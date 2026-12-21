"""
    Verification of the rules of project scope (plan 28, C5 follow-up): a check whose findings in a file depend on other
    files (`Layer.PROJECT`, or a check that spans the file set) is counted on the real project with only the text of
    the fixed file replaced, not on the one-file project of `engine.py:_single_file`, where it finds nothing.
"""
import dataclasses
import json
from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import Any

from sources.analysis.facts import FileFacts, extract_facts, lexical_typedef_names
from sources.analysis.project import LazyUnits, Located, ProjectContext, build_project_context
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.unit import CUnit, build_unit, lex_unit
from sources.constants import C_LANGUAGE
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import ActivePlan, BoundCheck
from sources.engine.runner import execute_plan, finish_diagnostics, spans_files
from sources.enums import Layer
from sources.languages.frontend import LanguageFrontend
from sources.languages.kinds import assign_kind
from sources.languages.registry import VANILLA_LANGUAGES
from sources.languages.view import ContextView


# Key, in the memo of a `ProjectContext`, of the cross-file facts of the files of each addon language (by language,
# then by path), computed once per pass and shared by every file fixed in it.
FACTS_MEMO_KEY: str = "fix:scope_facts"

# Key, in the memo of a `ProjectContext`, of the reverse indexes of its C facts (writers and definers of each name,
# includers of each file), built once per pass to find the C files a fix may affect.
C_INDEX_MEMO_KEY: str = "fix:scope_c_index"

# Key prefix, in the memo of a `ProjectContext`, of the hints of a language (`ProjectContext.language_hints`).
HINTS_MEMO_PREFIX: str = "hints:"

# Key, in the memo of a `ProjectContext`, of its configured frontends (`ProjectContext.frontend`).
FRONTENDS_MEMO_KEY: str = "frontends"


def project_scoped(bound: BoundCheck) -> bool:
    """
        Whether the findings of a check in a file depend on other files: its primitive needs the cross-file layer
        (`required_layer` at `Layer.PROJECT`, the layer that makes `check` link the index of a language), or the check
        runs on the whole file set at once (`runner.spans_files`).

        Parameters
        ----------
        bound : BoundCheck
            The check.

        Returns
        ----------
        bool
            True for a check of project scope.
    """
    return bound.primitive.required_layer(bound.check) >= Layer.PROJECT or spans_files(bound)


def scoped_rule_ids(plan: ActivePlan) -> frozenset[str]:
    """
        Rules of a plan (active or dormant) that hold at least one check of project scope.

        Parameters
        ----------
        plan : ActivePlan
            The plan.

        Returns
        ----------
        frozenset[str]
            Their IDs.
    """
    return frozenset(bound.rule.id for bound in (*plan.rules, *plan.dormant) if any(project_scoped(check) for check in bound.checks))


def restricted_plan(plan: ActivePlan, rule_ids: Iterable[str]) -> ActivePlan:
    """
        The plan reduced to some rules.

        Parameters
        ----------
        plan : ActivePlan
            The whole plan.
        rule_ids : Iterable[str]
            Rules kept.

        Returns
        ----------
        ActivePlan
            The reduced plan.
    """
    kept: frozenset[str] = frozenset(rule_ids)
    return dataclasses.replace(
        plan,
        rules=tuple(rule for rule in plan.rules if rule.rule.id in kept),
        dormant=tuple(rule for rule in plan.dormant if rule.rule.id in kept),
    )


def _same(first: Any, second: Any) -> bool:
    """
        Equality of two facts or hints that never raises (an object without a usable `==` is never equal).

        Parameters
        ----------
        first : Any
            First value.
        second : Any
            Second value.

        Returns
        ----------
        bool
            True when equal.
    """
    try:
        return bool(first == second)
    except Exception:  # noqa: BLE001 - an addon value without a usable == counts as changed
        return False


