import dataclasses
import hashlib
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePath
from typing import Any

from sources.analysis.facts import FileFacts, lexical_typedef_names
from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import SourceFile, build_source_file, detect_file_kind
from sources.analysis.unit import CUnit, lex_unit
from sources.cache.codec import decode_diagnostic, decode_directives, encode_diagnostic, encode_directives
from sources.cache.fingerprint import run_fingerprint
from sources.cache.store import CacheStore
from sources.constants import (
    C_LANGUAGE,
    CRASH_CODES,
    PROGRESS_CACHE_READ,
    PROGRESS_CACHE_WRITE,
    PROGRESS_INDEXING,
    PROGRESS_READING,
    SUPPRESSION_HYGIENE_CODES,
)
from sources.diagnostics.directives import DirectiveFile
from sources.diagnostics.model import Diagnostic
from sources.diagnostics.suppression import directive_signature, file_directives, may_hold_directives
from sources.engine.budget import RunBudget
from sources.engine.plan import ActivePlan, BoundCheck, BoundRule, CheckSelection
from sources.engine.progress import StepCallback
from sources.engine.runner import RunResult, execute_plan, finish_diagnostics, spans_files
from sources.languages.c.frontend import CFrontend
from sources.languages.frontend import LanguageFrontend
from sources.languages.kinds import VANILLA_KIND_REGISTRY
from sources.errors.config import ConfigError
from sources.errors.control import UnstableValueError
from sources.errors.internal import CacheCodecError


# Files hashed between two progress updates of PROGRESS_INDEXING.
INDEX_BATCH: int = 50

# Files read from the cache between two progress updates of PROGRESS_CACHE_READ.
CACHE_READ_BATCH: int = 20

# Version of the recipe of the per-file cache keys; changing it makes every stored file entry a miss.
FILE_KEY_VERSION: int = 2

# Prefix of the cache keys of the lexical typedef names of a C content ("lex:<language>:<frontend version>:<content>",
# plan 20 section 7).
LEXICAL_KEY_PREFIX: str = f"lex:c:{CFrontend.version}:"

# Prefix of the cache keys of the directives of a file ("directives:<hash>", plan 25 section 7.7): the hash covers the
# path, the language, its frontend version and hints hash, the content and `directive_signature`, never the plan.
DIRECTIVES_KEY_PREFIX: str = "directives:"

@dataclass(frozen=True, slots=True)
class CacheStatistics:
    """
        How a run used the result cache (plan 09, section 6).
        (dataclass)

        Attributes
        ----------
        directory : Path | None
            Cache directory of the run, or None when the cache is off.
        enabled : bool
            Whether a cache could be opened (False when it is off or unusable).
        writable : bool
            Whether the run stores its new results (False under `--stdin`, or for a read-only cache).
        problem : str | None
            Why the cache is unusable or degraded, or None.
        hits : int
            Analysed files whose diagnostics came from the cache.
        analysed : int
            Analysed files whose checks ran.
    """

    directory: Path | None = None
    enabled: bool = False
    writable: bool = False
    problem: str | None = None
    hits: int = 0
    analysed: int = 0


@dataclass(frozen=True, slots=True)
class CachedProject:
    """
        A project context built with the cached lexical names and facts, with what the per-file keys need.
        (dataclass)

        Attributes
        ----------
        project : ProjectContext
            The project.
        hashes : Mapping[str, str]
            SHA-256 of the content of every loaded file (skipped files have none), by path.
        type_hash : str
            SHA-256 of the typedef names of the whole project.
    """

    project: ProjectContext
    hashes: Mapping[str, str]
    type_hash: str


def _stable(value: Any) -> str:
    """
        Text of a setting value that is the same in every process (sets sorted, patterns by source, dataclasses
        field by field), for the cache keys.

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        str
            Its text.

        Raises
        ----------
        UnstableValueError
            The value has no stable text (e.g. an object shown by its address).
    """
    if isinstance(value, Enum):
        return f"{type(value).__name__}.{value.value!r}"
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return f"{type(value).__name__}:{value!r}"
    if isinstance(value, re.Pattern):
        return f"re:{value.pattern!r}:{value.flags}"
    if isinstance(value, PurePath):
        return f"path:{value.as_posix()!r}"
    if isinstance(value, Mapping):
        return "{" + ",".join(sorted(f"{_stable(key)}={_stable(item)}" for key, item in value.items())) + "}"
    if isinstance(value, (set, frozenset)):
        return "set{" + ",".join(sorted(_stable(item) for item in value)) + "}"
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(_stable(item) for item in value) + "]"
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        parts: list[str] = [f"{field.name}={_stable(getattr(value, field.name))}" for field in dataclasses.fields(value)]
        return f"{type(value).__name__}(" + ",".join(parts) + ")"
    text: str = repr(value)
    if " at 0x" in text:
        raise UnstableValueError(text)
    return f"{type(value).__qualname__}:{text}"


