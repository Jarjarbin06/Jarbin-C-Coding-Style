import difflib
import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from sources.constants import (
    IGNORED_SUPPRESSION_CODE,
    INVALID_SUPPRESSION_CODE,
    JCCS_FORM,
    SUPPRESSION_NATIVE_ALL,
    SUPPRESSION_NATIVE_NONE,
    SYNTAX_ERROR_CODE,
    UNUSED_SUPPRESSION_CODE,
    UNUSED_SUPPRESSION_FIXER,
    VANILLA_COMMENT_MARKERS,
)
from sources.diagnostics.directives import NO_DIRECTIVES, Directive, DirectiveFile, Selector, has_candidate, read_directives
from sources.diagnostics.model import Diagnostic, Location, Suppression
from sources.enums import FixApplicability, SeverityLevel, SuppressionPolicy, SuppressionScope
from sources.errors.config import ProjectConfigError


# Kind of a suppression written in the file (plan 25, section 7.2).
INLINE_KIND: str = "inline"

# Key of the directives read in a project, in `ProjectContext._memo` (plan 36, POLISH-02).
DIRECTIVES_MEMO_KEY: str = "suppression:directives"

# Narrowest scope first: a finding covered by several directives records the narrowest one (plan 25, section 7.1).
SCOPE_ORDER: dict[SuppressionScope, int] = {SuppressionScope.LINE: 0, SuppressionScope.NEXT_LINE: 1, SuppressionScope.BLOCK: 2, SuppressionScope.FILE: 3}

# Prefix of the internal codes, never suppressible and never a selector (plan 25, section 3.1).
INTERNAL_PREFIX: str = "jccs/"

# Number of suggestions given for an unknown selector.
SUGGESTIONS: int = 3


@dataclass(frozen=True, slots=True)
class RuleTarget:
    """
        What a selector may name: one rule of the catalog (plan 25, section 4.2).
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Qualified rule ID.
        language : str
            Language of the rule.
        suppressible : bool
            Whether inline directives may suppress it (rule file, `fatal`, `[rule:<id>] suppressible = false`).
        checks : frozenset[str]
            Its check IDs.
    """

    rule_id: str
    language: str
    suppressible: bool
    checks: frozenset[str]


@dataclass(frozen=True, slots=True)
class SuppressionContext:
    """
        What a run needs to apply the directives of its files (plan 25, section 7): the policy and the rules every
        selector may name.
        (dataclass)

        Attributes
        ----------
        policy : SuppressionPolicy
            `[suppressions] policy` (allow when unset).
        native : frozenset[str] | None
            Native tools honoured (None: every tool).
        unused : SeverityLevel | None
            Severity of `jccs/unused-suppression` (None: not reported).
        honoured : bool
            False under `--no-suppressions`: directives are read but none is honoured, and no hygiene diagnostic.
        names : Mapping[str, Mapping[str, tuple[str, ...]]]
            Language -> case-folded selector (ID, code, Epitech reference, alias) -> rule IDs.
        rules : Mapping[str, RuleTarget]
            Every rule a selector may name, by qualified ID.
        active : Mapping[str, Any]
            Rule ID -> bound rule of the run (`BoundRule.accepts`), for the unused detection.
        native_names : Mapping[str, Mapping[str, Mapping[str, tuple[str, ...]]]]
            Language -> tool -> case-folded native name -> JCCS codes, from the `names` tables of the native forms.
        labels : Mapping[str, str]
            Case-folded selector -> the selector as the rules write it, for the suggestions.
    """

    policy: SuppressionPolicy = SuppressionPolicy.ALLOW
    native: frozenset[str] | None = None
    unused: SeverityLevel | None = SeverityLevel.INFO
    honoured: bool = True
    names: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=lambda: MappingProxyType({}))
    rules: Mapping[str, RuleTarget] = field(default_factory=lambda: MappingProxyType({}))
    active: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    native_names: Mapping[str, Mapping[str, Mapping[str, tuple[str, ...]]]] = field(default_factory=lambda: MappingProxyType({}))
    labels: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True, slots=True)