def _name_entries(facts: FileFacts) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """
        What one file contributes to the per-name hashes of `ProjectContext.dependency_digest`: its declarations and
        its uses, by name.

        Parameters
        ----------
        facts : FileFacts
            Facts of the file.

        Returns
        ----------
        tuple[dict[str, list[str]], dict[str, list[str]]]
            Declaration entries by name, use entries by name.
    """
    declarations: dict[str, list[str]] = {}
    uses: dict[str, list[str]] = {}
    groups: tuple[tuple[str, tuple[Any, ...]], ...] = (
        ("function", facts.functions), ("prototype", facts.prototypes), ("variable", facts.variables), ("typedef", facts.typedefs), ("macro", facts.macros),
    )
    for kind, items in groups:
        for item in items:
            declarations.setdefault(item.name, []).append(f"{kind}\0{json.dumps(item.to_dict(), sort_keys=True)}")
    for call in facts.calls:
        uses.setdefault(call.name, []).append(f"call\0{call.caller}")
    for name in facts.references:
        uses.setdefault(name, []).append("reference")
    return declarations, uses


# Key of the memo of a project that keeps the dependency digests of its files, shared by the counters of every file of
# a pass (plan 30: each counter computed them again for the whole project).
DIGESTS_MEMO_KEY: str = "fix:dependency-digests"

# Key of the memo of a project that keeps the hints of each of its files alone (`_original_hints`).
FILE_HINTS_MEMO_KEY: str = "fix:file-hints"


class Overlay(Mapping[str, Any]):
    """
        A mapping with a few entries changed or removed over a base mapping that stays untouched (plan 30,
        FIXSPEED-05): building one costs the size of the changes, not the size of the base. Keys keep the order of the
        base; keys new to it come last, in the order of the changes.
        (Mapping)

        Attributes
        ----------
        base : Mapping[str, Any]
            The base mapping.
        changes : Mapping[str, Any]
            Entries added or replaced.
        removed : frozenset[str]
            Keys of the base left out.
    """

    def __init__(self, base: Mapping[str, Any], changes: Mapping[str, Any], removed: Iterable[str] = ()) -> None:
        """
            Build the overlay (nothing is copied).

            Parameters
            ----------
            base : Mapping[str, Any]
                The base mapping.
            changes : Mapping[str, Any]
                Entries added or replaced.
            removed : Iterable[str]
                Keys of the base left out.

            Returns
            ----------
            None
                Nothing.
        """
        self.base: Mapping[str, Any] = base
        self.changes: Mapping[str, Any] = changes
        self.removed: frozenset[str] = frozenset(removed) - frozenset(changes)

    def __getitem__(self, key: str) -> Any:
        """
            The value of a key.

            Parameters
            ----------
            key : str
                The key.

            Returns
            ----------
            Any
                The value.

            Raises
            ----------
            KeyError
                The key is not in the overlay.
        """
        if key in self.changes:
            return self.changes[key]
        if key in self.removed:
            raise KeyError(key)
        return self.base[key]

    def __iter__(self) -> Iterator[str]:
        """
            The keys: those of the base (without the removed ones), then the new ones.

            Returns
            ----------
            Iterator[str]
                The keys.
        """
        for key in self.base:
            if key not in self.removed:
                yield key
        for key in self.changes:
            if key not in self.base:
                yield key

    def __len__(self) -> int:
        """
            The number of keys.

            Returns
            ----------
            int
                The count.
        """
        added: int = sum(1 for key in self.changes if key not in self.base)
        return len(self.base) - sum(1 for key in self.removed if key in self.base) + added

    def __contains__(self, key: object) -> bool:
        """
            Whether a key is in the overlay.

            Parameters
            ----------
            key : object
                The key.

            Returns
            ----------
            bool
                True when it is.
        """
        return key in self.changes or (key not in self.removed and key in self.base)


