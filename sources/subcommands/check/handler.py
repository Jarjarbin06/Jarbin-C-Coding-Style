import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import GlobalConfig, find_project_root, history_settings, load_global_config, require_root_directory
from sources.constants import (
    FILELIST_MAX_BYTES,
    FILELIST_MAX_PATHS,
    GLOBAL_CONFIG_FILE_NAME,
    GLOBAL_DIRECTORY_VARIABLE,
    HTML_HISTORY_RUNS,
    INTERNAL_CODE_PREFIX,
    LATEST_JOURNAL,
    LEVEL_EXTREME_SILENT,
    LEVEL_NORMAL,
    LEVEL_SILENT,
    LEVEL_SUPER_SILENT,
    LOG_DIRECTORY_NAME,
    PROGRESS_HISTORY,
    PROGRESS_REPORT,
    PROGRESS_REPORT_UNIT,
    PROGRESS_RUN_UNIT,
    PROJECT_DIRECTORY_NAME,
    SEVERITY_RANK,
    STAGED_REF,
    STDIN_CHUNK_BYTES,
    STDIN_MAX_BYTES,
    STDOUT_PATH,
    UNAVAILABLE_FLAGS,
)
from sources.engine.api import CheckOptions, CheckReport, check_project, effective_min_severity, hide_below
from sources.engine.forecast import RunForecast, estimate_fix, estimate_run, long_run_warning
from sources.engine.progress import CheckProgress
from sources.enums import ExitCode, GroupBy, OutputFormat, ReportFormat, RunScope, RunState, SeverityLevel
from sources.errors.base import JccsError
from sources.errors.environment import HistoryStoreError, ProjectEnvironmentError
from sources.errors.usage import ConflictingFlagsError, FeatureUnavailableError, UsageError
from sources.explain.build import short_explanations
from sources.fixers.journal import RollbackResult, rollback
from sources.insights.recorder import RunStatus, build_run, selection_signature, state_of, write_status
from sources.insights.score import Score, score_files
from sources.insights.snapshot import Snapshot, build_snapshot, read_snapshot, write_snapshot
from sources.insights.store import NO_GLOBAL_DIRECTORY, HistoryStore, global_directory, project_id
from sources.integrations.ci.github import in_github_actions
from sources.outputs.registry import RenderOptions, ReportTarget, parse_report_target, render_report, stream_report
from sources.outputs.report import ReportView, write_atomically, write_atomically_stream
from sources.outputs.terminal.progress import ClearingStream, ProgressLine
from sources.outputs.terminal.renderer import TextOptions, render_text
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.subcommands.check.fixing import FixRun, dirty_files, run_fixes
from sources.subcommands.check.interactive import make_asker
from sources.utils.logging import RunLog


# Console level selected by each silent flag.
SILENT_LEVELS: tuple[tuple[str, int], ...] = (
    ("extreme_silent", LEVEL_EXTREME_SILENT),
    ("super_silent", LEVEL_SUPER_SILENT),
    ("silent", LEVEL_SILENT),
)


@dataclass(frozen=True, slots=True)
class CheckSettings:
    """
        Command-line settings of `check` that are not engine options.
        (dataclass)

        Attributes
        ----------
        level : int
            Console level (0 normal ... 3 extreme silent).
        verbosity : int
            0, 1 (`-V`) or 2 (`--super-verbose`).
        output_format : OutputFormat
            Report format.
        output : Path | None
            Report file, or None for stdout.
        reports : tuple[ReportTarget, ...]
            Extra report artifacts (`--report`).
        ci : bool
            Deterministic, uncoloured output without timing.
        no_color : bool
            Colours disabled by a flag.
        summary_only : bool
            Totals only.
        exit_zero : bool
            Exit 0 instead of 84.
        log_enabled : bool
            Whether a log file is written.
        json_log : bool
            Whether the log file is JSON lines.
        show_log : bool
            Whether the log is printed on stderr at the end.
        fix : bool
            Whether mechanically fixable findings are fixed (`--fix`).
        diff : bool
            Whether the fixes are printed as a unified diff instead of written (`--diff`).
        backup : bool
            Whether a fix journal is written before rewriting files (off with `--no-backup`).
        rollback : str | None
            Journal to restore (`--rollback`), or None.
        max_annotations : int | None
            Largest number of GitHub annotations (`--max-annotations`), or None.
        no_history : bool
            Whether the run is not recorded in the history (`--no-history`).
        explain : bool
            Whether the shown diagnostics are explained (`--explain`; `[jccs] explain` also turns it on).
        group_by : GroupBy | None
            Blocks of the text report from `--group-by`, or None for `[jccs] group_by`.
        top : int | None
            Largest groups kept in the text report (`--top`), or None for all.
        since_last : bool
            Whether only the findings new since the last full run are shown (`--since-last`).
        interactive : bool
            Whether each fix is confirmed (`-i`, `--interactive`).
        unsafe_fixes : bool
            Whether the unsafe fixes are applied too (`--unsafe-fixes`).
        show_suppressed : bool
            Whether the reports list the suppressed findings (`--show-suppressed`, plan 25).
        baseline : str | None
            Baseline file given by `--baseline` (plan 32, TEAM-01), or None.
        baseline_write : str | None
            Baseline file to write (`--baseline-write`), or None.
        no_baseline : bool
            Whether the `[jccs] baseline` file is ignored (`--no-baseline`).
        changed_lines : str | None
            Git ref of `--changed-lines` (plan 32, TEAM-02), or None.
    """

    level: int
    verbosity: int
    output_format: OutputFormat
    output: Path | None
    reports: tuple[ReportTarget, ...]
    ci: bool
    no_color: bool
    summary_only: bool
    exit_zero: bool
    log_enabled: bool
    json_log: bool
    show_log: bool
    fix: bool = False
    diff: bool = False
    backup: bool = True
    rollback: str | None = None
    max_annotations: int | None = None
    no_history: bool = False
    explain: bool = False
    group_by: GroupBy | None = None
    top: int | None = None
    since_last: bool = False
    interactive: bool = False
    unsafe_fixes: bool = False
    show_suppressed: bool = False
    baseline: str | None = None
    baseline_write: str | None = None
    no_baseline: bool = False
    changed_lines: str | None = None


def _reject_unavailable(flags: CommandArguments) -> None:
    """
        Refuse the flags that are not implemented yet.

        Parameters
        ----------
        flags : CommandArguments
            Parsed `check` flags.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        FeatureUnavailableError
            An unavailable flag was requested.
    """
    for name in UNAVAILABLE_FLAGS:
        if flags[name].is_called:
            raise FeatureUnavailableError(str(flags[name].token))


def _destination(cwd: Path, path: Path | str | None) -> str:
    """
        Comparable form of a report destination ("-" for stdout, else the absolute normalised path).

        Parameters
        ----------
        cwd : Path
            Working directory.
        path : Path | str | None
            Destination, or None for stdout.

        Returns
        ----------
        str
            The key.
    """
    if path is None or str(path) == STDOUT_PATH:
        return STDOUT_PATH
    return os.path.normpath(cwd / Path(path))