def _sha256(*parts: str) -> str:
    """
        SHA-256 of text parts, each followed by a NUL separator.

        Parameters
        ----------
        *parts : str
            The parts.

        Returns
        ----------
        str
            Hexadecimal digest.
    """
    hasher: Any = hashlib.sha256()
    for part in parts:
        hasher.update(part.encode("utf-8", "surrogatepass"))
        hasher.update(b"\0")
    return hasher.hexdigest()


class PlanSigner:
    """
        Signature of the checks a plan runs on a file (plan 09, section 8): for every bound check that would run on
        it, the rule (ID, code, tags, hash of its `.ini` file for custom rules; built-in rules are part of the
        engine fingerprint), the check definition, the bound parameters, the effective arguments, severity and
        detection, and whether the rule is dormant; plus the analysis layer and the analysis settings. Files that
        run the same checks share one memoised signature. Checks that span files, or whose settings have no
        stable text, are "fresh": never cached, they run at every run.
        (class)

        Attributes
        ----------
        plan : ActivePlan
            The plan.
        entries : tuple[tuple[BoundRule, BoundCheck, bool], ...]
            Every check of the plan with its rule and whether the rule is active by default, in run order.
        fresh : frozenset[int]
            Indexes (in `entries`) of the fresh checks.
        selection : CheckSelection
            Checks of each file, shared with `execute_plan` by `run_with_cache`.
    """

    def __init__(self, plan: ActivePlan, settings: str) -> None:
        """
            Prepare the signatures of the checks of a plan.

            Parameters
            ----------
            plan : ActivePlan
                The plan.
            settings : str
                Text of the analysis settings that change diagnostics (e.g. the size cap).

            Returns
            ----------
            None
                Nothing.
        """
        self.plan: ActivePlan = plan
        self.selection: CheckSelection = CheckSelection(plan)
        self.entries: tuple[tuple[BoundRule, BoundCheck, bool], ...] = self.selection.entries
        self._settings: str = settings
        self._sources: dict[str, str] = {}
        self._texts: list[str | None] = [self._check_text(rule, bound, active) for rule, bound, active in self.entries]
        self.fresh: frozenset[int] = frozenset(index for index, text in enumerate(self._texts) if text is None)
        self._fresh_checks: frozenset[int] = frozenset(id(self.entries[index][1]) for index in self.fresh)
        self._signatures: dict[tuple[int, ...], str] = {}

    def _source_hash(self, rule: BoundRule) -> str:
        """
            Hash of the file a custom rule comes from ("" for built-in and addon rules, covered by the engine
            fingerprint, ADD-11).

            Parameters
            ----------
            rule : BoundRule
                The rule.

            Returns
            ----------
            str
                Hexadecimal SHA-256 of the file, or "".

            Raises
            ----------
            UnstableValueError
                The rule file cannot be read.
        """
        if not rule.rule.custom:
            return ""
        source: str = rule.rule.source
        digest: str | None = self._sources.get(source)
        if digest is None:
            try:
                digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()
            except OSError as error:
                raise UnstableValueError(source) from error
            self._sources[source] = digest
        return digest

    def _check_text(self, rule: BoundRule, bound: BoundCheck, active: bool) -> str | None:
        """
            Text of everything about one check that changes its diagnostics.

            Parameters
            ----------
            rule : BoundRule
                Its rule.
            bound : BoundCheck
                The check.
            active : bool
                Whether the rule is active by default (False: dormant, enabled by an override).

            Returns
            ----------
            str | None
                The text, or None for a fresh check.
        """
        if spans_files(bound):
            return None
        try:
            return "\n".join((
                rule.rule.id, rule.rule.code, _stable(rule.rule.tags), self._source_hash(rule), _stable(rule.arguments),
                _stable(bound.check), _stable(bound.parameters), _stable(bound.severity), _stable(bound.detection),
                _stable(bound.file_kinds), bound.primitive.kind, str(active),
            ))
        except UnstableValueError:
            return None

    def plan_digest(self) -> str:
        """
            Digest of the whole plan: every check with its rule, settings and arguments, and the analysis settings.
            Fresh checks are named by their rule and position (their settings have no stable text). Two runs with the
            same digest ran the same rules with the same settings (plan 13, section 4.3).

            Returns
            ----------
            str
                Hexadecimal SHA-256.
        """
        parts: list[str] = [
            text if text is not None else f"fresh:{rule.rule.id}:{index}"
            for index, ((rule, _, _), text) in enumerate(zip(self.entries, self._texts))
        ]
        return _sha256(self._settings, *parts)

    def is_fresh(self, bound: BoundCheck) -> bool:
        """
            Whether a check of the plan is never cached.

            Parameters
            ----------
            bound : BoundCheck
                A check of the plan.

            Returns
            ----------
            bool
                True for a fresh check.
        """
        return id(bound) in self._fresh_checks

    def is_cached(self, bound: BoundCheck) -> bool:
        """
            Whether the diagnostics of a check of the plan are cached.

            Parameters
            ----------
            bound : BoundCheck
                A check of the plan.

            Returns
            ----------
            bool
                True for a cached check.
        """
        return id(bound) not in self._fresh_checks

    def applicable(self, source: SourceFile) -> tuple[int, ...]:
        """
            Checks that run on a file (same filter as `run_plan`: file kind, rule include/exclude, overrides).

            Parameters
            ----------
            source : SourceFile
                The file.

            Returns
            ----------
            tuple[int, ...]
                Their indexes in `entries`.
        """
        return self.selection.indexes(source.path, source.kind)

    def signature(self, applicable: tuple[int, ...]) -> str:
        """
            Signature of a set of checks (memoised).

            Parameters
            ----------
            applicable : tuple[int, ...]
                Indexes of the checks that run on a file (`applicable`).

            Returns
            ----------
            str
                Hexadecimal SHA-256 over the cached checks of the set, the layer and the settings.
        """
        cached: tuple[int, ...] = tuple(index for index in applicable if index not in self.fresh)
        signature: str | None = self._signatures.get(cached)
        if signature is None:
            texts: list[str] = [text for index in cached if (text := self._texts[index]) is not None]
            signature = _sha256("jccs-plan", str(int(self.plan.layer)), self._settings, *texts)
            self._signatures[cached] = signature
        return signature