def _regrouped(project: ProjectContext, path: str, old: FileFacts, new: FileFacts) -> dict[str, Any]:
    """
        Cross-file indexes of a project with the facts of one file replaced (`build_project_context` groups them over
        every file): only the names the file declares, calls or references, before or after, are rebuilt, their
        entries kept in path order. A name new to the project comes last in its mapping (the order of the names is not
        read by the checks; the order of the entries of a name is).

        Parameters
        ----------
        project : ProjectContext
            The project (original facts).
        path : str
            The file.
        old : FileFacts
            Its facts in the project.
        new : FileFacts
            Its new facts.

        Returns
        ----------
        dict[str, Any]
            The new indexes, as keyword arguments of `dataclasses.replace`.
    """
    fields: tuple[tuple[str, str], ...] = (
        ("function_definitions", "functions"), ("function_prototypes", "prototypes"), ("calls", "calls"), ("variables", "variables"),
        ("typedefs", "typedefs"), ("macros", "macros"),
    )
    changed: dict[str, Any] = {}
    for index, attribute in fields:
        table: Mapping[str, tuple[Any, ...]] = getattr(project, index)
        updates: dict[str, tuple[Any, ...]] = {}
        removed: set[str] = set()
        for name in sorted({item.name for item in getattr(old, attribute)} | {item.name for item in getattr(new, attribute)}):
            kept: list[Any] = [entry for entry in table.get(name, ()) if entry.path != path]
            kept.extend(Located(path, item) for item in getattr(new, attribute) if item.name == name)
            kept.sort(key=lambda entry: entry.path)
            if kept:
                updates[name] = tuple(kept)
            else:
                removed.add(name)
        changed[index] = Overlay(table, updates, removed)
    references: Mapping[str, tuple[str, ...]] = project.references
    reference_updates: dict[str, tuple[str, ...]] = {}
    reference_removed: set[str] = set()
    for name in sorted(set(old.references) | set(new.references)):
        users: list[str] = [user for user in references.get(name, ()) if user != path]
        users.extend(path for reference in new.references if reference == name)
        users.sort()
        if users:
            reference_updates[name] = tuple(users)
        else:
            reference_removed.add(name)
    changed["references"] = Overlay(references, reference_updates, reference_removed)
    changed["includes"] = Overlay(project.includes, {path: new.includes})
    return changed


def _links(frontend: Any) -> bool:
    """
        Whether a frontend builds a cross-file index of its own (`LanguageFrontend.link` overridden).

        Parameters
        ----------
        frontend : Any
            The frontend, or None.

        Returns
        ----------
        bool
            True when it links an index.
    """
    return frontend is not None and type(frontend).link is not LanguageFrontend.link