def read_report_targets(flags: CommandArguments, output: Path | None, level: int, cwd: Path) -> tuple[ReportTarget, ...]:
    """
        Parse the `--report` artifacts and refuse two writers on the same destination (plan 02, K9).

        Parameters
        ----------
        flags : CommandArguments
            Parsed `check` flags.
        output : Path | None
            Main report file, or None for stdout.
        level : int
            Console level (the main report does not use stdout at `--extreme-silent`).
        cwd : Path
            Working directory.

        Returns
        ----------
        tuple[ReportTarget, ...]
            The artifacts, in command-line order.

        Raises
        ----------
        UsageError
            Invalid value, or a destination used twice.
    """
    targets: tuple[ReportTarget, ...] = tuple(parse_report_target(str(raw)) for raw in flags["report"].value)
    used: dict[str, str] = {}
    if output is not None or level < LEVEL_EXTREME_SILENT:
        used[_destination(cwd, output)] = "--output" if output is not None else "the report on stdout"
    for target in targets:
        key: str = _destination(cwd, target.path)
        if key in used:
            raise UsageError(f"--report {target.path} writes to the same destination as {used[key]}.", "Give every report its own path.")
        used[key] = f"--report {target.path}"
    return targets


def read_settings(arguments: ParsedArguments, services: Services) -> CheckSettings:
    """
        Read and validate the output, console and logging flags of `check` (plan 02, section 4.1).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams (environment, working directory).

        Returns
        ----------
        CheckSettings
            The settings.

        Raises
        ----------
        UsageError
            Unavailable flag, or invalid combination (K3, K8, K9).
    """
    flags: CommandArguments = arguments.command
    _reject_unavailable(flags)
    ci: bool = flags["ci"].is_called
    diff: bool = flags["diff"].is_called
    output_format: OutputFormat = OutputFormat(flags["format"].value)
    if diff and output_format is not OutputFormat.TEXT:
        raise UsageError(f"--diff prints a unified diff; it cannot be combined with --format {output_format.value}.", "Use --report FORMAT:PATH for a machine-readable report next to the diff.")
    if ci and not diff and not flags["format"].is_called and in_github_actions(services.env):
        output_format = OutputFormat.GITHUB
    level: int = LEVEL_NORMAL
    for name, value in SILENT_LEVELS:
        if flags[name].is_called:
            level = value
            break
    verbosity: int = 2 if flags["super_verbose"].is_called else 1 if flags["verbose"].is_called else 0
    raw_output: Any = flags["output"].value
    output: Path | None = None if raw_output is None or str(raw_output) == STDOUT_PATH else Path(raw_output)
    if level == LEVEL_EXTREME_SILENT and output_format is not OutputFormat.TEXT and output is None:
        raise UsageError("Nothing would be printed: --extreme-silent hides the report.", "Write it to a file with --output.")
    if flags["strict"].is_called and flags["fail_on"].is_called and flags["fail_on"].value is not SeverityLevel.INFO:
        raise ConflictingFlagsError(("--strict", str(flags["fail_on"].token)))
    reports: tuple[ReportTarget, ...] = read_report_targets(flags, output, level, services.cwd)
    check_text_layout(flags, output_format, reports)
    if any(target.format is ReportFormat.REVIEW for target in reports):
        if not flags["changed_lines"].is_called:
            raise UsageError("--report review: needs --changed-lines.", "Suggestions are made for the changed lines of a pull request: add --changed-lines <base ref>.")
        if flags["fix"].is_called:
            raise ConflictingFlagsError(("--report review:", "--fix"))
    return CheckSettings(
        level=level,
        verbosity=verbosity,
        output_format=output_format,
        output=output,
        reports=reports,
        ci=ci,
        no_color=bool(arguments.value("no_color")),
        summary_only=flags["summary_only"].is_called,
        exit_zero=flags["exit_zero"].is_called,
        log_enabled=not flags["no_log"].is_called,
        json_log=flags["json_log"].is_called,
        show_log=flags["show_log"].is_called,
        fix=flags["fix"].is_called,
        diff=diff,
        backup=not flags["no_backup"].is_called,
        rollback=str(flags["rollback"].value) if flags["rollback"].is_called else None,
        max_annotations=int(flags["max_annotations"].value) if flags["max_annotations"].is_called else None,
        no_history=flags["no_history"].is_called,
        explain=flags["explain"].is_called,
        group_by=GroupBy(flags["group_by"].value) if flags["group_by"].is_called else None,
        top=int(flags["top"].value) if flags["top"].is_called else None,
        since_last=flags["since_last"].is_called,
        interactive=flags["interactive"].is_called,
        unsafe_fixes=flags["unsafe_fixes"].is_called,
        show_suppressed=flags["show_suppressed"].is_called,
        baseline=str(flags["baseline"].value) if flags["baseline"].is_called else None,
        baseline_write=str(flags["baseline_write"].value) if flags["baseline_write"].is_called else None,
        no_baseline=flags["no_baseline"].is_called,
        changed_lines=str(flags["changed_lines"].value) if flags["changed_lines"].is_called else None,
    )


def check_text_layout(flags: CommandArguments, output_format: OutputFormat, reports: tuple[ReportTarget, ...]) -> None:
    """
        K20 (plan 02, section 4.5): `--group-by` and `--top` change the text layout only, so they need a text output
        (the main format, or a text `--report`). The config key `group_by` is never refused.

        Parameters
        ----------
        flags : CommandArguments
            Parsed flags.
        output_format : OutputFormat
            Main format.
        reports : tuple[ReportTarget, ...]
            Extra report artifacts.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        UsageError
            `--group-by` or `--top` without a text output.
    """
    if output_format is OutputFormat.TEXT or any(target.format is ReportFormat.TEXT for target in reports):
        return
    for name in ("group_by", "top"):
        if flags[name].is_called:
            raise UsageError(f"{flags[name].token} only changes the text format.", "Use -f text, or add --report text:PATH.")


def _read_stdin_bytes(services: Services, limit: int, what: str) -> bytes:
    """
        Standard input, as bytes (binary stream when there is one, so encodings are kept), read in chunks and
        refused past a size limit, so that an endless input (`/dev/zero`) never fills the memory (plan 37,
        HARDEN-47).

        Parameters
        ----------
        services : Services
            Process seams.
        limit : int
            Largest number of bytes accepted.
        what : str
            What is read, for the messages (`--stdin`, `--stdin-filelist`).

        Returns
        ----------
        bytes
            The content.

        Raises
        ----------
        UsageError
            Standard input is closed, or holds more than `limit` bytes.
    """
    if services.stdin is None:
        raise UsageError(f"{what} reads standard input, which is closed.", "Give the input on standard input, or leave the flag out.")
    stream: Any = getattr(services.stdin, "buffer", None)
    chunks: list[bytes] = []
    size: int = 0
    while size <= limit:
        chunk: Any = stream.read(STDIN_CHUNK_BYTES) if stream is not None else services.stdin.read(STDIN_CHUNK_BYTES)
        if not chunk:
            break
        data: bytes = chunk if isinstance(chunk, bytes) else chunk.encode("utf-8", "surrogateescape")
        chunks.append(data)
        size += len(data)
    if size > limit:
        raise UsageError(f"{what}: standard input holds more than {limit} bytes.", "Give a smaller input, or check the files by path.")
    return b"".join(chunks)


