import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.addons.addon_set import EMPTY_ADDONS, AddonSet
from sources.addons.project import CheckedLanguages, checked_languages, disabled_reason, load_project as load_project_with_addons
from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import (
    ProjectConfig,
    ensure_project_directory,
    find_project_root,
    load_project_config,
    load_project_config_file,
    resolve_config_argument,
)
from sources.constants import (
    CACHE_FILE_NAME,
    INTERNAL_CODE_PREFIX,
    OTHER_KIND,
    PROGRESS_CHECKING,
    PROJECT_DIRECTORY_NAME,
    SEVERITY_RANK,
    VANILLA_LANGUAGES,
)
from sources.services import Services
from sources.diagnostics.model import Diagnostic
from sources.engine.forecast import RunForecast
from sources.engine.progress import CheckProgress, StepCallback
from sources.engine.incremental import CachedProject, CacheStatistics, load_project, open_cache, remember_project, run_with_cache, store_results
from sources.engine.outcome import Outcome, counts_toward_failure, describe_outcome
from sources.engine.plan import ActivePlan, build_plan, with_ruleset_flags
from sources.engine.runner import RunResult, run_plan
from sources.engine.scanner import LoadedFiles, discover_files, load_files, read_project_files
from sources.enums import ExitCode, SeverityLevel
from sources.errors.config import ProjectConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.rules.catalog import RuleCatalog
from sources.utils.globs import match_any_glob


# Usual file suffixes of well-known addon languages, to count their files when their addon is disabled (the claims of
# an addon are unknown without importing it).
ADDON_LANGUAGE_SUFFIXES: Mapping[str, tuple[str, ...]] = MappingProxyType({"python": (".py", ".pyi"), "cpp": (".cpp", ".hpp", ".cc", ".hh", ".cxx")})

@dataclass(frozen=True, slots=True)
class CheckOptions:
    """
        Settings of a check run that do not come from the project config (command line, API callers).
        (dataclass)

        Attributes
        ----------
        targets : tuple[Path, ...]
            Files or directories to analyse (empty: the whole project); the context always holds every file.
        only : tuple[str, ...]
            Selectors replacing the active rule set.
        argument_overrides : Mapping[str, Mapping[str, str]]
            Raw rule argument values by rule ID or alias.
        config_file : Path | None
            Config file or directory replacing the discovered `.JCCS/jccs.ini`.
        include : tuple[str, ...]
            Globs added to the config `include` list.
        exclude : tuple[str, ...]
            Globs added to the config `exclude` list.
        fail_on : SeverityLevel | None
            Overrides the config failure threshold.
        max_errors : int | None
            Overrides the config error budget.
        strict_heuristics : bool | None
            Overrides the config value.
        create_project_directory : bool
            Whether `.JCCS` is created when missing.
        restrict_to : tuple[Path, ...] | None
            When set, only these files are analysed (e.g. files changed since a git ref); combined with `targets`.
        buffer : tuple[Path, bytes] | None
            A file whose content comes from the caller instead of the disk (unsaved editor buffer); it is the only
            file analysed.
        use_cache : bool | None
            Whether the result cache is used: None lets the config decide (`[jccs] cache`), False turns it off
            (`--no-cache`, or `--ci` without `--cache`), True turns it on (`--cache`) (plan 09, section 6).
        cache_directory : Path | None
            Cache directory replacing the config `cache_dir` (`--cache`), or None.
        rulesets : tuple[str, ...]
            `--ruleset` values, merged over `[rulesets]` (plan 22, SET-13).
        no_addons : bool
            `--no-addons`: load no addon, check the vanilla languages only (plan 18, section 6.1).
        services : Any
            `Services` used to find the addons (environment, injected candidates); None: the process.
        on_forecast : Callable[[RunForecast], None] | None
            Called once the files to analyse are known, before the analysis (not under `--stdin`): `jccs check`
            warns about a long run with it.
        on_progress : Callable[[CheckProgress], None] | None
            Called after each file of each step: `PROGRESS_READING` and `PROGRESS_PARSING` (C/H files lexed, then
            parsed; files whose names or facts come from the result cache are not counted), then `PROGRESS_CHECKING`
            (the files to analyse of a checked language, as the run forecast counts them, `_checking_progress`; files of
            kind `other` are checked but not counted; the files served by the result cache count at once).
            `jccs check` shows it on
            stderr, `jccs ui` in the header.
    """

    targets: tuple[Path, ...] = ()
    only: tuple[str, ...] = ()
    argument_overrides: Mapping[str, Mapping[str, str]] = field(default_factory=lambda: MappingProxyType({}))
    config_file: Path | None = None
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    fail_on: SeverityLevel | None = None
    max_errors: int | None = None
    strict_heuristics: bool | None = None
    create_project_directory: bool = True
    restrict_to: tuple[Path, ...] | None = None
    buffer: tuple[Path, bytes] | None = None
    use_cache: bool | None = None
    cache_directory: Path | None = None
    rulesets: tuple[str, ...] = ()
    no_addons: bool = False
    services: Any = None
    on_forecast: Callable[[RunForecast], None] | None = None
    on_progress: Callable[[CheckProgress], None] | None = None


