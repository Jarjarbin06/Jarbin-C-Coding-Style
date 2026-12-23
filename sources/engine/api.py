import hashlib
import os
import pickle
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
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
    C_LANGUAGE,
    CACHE_FILE_NAME,
    CONFIGURING_STEPS,
    DEBUG_CACHE_VARIABLE,
    DEFAULT_MEMORY_GOAL,
    FIX_REJECTED_CODE,
    INTERNAL_CODE_PREFIX,
    OFFICIAL_ADDON_LANGUAGES,
    OTHER_KIND,
    PROGRAM_NAME,
    PROGRESS_CHECKING,
    PROGRESS_CONFIGURING,
    PROGRESS_FILE_UNIT,
    PROGRESS_STEP_UNIT,
    PROJECT_DIRECTORY_NAME,
    SEVERITY_RANK,
    VANILLA_LANGUAGES,
)
from sources.services import Services
from sources.diagnostics.model import Diagnostic
from sources.diagnostics.suppression import build_context
from sources.engine.budget import RunBudget
from sources.engine.forecast import RunForecast, estimate_run
from sources.engine.progress import CheckProgress, StepCallback
from sources.engine.editorconfig import editorconfig_arguments
from sources.engine.memory import admit_workers, checkpoint, memory_guard, refuse_large_files, run_memory
from sources.engine.incremental import CachedProject, CacheStatistics, load_project, open_cache, remember_project, run_with_cache, store_results
from sources.engine.outcome import Outcome, counts_toward_failure, describe_outcome
from sources.engine.plan import ActivePlan, build_plan, fixed_arguments, limits_for_rulesets, with_ruleset_flags
from sources.engine.pool import RunSpec, pool_start, resolve_workers
from sources.engine.runner import RunResult, run_plan
from sources.engine.scanner import LoadedFiles, discover_files, load_files, read_project_files
from sources.enums import ExitCode, Layer, PoolStart, SeverityLevel
from sources.errors.base import JccsError
from sources.errors.internal import PoolRebuildError
from sources.errors.config import ProjectConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.rules.catalog import RuleCatalog
from sources.utils.globs import match_any_glob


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
        contents : Mapping[Path, bytes]
            Files whose content comes from the caller instead of the disk, analysed like the others (the index
            versions of `:staged`, plan 37 HARDEN-11).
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
        parallel : int | None
            Worker processes of the check (`--parallel`, plan 26 section 5.1): None for auto (the usable CPUs, serial
            for a small run), 1 for serial in this process, N >= 1 for N workers (`pool.resolve_workers`).
        no_suppressions : bool
            `--no-suppressions`: directives are read but none is honoured, and no hygiene diagnostic (plan 25,
            section 7.4).
        timeout : float | None
            `--timeout`: seconds the run may take from the start of `check_project` (`budget.RunBudget`, IDEAS 1.2);
            None for no budget.
        max_memory : str | None
            `--max-memory` as written (`1G`, `none`), or None to take `[jccs] max_memory` of the project, then of the
            global config (plan 38, MEM-07).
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
    contents: Mapping[Path, bytes] = field(default_factory=lambda: MappingProxyType({}))
    use_cache: bool | None = None
    cache_directory: Path | None = None
    rulesets: tuple[str, ...] = ()
    no_addons: bool = False
    services: Any = None
    on_forecast: Callable[[RunForecast], None] | None = None
    on_progress: Callable[[CheckProgress], None] | None = None
    parallel: int | None = None
    no_suppressions: bool = False
    timeout: float | None = None
    max_memory: str | None = None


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
        paths : tuple[str, ...]
            Every file the fix changed, `path` first (more than one for a multi-file fix, plan 28 C6; empty: `path`
            only).
    """

    path: str
    rule_id: str
    check_id: str | None
    code: str
    kind: str
    line: int
    applicability: str = "safe"
    paths: tuple[str, ...] = ()

    @property
    def files(self) -> tuple[str, ...]:
        """
            Every file the fix changed.

            Returns
            ----------
            tuple[str, ...]
                `paths`, or `path` alone when it is empty.
        """
        return self.paths or (self.path,)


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
        suppressed : int
            Reference diagnostics (at or above the shown severity) that an inline directive now suppresses (plan 25,
            section 7.6); never counted in `fixed`.
    """

    reference: Mapping[str, Any] | None
    new: int
    fixed: int
    suppressed: int = 0