def open_cache(directory: Path | None, *, writable: bool, addons: Any = None) -> tuple[CacheStore | None, str | None]:
    """
        Open the result cache of a run. Its engine fingerprint includes the enabled addons (`run_fingerprint`,
        ADD-11): enabling or updating an addon drops the whole cache once.

        Parameters
        ----------
        directory : Path | None
            Cache directory, or None when the cache is off.
        writable : bool
            Whether the run may store results (False under `--stdin`: the buffer is not the file on disk).
        addons : AddonSet | None
            Addons of the run (None: vanilla).

        Returns
        ----------
        tuple[CacheStore | None, str | None]
            The store (None when off or unusable) and why it is unusable or degraded.
    """
    if directory is None:
        return None, None
    store, reason = CacheStore.open_with_reason(directory, run_fingerprint(addons))
    if store is not None and not writable:
        store.read_only = True
    return store, reason


def _names_entry(data: Mapping[str, Any] | None) -> frozenset[str] | None:
    """
        Lexical typedef names from a cache entry.

        Parameters
        ----------
        data : Mapping[str, Any] | None
            The entry, or None.

        Returns
        ----------
        frozenset[str] | None
            The names, or None for a missing or malformed entry.
    """
    names: Any = data.get("names") if data is not None else None
    if type(names) is not list or any(type(name) is not str for name in names):
        return None
    return frozenset(names)


def _type_hash(names: Iterable[str]) -> str:
    """
        Hash of the typedef names of a project (part of the facts and file keys).

        Parameters
        ----------
        names : Iterable[str]
            The names.

        Returns
        ----------
        str
            Hexadecimal SHA-256.
    """
    return _sha256("jccs-types", *sorted(names))