@dataclass(frozen=True, slots=True)
class FixRecord:
    """
        One fix applied by `check --fix` (reported in the summary and the JSON `fixes` array).
        (dataclass)

        Attributes
        ----------
        path : str
            File, relative POSIX path.
        rule_id : str
            Rule of the fixed diagnostic.
        check_id : str | None
            Check of the fixed diagnostic.
        code : str
            Display code of the rule.
        kind : str
            Fix primitive.
        line : int
            Line of the diagnostic before fixing.
        applicability : str
            `safe`, or `unsafe` for a fix applied with `--unsafe-fixes`.
    """

    path: str
    rule_id: str
    check_id: str | None
    code: str
    kind: str
    line: int
    applicability: str = "safe"


@dataclass(frozen=True, slots=True)
class SinceLast:
    """
        What `check --since-last` compared (plan 13, section 5): the reference run and the counts of shown findings new
        since it and gone since it.
        (dataclass)

        Attributes
        ----------
        reference : Mapping[str, Any] | None
            `{id, started_at, version, selection_changed}` of the reference run, or None without one.
        new : int
            Shown diagnostics whose fingerprint is not in the reference.
        fixed : int
            Reference diagnostics (at or above the shown severity) that no longer appear.
    """

    reference: Mapping[str, Any] | None
    new: int
    fixed: int


@dataclass(frozen=True, slots=True)
class CheckReport:
    """
        Everything a `check` run produced, for the output layer.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        config : ProjectConfig
            Configuration used.
        catalog : RuleCatalog
            Known rules.
        plan : ActivePlan
            Rules that ran.
        project : ProjectContext
            The project, as loaded in memory.
        result : RunResult
            Diagnostics and counters.
        outcome : Outcome
            Exit code and its explanation.
        fail_on : SeverityLevel
            Failure threshold used.
        max_errors : int
            Error budget used.
        strict_heuristics : bool
            Whether heuristic findings counted.
        timing : Mapping[str, float]
            Duration of each phase, in milliseconds.
        fixing : bool
            Whether the report describes the state after `--fix`.
        fixes : tuple[FixRecord, ...]
            Fixes applied, sorted by path, line and rule.
        min_severity : SeverityLevel
            Lowest severity kept in `result` (see `hide_below`).
        hidden : int
            Diagnostics removed from `result` by `hide_below`.
        cache : CacheStatistics
            How the run used the result cache (plan 09, section 6).
        since_last : SinceLast | None
            Comparison with the last recorded full run (`--since-last`), or None.
        addons : Any
            `AddonSet` of the run (empty without addons).
        languages : CheckedLanguages | None
            Checked languages, and the ones skipped because addons are disabled.
        unchecked_files : Mapping[str, int]
            Number of project files of each skipped language (warning of `--no-addons`).
    """

    root: Path
    config: ProjectConfig
    catalog: RuleCatalog
    plan: ActivePlan
    project: ProjectContext
    result: RunResult
    outcome: Outcome
    fail_on: SeverityLevel
    max_errors: int
    strict_heuristics: bool
    timing: Mapping[str, float]
    fixing: bool = False
    fixes: tuple[FixRecord, ...] = ()
    min_severity: SeverityLevel = SeverityLevel.INFO
    hidden: int = 0
    cache: CacheStatistics = CacheStatistics()
    since_last: SinceLast | None = None
    addons: Any = EMPTY_ADDONS
    languages: CheckedLanguages | None = None
    unchecked_files: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def exit_code(self) -> ExitCode:
        """
            Exit code of the run.

            Returns
            ----------
            ExitCode
                The exit code.
        """
        return self.outcome.exit_code