@dataclass(frozen=True, slots=True)
class BaselineSummary:
    """
        What `check --baseline` hid (plan 32, TEAM-01): the known findings of the baseline file found again in the run,
        and the entries of the file that no longer match a finding.
        (dataclass)

        Attributes
        ----------
        path : str
            The baseline file, as given (flag) or relative to the project root (`[jccs] baseline`).
        hidden : tuple[Diagnostic, ...]
            Findings of the run whose fingerprint is in the file, removed from `result.diagnostics`, sorted.
        fixed : int
            Entries of the file that match no finding among the analysed files (fixed or gone).
    """

    path: str
    hidden: tuple[Diagnostic, ...]
    fixed: int


@dataclass(frozen=True, slots=True)
class ChangedLinesSummary:
    """
        What `check --changed-lines` kept (plan 32, TEAM-02): the ref, the changed files and lines of the analysed
        files, and the findings left out because they touch no changed line.
        (dataclass)

        Attributes
        ----------
        ref : str
            The git ref, or `:staged`.
        files : int
            Analysed files with at least one changed line (or new).
        lines : int
            Changed lines of those files (every line of a new file).
        hidden : int
            Findings removed from `result.diagnostics` because their span overlaps no changed line.
        changed : Mapping[str, frozenset[int]]
            Changed lines by project path (the review suggestions of plan 36, POLISH-06, stay inside them).
        new_files : frozenset[str]
            New files (project paths): every line counts as changed.
    """

    ref: str
    files: int
    lines: int
    hidden: int
    changed: Mapping[str, frozenset[int]] = field(default_factory=lambda: MappingProxyType({}))
    new_files: frozenset[str] = frozenset()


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
        hidden_counted : int
            Of those, the ones that count toward failure (the summary line names them, so that a failing run never
            looks clean).
        cache : CacheStatistics
            How the run used the result cache (plan 09, section 6).
        since_last : SinceLast | None
            Comparison with the last recorded full run (`--since-last`), or None.
        baseline : BaselineSummary | None
            Known findings hidden by `--baseline` or `[jccs] baseline`, or None without a baseline.
        changed_lines : ChangedLinesSummary | None
            Findings kept by `--changed-lines`, or None without it.
        review : tuple[ReviewSuggestion, ...] | None
            Fix suggestions inside the changed lines (`review:` report, plan 36 POLISH-06), None when not asked.
        suggestions : tuple[ReviewSuggestion, ...] | None
            Fix suggestions of every shown finding, by project path (SARIF `fixes`, plan 36 POLISH-11), None when not
            asked.
        addons : Any
            `AddonSet` of the run (empty without addons).
        languages : CheckedLanguages | None
            Checked languages, and the ones skipped because addons are disabled.
        unchecked_files : Mapping[str, int]
            Number of project files of each skipped language (warning of `--no-addons`).
        workers : int
            Worker processes the check used (1 when serial, `pool.resolve_workers`).
        parallel : int | None
            The worker count asked for the run (`CheckOptions.parallel`: None for auto), that `--fix` uses too
            (plan 30, FIXSPEED-06).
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
    hidden_counted: int = 0
    cache: CacheStatistics = CacheStatistics()
    since_last: SinceLast | None = None
    baseline: BaselineSummary | None = None
    changed_lines: ChangedLinesSummary | None = None
    review: tuple[Any, ...] | None = None
    suggestions: tuple[Any, ...] | None = None
    addons: Any = EMPTY_ADDONS
    languages: CheckedLanguages | None = None
    unchecked_files: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    workers: int = 1
    parallel: int | None = 1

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

    @property
    def other_files_analysed(self) -> int:
        """
            Analysed files that no language checks (kind `other`: docs, scripts, files of unchecked languages), which
            only get the repository checks; the summary counts them apart (plan 37, HARDEN-31).

            Returns
            ----------
            int
                Their number.
        """
        files: Mapping[str, Any] = self.project.files
        return sum(1 for path in self.result.files_analyzed if (source := files.get(path)) is not None and source.kind == OTHER_KIND)