def remember_project(project: ProjectContext, store: CacheStore) -> CachedProject:
    """
        Store the lexical typedef names and the facts of a project built without the cache (every C/H unit
        built once): a cold run, or the analysis after `--fix`. The names come from `ProjectContext.lexical_names`
        (the lex pass of the context, plan 38 MEM-01); a file without them takes them from its unit, or, when the run
        dropped it (`LazyUnits.released`, plan 26 section 6), is lexed again for its names, never parsed.

        Parameters
        ----------
        project : ProjectContext
            The project.
        store : CacheStore
            The cache.

        Returns
        ----------
        CachedProject
            The project with the hashes of its keys.
    """
    hashes: dict[str, str] = {path: hashlib.sha256(source.raw).hexdigest() for path, source in project.files.items() if source.skipped is None}
    type_hash: str = _type_hash(project.type_names)
    built: frozenset[str] = frozenset(project.units.built)
    released: frozenset[str] = project.units.released
    for path, facts in project.facts.items():
        if path in project.lexical_names:
            store.put_facts(LEXICAL_KEY_PREFIX + hashes[path], {"names": sorted(project.lexical_names[path])})
        elif path in built:
            unit: CUnit = project.units[path]
            store.put_facts(LEXICAL_KEY_PREFIX + hashes[path], {"names": sorted(lexical_typedef_names(unit.source, unit.tokens))})
        elif path in released:
            source: SourceFile = project.files[path]
            store.put_facts(LEXICAL_KEY_PREFIX + hashes[path], {"names": sorted(lexical_typedef_names(source, lex_unit(source)))})
        store.put_facts(facts_key(C_LANGUAGE, CFrontend.version, hashes[path], type_hash), facts.to_dict())
    return CachedProject(project, hashes, type_hash)


def load_project(contents: Mapping[str, bytes], *, root: str, skipped: Mapping[str, str], store: CacheStore, languages: Any = None,
                 checked: Iterable[str] | None = None, file_kinds: Iterable[tuple[str, str]] = (),
                 addon_settings: Mapping[str, Mapping[str, Any]] | None = None, project_files: Mapping[str, str] | None = None,
                 progress: StepCallback | None = None, stop: Callable[[], bool] | None = None, keep_units: bool = True,
                 targets: Iterable[str] = (), parse_context: bool = True) -> CachedProject:
    """
        Build the project context with the cached lexical typedef names (key `lex:<content>`) and facts (key
        `facts:<content>:<types>`): files with cached facts are not parsed now (only if a check needs their unit).
        New names and facts are stored. Without any cached name (cold cache), the context is built as without a
        cache, so no file is lexed twice.

        Parameters
        ----------
        contents : Mapping[str, bytes]
            Content of every loaded file, by relative POSIX path.
        root : str
            Display name of the project root.
        skipped : Mapping[str, str]
            Files listed without content, with the reason.
        store : CacheStore
            The cache.
        languages : Any
            LanguageRegistry of the run (None: the vanilla languages).
        checked : Iterable[str] | None
            Checked languages (None: every language).
        file_kinds : Iterable[tuple[str, str]]
            `[files]` entries of the project.
        addon_settings : Mapping[str, Mapping[str, Any]] | None
            Typed `[addon:<name>]` values of the project.
        project_files : Mapping[str, str] | None
            Text of the declared project files, by relative path.
        progress : StepCallback | None
            Called while the files are hashed (`PROGRESS_INDEXING`), then after each C/H file lexed (names missing from the
            cache) and parsed (facts missing from the cache).
        stop : Callable[[], bool] | None
            Asked before each file to lex or parse (`check --timeout`); once True, the files left are not lexed nor
            parsed (`build_project_context`).
        keep_units : bool
            Whether the units parsed for the facts are kept (`build_project_context`; plan 38, MEM-01).
        targets : Iterable[str]
            Files the run checks, whose units may be kept (`build_project_context`).
        parse_context : bool
            Whether the other C/H files are parsed for their facts (`build_project_context`; plan 38, MEM-02).

        Returns
        ----------
        CachedProject
            The context and the hashes of the keys.
    """
    context: dict[str, Any] = {"languages": languages, "checked": checked, "file_kinds": tuple(file_kinds), "addon_settings": addon_settings,
                               "project_files": project_files, "progress": progress, "stop": stop, "keep_units": keep_units,
                               "targets": tuple(targets), "parse_context": parse_context}
    indexed: list[str] = [path for path in contents if path not in skipped]
    c_like: list[str] = [path for path in sorted(indexed) if VANILLA_KIND_REGISTRY.language_of(detect_file_kind(path)) == "c" and b"\0" not in contents[path]]
    total: int = len(indexed) + 2 * len(c_like)
    done: int = 0

    def indexing(count: int = 1) -> None:
        nonlocal done
        done += count
        if progress is not None and (done % INDEX_BATCH < count or done == total):
            progress(PROGRESS_INDEXING, done, total)

    if progress is not None and total:
        progress(PROGRESS_INDEXING, 0, total)
    hashes: dict[str, str] = {}
    for path in indexed:
        hashes[path] = hashlib.sha256(contents[path]).hexdigest()
        indexing()
    names: dict[str, frozenset[str]] = {}
    missing: list[str] = []
    for path in c_like:
        indexing()
        found: frozenset[str] | None = _names_entry(store.get_facts(LEXICAL_KEY_PREFIX + hashes[path]))
        if found is None:
            missing.append(path)
        else:
            names[path] = found
    if missing and not names:
        indexing(total - done)
        return remember_project(build_project_context(contents, root=root, skipped=skipped, **context), store)
    for position, path in enumerate(missing, 1):
        if stop is not None and stop():
            break
        names[path] = lexical_typedef_names(build_source_file(path, contents[path]))
        store.put_facts(LEXICAL_KEY_PREFIX + hashes[path], {"names": sorted(names[path])})
        if progress is not None:
            progress(PROGRESS_READING, position, len(missing))
    type_hash: str = _type_hash(set().union(*names.values()))
    known: dict[str, FileFacts] = {}
    for path in c_like:
        indexing()
        data: dict[str, Any] | None = store.get_facts(facts_key(C_LANGUAGE, CFrontend.version, hashes[path], type_hash))
        if data is None:
            continue
        try:
            known[path] = FileFacts.from_dict(data)
        except ValueError:
            continue
    project: ProjectContext = build_project_context(contents, root=root, skipped=skipped, facts=known, lexical_names=names, **context)
    for path, facts in project.facts.items():
        if path not in known:
            store.put_facts(facts_key(C_LANGUAGE, CFrontend.version, hashes[path], type_hash), facts.to_dict())
    return CachedProject(project, hashes, type_hash)