def effective_min_severity(requested: SeverityLevel, fail_on: SeverityLevel) -> SeverityLevel:
    """
        Lowest severity shown: the requested one, lowered to the failure threshold so that a diagnostic that counts
        toward failure is never hidden.

        Parameters
        ----------
        requested : SeverityLevel
            Value of `--min-severity`.
        fail_on : SeverityLevel
            Failure threshold of the run.

        Returns
        ----------
        SeverityLevel
            The lower of the two.
    """
    return requested if SEVERITY_RANK[requested] <= SEVERITY_RANK[fail_on] else fail_on


def hide_below(report: CheckReport, requested: SeverityLevel) -> CheckReport:
    """
        Report without the diagnostics below the lowest severity shown (`--min-severity`), for the output and the
        reports. Diagnostics that count toward failure and internal `jccs/` diagnostics are always kept, so the outcome
        never changes.

        Parameters
        ----------
        report : CheckReport
            The full report.
        requested : SeverityLevel
            Value of `--min-severity`.

        Returns
        ----------
        CheckReport
            The report with `result.diagnostics` filtered, `min_severity` and `hidden` set.
    """
    minimum: SeverityLevel = effective_min_severity(requested, report.fail_on)
    kept: tuple[Diagnostic, ...] = tuple(
        item for item in report.result.diagnostics
        if SEVERITY_RANK[item.severity] >= SEVERITY_RANK[minimum]
        or item.rule_id.startswith(INTERNAL_CODE_PREFIX)
        or counts_toward_failure(item, report.fail_on, report.strict_heuristics)
    )
    hidden: int = len(report.result.diagnostics) - len(kept)
    return replace(report, result=replace(report.result, diagnostics=kept), min_severity=minimum, hidden=report.hidden + hidden)


def _relative_targets(root: Path, targets: Iterable[Path]) -> list[str]:
    """
        Turn target paths (files or directories) into project-relative POSIX prefixes.

        Parameters
        ----------
        root : Path
            Project root.
        targets : Iterable[Path]
            Paths given by the user.

        Returns
        ----------
        list[str]
            Relative paths ("" for the root itself).

        Raises
        ----------
        ProjectEnvironmentError
            A target does not exist or is outside the project.
    """
    relative: list[str] = []
    for target in targets:
        resolved: Path = target.resolve()
        if not resolved.exists():
            raise ProjectEnvironmentError(f"'{target}' does not exist.")
        try:
            part: str = resolved.relative_to(root).as_posix()
        except ValueError:
            raise ProjectEnvironmentError(f"'{target}' is outside the project root '{root}'.") from None
        relative.append("" if part == "." else part)
    return relative


def _relative_file(root: Path, path: Path) -> str:
    """
        Project-relative POSIX path of a file that may not exist on disk (the `--stdin-filename` of a buffer).

        Parameters
        ----------
        root : Path
            Project root.
        path : Path
            Absolute path of the file.

        Returns
        ----------
        str
            The relative path.

        Raises
        ----------
        ProjectEnvironmentError
            The path is outside the project.
    """
    resolved: Path = path.parent.resolve() / path.name
    try:
        relative: str = resolved.relative_to(root).as_posix()
    except ValueError:
        raise ProjectEnvironmentError(f"'{path}' is outside the project root '{root}'.") from None
    if relative in ("", "."):
        raise ProjectEnvironmentError(f"'{path}' is not a file name.")
    return relative