def _stdin_filelist(services: Services, *, nul: bool) -> list[Path]:
    """
        Paths read from standard input (`--stdin-filelist`): one per line, or NUL-separated with `--null`;
        blank entries are ignored, relative paths start from the working directory.

        Parameters
        ----------
        services : Services
            Process seams.
        nul : bool
            Whether entries are NUL-separated.

        Returns
        ----------
        list[Path]
            The paths, in input order, without duplicates.
    """
    text: str = _read_stdin_bytes(services, FILELIST_MAX_BYTES, "--stdin-filelist").decode("utf-8", "surrogateescape")
    if not nul and "\0" in text:
        raise UsageError("--stdin-filelist: the list holds NUL bytes.", "Add --null to read NUL-separated paths (git ls-files -z, find -print0).")
    entries: list[str] = text.split("\0") if nul else text.splitlines()
    if len(entries) > FILELIST_MAX_PATHS:
        raise UsageError(f"--stdin-filelist: more than {FILELIST_MAX_PATHS} paths.", "Check the project by folder instead.")
    paths: list[Path] = []
    for entry in entries:
        cleaned: str = entry if nul else entry.strip()
        if cleaned:
            path: Path = services.cwd / Path(cleaned)
            if path not in paths:
                paths.append(path)
    return paths


def read_options(arguments: ParsedArguments, services: Services) -> CheckOptions:
    """
        Translate the engine flags of `check` into check options. The result cache is off with `--no-cache`, and
        under `--ci` unless `--cache` names a directory (plan 09, section 6). `--parallel` sets the worker count (None
        for auto); a `--stdin` buffer always runs in one process (plan 26, section 5.1). `--timeout` sets the time
        budget of the run (IDEAS 1.2).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams (working directory).

        Returns
        ----------
        CheckOptions
            The options.
    """
    flags: CommandArguments = arguments.command
    only: list[str] = list(flags["only"].value)
    overrides: dict[str, dict[str, str]] = {}
    for rule, name, value in flags["override"].value:
        overrides.setdefault(rule, {})[name] = value
    config: Any = flags["config"].value
    strict: bool = flags["strict"].is_called
    targets: list[Path] = [services.cwd / Path(operand) for operand in arguments.operands]
    if flags["stdin_filelist"].is_called:
        targets.extend(_stdin_filelist(services, nul=flags["null"].is_called))
        if not targets:
            raise UsageError("--stdin-filelist read no path.", "Pipe the files to check, e.g. git diff --name-only | jccs check --stdin-filelist")
    restrict_to: tuple[Path, ...] | None = None
    index: dict[Path, bytes] = {}
    changed: str = "changed_lines" if flags["changed_lines"].is_called else "changed_only"
    if flags[changed].is_called:
        from sources.integrations.git.repository import changed_files, staged_contents

        restrict_to = tuple(changed_files(services.cwd / Path(flags["root"].value), str(flags[changed].value), services.env or None))
        if str(flags[changed].value) == STAGED_REF:
            index = staged_contents(services.cwd / Path(flags["root"].value), services.env or None)
    buffer: tuple[Path, bytes] | None = None
    if flags["stdin"].is_called:
        if arguments.operands:
            raise UsageError("--stdin analyses one buffer; it cannot be combined with paths.", "Name the buffer with --stdin-filename only.")
        if flags["fix"].is_called and not flags["diff"].is_called:
            raise UsageError("--fix cannot rewrite a buffer read from stdin.", "Use --fix --diff to get the changes as a diff.")
        buffer = (services.cwd / Path(flags["stdin_filename"].value), _read_stdin_bytes(services, STDIN_MAX_BYTES, "--stdin"))
    use_cache: bool | None = None
    cache_directory: Path | None = None
    if flags["no_cache"].is_called:
        use_cache = False
    elif flags["cache"].is_called:
        use_cache = True
        cache_directory = services.cwd / Path(flags["cache"].value)
    elif flags["ci"].is_called:
        use_cache = False
    return CheckOptions(
        targets=tuple(targets),
        restrict_to=restrict_to,
        buffer=buffer,
        contents=MappingProxyType(index),
        only=tuple(only),
        argument_overrides=overrides,
        config_file=services.cwd / Path(config) if config is not None else None,
        include=tuple(str(pattern) for pattern in flags["include"].value),
        exclude=tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value),
        fail_on=SeverityLevel.INFO if strict else (SeverityLevel(flags["fail_on"].value) if flags["fail_on"].is_called else None),
        max_errors=flags["max_errors"].value if flags["max_errors"].is_called else None,
        strict_heuristics=True if strict else None,
        use_cache=use_cache,
        cache_directory=cache_directory,
        rulesets=tuple(flags["ruleset"].value),
        no_addons=bool(arguments.value("no_addons")),
        parallel=1 if buffer is not None else flags["parallel"].value,
        services=services,
        no_suppressions=flags["no_suppressions"].is_called,
        timeout=float(flags["timeout"].value) if flags["timeout"].is_called else None,
        max_memory=str(flags["max_memory"].value) if flags["max_memory"].is_called else None,
    )


def _trace(services: Services, settings: CheckSettings, log: RunLog, level: str, message: str, verbosity: int = 1) -> None:
    """
        Record a trace message in the log, and print it on stderr when verbose enough.

        Parameters
        ----------
        services : Services
            Process seams.
        settings : CheckSettings
            Console settings.
        log : RunLog
            The run log.
        level : str
            Log level.
        message : str
            The message.
        verbosity : int
            Verbosity from which the message is printed.

        Returns
        ----------
        None
            Nothing.
    """
    log.log(level, message, scope="check")
    if settings.verbosity >= verbosity:
        services.stderr.write(f"jccs: {level.lower()}: {message}\n")


def check_render_options(settings: CheckSettings) -> RenderOptions:
    """
        Options shared by the machine renderers of a run.

        Parameters
        ----------
        settings : CheckSettings
            Settings.

        Returns
        ----------
        RenderOptions
            The options.
    """
    return RenderOptions(not settings.ci, settings.summary_only, settings.max_annotations, settings.group_by, settings.top)