def _decode(path: str, items: list[dict[str, Any]] | None) -> list[Diagnostic] | None:
    """
        Diagnostics of a cache entry.

        Parameters
        ----------
        path : str
            File of the entry.
        items : list[dict[str, Any]] | None
            Encoded diagnostics, or None on a miss.

        Returns
        ----------
        list[Diagnostic] | None
            The diagnostics, or None when the entry is missing or invalid (then the file is analysed).
    """
    if items is None:
        return None
    try:
        decoded: list[Diagnostic] = [decode_diagnostic(item) for item in items]
    except CacheCodecError:
        return None
    if any(item.location.path != path or item.rule_id in CRASH_CODES for item in decoded):
        return None
    return decoded


def _store_files(store: CacheStore, keys: Mapping[str, str], diagnostics: Iterable[Diagnostic], step: StepCallback | None = None) -> None:
    """
        Store the diagnostics of freshly analysed files, one entry per file. A diagnostic is stored with the file
        it is located in: every check reports only on the files it analyses, and `run_plan` drops anything else.
        A file with a diagnostic that cannot be encoded is not stored.

        Parameters
        ----------
        store : CacheStore
            The cache.
        keys : Mapping[str, str]
            Key of every file to store.
        diagnostics : Iterable[Diagnostic]
            Diagnostics of the cached checks on those files.
        step : StepCallback | None
            Called with `PROGRESS_CACHE_WRITE` after each file stored, or None.

        Returns
        ----------
        None
            Nothing.
    """
    by_path: dict[str, list[Diagnostic]] = {path: [] for path in keys}
    for diagnostic in diagnostics:
        bucket: list[Diagnostic] | None = by_path.get(diagnostic.location.path)
        if bucket is not None:
            bucket.append(diagnostic)
    for done, (path, items) in enumerate(by_path.items(), 1):
        try:
            store.put_file(path, keys[path], [encode_diagnostic(item) for item in items])
        except CacheCodecError:
            pass
        if step is not None:
            step(PROGRESS_CACHE_WRITE, done, len(by_path))


def facts_key(language: str, version: str, content: str, hints: str) -> str:
    """
        Cache key of the facts of a content analysed with some hints (plan 20, section 7):
        `facts:<language>:<frontend version>:<content>:<hints hash>`.

        Parameters
        ----------
        language : str
            The language.
        version : str
            Analysis version of its frontend.
        content : str
            SHA-256 of the content.
        hints : str
            Hints hash of the language (`hints_hash`).

        Returns
        ----------
        str
            The key.
    """
    return f"facts:{language}:{version}:{content}:{hints}"