class _Resolved:
    """
        A selector resolved against the rules of the file's language.
        (dataclass)

        Attributes
        ----------
        selector : Selector
            The selector.
        rule_ids : tuple[str, ...]
            Rules it names.
        check : str | None
            Check it names, or None for the whole rule.
    """

    selector: Selector
    rule_ids: tuple[str, ...]
    check: str | None


def build_context(catalog: Any, plan: Any, config: Any, honoured: bool = True, registry: Any = None) -> SuppressionContext:
    """
        Suppression context of a run (plan 25, sections 4.2 and 10): every rule of the catalog by its names, per
        language, the policy of `[suppressions]` and the tightening of `[rule:<id>] suppressible = false`.

        Parameters
        ----------
        catalog : RuleCatalog
            Every rule known to the run.
        plan : ActivePlan
            The plan (active rules).
        config : ProjectConfig
            The project configuration.
        honoured : bool
            False under `--no-suppressions`.
        registry : LanguageRegistry | None
            Languages of the run (native forms of the addons), or None without addons.

        Returns
        ----------
        SuppressionContext
            The context.

        Raises
        ----------
        ProjectConfigError
            `[suppressions] native` names a tool no loaded addon declares.
    """
    tightened: set[str] = set()
    for settings in config.rules.values():
        if settings.suppressible is False:
            try:
                tightened.update(item.rule_id for item in catalog.resolve(settings.rule_id))
            except Exception:  # noqa: BLE001 - an unknown [rule:<id>] is reported by the plan, not here
                continue
    names: dict[str, dict[str, list[str]]] = {}
    labels: dict[str, str] = {}
    rules: dict[str, RuleTarget] = {}
    for rule_id, rule in catalog.rules.items():
        suppressible: bool = rule.suppressible and rule.severity is not SeverityLevel.FATAL and rule_id not in tightened
        rules[rule_id] = RuleTarget(rule_id, rule.language, suppressible, frozenset(check.id for check in rule.checks))
        language: dict[str, list[str]] = names.setdefault(rule.language, {})
        for name in rule.selectors:
            labels.setdefault(name.casefold(), name)
            owners: list[str] = language.setdefault(name.casefold(), [])
            if rule_id not in owners:
                owners.append(rule_id)
    native_names: dict[str, dict[str, dict[str, tuple[str, ...]]]] = {}
    tools: set[str] = set()
    for language in (registry.languages if registry is not None else ()):
        for form in registry.native_forms(language):
            tools.add(form.tool)
            table: dict[str, tuple[str, ...]] = native_names.setdefault(language, {}).setdefault(form.tool, {})
            table.update({name.casefold(): tuple(codes) for name, codes in form.names.items()})
    settings_: Any = config.suppressions
    native: frozenset[str] | None = None
    if settings_.native is not None and tuple(settings_.native) != (SUPPRESSION_NATIVE_ALL,):
        native = frozenset() if tuple(settings_.native) == (SUPPRESSION_NATIVE_NONE,) else frozenset(settings_.native)
        unknown: list[str] = sorted(native - tools)
        if unknown:
            close: list[str] = difflib.get_close_matches(unknown[0], sorted(tools), 1)
            raise ProjectConfigError(f"[suppressions] native names unknown tool(s): {', '.join(unknown)}.",
                                     (f"Did you mean '{close[0]}'? " if close else "") + ("Tools of the enabled addons: " + ", ".join(sorted(tools)) + "." if tools else
                                                                                            "No enabled addon declares a native form: write all or none."),
                                     path=config.source)
    unused: SeverityLevel | None = SeverityLevel.INFO
    if settings_.unused is not None:
        unused = None if settings_.unused == "off" else SeverityLevel(settings_.unused)
    active: dict[str, Any] = {bound.rule.id: bound for bound in plan.rules}
    return SuppressionContext(
        settings_.policy or SuppressionPolicy.ALLOW, native, unused, honoured,
        MappingProxyType({language: MappingProxyType({key: tuple(value) for key, value in table.items()}) for language, table in names.items()}),
        MappingProxyType(rules), MappingProxyType(active),
        MappingProxyType({language: MappingProxyType({tool: MappingProxyType(table) for tool, table in by_tool.items()}) for language, by_tool in native_names.items()}),
        MappingProxyType(labels),
    )