class _Stopwatch:
    """
        Measures the duration of the phases of a run.

        Attributes
        ----------
        phases : dict[str, float]
            Duration of each finished phase, in milliseconds.
    """

    def __init__(self) -> None:
        """
            Start measuring.

            Returns
            ----------
            None
                Nothing.
        """
        self.phases: dict[str, float] = {}
        self._last: float = time.perf_counter()

    def lap(self, phase: str) -> None:
        """
            End a phase.

            Parameters
            ----------
            phase : str
                Name of the phase.

            Returns
            ----------
            None
                Nothing.
        """
        now: float = time.perf_counter()
        self.phases[phase] = round((now - self._last) * 1000, 3)
        self._last = now


def resolve_cache_directory(root: Path, config: ProjectConfig, options: CheckOptions) -> Path | None:
    """
        Result cache directory of a run (plan 09, section 6): the options win over the config, and `--no-cache`
        wins over everything.

        Parameters
        ----------
        root : Path
            Project root (relative `cache_dir` values are resolved against it).
        config : ProjectConfig
            Project configuration (`[jccs] cache`, `[jccs] cache_dir`).
        options : CheckOptions
            Run settings (`use_cache`, `cache_directory`).

        Returns
        ----------
        Path | None
            The cache directory, or None when the run uses no cache.
    """
    if options.use_cache is False:
        return None
    if options.cache_directory is not None:
        return options.cache_directory
    if not config.cache and options.use_cache is not True:
        return None
    return config.cache_directory(root)


def _without_caches(root: Path, paths: list[str], directories: Iterable[Path | None]) -> list[str]:
    """
        Remove the files of the result cache directories from the project files, so that a cache kept inside the
        project (`--cache build/cache`, `[jccs] cache_dir`) is never analysed, whether the run uses it or not.

        Parameters
        ----------
        root : Path
            Project root.
        paths : list[str]
            Discovered files, relative POSIX paths.
        directories : Iterable[Path | None]
            Cache directories (None entries are ignored); for the project root itself, only the database files
            are removed.

        Returns
        ----------
        list[str]
            The files outside every cache directory.
    """
    prefixes: list[str] = []
    for directory in directories:
        if directory is None:
            continue
        try:
            relative: str = directory.resolve().relative_to(root).as_posix()
        except (ValueError, OSError):
            continue
        prefixes.append(CACHE_FILE_NAME if relative in ("", ".") else relative + "/")
    if not prefixes:
        return paths
    return [path for path in paths if not any(path.startswith(prefix) for prefix in prefixes)]


def _analysed_files(root: Path, files: Iterable[str], settings: CheckOptions, include: tuple[str, ...], buffered: str | None) -> list[str]:
    """
        Files of the project to analyse: under the targets, matching the `include` globs and the restriction
        (`--changed`), or only the buffer of `--stdin`.

        Parameters
        ----------
        root : Path
            Project root.
        files : Iterable[str]
            Files of the project (`ProjectContext.files`, or the loaded files before the project is built).
        settings : CheckOptions
            Run settings (targets, restriction).
        include : tuple[str, ...]
            Globs of the files to analyse (empty: every file).
        buffered : str | None
            Path of the `--stdin` buffer, or None.

        Returns
        ----------
        list[str]
            The relative paths, in project order.

        Raises
        ----------
        ProjectEnvironmentError
            A target does not exist or is outside the project.
    """
    prefixes: list[str] = _relative_targets(root, settings.targets)
    allowed: set[str] | None = None
    if settings.restrict_to is not None:
        allowed = set()
        for item in settings.restrict_to:
            try:
                allowed.add(item.resolve().relative_to(root).as_posix())
            except ValueError:
                continue
    analysed: list[str] = [
        path for path in files
        if (not prefixes or any(not prefix or path == prefix or path.startswith(prefix + "/") for prefix in prefixes))
        and (not include or match_any_glob(path, include))
        and (allowed is None or path in allowed)
    ]
    return [buffered] if buffered is not None else analysed