def hints_hash(loaded: CachedProject, language: str) -> str | None:
    """
        Hints hash of a language (plan 20, section 7): what the analysis of one of its files depends on besides the
        file itself. For C, the hash of the typedef names of the project (`CachedProject.type_hash`); for another
        language, the hash of its frontend version, its `[addon:<name>]` values, the text of the project files it
        declares and the result of its `hints` pre-pass (run only when the frontend overrides `hints`); "" for `other`
        files.

        Parameters
        ----------
        loaded : CachedProject
            The project and its hashes.
        language : str
            The language ("" for `other` files).

        Returns
        ----------
        str | None
            The hash, or None when the hints or the settings have no stable text or the pre-pass raised (the files
            of the language are then never cached).
    """
    if language == C_LANGUAGE:
        return loaded.type_hash
    project: ProjectContext = loaded.project
    frontend: Any = project.frontend(language)
    if frontend is None:
        return ""
    hints: Any = project.language_hints(language) if type(frontend).hints is not LanguageFrontend.hints else {}
    if project.hints_failure(language) is not None:
        return None
    try:
        return _sha256("jccs-hints", language, str(frontend.version), _stable(frontend.settings), _stable(frontend.project_files), _stable(hints))
    except UnstableValueError:
        return None


def _file_keys(signer: PlanSigner, loaded: CachedProject, paths: Iterable[str]) -> tuple[dict[str, str], set[int]]:
    """
        Cache key of every analysed file (path, language, frontend version, content, hints hash of its language, plan
        signature, dependency digest, and the addon dependency digest when the frontend of its language declares one,
        `_addon_digest`) and the checks that run on at least one of them.

        Parameters
        ----------
        signer : PlanSigner
            Signatures of the plan.
        loaded : CachedProject
            The project and its hashes.
        paths : Iterable[str]
            Analysed files.

        Returns
        ----------
        tuple[dict[str, str], set[int]]
            Keys by path (skipped files, files of a language without a stable hints hash and files whose addon
            dependency digest raised have none: they are always analysed), and the indexes of the checks used.
    """
    keys: dict[str, str] = {}
    used: set[int] = set()
    languages: dict[str, str | None] = {}
    for path in paths:
        source: SourceFile = loaded.project.files[path]
        applicable: tuple[int, ...] = signer.applicable(source)
        used.update(applicable)
        content: str | None = loaded.hashes.get(path)
        if source.skipped is not None or content is None:
            continue
        if source.language not in languages:
            languages[source.language] = hints_hash(loaded, source.language)
        hints: str | None = languages[source.language]
        if hints is None:
            continue
        addon: str | None = _addon_digest(loaded.project, source.language, path)
        if addon is None:
            continue
        parts: tuple[str, ...] = (
            "jccs-file", str(FILE_KEY_VERSION), path, source.language, _frontend_version(loaded.project, source.language), content, hints,
            signer.signature(applicable),
            loaded.project.dependency_digest(path),
        )
        keys[path] = _sha256(*parts, "addon-deps", addon) if addon else _sha256(*parts)
    return keys, used


def _addon_digest(project: ProjectContext, language: str, path: str) -> str | None:
    """
        Cross-file dependency digest an addon frontend declares for a file (`LanguageFrontend.dependency_digest`,
        plan 26 SPEED-05). C keeps `ProjectContext.dependency_digest` only, and a frontend that does not override the
        method declares nothing.

        Parameters
        ----------
        project : ProjectContext
            The project.
        language : str
            Language of the file ("" for `other` files).
        path : str
            Relative POSIX path.

        Returns
        ----------
        str | None
            The digest ("" when the file declares no dependency), or None when the frontend raised (the file is then
            never cached: it is analysed on every run, where its analysis failure, if any, is reported).

        Raises
        ----------
        ConfigError
            The frontend refused a setting or a project file (the run stops as a configuration error).
    """
    if language == C_LANGUAGE:
        return ""
    frontend: Any = project.frontend(language)
    if frontend is None or type(frontend).dependency_digest is LanguageFrontend.dependency_digest:
        return ""
    try:
        return str(frontend.dependency_digest(path, project))
    except ConfigError:
        raise
    except Exception:  # noqa: BLE001 - a frontend bug only costs the cache of the file
        return None


def _frontend_version(project: ProjectContext, language: str) -> str:
    """
        Analysis version of the frontend of a language, part of the cache key of its files (plan 20, section 7).

        Parameters
        ----------
        project : ProjectContext
            The project.
        language : str
            The language ("" for `other` files).

        Returns
        ----------
        str
            The version, or "" without frontend.
    """
    frontend: Any = project.languages.frontend(language) if project.languages is not None and language else None
    return str(frontend.version) if frontend is not None else ""