def effective_min_severity(requested: SeverityLevel, fail_on: SeverityLevel) -> SeverityLevel:
    """
        Lowest severity shown: the requested one, whatever the failure threshold. A diagnostic that counts toward
        failure but is below it is hidden too; the outcome, the exit code and the summary counts do not change.

        Parameters
        ----------
        requested : SeverityLevel
            Value of `--min-severity`.
        fail_on : SeverityLevel
            Failure threshold of the run.

        Returns
        ----------
        SeverityLevel
            The requested severity (`fail_on` is kept for the callers; it no longer lowers it).
    """
    return requested


def hide_below(report: CheckReport, requested: SeverityLevel) -> CheckReport:
    """
        Report without the diagnostics below the lowest severity shown (`--min-severity`), for the output and the
        reports, including those that count toward failure. Internal `jccs/` diagnostics are always kept, except
        `jccs/fix-rejected`, which follows the filter like any info item (plan 37, HARDEN-05). The outcome
        (verdict, exit code, failure counts) comes from the full report and never changes.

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
        or (item.rule_id.startswith(INTERNAL_CODE_PREFIX) and item.rule_id != FIX_REJECTED_CODE)
    )
    hidden: int = len(report.result.diagnostics) - len(kept)
    shown: set[int] = {id(item) for item in kept}
    counted: int = sum(1 for item in report.result.diagnostics
                       if id(item) not in shown and counts_toward_failure(item, report.fail_on, report.strict_heuristics))
    return replace(report, result=replace(report.result, diagnostics=kept), min_severity=minimum, hidden=report.hidden + hidden,
                   hidden_counted=report.hidden_counted + counted)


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
            A target does not exist, is outside the project, is not a regular file or directory, or cannot be read
            (plan 37, HARDEN-12).
    """
    relative: list[str] = []
    for target in targets:
        shown: str = str(target).encode("utf-8", "backslashreplace").decode("utf-8")
        try:
            resolved: Path = target.resolve()
            present: bool = resolved.exists()
        except OSError:
            present = False
        if not present:
            raise ProjectEnvironmentError(f"'{shown}' does not exist.")
        if not resolved.is_dir() and not resolved.is_file():
            raise ProjectEnvironmentError(f"'{shown}' is not a regular file (a pipe, a socket or a device).", "Name the files to check.")
        if resolved.is_file() and not os.access(resolved, os.R_OK):
            raise ProjectEnvironmentError(f"'{shown}' cannot be read: permission denied.", "Fix its permissions, or leave it out.")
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
    return RunForecast(root, len(files), new_bytes, sum(1 for path in files if path in known), sum(len(contents.get(path, b"")) for path in files))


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
        the language (`.<language>`, and OFFICIAL_ADDON_LANGUAGES): the addon is not loaded, so its claims are unknown.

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
        suffixes: tuple[str, ...] = (f".{language}", *OFFICIAL_ADDON_LANGUAGES.get(language, ()))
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
        if added or not paths:
            done[0] += added
            step(PROGRESS_CHECKING, done[0], len(counted))
    return report


def _builtin_rules() -> Iterator[Any]:
    """
        Rules of the built-in sets, loaded only when iterated (plan 26, SPEED-06): `ensure_project_directory` reads
        them only to write a new config file, so a project that has one never loads the built-in catalog a second
        time.

        Returns
        ----------
        Iterator[Any]
            The `RuleDefinition` of every built-in rule.
    """
    yield from RuleCatalog.load().rules.values()


# `CheckOptions` fields a `forkserver` worker of the pool receives (`RunSpec.options`): those that define the
# configuration, the plan and the discovered files (`prepare_run`); the other fields only change what the checking
# process does with them.
REBUILD_OPTIONS: tuple[str, ...] = ("only", "argument_overrides", "config_file", "include", "exclude", "use_cache", "cache_directory", "rulesets", "no_addons")