def _github_files(report: CheckReport, settings: CheckSettings, services: Services, log: RunLog) -> None:
    """
        Under `--ci`, print the machine-readable `[limits]` line on stderr (plan 05, section 4.6); in GitHub Actions,
        also append the job summary and the step outputs (plan 10, section 5).

        Parameters
        ----------
        report : CheckReport
            Report to describe.
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.engine.outcome import limits_record
    from sources.integrations.ci.github import write_github_files
    from sources.outputs.json.renderer import json_document

    if settings.ci and report.outcome.limits is not None:
        services.stderr.write(limits_record(report.outcome.limits) + "\n")
    if not settings.ci or not in_github_actions(services.env):
        return
    document = json_document(ReportView.build(report), include_timing=False, summary_only=False)
    codes: dict[str, str] = {rule.id: rule.code for rule in report.catalog.rules.values()}
    for problem in write_github_files(services.env, document, codes):
        services.stderr.write(f"jccs: warning: {problem}\n")
        log.log("WARNING", problem, scope="ci")


def check_report_view(report: CheckReport, settings: CheckSettings) -> ReportView:
    """
        View of a report, with the short explanations of its diagnostics under `--explain` or `[jccs] explain`
        (plan 15, section 9.1); they never change the counts, the order or the exit code.

        Parameters
        ----------
        report : CheckReport
            The report (diagnostics below --min-severity already hidden).
        settings : CheckSettings
            Settings of the run.

        Returns
        ----------
        ReportView
            The view.
    """
    if not (settings.explain or report.config.explain):
        return ReportView.build(report, show_suppressed=settings.show_suppressed)
    rule_ids: set[str] = {item.rule_id for item in report.result.diagnostics} | {bound.rule.id for bound in report.plan.rules}
    return ReportView.build(report, short_explanations(report.catalog, rule_ids), settings.show_suppressed)


def write_check_report(report: CheckReport, settings: CheckSettings, services: Services, write: Callable[[str], None]) -> None:
    """
        Write the report in the requested format: the machine formats piece by piece (plan 38, MEM-04), the text
        report as one string (`render_check_report`).

        Parameters
        ----------
        report : CheckReport
            The report.
        settings : CheckSettings
            Output settings.
        services : Services
            Process seams (terminal detection).
        write : Callable[[str], None]
            Called with each piece of the report.

        Returns
        ----------
        None
            Nothing.
    """
    if settings.output_format is not OutputFormat.TEXT:
        stream_report(check_report_view(report, settings), ReportFormat(settings.output_format.value), check_render_options(settings), write)
        return
    write(render_check_report(report, settings, services))


def render_check_report(report: CheckReport, settings: CheckSettings, services: Services) -> str:
    """
        Render the report in the requested format.

        Parameters
        ----------
        report : CheckReport
            The report.
        settings : CheckSettings
            Output settings.
        services : Services
            Process seams (terminal detection).

        Returns
        ----------
        str
            The rendered report.
    """
    view: ReportView = check_report_view(report, settings)
    if settings.output_format is not OutputFormat.TEXT:
        return render_report(view, ReportFormat(settings.output_format.value), check_render_options(settings))
    to_terminal: bool = settings.output is None
    colored: bool = to_terminal and services.color_enabled(services.stdout, disabled=settings.no_color or settings.ci)
    grouped: bool = to_terminal and not settings.ci and services.is_tty(services.stdout)
    group_by: GroupBy = settings.group_by or GroupBy(report.config.group_by)
    return render_text(view, TextOptions(settings.level, grouped, settings.summary_only, Style(colored), group_by, settings.top))


def describe_cache(report: CheckReport) -> str:
    """
        Trace line about the result cache of a run (plan 09, section 6).

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        str
            "cache: 298/301 file(s) from cache (<dir>)", "cache: off", or "cache: unusable (<reason>)".
    """
    cache = report.cache
    if cache.directory is None:
        return "cache: off"
    if not cache.enabled:
        return f"cache: unusable ({cache.problem or 'unknown reason'}), every file analysed"
    total: int = cache.hits + cache.analysed
    notes: list[str] = [str(cache.directory)]
    if not cache.writable:
        notes.append("read only")
    if cache.problem:
        notes.append(cache.problem)
    return f"cache: {cache.hits}/{total} file(s) from cache ({'; '.join(notes)})"


def _trace_report(report: CheckReport, settings: CheckSettings, services: Services, log: RunLog) -> None:
    """
        Trace what the run did (config, rules, files, timing, warnings).

        Parameters
        ----------
        report : CheckReport
            The report.
        settings : CheckSettings
            Console settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        None
            Nothing.
    """
    warnings: list[str] = list(report.plan.warnings)
    if report.languages is not None and report.languages.skipped:
        for language in report.languages.skipped:
            unchecked: int = report.unchecked_files.get(language, 0)
            files: str = f" ({unchecked} file{'s' if unchecked != 1 else ''})" if unchecked else ""
            warnings.append(f"addons are disabled ({report.languages.reason}): {language} files are not checked{files}")
    if report.languages is not None and report.languages.skipped_addons and not report.languages.skipped:
        names: str = ", ".join(report.languages.skipped_addons)
        warnings.append(f"addons are disabled ({report.languages.reason}): the files of the addon(s) {names} are not checked")
    for rule_id in sorted(report.catalog.left_out):
        warnings.append(f"custom rule {rule_id} needs an addon that is not loaded; left out")
    if not report.result.files_analyzed and report.exit_code is not ExitCode.TIMEOUT:
        warnings.append(f"no file to analyse under '{report.root}' (check the include/exclude settings and .gitignore)")
    for warning in warnings:
        services.stderr.write(f"jccs: warning: {warning}\n")
        log.log("WARNING", warning, scope="engine")
    _trace(services, settings, log, "INFO", f"project root: {report.root}")
    _trace(services, settings, log, "INFO", f"config: {report.config.source or 'defaults'}")
    _trace(services, settings, log, "INFO", f"active rules: {len(report.plan.rules)}, files in context: {len(report.project.files)}, files analysed: {len(report.result.files_analyzed)}")
    _trace(services, settings, log, "INFO", describe_cache(report))
    _trace(services, settings, log, "INFO", f"workers: {report.workers}")
    _trace(services, settings, log, "INFO", f"outcome: {report.outcome.reason}")
    for phase, duration in report.timing.items():
        _trace(services, settings, log, "DEBUG", f"phase {phase}: {duration:.1f} ms", verbosity=2)
    counts: Counter[str] = Counter(item.rule_id for item in report.result.diagnostics)
    for bound in report.plan.rules:
        _trace(services, settings, log, "DEBUG", f"rule {bound.rule.code} ({bound.rule.id}): {counts[bound.rule.id]} diagnostic(s)", verbosity=2)


def html_history(report: CheckReport, settings: CheckSettings, services: Services) -> tuple[Any, ...]:
    """
        Recorded full runs of the project for the History section of the HTML report (plan 36, POLISH-07): the last
        `HTML_HISTORY_RUNS`, oldest first. None with `--no-history` or `[history]` off, under `--ci` unless
        `JCCS_GLOBAL_DIR` names the history (a CI cache), or when the store cannot be read.

        Parameters
        ----------
        report : CheckReport
            The report.
        settings : CheckSettings
            Settings of the run.
        services : Services
            Process seams (the environment).

        Returns
        ----------
        tuple[StoredRun, ...]
            The runs.
    """
    from sources.insights.store import HistoryStore, global_directory, project_id

    if settings.no_history or not report.config.history or (settings.ci and not services.env.get(GLOBAL_DIRECTORY_VARIABLE)):
        return ()
    directory: Path | None = global_directory(services.env)
    if directory is None:
        return ()
    try:
        store: HistoryStore | None = HistoryStore.open_reader(directory, immutable=True)
        if store is None:
            return ()
        try:
            runs: list[Any] = store.runs(project_id(report.root), limit=HTML_HISTORY_RUNS)
        finally:
            store.close()
    except JccsError:
        return ()
    return tuple(reversed(runs))


def write_report_files(report: CheckReport, settings: CheckSettings, services: Services, log: RunLog) -> None:
    """
        Write the `--report` artifacts, whatever the console level (plan 08, section 9). A failed write prints
        the outcome on stderr first, so the result is never silently lost, then exits 4.

        Parameters
        ----------
        report : CheckReport
            The report.
        settings : CheckSettings
            Output settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            An artifact cannot be written.
    """
    if not settings.reports:
        return
    view: ReportView = check_report_view(report, settings)
    if any(target.format is ReportFormat.HTML for target in settings.reports):
        view = replace(view, history=html_history(report, settings, services))
    options: RenderOptions = check_render_options(settings)
    for target in settings.reports:
        if target.path == STDOUT_PATH:
            stream_report(view, target.format, options, services.stdout.write)
            continue
        try:
            write_atomically_stream(services.cwd / target.path, lambda write, target=target: stream_report(view, target.format, options, write))
        except ProjectEnvironmentError as error:
            services.stderr.write(f"jccs: {report.outcome.reason}\n")
            log.log("ERROR", str(error.args[0]), scope="check")
            log.close(result="FAILURE")
            raise
        _trace(services, settings, log, "INFO", f"{target.format.value} report written to {target.path}")


def run_scope(options: CheckOptions) -> RunScope:
    """
        Scope of a run: partial when it is limited by paths, `--changed-only`, `--stdin-filelist`, `--only` or
        `--include` (plan 13, section 4.2), full otherwise.

        Parameters
        ----------
        options : CheckOptions
            Options of the run.

        Returns
        ----------
        RunScope
            The scope.
    """
    partial: bool = bool(options.targets) or options.restrict_to is not None or bool(options.only) or bool(options.include)
    return RunScope.PARTIAL if partial else RunScope.FULL


def report_score(report: CheckReport) -> Score:
    """
        Score of a check report (plan 13, section 7): its counted diagnostics over the lines of its analysed files.

        Parameters
        ----------
        report : CheckReport
            The report, before the display filters.

        Returns
        ----------
        Score
            The score.
    """
    texts: dict[str, str] = {path: report.project.files[path].text for path in report.result.files_analyzed if path in report.project.files}
    return score_files(report.result.diagnostics, texts, fail_on=report.fail_on, strict_heuristics=report.strict_heuristics)


def write_run_status(root: Path, options: CheckOptions, settings: CheckSettings, report: CheckReport | None) -> None:
    """
        Write `.JCCS/status` for the shell prompt (plan 14, section 5.1), except under `--ci`, for a `--stdin`
        buffer and for `--diff` (the files on disk were not checked as they are). A project without a JCCS
        directory gets no status; a write error is ignored.

        Parameters
        ----------
        root : Path
            Project root.
        options : CheckOptions
            Options of the run.
        settings : CheckSettings
            Settings of the run.
        report : CheckReport | None
            The report before the display filters, or None when the run ended with an error.

        Returns
        ----------
        None
            Nothing.
    """
    if settings.ci or settings.diff or options.buffer is not None:
        return
    epoch: int = int(time.time())
    if report is None:
        status: RunStatus = RunStatus(RunState.ERROR, None, None, None, epoch, run_scope(options))
    else:
        review: int = sum(1 for diagnostic in report.result.diagnostics if diagnostic.review)
        status = RunStatus(state_of(report.exit_code), report.outcome.counted, review, report_score(report).value, epoch, run_scope(options))
    write_status(root / PROJECT_DIRECTORY_NAME, status)


def _last_run(root: Path, services: Services) -> tuple[int, int] | None:
    """
        Files and duration of the last recorded full run of a project, for the run estimate.

        Parameters
        ----------
        root : Path
            Project root.
        services : Services
            Process seams (global directory).

        Returns
        ----------
        tuple[int, int] | None
            (files, duration in milliseconds), None without history or when it cannot be read (a problem with the
            history is reported once, by the recording after the run).
    """
    try:
        directory: Path | None = global_directory(services.env)
        if directory is None:
            return None
        store: HistoryStore | None = HistoryStore.open_reader(directory)
        if store is None:
            return None
        try:
            runs: list[Any] = store.runs(project_id(root.resolve()), limit=1)
        finally:
            store.close()
    except JccsError:
        return None
    return (runs[0].record.files, runs[0].record.duration_ms) if runs else None


def _warn_long_run(forecast: RunForecast, settings: CheckSettings, services: Services, log: RunLog,
                   notice: Callable[[str], None] | None) -> None:
    """
        Before the analysis: warn when the run is estimated to last at least `LONG_RUN_SECONDS` (stderr unless
        --silent or quieter, the run log, and `notice` for `jccs ui`); a `--fix` run adds the cost of its fix passes
        (`estimate_fix`, plan 37 HARDEN-45).

        Parameters
        ----------
        forecast : RunForecast
            What the run is about to analyse.
        settings : CheckSettings
            Settings of the run.
        services : Services
            Process seams.
        log : RunLog
            The run log.
        notice : Callable[[str], None] | None
            Also called with the warning.

        Returns
        ----------
        None
            Nothing.
    """
    last_run: tuple[int, int] | None = _last_run(forecast.root, services)
    text: str | None = long_run_warning(forecast, estimate_fix(forecast, last_run) if settings.fix else estimate_run(forecast, last_run))
    if text is None:
        return
    log.log("WARNING", text, scope="engine")
    if settings.level < LEVEL_SILENT:
        services.stderr.write(f"jccs: warning: {text}\n")
    if notice is not None:
        notice(text)


def _progress_line(options: CheckOptions, settings: CheckSettings, services: Services) -> ProgressLine | None:
    """
        Progress line of a run on stderr: only when stderr is a terminal, below `--silent`, without `--ci` and
        without `--stdin` (a single buffer); a coloured bar as wide as the terminal when colours are allowed.

        Parameters
        ----------
        options : CheckOptions
            Options of the run.
        settings : CheckSettings
            Settings of the run.
        services : Services
            Process seams.

        Returns
        ----------
        ProgressLine | None
            The line, or None when the progress is not shown.
    """
    if options.buffer is not None or settings.ci or settings.level >= LEVEL_SILENT or not services.is_tty(services.stderr):
        return None
    return ProgressLine(services.stderr, color=services.color_enabled(services.stderr, disabled=settings.no_color))


def _warn(text: str, settings: CheckSettings, services: Services, log: RunLog) -> None:
    """
        Print a warning on stderr (unless --super-silent or --extreme-silent) and write it to the run log.

        Parameters
        ----------
        text : str
            The warning.
        settings : CheckSettings
            Settings of the run.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        None
            Nothing.
    """
    log.log("WARNING", text, scope="history")
    if settings.level < LEVEL_SUPER_SILENT:
        services.stderr.write(f"jccs: warning: {text}\n")


def _error_text(error: JccsError) -> str:
    """
        First line of the message of an error, without its hint.

        Parameters
        ----------
        error : JccsError
            The error.

        Returns
        ----------
        str
            The text.
    """
    return str(error.args[0]).splitlines()[0] if error.args else type(error).__name__


def _record_history(report: CheckReport, hidden: int, options: CheckOptions, settings: CheckSettings, services: Services, log: RunLog, started: float,
                    line: ProgressLine | None = None) -> None:
    """
        Record a run in the history of the global directory (plan 13, section 4), and the snapshot of a full run that
        `jccs stats` reads (section 4.4), when the run allows it: not with --no-history, --ci, --no-suppressions (plan 25,
        section 7.4) or --stdin, only for outcome 0 or 84, only when both the project and the global config allow it,
        never when the project enables addons that are disabled (`--no-addons`, JCCS_DISABLE_ADDONS: the run is not
        comparable, plan 18, section 6.1; ADD-16). Without a global directory (no HOME, no JCCS_GLOBAL_DIR) history is
        off, with one warning that says why (plan 37, HARDEN-36). Problems are warnings: the exit code never changes.

        Parameters
        ----------
        report : CheckReport
            The report, before the display filters.
        hidden : int
            Diagnostics hidden by --min-severity.
        options : CheckOptions
            Options of the run.
        settings : CheckSettings
            Settings of the run.
        services : Services
            Process seams (environment, stderr).
        log : RunLog
            The run log.
        started : float
            Unix time of the start of the run.
        line : ProgressLine | None
            Progress line: it shows `PROGRESS_HISTORY` while the run is recorded (the caller erases it).

        Returns
        ----------
        None
            Nothing.
    """
    if settings.no_history or settings.ci or options.no_suppressions or options.buffer is not None or report.exit_code not in (ExitCode.OK, ExitCode.FINDINGS):
        return
    if report.addons.disabled and report.addons.skipped:
        return
    try:
        directory: Path | None = global_directory(services.env)
    except HistoryStoreError as error:
        _warn(f"history not recorded: {_error_text(error)}" + (f" {error.hint}" if error.hint else ""), settings, services, log)
        return
    if directory is None:
        _warn(f"history not recorded: {NO_GLOBAL_DIRECTORY}", settings, services, log)
        return
    try:
        global_config: GlobalConfig = load_global_config(directory / GLOBAL_CONFIG_FILE_NAME)
    except JccsError:
        global_config = GlobalConfig()
    enabled, limit = history_settings(report.config, global_config)
    if not enabled:
        return
    _show_step(line, PROGRESS_HISTORY, 1, PROGRESS_RUN_UNIT)
    duration_ms: int = int((time.time() - started) * 1000)
    selection: str = selection_signature(report, options.only, report.config.include + options.include, report.config.exclude + options.exclude)
    run = build_run(report, report_score(report), scope=run_scope(options), hidden=hidden, started=started, duration_ms=duration_ms, selection=selection)
    project: str = project_id(report.root)
    try:
        store: HistoryStore | None = HistoryStore.open_writer(directory)
        assert store is not None
        try:
            run_id: int = store.record(project, report.root.resolve(), run, limit)
        finally:
            store.close()
    except HistoryStoreError as error:
        _warn(f"history not recorded: {_error_text(error)}" + (f" {error.hint}" if error.hint else ""), settings, services, log)
        return
    if run.scope != RunScope.FULL.value:
        return
    try:
        write_snapshot(directory, project, build_snapshot(report, project, run_id, run, selection))
    except HistoryStoreError as error:
        _warn(f"history snapshot not written: {_error_text(error)}", settings, services, log)


def read_reference(root: Path, settings: CheckSettings, services: Services) -> Snapshot | None:
    """
        Reference of `--since-last` (plan 13, section 5.2): the snapshot of the last recorded full run of the project,
        read before the analysis (this run records a new one afterwards). Without one, or when the store cannot be
        read, a notice says every finding is new.

        Parameters
        ----------
        root : Path
            Project root.
        settings : CheckSettings
            Settings (console level).
        services : Services
            Process seams.

        Returns
        ----------
        Snapshot | None
            The snapshot, or None.
    """
    snapshot: Snapshot | None = None
    try:
        directory: Path | None = global_directory(services.env)
        if directory is not None:
            snapshot = read_snapshot(directory, project_id(root.resolve()))
    except HistoryStoreError:
        snapshot = None
    if snapshot is None and settings.level < LEVEL_SUPER_SILENT:
        services.stderr.write("jccs: note: no previous run: every finding is new\n")
    return snapshot


def since_last_report(report: CheckReport, analysed: CheckReport, options: CheckOptions, reference: Snapshot | None,
                      settings: CheckSettings, services: Services) -> CheckReport:
    """
        Apply `--since-last` after `--min-severity` (plan 08, section 4.3): only the new diagnostics are shown, with the
        New and Fixed counts; a reference made with another rule selection is noted on stderr.

        Parameters
        ----------
        report : CheckReport
            Report after --min-severity.
        analysed : CheckReport
            Report before the display filters.
        options : CheckOptions
            Options of the run.
        reference : Snapshot | None
            Reference snapshot.
        settings : CheckSettings
            Settings (console level).
        services : Services
            Process seams.

        Returns
        ----------
        CheckReport
            The report to render.
    """
    from sources.insights.since_last import compare_since_last

    selection: str = selection_signature(analysed, options.only, analysed.config.include + options.include, analysed.config.exclude + options.exclude)
    result: CheckReport = compare_since_last(report, analysed, reference, run_scope(options) is not RunScope.FULL, selection)
    since = result.since_last
    if since is not None and since.reference is not None and since.reference.get("selection_changed") and settings.level < LEVEL_SUPER_SILENT:
        services.stderr.write("jccs: note: the previous run used a different rule selection; new and fixed may include rule changes\n")
    return result


def baseline_report(report: CheckReport, options: CheckOptions, settings: CheckSettings, services: Services) -> CheckReport:
    """
        Hide the known findings of the baseline file (plan 32, TEAM-01): `--baseline` (relative to the working
        directory), else `[jccs] baseline` (relative to the project root) unless `--no-baseline`; nothing while
        `--baseline-write` writes a new file.

        Parameters
        ----------
        report : CheckReport
            Report of the analysis (after `--fix`).
        options : CheckOptions
            Options of the run.
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.

        Returns
        ----------
        CheckReport
            The report without the known findings, or the same report without a baseline.

        Raises
        ----------
        ConfigError
            The baseline file is missing or invalid (exit code 3).
    """
    from sources.insights.baseline import apply_baseline, read_baseline

    if settings.baseline_write is not None:
        return report
    if settings.baseline is not None:
        shown: str = settings.baseline
        path: Path = services.cwd / Path(settings.baseline)
    elif report.config.baseline and not settings.no_baseline:
        shown = report.config.baseline
        path = report.root / Path(report.config.baseline)
    else:
        return report
    return apply_baseline(report, read_baseline(path, shown), shown, run_scope(options) is not RunScope.FULL)


def changed_lines_report(report: CheckReport, settings: CheckSettings, services: Services) -> CheckReport:
    """
        `--changed-lines`: keep only the findings whose span overlaps a line added or changed since the ref (plan 32,
        TEAM-02).

        Parameters
        ----------
        report : CheckReport
            Report of the analysis (after the baseline).
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.

        Returns
        ----------
        CheckReport
            The report of the changed lines, or the same report without the flag.

        Raises
        ----------
        ProjectEnvironmentError
            No git, not a work tree, or unknown ref (exit code 4).
    """
    if settings.changed_lines is None:
        return report
    from sources.insights.changed_lines import apply_changed_lines
    from sources.integrations.git.repository import changed_lines

    return apply_changed_lines(report, changed_lines(report.root, settings.changed_lines, services.env or None), settings.changed_lines)


def write_baseline_file(report: CheckReport, settings: CheckSettings, services: Services, log: RunLog, requested: SeverityLevel = SeverityLevel.MINOR) -> ExitCode:
    """
        `--baseline-write`: write every finding of the run to the baseline file and exit 0; a run that crashed or that
        its time budget cut writes nothing and keeps its exit code (its findings are incomplete).

        Parameters
        ----------
        report : CheckReport
            Report of the analysis (after `--fix`), before the display filters.
        settings : CheckSettings
            Settings (`baseline_write` set).
        services : Services
            Process seams.
        log : RunLog
            The run log.
        requested : SeverityLevel
            Value of `--min-severity`: the message counts the findings written below it (plan 37, HARDEN-18).

        Returns
        ----------
        ExitCode
            OK when written, else the exit code of the run.
    """
    from sources.insights.baseline import hideable, write_baseline

    if report.exit_code in (ExitCode.INTERNAL, ExitCode.TIMEOUT):
        services.stderr.write(f"jccs: baseline not written: {report.outcome.reason}\n")
        return report.exit_code
    count: int = write_baseline(services.cwd / Path(settings.baseline_write or ""), report)
    minimum: SeverityLevel = effective_min_severity(requested, report.fail_on)
    below: int = sum(1 for item in report.result.diagnostics if hideable(report, item) and SEVERITY_RANK[item.severity] < SEVERITY_RANK[minimum])
    kept: int = sum(1 for item in report.result.diagnostics if not hideable(report, item) and not item.rule_id.startswith(INTERNAL_CODE_PREFIX))
    detail: str = f" ({below} below --min-severity {minimum.value})" if below else ""
    if kept:
        detail += f"; {kept} fatal, review or unsuppressible item(s) not written"
    _trace(services, settings, log, "INFO", f"baseline written to {settings.baseline_write} ({count} finding(s){detail})")
    if settings.level < LEVEL_EXTREME_SILENT:
        services.stderr.write(f"jccs: baseline written to {settings.baseline_write}: {count} finding(s){detail}\n")
    return ExitCode.OK


def _warn_broken_global_config(settings: CheckSettings, services: Services, log: RunLog) -> None:
    """
        Warn once per run, whatever `--no-history` or `--ci`, when the global config cannot be read: it is then
        ignored as a whole, its `[addons] disable` included.

        Parameters
        ----------
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        directory: Path | None = global_directory(services.env)
    except HistoryStoreError:
        return
    if directory is None:
        return
    try:
        load_global_config(directory / GLOBAL_CONFIG_FILE_NAME)
    except JccsError as error:
        _warn(f"global config ignored: {_error_text(error)}", settings, services, log)