def _language_files(paths: list[str], contents: Mapping[str, bytes], registry: Any, checked: Iterable[str], file_kinds: Any) -> list[str]:
    """
        The files that a language of the run analyses (their kind is not `other`), as the project context classifies
        them: the others (documentation, scripts, files of unchecked languages) only get the cheap repository checks.

        Parameters
        ----------
        paths : list[str]
            Files to analyse.
        contents : Mapping[str, bytes]
            Loaded contents (the first bytes decide shebang claims).
        registry : Any
            Language registry of the run (`AddonSet.languages`), None for the vanilla languages.
        checked : Iterable[str]
            Checked languages.
        file_kinds : Any
            `[files]` entries of the configuration.

        Returns
        ----------
        list[str]
            The files of a checked language.
    """
    from sources.languages.kinds import assign_kind
    from sources.languages.registry import VANILLA_LANGUAGES as VANILLA_REGISTRY

    kinds: Any = (registry if registry is not None else VANILLA_REGISTRY).kinds
    languages: tuple[str, ...] = tuple(checked)
    entries: tuple[tuple[str, str], ...] = tuple(file_kinds)
    return [path for path in paths
            if assign_kind(path, contents.get(path, b"")[:256], registry=kinds, languages=languages, files=entries) != OTHER_KIND]


def _forecast(root: Path, files: list[str], contents: Mapping[str, bytes], store: Any) -> RunForecast:
    """
        What a run is about to analyse: the files, how many have an entry in the result cache, and the size of the
        others (`RunForecast`).

        Parameters
        ----------
        root : Path
            Project root.
        files : list[str]
            Files to analyse.
        contents : Mapping[str, bytes]
            Loaded contents.
        store : Any
            Open result cache (`CacheStore`), or None.

        Returns
        ----------
        RunForecast
            The forecast.
    """
    known: set[str] = store.known_paths() if store is not None else set()
    new_bytes: int = sum(len(contents.get(path, b"")) for path in files if path not in known)
    return RunForecast(root, len(files), new_bytes, sum(1 for path in files if path in known))


def analysis_settings(config: ProjectConfig, languages: Iterable[str] | None = None) -> str:
    """
        Text of the project settings that change the diagnostics of a file without changing the plan (part of the
        cache keys and of the plan digest; plan 09, section 8; plan 05, CFG-24): the size cap, and, only when they
        differ from a vanilla run so that vanilla keys stay the same, the checked languages, the `[files]` entries
        and the `[addon:<name>]` values.

        Parameters
        ----------
        config : ProjectConfig
            Project configuration.
        languages : Iterable[str] | None
            Checked languages of the run (None: the vanilla languages).

        Returns
        ----------
        str
            The text.
    """
    parts: list[str] = [f"max_file_size={config.max_file_size}"]
    checked: tuple[str, ...] = tuple(languages) if languages is not None else VANILLA_LANGUAGES
    if checked != VANILLA_LANGUAGES:
        parts.append(f"languages={','.join(checked)}")
    if config.files:
        parts.append("files=" + ";".join(f"{pattern}={language}" for pattern, language in config.files))
    for name, values in sorted(config.addon_settings.items()):
        parts.append(f"addon:{name}=" + ";".join(f"{key}={values[key]!r}" for key in sorted(values)))
    return "\n".join(parts)


def checked_of(report: CheckReport) -> tuple[str, ...] | None:
    """
        Checked languages of a report, for `analysis_settings`.

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        tuple[str, ...] | None
            The languages, or None for a report built without them (vanilla).
    """
    return report.languages.checked if report.languages is not None else None


def remember_run(report: CheckReport, project: ProjectContext, result: RunResult) -> None:
    """
        Store in the cache of a report the results of a run made without it on new contents (the analysis after
        `check --fix`), so that the next run reuses them. Does nothing when the run of the report could not write
        the cache.

        Parameters
        ----------
        report : CheckReport
            Report of the run (cache directory, plan, config).
        project : ProjectContext
            Project analysed by the new run, built without cached facts.
        result : RunResult
            The new run.

        Returns
        ----------
        None
            Nothing.
    """
    if report.cache.directory is None or not report.cache.writable:
        return
    store, _ = open_cache(report.cache.directory, writable=True, addons=report.addons)
    if store is None:
        return
    with store:
        store_results(report.plan, remember_project(project, store), result, store, analysis_settings(report.config, checked_of(report)))