@dataclass(frozen=True, slots=True)
class PreparedRun:
    """
        State of a check up to its project context (`prepare_run`): shared by `check_project` and the `forkserver`
        workers of the process pool (`rebuild_run`), so that both build the same run.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        services : Any
            `Services` of the run.
        config : ProjectConfig
            Project configuration (with the `--ruleset` values).
        addons : AddonSet
            Loaded addons.
        languages : CheckedLanguages
            Checked and skipped languages.
        catalog : RuleCatalog
            Rule catalog.
        plan : ActivePlan
            What runs.
        include : tuple[str, ...]
            Include globs (config and options).
        cache_directory : Path | None
            Result cache directory of the run, or None.
        paths : list[str]
            Discovered files.
        contents : dict[str, bytes]
            Loaded files (with the `--stdin` buffer).
        buffered : str | None
            Path of the `--stdin` buffer, or None.
        skipped : dict[str, str]
            Files not loaded, with the reason.
        registry : Any
            Language registry of the addons, or None without addon.
        project_files : Mapping[str, str] | None
            Project files the addon languages read (`read_project_files`), or None.
    """

    root: Path
    services: Any
    config: ProjectConfig
    addons: AddonSet
    languages: CheckedLanguages
    catalog: RuleCatalog
    plan: ActivePlan
    include: tuple[str, ...]
    cache_directory: Path | None
    paths: list[str]
    contents: dict[str, bytes]
    buffered: str | None
    skipped: dict[str, str]
    registry: Any
    project_files: Mapping[str, str] | None


def _with_editorconfig(plan: ActivePlan, catalog: RuleCatalog, config: ProjectConfig, settings: CheckOptions, addons: AddonSet, languages: CheckedLanguages,
                       root: Path, contents: Mapping[str, bytes], registry: Any) -> ActivePlan:
    """
        The plan with the rule arguments `.editorconfig` sets (plan 36, POLISH-04): built again only when a value or a
        notice comes out, with the notices first among its warnings.

        Parameters
        ----------
        plan : ActivePlan
            The plan built without `.editorconfig`.
        catalog : RuleCatalog
            Known rules.
        config : ProjectConfig
            Project config.
        settings : CheckOptions
            Options of the run (`--only`, `--override`, `--no-suppressions`).
        addons : AddonSet
            Addons of the run.
        languages : CheckedLanguages
            Checked languages.
        root : Path
            Project root.
        contents : Mapping[str, bytes]
            Loaded files (their first bytes decide shebang claims).
        registry : Any
            Language registry of the run, None for the vanilla languages.

        Returns
        ----------
        ActivePlan
            The plan.
    """
    from sources.languages.kinds import assign_kind
    from sources.languages.registry import VANILLA_LANGUAGES as VANILLA_REGISTRY

    kinds: Any = (registry if registry is not None else VANILLA_REGISTRY).kinds
    checked: tuple[str, ...] = tuple(languages.checked)
    entries: tuple[tuple[str, str], ...] = tuple(config.files)

    def language_of(path: str) -> str:
        kind: str = assign_kind(path, contents.get(path, b"")[:256], registry=kinds, languages=checked, files=entries)
        return "" if kind == OTHER_KIND else str(kinds.language_of(kind))

    def suffix_of(language: str) -> str:
        first: str | None = kinds.first_kind(language)
        spec: Any = kinds.kinds.get(first) if first is not None else None
        return next((claim.pattern[1:] for claim in (spec.claims if spec is not None else ()) if claim.pattern.startswith("*.")), "")

    values, notices = editorconfig_arguments(plan, root, contents, language_of, fixed_arguments(catalog, config, settings.argument_overrides), suffix_of)
    if not values and not notices:
        return plan
    rebuilt: ActivePlan = build_plan(catalog, config, only=settings.only, argument_overrides=settings.argument_overrides, primitives=addons.primitives,
                                     languages=languages.checked, editorconfig=values, notices=notices)
    return replace(rebuilt, suppressions=build_context(catalog, rebuilt, config, honoured=not settings.no_suppressions,
                                                       registry=addons.languages if len(addons) else None))