def run_with_cache(plan: ActivePlan, loaded: CachedProject, targets: Iterable[str], store: CacheStore, settings: str,
                   on_file: Callable[[Sequence[str]], None] | None = None, workers: int = 1, rebuild: Any = None,
                   budget: RunBudget | None = None, step: StepCallback | None = None, trace: Callable[[str], None] | None = None) -> tuple[RunResult, int]:
    """
        Run a plan like `run_plan`, reusing the cached diagnostics of the files whose key did not change (plan 09,
        section 8). The other files are parsed and checked in one run, and their diagnostics are stored unless a
        check crashed. Fresh checks (`PlanSigner`) run on every analysed file. The result is the one `run_plan`
        gives: the same diagnostics, de-duplicated, sorted and fingerprinted after the merge, `checks_run` counts
        every check that runs on at least one analysed file (cached or not) and `internal_errors` the crashes of
        this run (a file whose run crashed is never stored).

        Parameters
        ----------
        plan : ActivePlan
            What to run.
        loaded : CachedProject
            The project, built by `load_project`.
        targets : Iterable[str]
            Files to analyse.
        store : CacheStore
            The cache.
        settings : str
            Text of the analysis settings that change diagnostics (part of the plan signature).
        on_file : Callable[[Sequence[str]], None] | None
            Called with the paths of the files done: once with every file served from the cache, then with each
            other file or batch of files (the fresh checks run after the last call).
        workers : int
            Worker processes of the misses and of the fresh checks (`execute_plan`); the cache is written here, by
            the calling process only.
        rebuild : RunSpec | None
            Run the `forkserver` workers rebuild (`execute_plan`); None forks.
        budget : RunBudget | None
            Time budget of `check --timeout`: the files served by the cache are always kept; a miss the budget left
            is not stored and gets one `jccs/timeout` diagnostic, and once it is spent the fresh checks do not run.
        step : StepCallback | None
            Progress of the steps around the per-file checks: `PROGRESS_CACHE_READ`, `PROGRESS_PROJECT_RULES`,
            `PROGRESS_CACHE_WRITE` and `PROGRESS_FINISHING`, or None.
        trace : Callable[[str], None] | None
            Called with one line per file the cache missed, and the reason, then a summary (`JCCS_DEBUG_CACHE`, plan
            36 POLISH-01), or None.

        Returns
        ----------
        tuple[RunResult, int]
            The result, and the number of files served from the cache.
    """
    project: ProjectContext = loaded.project
    paths: list[str] = [path for path in sorted(set(targets)) if path in project.files]
    signer: PlanSigner = PlanSigner(plan, settings)
    if step is not None and paths:
        step(PROGRESS_CACHE_READ, 0, len(paths))
    keys, used = _file_keys(signer, loaded, paths)
    cached: list[Diagnostic] = []
    misses: list[str] = []
    for done, path in enumerate(paths, 1):
        if step is not None and done % CACHE_READ_BATCH == 0:
            step(PROGRESS_CACHE_READ, done, len(paths))
        decoded: list[Diagnostic] | None = _decode(path, store.get_file(path, keys[path])) if path in keys else None
        if decoded is None:
            misses.append(path)
            if trace is not None:
                trace(f"miss {path}: {_miss_reason(loaded, store, keys, path)}")
        else:
            cached.extend(decoded)
    if step is not None and paths:
        step(PROGRESS_CACHE_READ, len(paths), len(paths))
    if trace is not None:
        trace(f"{len(paths) - len(misses)} of {len(paths)} files served, {len(misses)} missed")
    fresh: list[Diagnostic] = []
    crashes: int = 0
    if on_file is not None and len(misses) < len(paths):
        missed: set[str] = set(misses)
        on_file([path for path in paths if path not in missed])
    if misses:
        fresh, _, _, crashes = execute_plan(plan, project, misses, include=signer.is_cached, on_file=on_file, selection=signer.selection,
                                            workers=workers, rebuild=rebuild, budget=budget, step=step)
        if not crashes:
            _store_files(store, {path: keys[path] for path in misses if path in keys and not (budget is not None and path in budget.not_analysed)}, fresh,
                         step)
    spanning: list[Diagnostic] = []
    if signer.fresh and paths and not (budget is not None and budget.expired()):
        spanning, _, _, spanning_crashes = execute_plan(plan, project, paths, include=signer.is_fresh, file_diagnostics=False,
                                                        selection=signer.selection, workers=workers, rebuild=rebuild, step=step)
        crashes += spanning_crashes
    left: Collection[str] = budget.not_analysed if budget is not None else ()
    analysed: tuple[str, ...] = tuple(path for path in paths if path not in left)
    timeouts: list[Diagnostic] = budget.diagnostics() if budget is not None else []
    diagnostics: tuple[Diagnostic, ...] = finish_diagnostics(project, [*cached, *fresh, *spanning, *timeouts], plan, analysed, directive_reader(store, loaded),
                                                             step)
    return RunResult.split(diagnostics, analysed, len(used), crashes), len(paths) - len(misses)