def _unchecked_files(paths: Iterable[str], languages: CheckedLanguages) -> dict[str, int]:
    """
        Number of files of each language skipped because its addon is disabled, matched by the usual suffixes of
        the language (`.<language>`, and ADDON_LANGUAGE_SUFFIXES): the addon is not loaded, so its claims are unknown.

        Parameters
        ----------
        paths : Iterable[str]
            Project files.
        languages : CheckedLanguages
            Checked and skipped languages.

        Returns
        ----------
        dict[str, int]
            Language -> count (only languages with files).
    """
    files: tuple[str, ...] = tuple(paths)
    counts: dict[str, int] = {}
    for language in languages.skipped:
        suffixes: tuple[str, ...] = (f".{language}", *ADDON_LANGUAGE_SUFFIXES.get(language, ()))
        count: int = sum(1 for path in files if path.endswith(suffixes))
        if count:
            counts[language] = count
    return counts

def _checking_progress(step: StepCallback, project: ProjectContext, analysed: Iterable[str]) -> Callable[[Sequence[str]], None]:
    """
        Callback of the files done of a run (`run_plan`, `run_with_cache`) that reports `PROGRESS_CHECKING` over the
        analysed files of a checked language only: the same files as the run forecast (`_language_files`). Files of
        kind `other` (Markdown, scripts, files of unchecked languages) are still checked, by the cheap repository
        checks, but are not counted.

        Parameters
        ----------
        step : StepCallback
            Progress callback of the run.
        project : ProjectContext
            The project context (file kinds).
        analysed : Iterable[str]
            Analysed paths.

        Returns
        ----------
        Callable[[Sequence[str]], None]
            The callback.
    """
    counted: frozenset[str] = frozenset(path for path in analysed if path in project.files and project.files[path].kind != OTHER_KIND)
    done: list[int] = [0]

    def report(paths: Sequence[str]) -> None:
        added: int = sum(1 for path in paths if path in counted)
        if added:
            done[0] += added
            step(PROGRESS_CHECKING, done[0], len(counted))
    return report