def may_hold_directives(project: Any, path: str) -> bool:
    """
        The pre-scan of one project file (plan 25, section 5.3): whether its text may hold a JCCS directive or a
        native form of its language. A file of no language, binary or skipped never does.

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            Relative POSIX path.

        Returns
        ----------
        bool
            False when the file surely holds no directive (`file_directives` then reads nothing).
    """
    source: Any = project.files.get(path)
    if source is None or source.binary or source.skipped is not None or not source.language:
        return False
    registry: Any = project.languages
    forms: tuple[Any, ...] = registry.native_forms(source.language) if registry is not None else ()
    return has_candidate(source.text, tuple(form.marker for form in forms))


def directive_signature(project: Any, language: str) -> str:
    """
        What the reading of the directives of a language depends on besides the file (the cache key of plan 25,
        section 7.7): its comment markers and the fields of its native forms that change what is read.

        Parameters
        ----------
        project : ProjectContext
            The project.
        language : str
            The language.

        Returns
        ----------
        str
            Hexadecimal sha256.
    """
    registry: Any = project.languages
    markers: tuple[str, ...] = registry.comment_markers(language) if registry is not None else VANILLA_COMMENT_MARKERS.get(language, ())
    forms: tuple[Any, ...] = registry.native_forms(language) if registry is not None else ()
    digest: "hashlib._Hash" = hashlib.sha256(f"jccs-directives\0{language}\0{markers!r}".encode("utf-8"))
    for form in forms:
        fields: tuple[Any, ...] = (form.tool, form.marker, form.pattern, str(form.scope), str(form.next_line), form.separator, form.case_sensitive,
                                   str(form.position), form.header_file)
        digest.update(f"\0{fields!r}".encode("utf-8"))
    return digest.hexdigest()


def file_directives(project: Any, path: str) -> DirectiveFile:
    """
        Directives of one project file: from its comment tokens when its language has tokens, from its lines with
        the comment markers of its language otherwise (plan 25, section 5). A file without the text `jccs` is not
        analysed for this.

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            Relative POSIX path.

        Returns
        ----------
        DirectiveFile
            The directives and problems (none for a file of no language, binary or skipped).
    """
    if not may_hold_directives(project, path):
        return NO_DIRECTIVES
    memo: dict[str, DirectiveFile] | None = _directive_memo(project)
    if memo is not None and path in memo:
        return memo[path]
    source: Any = project.files[path]
    registry: Any = project.languages
    markers: tuple[str, ...] = registry.comment_markers(source.language) if registry is not None else VANILLA_COMMENT_MARKERS.get(source.language, ())
    forms: tuple[Any, ...] = registry.native_forms(source.language) if registry is not None else ()
    unit: Any = project.unit(path) if source.language == "c" else project.language_unit(path)
    tokens: Sequence[Any] = tuple(getattr(unit, "tokens", ()) or ()) if unit is not None else ()
    frontend: Any = project.frontend(source.language) if registry is not None else None
    if frontend is None and source.language == "c":
        from sources.languages.c.frontend import CFrontend
        frontend = CFrontend()
    vocabulary: Any = getattr(frontend, "vocabulary", None)
    comment_kinds: frozenset[str] = vocabulary.token_kinds_of("comment") if vocabulary is not None else frozenset({"comment"})
    trivia_kinds: frozenset[str] = frozenset(str(kind) for kind in vocabulary.trivia_kinds) if vocabulary is not None else frozenset()
    found: DirectiveFile = read_directives(source, tokens, comment_kinds, trivia_kinds, markers, forms)
    if memo is not None:
        memo[path] = found
    return found


def _directive_memo(project: Any) -> dict[str, DirectiveFile] | None:
    """
        Directives already read in a project, by path (plan 36, POLISH-02): read while the file's analysis is in
        memory, during the checks, so that the finishing of the run never analyses a file again for its comments.

        Parameters
        ----------
        project : ProjectContext
            The project (any object without `_memo` keeps nothing).

        Returns
        ----------
        dict[str, DirectiveFile] | None
            The memo, or None.
    """
    memo: Any = getattr(project, "_memo", None)
    return memo.setdefault(DIRECTIVES_MEMO_KEY, {}) if isinstance(memo, dict) else None