def prepare_run(start: Path, settings: CheckOptions, watch: _Stopwatch | None = None, step: StepCallback | None = None) -> PreparedRun:
    """
        First part of a check, up to the project context: find the root, create `.JCCS` if asked, load the config,
        the addons and the rules, build the plan, discover and load the files.

        Parameters
        ----------
        start : Path
            Directory inside the project.
        settings : CheckOptions
            Run settings.
        watch : _Stopwatch | None
            Phase timer (`configure`, `discover`), or None.
        step : StepCallback | None
            Progress of the files read (`PROGRESS_LOADING`), or None.

        Returns
        ----------
        PreparedRun
            The state.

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
    if not start.is_dir():
        raise ProjectEnvironmentError(f"Project directory '{start}' does not exist.")
    if step is not None:
        step(PROGRESS_CONFIGURING, 0, CONFIGURING_STEPS, unit=PROGRESS_STEP_UNIT)
    root: Path = find_project_root(start)
    directory: Path | None
    if settings.create_project_directory:
        directory = ensure_project_directory(root, _builtin_rules())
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
    if step is not None:
        step(PROGRESS_CONFIGURING, 1, CONFIGURING_STEPS, unit=PROGRESS_STEP_UNIT)
    catalog: RuleCatalog = RuleCatalog.load([custom] if custom is not None and custom.is_dir() else [], custom_prefix=config.custom_prefix, addons=addons)
    if step is not None:
        step(PROGRESS_CONFIGURING, 2, CONFIGURING_STEPS, unit=PROGRESS_STEP_UNIT)
    limits_note: str | None
    config, limits_note = limits_for_rulesets(config, with_ruleset_flags(config, catalog, settings.rulesets), catalog)
    plan: ActivePlan = build_plan(catalog, config, only=settings.only, argument_overrides=settings.argument_overrides, primitives=addons.primitives,
                                  languages=languages.checked, notices=(limits_note,) if limits_note is not None else ())
    if not plan.rules and not plan.dormant:
        raise ProjectConfigError("No active rule.", "Check the [rules] selection of the config and --only.", path=config.source)
    plan = replace(plan, suppressions=build_context(catalog, plan, config, honoured=not settings.no_suppressions,
                                                registry=addons.languages if len(addons) else None))
    if step is not None:
        step(PROGRESS_CONFIGURING, CONFIGURING_STEPS, CONFIGURING_STEPS, unit=PROGRESS_STEP_UNIT)
    if watch is not None:
        watch.lap("configure")
    exclude: tuple[str, ...] = config.exclude + settings.exclude
    include: tuple[str, ...] = config.include + settings.include
    cache_directory: Path | None = resolve_cache_directory(root, config, settings)
    paths: list[str] = _without_caches(root, discover_files(root, exclude=exclude, use_gitignore=config.use_gitignore), (config.cache_directory(root), cache_directory))
    loaded: LoadedFiles = load_files(root, paths, max_file_size=config.max_file_size, progress=step)
    contents: dict[str, bytes] = dict(loaded.contents)
    buffered: str | None = None
    for given, content in settings.contents.items():
        relative: str = _relative_file(root, given)
        if relative in contents or relative in loaded.skipped:
            contents[relative] = content
    if settings.buffer is not None:
        buffered = _relative_file(root, settings.buffer[0])
        contents[buffered] = settings.buffer[1]
    if watch is not None:
        watch.lap("discover")
    skipped: dict[str, str] = {path: reason for path, reason in loaded.skipped.items() if path != buffered}
    registry: Any = addons.languages if len(addons) else None
    if config.editorconfig:
        plan = _with_editorconfig(plan, catalog, config, settings, addons, languages, root, contents, registry)
    project_files: Mapping[str, str] | None = read_project_files(root, registry.project_files(languages.checked)) if registry is not None else None
    return PreparedRun(root, services, config, addons, languages, catalog, plan, include, cache_directory, paths, contents, buffered, skipped, registry,
                       project_files)


def run_memory_budget(prepared: PreparedRun, settings: CheckOptions) -> int | None:
    """
        Memory budget of a check (plan 38, MEM-07): `--max-memory`, else `[jccs] max_memory` of the project, else of
        the global config; None for no limit.

        Parameters
        ----------
        prepared : PreparedRun
            The run (its project config and environment).
        settings : CheckOptions
            Run settings (`max_memory`).

        Returns
        ----------
        int | None
            Bytes, or None.

    """
    from sources.configs.project import GlobalConfig, load_global_config, memory_budget
    from sources.constants import GLOBAL_CONFIG_FILE_NAME
    from sources.insights.store import global_directory

    global_config: GlobalConfig = GlobalConfig()
    if settings.max_memory is None and prepared.config.max_memory is None:
        try:
            directory: Path | None = global_directory(prepared.services.env) if prepared.services is not None else None
        except JccsError:
            directory = None
        if directory is not None:
            try:
                global_config = load_global_config(directory / GLOBAL_CONFIG_FILE_NAME)
            except JccsError:
                # An invalid global config never stops a check (the handler warns about it): no global budget.
                global_config = GlobalConfig()
    return memory_budget(prepared.config, global_config, settings.max_memory)


def _stopper(budget: RunBudget | None) -> Callable[[], bool]:
    """
        What the project context asks before each file: the memory checkpoint (it raises past the budget, plan 38
        MEM-08), then the time budget of `--timeout`.

        Parameters
        ----------
        budget : RunBudget | None
            The time budget, or None.

        Returns
        ----------
        Callable[[], bool]
            True once the time budget is spent.
    """
    def stop() -> bool:
        """
            Memory checkpoint, then the time budget.

            Returns
            ----------
            bool
                True once the time budget is spent.
        """
        checkpoint()
        return budget.expired() if budget is not None else False

    return stop


def project_context(prepared: PreparedRun, store: Any, step: StepCallback | None, stop: Callable[[], bool] | None = None,
                    targets: Iterable[str] = ()) -> tuple[ProjectContext, CachedProject | None]:
    """
        Project context of a prepared run: from the result cache when there is one (unchanged files reuse their
        names and facts), else built from the files.

        Parameters
        ----------
        prepared : PreparedRun
            The run.
        store : CacheStore | None
            The open result cache, or None.
        step : StepCallback | None
            Progress callback, or None.
        stop : Callable[[], bool] | None
            Asked before each file to lex or parse (`RunBudget.expired` of `--timeout`), or None.
        targets : Iterable[str]
            Files the run checks: the context keeps their units within `CONTEXT_UNIT_KEEP_BYTES`, and only the facts of
            the other files (plan 38, MEM-01).

        Returns
        ----------
        tuple[ProjectContext, CachedProject | None]
            The project, and its cached form (None without cache).
    """
    context: dict[str, Any] = {"languages": prepared.registry, "checked": prepared.languages.checked, "file_kinds": prepared.config.files,
                               "addon_settings": prepared.config.addon_settings, "project_files": prepared.project_files, "progress": step, "stop": stop,
                               "keep_units": False, "targets": tuple(targets), "parse_context": prepared.plan.language_layer(C_LANGUAGE) >= Layer.PROJECT}
    cached: CachedProject | None = load_project(prepared.contents, root=str(prepared.root), skipped=prepared.skipped, store=store, **context) if store is not None else None
    project: ProjectContext = cached.project if cached is not None else build_project_context(prepared.contents, root=str(prepared.root), skipped=prepared.skipped,
                                                                                             **context)
    return project, cached


def run_digest(prepared: PreparedRun) -> str:
    """
        Digest of what a prepared run read from the disk: the configuration file, every loaded file and every skipped
        file. A `forkserver` worker compares it with the one of the checking process, so that it never checks a
        project that changed on disk meanwhile (plan 26, section 5.3).

        Parameters
        ----------
        prepared : PreparedRun
            The run.

        Returns
        ----------
        str
            The digest (hexadecimal).
    """
    digest: Any = hashlib.blake2b(digest_size=16)
    source: str | None = prepared.config.source
    if source is not None and Path(source).is_file():
        digest.update(Path(source).read_bytes())
    for path in sorted(prepared.contents):
        content: bytes = prepared.contents[path]
        digest.update(f"\0{path}\0{len(content)}\0".encode("utf-8", "surrogateescape"))
        digest.update(content)
    for path in sorted(prepared.skipped):
        digest.update(f"\1{path}\0{prepared.skipped[path]}".encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def run_spec(start: Path, settings: CheckOptions, prepared: PreparedRun) -> RunSpec | None:
    """
        Description of a run for the `forkserver` workers of the pool (`pool.RunSpec`).

        Parameters
        ----------
        start : Path
            Directory given to `check_project`.
        settings : CheckOptions
            Run settings.
        prepared : PreparedRun
            The run, as the checking process prepared it.

        Returns
        ----------
        RunSpec | None
            The description, or None when the injected addon candidates cannot be sent to a worker (the run is then
            serial).
    """
    services: Any = prepared.services
    candidates: tuple[Any, ...] | None = services.addon_candidates
    if candidates is not None:
        try:
            pickle.dumps(candidates)
        except Exception:
            return None
    options: dict[str, Any] = {name: getattr(settings, name) for name in REBUILD_OPTIONS}
    options["argument_overrides"] = {key: dict(values) for key, values in settings.argument_overrides.items()}
    return RunSpec(str(start), os.getcwd(), options, tuple(services.env.items()), str(services.cwd), candidates, run_digest(prepared))


def rebuild_run(spec: RunSpec) -> tuple[ActivePlan, ProjectContext]:
    """
        Rebuild, in a `forkserver` worker of the pool, the plan and the project context of a check (`prepare_run`
        and `project_context`, the code of `check_project`), without cache.

        Parameters
        ----------
        spec : RunSpec
            The run.

        Returns
        ----------
        tuple[ActivePlan, ProjectContext]
            The plan and the project.

        Raises
        ----------
        PoolRebuildError
            The files or the configuration on disk differ from those of the checking process.
        JccsError
            Loading the configuration, the addons or the rules failed.
    """
    services: Services = Services(sys.stdin, sys.stdout, sys.stderr, MappingProxyType(dict(spec.env)), Path(spec.services_cwd), spec.candidates)
    settings: CheckOptions = CheckOptions(**spec.options, create_project_directory=False, services=services)
    prepared: PreparedRun = prepare_run(Path(spec.start), settings)
    if run_digest(prepared) != spec.digest:
        raise PoolRebuildError("the project changed on disk since the check started")
    project, _ = project_context(prepared, None, None)
    return prepared.plan, project


def _cache_trace(services: Any) -> Callable[[str], None] | None:
    """
        Writer of the result cache trace when `JCCS_DEBUG_CACHE` is `1` (plan 36, POLISH-01): each line goes to stderr
        as `jccs: cache: <text>`.

        Parameters
        ----------
        services : Any
            Process seams (environment, stderr).

        Returns
        ----------
        Callable[[str], None] | None
            The writer, or None when the variable is not `1`.
    """
    if services.env.get(DEBUG_CACHE_VARIABLE) != "1":
        return None
    stream: Any = services.stderr
    return lambda text: print(f"{PROGRAM_NAME}: cache: {text}", file=stream, flush=True)


def check_project(start: Path, options: CheckOptions | None = None) -> CheckReport:
    """
        Check a project end to end: find the root, create `.JCCS` if needed, load the config and the rules,
        load every project file in memory (project context), run the active rules on the files to analyse and
        compute the outcome. With a result cache (`resolve_cache_directory`), unchanged files reuse their cached
        lexical names, facts and diagnostics and are not parsed; the result is the same as without the cache
        (plan 09, sections 6 and 8). A `--stdin` buffer never writes the cache. With a pool whose workers start from
        the forkserver of `jccs ui` (`pool.pool_start`), the workers rebuild the run with `rebuild_run`.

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
    budget: RunBudget | None = RunBudget(settings.timeout) if settings.timeout is not None else None
    watch: _Stopwatch = _Stopwatch()
    step: StepCallback | None = None
    if settings.on_progress is not None:
        report_step: Callable[[CheckProgress], None] = settings.on_progress
        step = lambda name, done, total, unit=PROGRESS_FILE_UNIT: report_step(CheckProgress(name, done, total, unit))  # noqa: E731
    prepared: PreparedRun = prepare_run(start, settings, watch, step)
    root: Path = prepared.root
    config: ProjectConfig = prepared.config
    languages: CheckedLanguages = prepared.languages
    contents: dict[str, bytes] = prepared.contents
    buffered: str | None = prepared.buffered
    skipped: dict[str, str] = prepared.skipped
    registry: Any = prepared.registry
    cache_directory: Path | None = prepared.cache_directory
    plan: ActivePlan = prepared.plan
    store, problem = open_cache(cache_directory, writable=settings.buffer is None, addons=prepared.addons)
    statistics: CacheStatistics = CacheStatistics(cache_directory, problem=problem)
    trace: Callable[[str], None] | None = _cache_trace(prepared.services)
    memory: int | None = run_memory_budget(prepared, settings)
    try:
        if memory is not None:
            # Every file of a checked language is analysed, for its checks or for its facts: each must fit (MEM-08).
            analysed_files: list[str] = _language_files([path for path in contents if path not in skipped], contents, registry, languages.checked, config.files)
            refuse_large_files(((path, len(contents[path])) for path in analysed_files), memory)
        workers: int = 1
        if buffered is None and (settings.on_forecast is not None or settings.parallel is None):
            analysed_paths: list[str] = _analysed_files(root, (path for path in contents if path not in skipped), settings, prepared.include, None)
            language_paths: list[str] = _language_files(analysed_paths, contents, registry, languages.checked, config.files)
            forecast: RunForecast = _forecast(root, language_paths, contents, store)
            if settings.on_forecast is not None:
                settings.on_forecast(forecast)
            workers = resolve_workers(settings.parallel, estimate_run(forecast).seconds, len(language_paths))
        elif buffered is None:
            workers = resolve_workers(settings.parallel, 0.0, 0)
        if workers > 1 and (memory is not None or settings.parallel is None):
            # A budget bounds every worker count; without one, `-p auto` only aims at the 1 GB goal (plan 38, MEM-08).
            largest: int = max((len(contents[path]) for path in contents if path not in skipped), default=0)
            workers = admit_workers(workers, memory if memory is not None else DEFAULT_MEMORY_GOAL, run_memory(), largest)
        rebuild: RunSpec | None = None
        if workers > 1 and pool_start() is PoolStart.FORKSERVER:
            rebuild = run_spec(start, settings, prepared)
            if rebuild is None:
                workers = 1
        targets: list[str] = _analysed_files(root, (*contents, *skipped), settings, prepared.include, buffered)
        with memory_guard(memory):
            stop: Callable[[], bool] = _stopper(budget)
            project, cached = project_context(prepared, store, step, stop, targets)
            watch.lap("analyze")
            analysed: list[str] = _analysed_files(root, project.files, settings, prepared.include, buffered)
            on_file: Callable[[Sequence[str]], None] | None = _checking_progress(step, project, analysed) if step is not None else None
            result: RunResult
            hits: int = 0
            if store is not None and cached is not None:
                result, hits = run_with_cache(plan, cached, analysed, store, analysis_settings(config, languages.checked), on_file, workers, rebuild,
                                              budget, step, trace)
            else:
                result = run_plan(plan, project, analysed, on_file, workers, rebuild, budget, step)
            checkpoint()
    finally:
        if store is not None:
            store.close()
            if trace is not None:
                trace(f"{store.pruned} rows pruned on save" + (f" ({store.problem})" if store.problem else ""))
    if store is not None:
        statistics = CacheStatistics(cache_directory, True, not store.read_only, store.problem, hits, len(result.files_analyzed) - hits)
    else:
        statistics = replace(statistics, analysed=len(result.files_analyzed))
    watch.lap("rules")
    fail_on: SeverityLevel = settings.fail_on or config.fail_on
    max_errors: int = config.max_errors if settings.max_errors is None else settings.max_errors
    strict: bool = config.strict_heuristics if settings.strict_heuristics is None else settings.strict_heuristics
    outcome: Outcome = describe_outcome(result.diagnostics, fail_on=fail_on, max_errors=max_errors, strict_heuristics=strict, limits=config.limits,
                                        timeout=budget.reason() if budget is not None and budget.cut else None)
    return CheckReport(root, config, prepared.catalog, plan, project, result, outcome, fail_on, max_errors, strict, MappingProxyType(watch.phases), cache=statistics,
                       addons=prepared.addons, languages=languages, unchecked_files=MappingProxyType(_unchecked_files(prepared.paths, languages)), workers=workers,
                       parallel=settings.parallel)