def _miss_reason(loaded: CachedProject, store: CacheStore, keys: Mapping[str, str], path: str) -> str:
    """
        Why the cache missed a file (the trace of `JCCS_DEBUG_CACHE`, plan 36 POLISH-01).

        Parameters
        ----------
        loaded : CachedProject
            The project and its hashes.
        store : CacheStore
            The cache.
        keys : Mapping[str, str]
            Keys of the files that have one (`_file_keys`).
        path : str
            The missed file.

        Returns
        ----------
        str
            The reason, in a few words.
    """
    if path not in keys:
        source: SourceFile = loaded.project.files[path]
        if source.skipped is not None:
            return "no key (skipped file)"
        if loaded.hashes.get(path) is None:
            return "no key (no content hash)"
        return "no key (no stable hints or addon dependency digest)"
    stored: str | None = store.stored_key(path)
    if stored is None:
        return "no entry"
    if stored != keys[path]:
        return "entry of another key"
    return "entry unreadable"


def directive_reader(store: CacheStore, loaded: CachedProject) -> Callable[[Any, str], DirectiveFile]:
    """
        Reader of the directives of the files of a cached run (plan 25, section 7.7, IDEAS 1.8): the directives of a
        file whose text may hold one are kept in the cache under its content and the way its language reads them, so
        that a warm run never analyses a file again only to read its comments. Any other file is read as without the
        cache.

        Parameters
        ----------
        store : CacheStore
            The cache.
        loaded : CachedProject
            The project and its content hashes.

        Returns
        ----------
        Callable[[Any, str], DirectiveFile]
            `read(project, path)`, for `finish_diagnostics`.
    """
    languages: dict[str, tuple[str, str] | None] = {}

    def read(project: Any, path: str) -> DirectiveFile:
        content: str | None = loaded.hashes.get(path)
        if content is None or project is not loaded.project or not may_hold_directives(project, path):
            return file_directives(project, path)
        language: str = project.files[path].language
        if language not in languages:
            hints: str | None = hints_hash(loaded, language)
            languages[language] = (hints, directive_signature(project, language)) if hints is not None else None
        signature: tuple[str, str] | None = languages[language]
        if signature is None:
            return file_directives(project, path)
        key: str = DIRECTIVES_KEY_PREFIX + _sha256("jccs-directives", path, language, _frontend_version(project, language), content, *signature)
        data: dict[str, Any] | None = store.get_facts(key)
        if data is not None:
            try:
                return decode_directives(data)
            except CacheCodecError:
                pass
        found: DirectiveFile = file_directives(project, path)
        store.put_facts(key, encode_directives(found))
        return found

    return read


def store_results(plan: ActivePlan, loaded: CachedProject, result: RunResult, store: CacheStore, settings: str) -> None:
    """
        Store the diagnostics of a run made without the cache on the same project (the analysis after `--fix`),
        so that the next run finds them. Nothing is stored when a check crashed.

        Parameters
        ----------
        plan : ActivePlan
            The plan that ran.
        loaded : CachedProject
            The project the run analysed, with its hashes.
        result : RunResult
            The run (every analysed file is stored).
        store : CacheStore
            The cache.
        settings : str
            Text of the analysis settings that change diagnostics.

        Returns
        ----------
        None
            Nothing.
    """
    if result.internal_errors or any(item.rule_id in CRASH_CODES for item in result.diagnostics):
        return
    signer: PlanSigner = PlanSigner(plan, settings)
    keys, _ = _file_keys(signer, loaded, [path for path in result.files_analyzed if path in loaded.project.files])
    fresh_checks: set[tuple[str, str | None]] = {(signer.entries[index][1].rule.id, signer.entries[index][1].check.id) for index in signer.fresh}
    stored: Iterable[Diagnostic] = (dataclasses.replace(item, suppressed=None) for item in (*result.diagnostics, *result.suppressed)
                                    if item.rule_id not in SUPPRESSION_HYGIENE_CODES)
    _store_files(store, keys, (item for item in stored if (item.rule_id, item.check_id) not in fresh_checks))