def remember_directives(project: Any, path: str, found: DirectiveFile | None = None) -> DirectiveFile | None:
    """
        Read the directives of a file now, or keep directives read elsewhere (a worker process), so that
        `file_directives` returns them without reading the file again (plan 36, POLISH-02).

        Parameters
        ----------
        project : ProjectContext
            The project.
        path : str
            Relative POSIX path.
        found : DirectiveFile | None
            Directives read by a worker, or None to read them here.

        Returns
        ----------
        DirectiveFile | None
            The directives, or None when the file surely holds none (nothing is kept).
    """
    if found is None:
        read: DirectiveFile = file_directives(project, path)
        return None if read is NO_DIRECTIVES else read
    memo: dict[str, DirectiveFile] | None = _directive_memo(project)
    if memo is not None:
        memo[path] = found
    return found


def _hygiene(code: str, severity: SeverityLevel, path: str, line: int, column: int, end_column: int, message: str, data: Mapping[str, Any]) -> Diagnostic:
    """
        One hygiene diagnostic of a directive (plan 25, section 9.1).

        Parameters
        ----------
        code : str
            `jccs/invalid-suppression`, `jccs/unused-suppression` or `jccs/ignored-suppression`.
        severity : SeverityLevel
            Its severity.
        path : str
            File.
        line : int
            1-based line.
        column : int
            1-based column.
        end_column : int
            1-based column just after the span.
        message : str
            The message.
        data : Mapping[str, Any]
            Structured payload.

        Returns
        ----------
        Diagnostic
            The diagnostic.
    """
    return Diagnostic(code, None, code, severity, message, Location(path, line, column, line, end_column), data=MappingProxyType(dict(data)))


def _resolve(context: SuppressionContext, language: str, selector: Selector) -> tuple[_Resolved | None, str, str]:
    """
        Resolve one selector against the rules of a language (plan 25, section 4.2).

        Parameters
        ----------
        context : SuppressionContext
            The run.
        language : str
            Language of the file.
        selector : Selector
            The selector.

        Returns
        ----------
        tuple[_Resolved | None, str, str]
            (resolution, problem, hint): the resolution, or None with what is wrong.
    """
    text: str = selector.text
    key: str = selector.key
    if key.startswith(INTERNAL_PREFIX):
        return None, f"'{text}' is an internal code and cannot be suppressed", ""
    table: Mapping[str, tuple[str, ...]] = context.names.get(language, MappingProxyType({}))
    rule_ids: tuple[str, ...] | None = table.get(key)
    check: str | None = None
    if rule_ids is None and ":" in key:
        base: str = key.rpartition(":")[0]
        found: tuple[str, ...] | None = table.get(base)
        if found is not None:
            checks: set[str] = {item for rule_id in found for item in context.rules[rule_id].checks}
            original: str = text.rpartition(":")[2]
            if original not in checks:
                return None, f"rule '{text.rpartition(':')[0]}' has no check '{original}'", "checks: " + ", ".join(sorted(checks)) if checks else ""
            rule_ids, check = found, original
    if rule_ids is None:
        other: list[str] = [name for name, table_ in context.names.items() if name != language and key in table_]
        if other:
            return None, f"'{text}' is a rule of another language ({', '.join(sorted(other))})", f"a {language} file can only suppress {language} rules"
        close: list[str] = [context.labels.get(item, item) for item in difflib.get_close_matches(key, list(table), SUGGESTIONS)]
        return None, f"unknown rule '{text}'", ("did you mean " + ", ".join(close) + "?") if close else "name a rule code, an alias or a qualified rule ID"
    return _Resolved(selector, rule_ids, check), "", ""