def check_project(start: Path, options: CheckOptions | None = None) -> CheckReport:
    """
        Check a project end to end: find the root, create `.JCCS` if needed, load the config and the rules,
        load every project file in memory (project context), run the active rules on the files to analyse and
        compute the outcome. With a result cache (`resolve_cache_directory`), unchanged files reuse their cached
        lexical names, facts and diagnostics and are not parsed; the result is the same as without the cache
        (plan 09, sections 6 and 8). A `--stdin` buffer never writes the cache.

        Parameters
        ----------
        start : Path
            Directory inside the project.
        options : CheckOptions | None
            Run settings (defaults when None).

        Returns
        ----------
        CheckReport
            The report.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid, or no rule is active.
        RuleDefinitionError
            A rule file is invalid.
        UnknownSelectorError
            A selector matches nothing.
        ProjectEnvironmentError
            The project cannot be read or `.JCCS` cannot be created.
    """
    settings: CheckOptions = options or CheckOptions()
    watch: _Stopwatch = _Stopwatch()
    if not start.is_dir():
        raise ProjectEnvironmentError(f"Project directory '{start}' does not exist.")
    root: Path = find_project_root(start)
    builtin: RuleCatalog = RuleCatalog.load()
    directory: Path | None
    if settings.create_project_directory:
        directory = ensure_project_directory(root, builtin.rules.values())
    else:
        existing: Path = root / PROJECT_DIRECTORY_NAME
        directory = existing if existing.is_dir() else None
    services: Any = settings.services if settings.services is not None else Services.from_process()
    config_file: Path | None = resolve_config_argument(settings.config_file) if settings.config_file is not None else None
    config: ProjectConfig
    addons: AddonSet
    config, addons = load_project_with_addons(directory, services, config_file=config_file, no_addons=settings.no_addons)
    languages: CheckedLanguages = checked_languages(config, addons, disabled_reason(services.env, settings.no_addons, addons))
    custom: Path | None = config.custom_rules_directory
    catalog: RuleCatalog = RuleCatalog.load([custom] if custom is not None and custom.is_dir() else [], custom_prefix=config.custom_prefix, addons=addons)
    config = with_ruleset_flags(config, catalog, settings.rulesets)
    plan: ActivePlan = build_plan(catalog, config, only=settings.only, argument_overrides=settings.argument_overrides, primitives=addons.primitives,
                                  languages=languages.checked)
    if not plan.rules and not plan.dormant:
        raise ProjectConfigError("No active rule.", "Check the [rules] selection of the config and --only.", path=config.source)
    watch.lap("configure")
    exclude: tuple[str, ...] = config.exclude + settings.exclude
    include: tuple[str, ...] = config.include + settings.include
    cache_directory: Path | None = resolve_cache_directory(root, config, settings)
    paths: list[str] = _without_caches(root, discover_files(root, exclude=exclude, use_gitignore=config.use_gitignore), (config.cache_directory(root), cache_directory))
    loaded: LoadedFiles = load_files(root, paths, max_file_size=config.max_file_size)
    contents: dict[str, bytes] = dict(loaded.contents)
    buffered: str | None = None
    if settings.buffer is not None:
        buffered = _relative_file(root, settings.buffer[0])
        contents[buffered] = settings.buffer[1]
    watch.lap("discover")
    skipped: dict[str, str] = {path: reason for path, reason in loaded.skipped.items() if path != buffered}
    registry: Any = addons.languages if len(addons) else None
    project_files: Mapping[str, str] | None = read_project_files(root, registry.project_files(languages.checked)) if registry is not None else None
    store, problem = open_cache(cache_directory, writable=settings.buffer is None, addons=addons)
    statistics: CacheStatistics = CacheStatistics(cache_directory, problem=problem)
    try:
        if settings.on_forecast is not None and buffered is None:
            analysed_paths: list[str] = _analysed_files(root, (path for path in contents if path not in skipped), settings, include, None)
            settings.on_forecast(_forecast(root, _language_files(analysed_paths, contents, registry, languages.checked, config.files), contents, store))
        step: StepCallback | None = None
        if settings.on_progress is not None:
            report_step: Callable[[CheckProgress], None] = settings.on_progress
            step = lambda name, done, total: report_step(CheckProgress(name, done, total))  # noqa: E731
        context: dict[str, Any] = {"languages": registry, "checked": languages.checked, "file_kinds": config.files,
                                   "addon_settings": config.addon_settings, "project_files": project_files, "progress": step}
        cached: CachedProject | None = load_project(contents, root=str(root), skipped=skipped, store=store, **context) if store is not None else None
        project: ProjectContext = cached.project if cached is not None else build_project_context(contents, root=str(root), skipped=skipped, **context)
        watch.lap("analyze")
        analysed: list[str] = _analysed_files(root, project.files, settings, include, buffered)
        on_file: Callable[[Sequence[str]], None] | None = _checking_progress(step, project, analysed) if step is not None else None
        result: RunResult
        hits: int = 0
        if store is not None and cached is not None:
            result, hits = run_with_cache(plan, cached, analysed, store, analysis_settings(config, languages.checked), on_file)
        else:
            result = run_plan(plan, project, analysed, on_file)
    finally:
        if store is not None:
            store.close()
    if store is not None:
        statistics = CacheStatistics(cache_directory, True, not store.read_only, store.problem, hits, len(result.files_analyzed) - hits)
    else:
        statistics = replace(statistics, analysed=len(result.files_analyzed))
    watch.lap("rules")
    fail_on: SeverityLevel = settings.fail_on or config.fail_on
    max_errors: int = config.max_errors if settings.max_errors is None else settings.max_errors
    strict: bool = config.strict_heuristics if settings.strict_heuristics is None else settings.strict_heuristics
    outcome: Outcome = describe_outcome(result.diagnostics, fail_on=fail_on, max_errors=max_errors, strict_heuristics=strict, limits=config.limits)
    return CheckReport(root, config, catalog, plan, project, result, outcome, fail_on, max_errors, strict, MappingProxyType(watch.phases), cache=statistics,
                       addons=addons, languages=languages, unchecked_files=MappingProxyType(_unchecked_files(paths, languages)))