class ScopedCounter:
    """
        Diagnostics of the rules of project scope of a plan, for the fixes of one file (one per `fix_file` call). Each
        candidate content gets a copy of the project with that file replaced (`substituted`), built from the files, C
        facts, addon facts and hints of the project whenever the edit cannot change them for the other files; the
        rules run on the fixed file and on the files whose cross-file dependencies changed (`affected`, the digests of
        the result cache, plan 09 section 8 and plan 26 SPEED-05), and the counts before come from the same files of
        the original project.

        Attributes
        ----------
        project : ProjectContext
            The whole project (original content).
        path : str
            The fixed file.
        rule_ids : frozenset[str]
            Rules of project scope of the plan.
        plan : ActivePlan
            The plan reduced to them.
        languages : frozenset[str]
            Languages of those rules.
    """

    def __init__(self, plan: ActivePlan, project: ProjectContext, path: str) -> None:
        """
            Prepare the counter (nothing is run yet).

            Parameters
            ----------
            plan : ActivePlan
                The whole plan.
            project : ProjectContext
                The whole project (original content).
            path : str
                The fixed file.

            Returns
            ----------
            None
                Nothing.
        """
        self.project: ProjectContext = project
        self.path: str = path
        self.rule_ids: frozenset[str] = scoped_rule_ids(plan)
        self.plan: ActivePlan = restricted_plan(plan, self.rule_ids)
        self.languages: frozenset[str] = frozenset(bound.rule.language for bound in (*self.plan.rules, *self.plan.dormant))
        self._before: dict[str, tuple[Diagnostic, ...]] = {}
        self._digests: dict[str, str | None] = project._memo.setdefault(DIGESTS_MEMO_KEY, {})
        self._names: frozenset[str] | None = None
        self._last: tuple[bytes, ProjectContext, tuple[str, ...], tuple[Diagnostic, ...]] | None = None

    @property
    def active(self) -> bool:
        """
            Whether the plan has a rule of project scope.

            Returns
            ----------
            bool
                True when it has one.
        """
        return bool(self.rule_ids)

    def _diagnostics(self, project: ProjectContext, files: Iterable[str]) -> tuple[Diagnostic, ...]:
        """
            Diagnostics of the rules of project scope in some files (no internal diagnostic about the files).

            Parameters
            ----------
            project : ProjectContext
                The project.
            files : Iterable[str]
                The files.

            Returns
            ----------
            tuple[Diagnostic, ...]
                The diagnostics located in these files.
        """
        wanted: frozenset[str] = frozenset(files)
        if not wanted:
            return ()
        raw: list[Diagnostic] = execute_plan(self.plan, project, sorted(wanted), file_diagnostics=False)[0]
        return tuple(item for item in finish_diagnostics(project, raw, self.plan, sorted(wanted)) if item.location.path in wanted and item.suppressed is None)

    def _before_of(self, files: Iterable[str]) -> tuple[Diagnostic, ...]:
        """
            Diagnostics of the original project in some files, each file run once per batch.

            Parameters
            ----------
            files : Iterable[str]
                The files.

            Returns
            ----------
            tuple[Diagnostic, ...]
                Their diagnostics.
        """
        paths: list[str] = sorted(set(files))
        missing: list[str] = [path for path in paths if path not in self._before]
        if missing:
            found: tuple[Diagnostic, ...] = self._diagnostics(self.project, missing)
            for path in missing:
                self._before[path] = tuple(item for item in found if item.location.path == path)
        return tuple(item for path in paths for item in self._before[path])

    def _language_facts(self, language: str) -> Mapping[str, Any]:
        """
            Cross-file facts of the files of an addon language in the original project (`LanguageFrontend.facts` of
            each unit), computed once per pass in the memo of the project; a file whose analysis or facts raise has
            none, as when the index is linked (`ContextView.link_index`).

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            Mapping[str, Any]
                Facts by path.
        """
        memo: dict[str, dict[str, Any]] = self.project._memo.setdefault(FACTS_MEMO_KEY, {})
        if language not in memo:
            frontend: Any = self.project.frontend(language)
            built: dict[str, Any] = {}
            units: dict[str, Any] = self.project._memo.get("language_units", {})
            for path, source in self.project.files.items():
                if source.language != language:
                    continue
                kept: bool = path in units
                unit: Any = self.project.language_unit(path)
                if unit is not None:
                    try:
                        built[path] = frontend.facts(unit)
                    except Exception:  # noqa: BLE001 - reported by the checks as an analysis error
                        pass
                if not kept:
                    self.project.release(path)
            memo[language] = built
        return memo[language]

    def _original_hints(self, frontend: Any, source: SourceFile) -> Any:
        """
            `_file_hints` of a file of the original project, kept in its memo: the counters of every file of a pass
            share them (plan 30).

            Parameters
            ----------
            frontend : Any
                The frontend.
            source : SourceFile
                The file, as in the original project.

            Returns
            ----------
            Any
                The hints, or None when the pre-pass raised.
        """
        memo: dict[str, Any] = self.project._memo.setdefault(FILE_HINTS_MEMO_KEY, {})
        key: str = f"{source.language}\0{source.path}"
        if key not in memo:
            memo[key] = self._file_hints(frontend, source)
        return memo[key]

    def _file_hints(self, frontend: Any, source: SourceFile) -> Any:
        """
            Hints of a language computed over one file only (`LanguageFrontend.hints`).

            Parameters
            ----------
            frontend : Any
                The frontend.
            source : SourceFile
                The file.

            Returns
            ----------
            Any
                The hints, or None when the pre-pass raised.
        """
        try:
            return frontend.hints([source], {})
        except Exception:  # noqa: BLE001 - the project is then analysed again in full
            return None

    def substituted(self, content: bytes) -> ProjectContext:
        """
            The project with the fixed file replaced by a new content. The other files are reused as loaded; their C
            facts and lexical typedef names too when the typedef names of the fixed file did not change (otherwise
            every C file is parsed again); for each addon language of a rule of project scope whose hints over the
            fixed file did not change, the hints of the project and the facts of the other files are reused, and the
            index is linked from them (otherwise the language is analysed again in full).

            Parameters
            ----------
            content : bytes
                New content of the fixed file.

            Returns
            ----------
            ProjectContext
                The new project.
        """
        project: ProjectContext = self.project
        old: SourceFile = project.files[self.path]
        quick: ProjectContext | None = self._patched(content)
        if quick is not None:
            for language in sorted(self.languages - {C_LANGUAGE}):
                self._seed(quick, language)
            return quick
        contents: dict[str, bytes] = {path: source.raw for path, source in project.files.items() if source.skipped is None}
        contents[self.path] = content
        skipped: dict[str, str] = {path: source.skipped for path, source in project.files.items() if source.skipped is not None}
        known: dict[str, SourceFile] = {path: source for path, source in project.files.items() if path != self.path}
        options: dict[str, Any] = {
            "root": project.root, "skipped": skipped, "languages": project.languages, "checked": project.checked, "file_kinds": project.file_kinds,
            "addon_settings": project.addon_settings, "project_files": project.project_files, "known_files": known,
        }
        same_names: bool = True
        if old.is_c_like:
            if self._names is None:
                self._names = lexical_typedef_names(old, lex_unit(old))
            probe: SourceFile = build_source_file(self.path, content, kind=old.kind, language=old.language)
            same_names = probe.is_c_like and lexical_typedef_names(probe, lex_unit(probe)) == self._names
        reuse: dict[str, Any] = {
            "facts": {path: facts for path, facts in project.facts.items() if path != self.path},
            "lexical_names": {path: frozenset() for path in project.facts if path != self.path},
            "extra_type_names": project.type_names,
        }
        new: ProjectContext = build_project_context(contents, **options, **(reuse if same_names else {}))
        if same_names and new.files[self.path].language != old.language:
            new = build_project_context(contents, **options)
        for language in sorted(self.languages - {C_LANGUAGE}):
            self._seed(new, language)
        return new

    def _patched(self, content: bytes) -> ProjectContext | None:
        """
            The substituted project without a new analysis of the project, when the new content keeps the kind of
            the file and, for a C file, its lexical typedef names (so the facts of the other files stay valid): the
            file, its unit and its facts are replaced, and the cross-file indexes are kept when its facts did not
            change (most layout fixes), else only the entries of the names it declares or uses are rebuilt
            (`_regrouped`).

            Parameters
            ----------
            content : bytes
                New content of the fixed file.

            Returns
            ----------
            ProjectContext | None
                The new project, or None when it needs a full analysis.
        """
        project: ProjectContext = self.project
        old: SourceFile = project.files[self.path]
        if old.skipped is not None:
            return None
        kind: str = assign_kind(self.path, content[:256], registry=project.languages.kinds if project.languages is not None else VANILLA_LANGUAGES.kinds,
                                languages=project.checked, files=project.file_kinds)
        if kind != old.kind:
            return None
        source: SourceFile = build_source_file(self.path, content, kind=kind, language=old.language)
        if source.is_c_like != old.is_c_like:
            return None
        files: Overlay = Overlay(project.files, {self.path: source})
        base_sources: Any = getattr(project.units, "_sources", None)
        sources: Mapping[str, SourceFile] = (Overlay(base_sources, {self.path: source}) if source.is_c_like else base_sources) if base_sources is not None \
            else MappingProxyType({path: item for path, item in files.items() if item.is_c_like})
        units: LazyUnits = LazyUnits(sources, project.type_names)
        facts: Mapping[str, FileFacts] = project.facts
        if source.is_c_like:
            if self._names is None:
                self._names = lexical_typedef_names(old, lex_unit(old))
            tokens: Any = lex_unit(source)
            if lexical_typedef_names(source, tokens) != self._names:
                return None
            unit: CUnit = build_unit(source, project.type_names, tokens)
            new_facts: FileFacts = extract_facts(unit)
            old_facts: FileFacts | None = project.facts.get(self.path)
            if old_facts is None:
                return None
            units.store(unit)
            facts = Overlay(project.facts, {self.path: new_facts})
            if not _same(new_facts.to_dict(), old_facts.to_dict()):
                return dataclasses.replace(project, files=files, units=units, facts=facts, _memo={},
                                           **_regrouped(project, self.path, old_facts, new_facts))
        return dataclasses.replace(project, files=files, units=units, facts=facts, _memo={})

    def _seed(self, new: ProjectContext, language: str) -> None:
        """
            Give a substituted project the hints and the index of an addon language built from those of the original
            project, when the hints over the fixed file did not change (the hints of a language are taken as the
            union of what each file contributes, as the `cached` argument of `LanguageFrontend.hints` assumes).

            Parameters
            ----------
            new : ProjectContext
                The substituted project.
            language : str
                The language.

            Returns
            ----------
            None
                Nothing.
        """
        frontend: Any = self.project.frontend(language)
        if frontend is None or self.project.hints_failure(language) is not None:
            return
        new._memo.setdefault(FRONTENDS_MEMO_KEY, {})[language] = frontend
        old_source: SourceFile = self.project.files[self.path]
        new_source: SourceFile = new.files[self.path]
        if old_source.language == language or new_source.language == language:
            before: Any = self._original_hints(frontend, old_source) if old_source.language == language else None
            after: Any = self._file_hints(frontend, new_source) if new_source.language == language else None
            if before is None or after is None or not _same(before, after):
                return
        new._memo[HINTS_MEMO_PREFIX + language] = self.project.language_hints(language)
        if not _links(frontend):
            return
        known: dict[str, Any] = {path: facts for path, facts in self._language_facts(language).items() if path != self.path}
        if new_source.language == language:
            unit: Any = new.language_unit(self.path)
            if unit is not None:
                try:
                    known[self.path] = frontend.facts(unit)
                except Exception:  # noqa: BLE001 - reported by the checks as an analysis error
                    pass
        ContextView(new).link_index(language, known)

    def _digest(self, project: ProjectContext, path: str) -> str | None:
        """
            Cross-file dependency digest of a file, as the result cache computes it: `ProjectContext.dependency_digest`
            for C, `LanguageFrontend.dependency_digest` for an addon language that declares one, "" otherwise.

            Parameters
            ----------
            project : ProjectContext
                The project.
            path : str
                The file.

            Returns
            ----------
            str | None
                The digest, or None when the frontend raised.
        """
        source: SourceFile = project.files[path]
        if source.language == C_LANGUAGE:
            return project.dependency_digest(path) if path in project.facts else ""
        frontend: Any = project.frontend(source.language)
        if frontend is None or type(frontend).dependency_digest is LanguageFrontend.dependency_digest:
            return ""
        try:
            return str(frontend.dependency_digest(path, project))
        except Exception:  # noqa: BLE001 - the file is then counted as affected
            return None

    def _own_facts(self, project: ProjectContext) -> Any:
        """
            Cross-file facts of the fixed file in a project (C facts, or the facts of its addon frontend).

            Parameters
            ----------
            project : ProjectContext
                The project.

            Returns
            ----------
            Any
                The facts, or None when there are none.
        """
        source: SourceFile = project.files[self.path]
        if source.language == C_LANGUAGE:
            facts: Any = project.facts.get(self.path)
            return facts.to_dict() if facts is not None else None
        frontend: Any = project.frontend(source.language)
        unit: Any = project.language_unit(self.path) if frontend is not None else None
        if unit is None:
            return None
        try:
            return frontend.facts(unit)
        except Exception:  # noqa: BLE001 - counted as a change
            return None

    def _c_index(self) -> tuple[Mapping[str, frozenset[str]], Mapping[str, frozenset[str]], Mapping[str, frozenset[str]]]:
        """
            Reverse indexes of the C facts of the original project, built once per pass in its memo: the files that
            write each name, the files that define each function or variable, and the files that include each file
            (directly or not).

            Returns
            ----------
            tuple[Mapping[str, frozenset[str]], Mapping[str, frozenset[str]], Mapping[str, frozenset[str]]]
                Writers by name, definers by name, includers by path.
        """
        cached: Any = self.project._memo.get(C_INDEX_MEMO_KEY)
        if cached is None:
            writers: dict[str, set[str]] = {}
            definers: dict[str, set[str]] = {}
            includers: dict[str, set[str]] = {}
            for path, facts in self.project.facts.items():
                for name in facts.identifiers:
                    writers.setdefault(name, set()).add(path)
                for name in {item.name for item in facts.functions} | {item.name for item in facts.variables}:
                    definers.setdefault(name, set()).add(path)
                for header in self.project.included_files(path):
                    includers.setdefault(header, set()).add(path)
            cached = tuple({key: frozenset(value) for key, value in table.items()} for table in (writers, definers, includers))
            self.project._memo[C_INDEX_MEMO_KEY] = cached
        return cached

    def _c_candidates(self, new: ProjectContext) -> frozenset[str] | None:
        """
            C files whose dependency digest (`ProjectContext.dependency_digest`) may differ in the new project: the
            files that write a name whose declarations in the fixed file changed, the files that define a name whose
            uses in the fixed file changed, and the files that include the fixed file. The other digests are not
            computed.

            Parameters
            ----------
            new : ProjectContext
                The substituted project.

            Returns
            ----------
            frozenset[str] | None
                The files, or None when the fixed file has no C facts in one of the projects (every file is a
                candidate).
        """
        old_facts: FileFacts | None = self.project.facts.get(self.path)
        new_facts: FileFacts | None = new.facts.get(self.path)
        if old_facts is None or new_facts is None:
            return None
        writers, definers, includers = self._c_index()
        declared: set[str] = set()
        used: set[str] = set()
        before: tuple[dict[str, list[str]], dict[str, list[str]]] = _name_entries(old_facts)
        after: tuple[dict[str, list[str]], dict[str, list[str]]] = _name_entries(new_facts)
        for name in set(before[0]) | set(after[0]):
            if sorted(before[0].get(name, [])) != sorted(after[0].get(name, [])):
                declared.add(name)
        for name in set(before[1]) | set(after[1]):
            if sorted(before[1].get(name, [])) != sorted(after[1].get(name, [])):
                used.add(name)
        found: set[str] = set(includers.get(self.path, frozenset()))
        for name in declared:
            found |= writers.get(name, frozenset())
        for name in used:
            found |= definers.get(name, frozenset())
        return frozenset(found)

    def affected(self, new: ProjectContext) -> tuple[str, ...]:
        """
            Other files whose findings of project scope may change with the new content: none when the cross-file
            facts of the fixed file did not change, else the files of the languages of those rules whose dependency
            digest changed (or could not be computed).

            Parameters
            ----------
            new : ProjectContext
                The substituted project.

            Returns
            ----------
            tuple[str, ...]
                The files, sorted.
        """
        old_facts: Any = self._own_facts(self.project)
        new_facts: Any = self._own_facts(new)
        if old_facts is not None and new_facts is not None and _same(old_facts, new_facts):
            return ()
        files: list[str] = []
        candidates: frozenset[str] | None = self._c_candidates(new)
        for path, source in new.files.items():
            if path == self.path or source.language not in self.languages:
                continue
            if source.language == C_LANGUAGE and candidates is not None and path not in candidates:
                continue
            if path not in self._digests:
                self._digests[path] = self._digest(self.project, path)
            before: str | None = self._digests[path]
            after: str | None = self._digest(new, path)
            if before is None or after is None or before != after:
                files.append(path)
        return tuple(files)

    def substituted_files(self, contents: Mapping[str, bytes]) -> ProjectContext:
        """
            The project with several files replaced (a multi-file fix, plan 28 C6), analysed again in full; the other
            files are reused as loaded.

            Parameters
            ----------
            contents : Mapping[str, bytes]
                New content of each replaced file.

            Returns
            ----------
            ProjectContext
                The new project.
        """
        project: ProjectContext = self.project
        files: dict[str, bytes] = {path: source.raw for path, source in project.files.items() if source.skipped is None}
        files.update(contents)
        skipped: dict[str, str] = {path: source.skipped for path, source in project.files.items() if source.skipped is not None}
        known: dict[str, SourceFile] = {path: source for path, source in project.files.items() if path not in contents}
        return build_project_context(files, root=project.root, skipped=skipped, languages=project.languages, checked=project.checked,
                                     file_kinds=project.file_kinds, addon_settings=project.addon_settings, project_files=project.project_files,
                                     known_files=known)

    def compare_files(self, contents: Mapping[str, bytes], rule_ids: Iterable[str]) -> tuple[tuple[Diagnostic, ...], tuple[Diagnostic, ...], ProjectContext]:
        """
            `compare` for a multi-file fix (plan 28, C6): diagnostics of some rules of project scope before and after
            new contents of several files, counted once on the project with every one of them replaced, in those
            files and in the other files of the languages of those rules whose dependency digest changed (or could not
            be computed). One file is `compare` itself.

            Parameters
            ----------
            contents : Mapping[str, bytes]
                New content of each edited file.
            rule_ids : Iterable[str]
                Rules counted.

            Returns
            ----------
            tuple[tuple[Diagnostic, ...], tuple[Diagnostic, ...], ProjectContext]
                Diagnostics before, diagnostics after, and the substituted project.
        """
        if set(contents) == {self.path}:
            return self.compare(contents[self.path], rule_ids)
        new: ProjectContext = self.substituted_files(contents)
        files: list[str] = sorted(contents)
        for path, source in sorted(new.files.items()):
            if path in contents or source.language not in self.languages:
                continue
            if path not in self._digests:
                self._digests[path] = self._digest(self.project, path)
            before: str | None = self._digests[path]
            after: str | None = self._digest(new, path)
            if before is None or after is None or before != after:
                files.append(path)
        wanted: frozenset[str] = frozenset(rule_ids) & self.rule_ids
        after_items: tuple[Diagnostic, ...] = self._diagnostics(new, files)
        before_items: tuple[Diagnostic, ...] = self._before_of(files)
        return (tuple(item for item in before_items if item.rule_id in wanted), tuple(item for item in after_items if item.rule_id in wanted), new)

    def compare(self, content: bytes, rule_ids: Iterable[str]) -> tuple[tuple[Diagnostic, ...], tuple[Diagnostic, ...], ProjectContext]:
        """
            Diagnostics of some rules of project scope before and after a new content of the fixed file, in that file
            and the affected files (the last content is kept, so the batch and its retries share it).

            Parameters
            ----------
            content : bytes
                New content of the fixed file.
            rule_ids : Iterable[str]
                Rules counted (those of the plan being verified).

            Returns
            ----------
            tuple[tuple[Diagnostic, ...], tuple[Diagnostic, ...], ProjectContext]
                Diagnostics before, diagnostics after, and the substituted project.
        """
        if self._last is None or self._last[0] != content:
            new: ProjectContext = self.substituted(content)
            files: tuple[str, ...] = (self.path, *self.affected(new))
            self._last = (content, new, files, self._diagnostics(new, files))
        _, new, files, after = self._last
        wanted: frozenset[str] = frozenset(rule_ids) & self.rule_ids
        before: tuple[Diagnostic, ...] = self._before_of(files)
        return (tuple(item for item in before if item.rule_id in wanted), tuple(item for item in after if item.rule_id in wanted), new)