def _resolve_native(context: SuppressionContext, language: str, directive: Directive) -> tuple[_Resolved, ...]:
    """
        Names of a native directive resolved to rules (plan 25, section 6.2): the `names` table of the tool, then the
        codes and aliases of the language. A name that resolves to nothing belongs to the other tool and is skipped;
        a rule that cannot be suppressed inline is skipped too.

        Parameters
        ----------
        context : SuppressionContext
            The run.
        language : str
            Language of the file.
        directive : Directive
            A directive of a native form.

        Returns
        ----------
        tuple[_Resolved, ...]
            The resolved names (empty: the directive does nothing).
    """
    table: Mapping[str, tuple[str, ...]] = context.native_names.get(language, MappingProxyType({})).get(directive.form, MappingProxyType({}))
    codes: Mapping[str, tuple[str, ...]] = context.names.get(language, MappingProxyType({}))
    items: list[_Resolved] = []
    for selector in directive.selectors:
        keys: tuple[str, ...] = tuple(code.casefold() for code in table.get(selector.key, (selector.text,)))
        rule_ids: tuple[str, ...] = tuple(dict.fromkeys(rule_id for key in keys for rule_id in codes.get(key, ()) if context.rules[rule_id].suppressible))
        if rule_ids:
            items.append(_Resolved(selector, rule_ids, None))
    return tuple(items)


def _covering(directives: Sequence[Directive], resolved: Mapping[int, tuple[_Resolved, ...]], diagnostic: Diagnostic) -> list[tuple[int, int]]:
    """
        Directives (and their selectors) whose scope covers a diagnostic and whose selectors name it.

        Parameters
        ----------
        directives : Sequence[Directive]
            Honoured directives of the file.
        resolved : Mapping[int, tuple[_Resolved, ...]]
            Resolved selectors by directive index.
        diagnostic : Diagnostic
            The diagnostic.

        Returns
        ----------
        list[tuple[int, int]]
            Matching (directive index, selector index) pairs.
    """
    line: int = diagnostic.location.line
    found: list[tuple[int, int]] = []
    for index, directive in enumerate(directives):
        if not directive.covers(line):
            continue
        for position, item in enumerate(resolved.get(index, ())):
            if diagnostic.rule_id in item.rule_ids and (item.check is None or item.check == diagnostic.check_id):
                found.append((index, position))
    return found


def _offset(source: Any, line: int, column: int) -> int:
    """
        Character offset of a 1-based line and column of a file.

        Parameters
        ----------
        source : SourceFile
            The file.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        int
            The offset in the decoded text.
    """
    return source.lines[line - 1].start + column - 1


def _comment_removal(source: Any, directive: Directive) -> tuple[int, int] | None:
    """
        Characters to delete to remove the comment segment of a directive whose every selector is unused (plan 25,
        section 9.4): an own-line comment goes with its line, a trailing one with the spaces before it, a directive
        after another line comment marker with the spaces before its marker.

        Parameters
        ----------
        source : SourceFile
            The file.
        directive : Directive
            The directive.

        Returns
        ----------
        tuple[int, int] | None
            (start, end) offsets, or None when the comment holds other text the fix cannot keep apart.
    """
    place = directive.comment
    line = source.lines[place.line - 1]
    if place.alone and place.line == place.end_line:
        if place.own_line:
            return line.start, line.start + len(line.text) + len(line.eol)
        before: str = line.text[:place.column - 1]
        return line.start + len(before.rstrip(" \t")), line.start + place.end_column - 1
    if not place.block and place.marker_column != place.column and directive.end_column >= len(line.text.rstrip()) + 1:
        before = line.text[:place.marker_column - 1]
        return line.start + len(before.rstrip(" \t")), line.start + len(line.text.rstrip())
    return None