def run_check(arguments: ParsedArguments, services: Services,
              observe: Callable[[CheckReport, CheckReport], None] | None = None,
              notice: Callable[[str], None] | None = None, progress: Callable[[CheckProgress], None] | None = None) -> ExitCode:
    """
        `jccs check`: load the project, run the active rules, write the report and compute the exit code
        (plan 01, section 7.2; plan 02, section 4).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.
        observe : Callable[[CheckReport, CheckReport], None] | None
            Called with the analysed report and the shown one (after `--min-severity` and `--since-last`) before
            the output is written; `jccs ui` uses it to get the structured reports of the same run (ui/02 UIC-06).
        notice : Callable[[str], None] | None
            Called with the long-run warning before the analysis (`_warn_long_run`); `jccs ui` shows it as a toast.
        progress : Callable[[CheckProgress], None] | None
            Called with the progress of the analysis (`jccs ui` shows it in its header); without it, a terminal stderr
            shows the progress on one line (`_progress_line`).

        Returns
        ----------
        ExitCode
            OK, FINDINGS (unless --exit-zero), INTERNAL when a check crashed, or TIMEOUT when --timeout cut the run.

        Raises
        ----------
        JccsError
            Usage, configuration or environment errors.
    """
    started: float = time.time()
    settings: CheckSettings = read_settings(arguments, services)
    start: Path = services.cwd / Path(arguments.command["root"].value)
    require_root_directory(start)
    options: CheckOptions = read_options(arguments, services)
    if settings.interactive and not (services.is_tty(services.stdin) and services.is_tty(services.stdout)):
        raise UsageError("--interactive needs a terminal.", "Run it in a terminal, or use --fix without -i.")
    reference: Snapshot | None = read_reference(find_project_root(start), settings, services) if settings.since_last else None
    log_directory: Path | None = find_project_root(start) / PROJECT_DIRECTORY_NAME / LOG_DIRECTORY_NAME if settings.log_enabled else None
    log: RunLog = RunLog(log_directory, json_format=settings.json_log)
    if settings.rollback is not None:
        return _run_rollback(find_project_root(start), settings, services, log)
    _trace(services, settings, log, "INFO", "check started")
    _warn_broken_global_config(settings, services, log)
    options = replace(options, on_forecast=lambda forecast: _warn_long_run(forecast, settings, services, log, notice))
    line: ProgressLine | None = _progress_line(options, settings, services) if progress is None else None
    if line is not None:
        services = replace(services, stdout=ClearingStream(services.stdout, line), stderr=ClearingStream(services.stderr, line))
        options = replace(options, services=services)
    if progress is not None or line is not None:
        options = replace(options, on_progress=progress if progress is not None else line.update)
    try:
        report: CheckReport = check_project(start, options)
    except JccsError as error:
        log.log("ERROR", str(error.args[0]) if error.args else type(error).__name__, scope="check")
        log.close(result="FAILURE")
        if error.exit_code is not ExitCode.USAGE:
            write_run_status(find_project_root(start), options, settings, None)
        raise
    finally:
        if line is not None:
            line.clear()
    _trace_report(report, settings, services, log)
    write_failed: bool = False
    if settings.fix:
        try:
            run: FixRun = _run_fix(report, settings, services, log, line)
        except JccsError as error:
            log.log("ERROR", str(error.args[0]) if error.args else type(error).__name__, scope="fix")
            log.close(result="FAILURE")
            raise
        if run.diff is not None:
            shown: CheckReport = changed_lines_report(baseline_report(run.report, options, settings, services), settings, services)
            return _finish_diff(replace(run, report=shown), settings, services, log)
        if run.interrupted:
            services.stderr.write(f"jccs: interrupted: {len(run.written)} file(s) fixed before Ctrl-C were kept\n")
            log.close(result="INTERRUPTED")
            return ExitCode.INTERRUPTED
        report = run.report
        write_failed = bool(run.failed)
    recorded: CheckReport = report
    report = changed_lines_report(baseline_report(report, options, settings, services), settings, services)
    formats: set[ReportFormat] = {target.format for target in settings.reports}
    if report.changed_lines is not None and not settings.fix and formats & {ReportFormat.SARIF, ReportFormat.REVIEW}:
        from sources.integrations.review.suggest import fix_suggestions, review_suggestions

        shown: CheckReport = hide_below(report, SeverityLevel(arguments.command["min_severity"].value))
        suggestions: tuple[Any, ...] = fix_suggestions(shown, changes=report.changed_lines)
        report = replace(report, suggestions=suggestions, review=review_suggestions(report, suggestions) if ReportFormat.REVIEW in formats else None)
    write_run_status(report.root, options, settings, report)
    analysed: CheckReport = report
    report = hide_below(report, SeverityLevel(arguments.command["min_severity"].value))
    if settings.since_last:
        report = since_last_report(report, analysed, options, reference, settings, services)
    if observe is not None:
        observe(analysed, report)
    _show_step(line, PROGRESS_REPORT, 1, PROGRESS_REPORT_UNIT)
    if line is not None:
        line.clear()
    if settings.output is not None:
        write_atomically_stream(services.cwd / settings.output, lambda write: write_check_report(report, settings, services, write))
        _trace(services, settings, log, "INFO", f"report written to {settings.output}")
        if settings.level < LEVEL_EXTREME_SILENT:
            services.stderr.write(f"jccs: {report.outcome.reason}\n")
    else:
        write_check_report(report, settings, services, lambda text: services.stdout.write(text) if text else None)
    if settings.reports:
        _show_step(line, PROGRESS_REPORT, len(settings.reports), PROGRESS_REPORT_UNIT)
    write_report_files(report, settings, services, log)
    _github_files(report, settings, services, log)
    if line is not None:
        line.clear()
    _record_history(recorded, report.hidden, options, settings, services, log, started, line)
    if line is not None:
        line.clear()
    exit_code: ExitCode = report.exit_code
    if settings.baseline_write is not None:
        exit_code = write_baseline_file(recorded, settings, services, log, SeverityLevel(arguments.command["min_severity"].value))
    if settings.exit_zero and exit_code is ExitCode.FINDINGS:
        exit_code = ExitCode.OK
    if write_failed and exit_code is not ExitCode.INTERNAL:
        exit_code = ExitCode.ENVIRONMENT
    return _close(exit_code, settings, services, log)