def _removal_edits(source: Any, directive: Directive, unused: Sequence[Selector]) -> list[list[Any]] | None:
    """
        Edits of the unused-directive fixer for one directive (plan 25, section 9.4): the unused selectors leave the
        list (and the same ones leave the list of the matching `ignore-end`), or the whole comment goes when none is
        left.

        Parameters
        ----------
        source : SourceFile
            The file.
        directive : Directive
            The directive (an `ignore-begin` carries its `end`).
        unused : Sequence[Selector]
            Its unused selectors.

        Returns
        ----------
        list[list[Any]] | None
            `[start, end, replacement]` edits, or None when the fix is not offered.
    """
    gone: set[str] = {item.key for item in unused}
    parts: list[Directive] = [directive] + ([directive.end] if directive.end is not None else [])
    edits: list[list[Any]] = []
    for part in parts:
        kept: list[Selector] = [item for item in part.selectors if item.key not in gone]
        if not kept:
            span: tuple[int, int] | None = _comment_removal(source, part)
            if span is None:
                return None
            edits.append([span[0], span[1], ""])
            continue
        first: Selector = part.selectors[0]
        last: Selector = part.selectors[-1]
        edits.append([_offset(source, first.line, first.column), _offset(source, last.line, last.end_column), ", ".join(item.text for item in kept)])
    return edits


def apply_suppressions(project: Any, diagnostics: Sequence[Diagnostic], context: SuppressionContext | None, files: Iterable[str],
                       read: Callable[[Any, str], DirectiveFile] = file_directives,
                       progress: Callable[[int, int], None] | None = None) -> list[Diagnostic]:
    """
        Mark the diagnostics the directives of their files suppress, and add the hygiene diagnostics of the
        directives (plan 25, sections 7 and 9). Never drops a diagnostic.

        Parameters
        ----------
        project : ProjectContext
            The project.
        diagnostics : Sequence[Diagnostic]
            Diagnostics of the run, without fingerprints.
        context : SuppressionContext | None
            The run's context (None: nothing to apply).
        files : Iterable[str]
            Files analysed by the run (their directives are read even when they have no finding).
        read : Callable[[Any, str], DirectiveFile]
            Reads the directives of one file (`file_directives`, or the cached reader of `engine/incremental.py`).
        progress : Callable[[int, int], None] | None
            Called with (files read, files) after the directives of each file are read, or None.

        Returns
        ----------
        list[Diagnostic]
            The diagnostics, suppressed ones marked, followed by the hygiene diagnostics.
    """
    if context is None or not context.honoured:
        return list(diagnostics)
    by_path: dict[str, list[int]] = {}
    for index, diagnostic in enumerate(diagnostics):
        by_path.setdefault(diagnostic.location.path, []).append(index)
    result: list[Diagnostic] = list(diagnostics)
    hygiene: list[Diagnostic] = []
    paths: list[str] = sorted(set(files))
    for done, path in enumerate(paths, 1):
        found: DirectiveFile = read(project, path)
        if progress is not None:
            progress(done, len(paths))
        selected: list[Directive] = [item for item in found.directives if item.form == JCCS_FORM or context.native is None or item.form in context.native]
        if not selected and not found.problems and not found.ignored:
            continue
        indexes: list[int] = by_path.get(path, [])
        for ignored in found.ignored:
            if context.native is None or ignored.tool in context.native:
                hygiene.append(_hygiene(IGNORED_SUPPRESSION_CODE, SeverityLevel.INFO, path, ignored.line, ignored.column, ignored.end_column,
                                        ignored.message + (f" ({ignored.hint})" if ignored.hint else ""), {"form": ignored.tool, "reason": "form"}))
        if context.policy is SuppressionPolicy.FORBID:
            for directive in selected:
                hygiene.append(_hygiene(IGNORED_SUPPRESSION_CODE, SeverityLevel.INFO, path, directive.line, directive.column, directive.end_column,
                                        "suppression directives are not honoured in this project ([suppressions] policy = forbid)",
                                        {"form": directive.form, "reason": "policy"}))
            continue
        for problem in found.problems:
            hygiene.append(_hygiene(INVALID_SUPPRESSION_CODE, SeverityLevel.MINOR, path, problem.line, problem.column, problem.end_column,
                                    problem.message + (f" ({problem.hint})" if problem.hint else ""), {"problem": problem.message}))
        language: str = project.files[path].language
        honoured: list[Directive] = []
        resolved: dict[int, tuple[_Resolved, ...]] = {}
        for directive in selected:
            if directive.form != JCCS_FORM:
                if context.policy is SuppressionPolicy.REQUIRE_REASON:
                    hygiene.append(_hygiene(IGNORED_SUPPRESSION_CODE, SeverityLevel.INFO, path, directive.line, directive.column, directive.end_column,
                                            f"{directive.form} directives carry no reason and this project requires one ([suppressions] policy = require-reason)",
                                            {"form": directive.form, "reason": "require-reason"}))
                    continue
                natives: tuple[_Resolved, ...] = _resolve_native(context, language, directive)
                if natives:
                    resolved[len(honoured)] = natives
                    honoured.append(directive)
                continue
            items: list[_Resolved] = []
            valid: bool = True
            for selector in directive.selectors:
                item, problem_text, hint = _resolve(context, language, selector)
                if item is None:
                    valid = False
                    hygiene.append(_hygiene(INVALID_SUPPRESSION_CODE, SeverityLevel.MINOR, path, selector.line, selector.column, selector.end_column,
                                            problem_text + (f" ({hint})" if hint else ""), {"selector": selector.text}))
                    continue
                blocked: list[str] = [rule_id for rule_id in item.rule_ids if not context.rules[rule_id].suppressible]
                if blocked and len(blocked) == len(item.rule_ids):
                    valid = False
                    hygiene.append(_hygiene(INVALID_SUPPRESSION_CODE, SeverityLevel.MINOR, path, selector.line, selector.column, selector.end_column,
                                            f"rule '{selector.text}' cannot be suppressed inline (fatal or suppressible = false)", {"selector": selector.text}))
                    continue
                items.append(item)
            if valid and context.policy is SuppressionPolicy.REQUIRE_REASON and not directive.reason:
                valid = False
                hygiene.append(_hygiene(INVALID_SUPPRESSION_CODE, SeverityLevel.MINOR, path, directive.line, directive.column, directive.end_column,
                                        "this project requires a reason ([suppressions] policy = require-reason) (add ` -- <reason>`)", {"problem": "reason"}))
            if valid:
                resolved[len(honoured)] = tuple(items)
                honoured.append(directive)
        used: set[tuple[int, int]] = set()
        for index in indexes:
            diagnostic: Diagnostic = result[index]
            if diagnostic.rule_id.startswith(INTERNAL_PREFIX) or diagnostic.severity is SeverityLevel.FATAL:
                continue
            target: RuleTarget | None = context.rules.get(diagnostic.rule_id)
            if target is not None and not target.suppressible:
                continue
            matches: list[tuple[int, int]] = _covering(honoured, resolved, diagnostic)
            if not matches:
                continue
            used.update(matches)
            directive: Directive = min((honoured[pair[0]] for pair in matches), key=lambda item: (SCOPE_ORDER[item.scope], -item.line))
            result[index] = replace(diagnostic, suppressed=Suppression(INLINE_KIND, directive.form, directive.scope.value, directive.line, directive.column, directive.reason))
        if context.unused is None:
            continue
        partial: bool = any(result[index].rule_id == SYNTAX_ERROR_CODE for index in indexes)
        if partial:
            continue
        for position, directive in enumerate(honoured):
            if directive.form != JCCS_FORM:
                continue
            unused: list[Selector] = []
            for number, item in enumerate(resolved.get(position, ())):
                if (position, number) in used:
                    continue
                if not any(rule_id in context.active and context.active[rule_id].accepts(path) for rule_id in item.rule_ids):
                    continue
                unused.append(item.selector)
            edits: list[list[Any]] | None = _removal_edits(project.files[path], directive, unused) if unused else None
            for index, selector in enumerate(unused):
                item_: Diagnostic = _hygiene(UNUSED_SUPPRESSION_CODE, context.unused, path, selector.line, selector.column, selector.end_column,
                                             f"'{selector.text}' suppresses nothing here",
                                             {"selector": selector.text, "directive_line": directive.line, **({"edits": edits} if index == 0 and edits else {})})
                if index == 0 and edits:
                    item_ = replace(item_, fix=FixApplicability.UNSAFE, fix_kind=UNUSED_SUPPRESSION_FIXER)
                hygiene.append(item_)
    return result + hygiene