def _show_step(line: ProgressLine | None, step: str, total: int, unit: str) -> None:
    """
        Show a step of the end of a run on the progress line (the report, the history), before it starts; the caller
        erases the line when the step is done, before printing anything.

        Parameters
        ----------
        line : ProgressLine | None
            The progress line, or None when it is not shown.
        step : str
            `PROGRESS_REPORT` or `PROGRESS_HISTORY`.
        total : int
            Items of the step.
        unit : str
            What is counted.

        Returns
        ----------
        None
            Nothing.
    """
    if line is not None:
        line.update(CheckProgress(step, 0, total, unit))


def _close(exit_code: ExitCode, settings: CheckSettings, services: Services, log: RunLog) -> ExitCode:
    """
        Close the run log (and print it with --show-log).

        Parameters
        ----------
        exit_code : ExitCode
            Exit code of the run.
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        ExitCode
            The same exit code.
    """
    log.close(result="SUCCESS" if exit_code is ExitCode.OK else "FAILURE")
    if settings.show_log and log.enabled:
        services.stderr.write(log.read())
    return exit_code


def _run_fix(report: CheckReport, settings: CheckSettings, services: Services, log: RunLog, line: ProgressLine | None = None) -> FixRun:
    """
        Run the fixes and trace what they did (plan 07).

        Parameters
        ----------
        report : CheckReport
            Report of the analysis.
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.
        line : ProgressLine | None
            Progress line of the run: it shows the fix passes, then is erased (not with --interactive).

        Returns
        ----------
        FixRun
            What was done.
    """
    if settings.ci and not settings.diff:
        services.stderr.write("jccs: notice: --fix rewrites files in a CI run; the exit code reflects the remaining findings\n")
    ask = make_asker(services, Style(services.color_enabled(services.stderr, disabled=settings.no_color))) if settings.interactive else None
    shown: ProgressLine | None = line if ask is None else None
    allowed: dict[str, frozenset[int] | None] | None = None
    if settings.changed_lines is not None:
        changes: Any = changed_lines_report(report, settings, services).changed_lines
        allowed = {path: None for path in changes.new_files}
        allowed.update({path: lines for path, lines in changes.changed.items() if path not in changes.new_files})
    try:
        run: FixRun = run_fixes(report, diff_only=settings.diff, backup=settings.backup, project_directory=report.root / PROJECT_DIRECTORY_NAME, ask=ask,
                               unsafe=settings.unsafe_fixes, progress=shown.update if shown is not None else None, changed_lines=allowed)
    finally:
        if shown is not None:
            shown.clear()
    changed: list[str] = [file.path for file in run.outcome.files if file.changed]
    _trace(services, settings, log, "INFO", f"fix: {len(changed)} file(s) changed in {run.outcome.passes} pass(es){'' if run.outcome.converged else ' (pass limit reached)'}")
    if not settings.diff:
        for path in dirty_files(report.root, list(run.written)):
            _trace(services, settings, log, "WARNING", f"{path} had uncommitted changes before the fix")
    if run.journal_id is not None:
        _trace(services, settings, log, "INFO", f"fix journal: {run.journal_id} (undo with: jccs check --rollback {run.journal_id})")
    for file in run.outcome.files:
        for rejected in file.rejected:
            _trace(services, settings, log, "WARNING", f"{file.path}: fix {rejected.fix.kind} rejected: {rejected.reason}")
    counts: Counter[str] = Counter(path for file in run.outcome.files for fix in file.applied for path in fix.paths)
    for path in run.written:
        count: int = counts[path]
        _trace(services, settings, log, "INFO", f"fixed {path} ({count} fix(es))")
    for path, reason in run.failed:
        services.stderr.write(f"jccs: error: cannot rewrite {path}: {reason}\n")
        log.log("ERROR", f"cannot rewrite {path}: {reason}", scope="fix")
    return run


def _finish_diff(run: FixRun, settings: CheckSettings, services: Services, log: RunLog) -> ExitCode:
    """
        `--fix --diff`: print the diff (stdout or --output), write the --report artifacts of the original
        analysis, and exit as the original analysis does (plan 07, section 11).

        Parameters
        ----------
        run : FixRun
            The fix run (with its diff).
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        ExitCode
            Exit code of the analysis before fixing.
    """
    diff: str = run.diff or ""
    if settings.output is not None:
        write_atomically(services.cwd / settings.output, diff)
        _trace(services, settings, log, "INFO", f"diff written to {settings.output}")
    elif settings.level < LEVEL_EXTREME_SILENT:
        services.stdout.write(diff)
    write_report_files(run.report, settings, services, log)
    _github_files(run.report, settings, services, log)
    changed: int = sum(1 for file in run.outcome.files if file.changed)
    if settings.level < LEVEL_EXTREME_SILENT:
        services.stderr.write(f"jccs: {changed} file(s) would change; {run.report.outcome.reason}\n")
    exit_code: ExitCode = run.report.exit_code
    if settings.exit_zero and exit_code is ExitCode.FINDINGS:
        exit_code = ExitCode.OK
    return _close(exit_code, settings, services, log)


def _run_rollback(root: Path, settings: CheckSettings, services: Services, log: RunLog) -> ExitCode:
    """
        `--rollback <ID|latest>`: restore the files of a fix journal; files edited since the fix are reported
        and kept (plan 07, section 9).

        Parameters
        ----------
        root : Path
            Project root.
        settings : CheckSettings
            Settings.
        services : Services
            Process seams.
        log : RunLog
            The run log.

        Returns
        ----------
        ExitCode
            OK when every file is back, ENVIRONMENT when some file was kept.
    """
    try:
        result: RollbackResult = rollback(root, root / PROJECT_DIRECTORY_NAME, settings.rollback or LATEST_JOURNAL)
    except JccsError as error:
        log.log("ERROR", str(error.args[0]) if error.args else type(error).__name__, scope="rollback")
        log.close(result="FAILURE")
        raise
    lines: list[str] = [f"restored {path}" for path in result.restored]
    lines.extend(f"kept {path} ({reason})" for path, reason in result.skipped)
    for line in lines:
        log.log("INFO", line, scope="rollback")
    summary: str = f"jccs: rollback of {result.journal_id}: {len(result.restored)} restored, {len(result.unchanged)} already original, {len(result.skipped)} kept"
    if settings.level < LEVEL_EXTREME_SILENT:
        services.stdout.write("".join(f"{line}\n" for line in lines) + summary + "\n")
    return _close(ExitCode.ENVIRONMENT if result.skipped else ExitCode.OK, settings, services, log)
