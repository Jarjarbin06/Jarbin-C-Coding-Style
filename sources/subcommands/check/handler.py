from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import PROJECT_DIRECTORY_NAME, find_project_root
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.enums import ExitCode, OutputFormat, SeverityLevel
from sources.errors.exceptions import ConflictingFlagsError, FeatureUnavailableError, JccsError, ProjectEnvironmentError, UsageError
from sources.outputs.json.renderer import render_json
from sources.outputs.report import ReportView, write_atomically
from sources.outputs.terminal.renderer import (
    LEVEL_EXTREME_SILENT,
    LEVEL_NORMAL,
    LEVEL_SILENT,
    LEVEL_SUPER_SILENT,
    TextOptions,
    render_text,
)
from sources.outputs.terminal.style import Style
from sources.services import Services
from sources.utils.logging import RunLog


# `check` flags declared by the CLI specification but not implemented yet (decision of 2026-12-01).
UNAVAILABLE_FLAGS: tuple[str, ...] = (
    "report", "changed_only", "baseline", "parallel", "timeout", "cache", "no_cache", "stdin_filelist", "fix", "diff",
)

# Report formats implemented so far.
AVAILABLE_FORMATS: tuple[OutputFormat, ...] = (OutputFormat.TEXT, OutputFormat.JSON)

# Value of `--output` meaning standard output.
STDOUT_PATH: str = "-"

# Rule name meaning "every rule of the category" in `--only <category> <rule>`.
ANY_RULE: str = "*"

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
    """

    level: int
    verbosity: int
    output_format: OutputFormat
    output: Path | None
    ci: bool
    no_color: bool
    summary_only: bool
    exit_zero: bool
    log_enabled: bool
    json_log: bool
    show_log: bool


def _reject_unavailable(flags: CommandArguments, output_format: OutputFormat) -> None:
    """
        Refuse the flags and formats that are not implemented yet.

        Parameters
        ----------
        flags : CommandArguments
            Parsed `check` flags.
        output_format : OutputFormat
            Requested format.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        FeatureUnavailableError
            An unavailable flag or format was requested.
    """
    for name in UNAVAILABLE_FLAGS:
        if flags[name].is_called:
            raise FeatureUnavailableError(str(flags[name].token))
    if output_format not in AVAILABLE_FORMATS:
        raise FeatureUnavailableError(f"--format {output_format.value}", "Available formats: " + ", ".join(item.value for item in AVAILABLE_FORMATS) + ".")


def read_settings(arguments: ParsedArguments) -> CheckSettings:
    """
        Read and validate the output, console and logging flags of `check` (plan 02, section 4.1).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.

        Returns
        ----------
        CheckSettings
            The settings.

        Raises
        ----------
        UsageError
            Unavailable flag, or invalid combination (K3, K8).
    """
    flags: CommandArguments = arguments.command
    output_format: OutputFormat = OutputFormat(flags["format"].value)
    _reject_unavailable(flags, output_format)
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
    return CheckSettings(
        level=level,
        verbosity=verbosity,
        output_format=output_format,
        output=output,
        ci=flags["ci"].is_called,
        no_color=bool(arguments.value("no_color")),
        summary_only=flags["summary_only"].is_called,
        exit_zero=flags["exit_zero"].is_called,
        log_enabled=not flags["no_log"].is_called,
        json_log=flags["json_log"].is_called,
        show_log=flags["show_log"].is_called,
    )


def read_options(arguments: ParsedArguments, services: Services) -> CheckOptions:
    """
        Translate the engine flags of `check` into check options.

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
    only: list[str] = [category if rule == ANY_RULE else f"{category}/{rule}" for category, rule in flags["only"].value]
    overrides: dict[str, dict[str, str]] = {}
    for category, rule, name, value in flags["override"].value:
        overrides.setdefault(f"{category}/{rule}", {})[name] = value
    config: Any = flags["config"].value
    strict: bool = flags["strict"].is_called
    return CheckOptions(
        targets=tuple(services.cwd / Path(operand) for operand in arguments.operands),
        only=tuple(only),
        argument_overrides=overrides,
        config_file=services.cwd / Path(config) if config is not None else None,
        include=tuple(str(pattern) for pattern in flags["include"].value),
        exclude=tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value),
        fail_on=SeverityLevel.INFO if strict else (SeverityLevel(flags["fail_on"].value) if flags["fail_on"].is_called else None),
        max_errors=flags["max_errors"].value if flags["max_errors"].is_called else None,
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


def _render(report: CheckReport, settings: CheckSettings, services: Services) -> str:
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
    view: ReportView = ReportView.build(report)
    if settings.output_format is OutputFormat.JSON:
        return render_json(view, include_timing=not settings.ci, summary_only=settings.summary_only)
    to_terminal: bool = settings.output is None
    colored: bool = to_terminal and services.color_enabled(services.stdout, disabled=settings.no_color or settings.ci)
    grouped: bool = to_terminal and not settings.ci and services.is_tty(services.stdout)
    return render_text(view, TextOptions(settings.level, grouped, settings.summary_only, Style(colored)))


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
    if not report.result.files_analyzed:
        warnings.append(f"no file to analyse under '{report.root}' (check the include/exclude settings and .gitignore)")
    for warning in warnings:
        services.stderr.write(f"jccs: warning: {warning}\n")
        log.log("WARNING", warning, scope="engine")
    _trace(services, settings, log, "INFO", f"project root: {report.root}")
    _trace(services, settings, log, "INFO", f"config: {report.config.source or 'defaults'}")
    _trace(services, settings, log, "INFO", f"active rules: {len(report.plan.rules)}, files in context: {len(report.project.files)}, files analysed: {len(report.result.files_analyzed)}")
    _trace(services, settings, log, "INFO", f"outcome: {report.outcome.reason}")
    for phase, duration in report.timing.items():
        _trace(services, settings, log, "DEBUG", f"phase {phase}: {duration:.1f} ms", verbosity=2)
    for bound in report.plan.rules:
        count: int = sum(1 for item in report.result.diagnostics if item.rule_id == bound.rule.id)
        _trace(services, settings, log, "DEBUG", f"rule {bound.rule.code} ({bound.rule.id}): {count} diagnostic(s)", verbosity=2)


def run_check(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs check`: load the project, run the active rules, write the report and compute the exit code
        (plan 01, section 7.2; plan 02, section 4).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, FINDINGS (unless --exit-zero) or INTERNAL when a check crashed.

        Raises
        ----------
        JccsError
            Usage, configuration or environment errors.
    """
    settings: CheckSettings = read_settings(arguments)
    options: CheckOptions = read_options(arguments, services)
    start: Path = services.cwd / Path(arguments.command["root"].value)
    if not start.is_dir():
        raise ProjectEnvironmentError(f"Root directory '{start}' does not exist.")
    log_directory: Path | None = find_project_root(start) / PROJECT_DIRECTORY_NAME / "logs" if settings.log_enabled else None
    log: RunLog = RunLog(log_directory, json_format=settings.json_log)
    _trace(services, settings, log, "INFO", "check started")
    try:
        report: CheckReport = check_project(start, options)
    except JccsError as error:
        log.log("ERROR", str(error.args[0]) if error.args else type(error).__name__, scope="check")
        log.close(result="FAILURE")
        raise
    _trace_report(report, settings, services, log)
    rendered: str = _render(report, settings, services)
    if settings.output is not None:
        write_atomically(services.cwd / settings.output, rendered)
        _trace(services, settings, log, "INFO", f"report written to {settings.output}")
        if settings.level < LEVEL_EXTREME_SILENT:
            services.stderr.write(f"jccs: {report.outcome.reason}\n")
    elif rendered:
        services.stdout.write(rendered)
    exit_code: ExitCode = report.exit_code
    if settings.exit_zero and exit_code is ExitCode.FINDINGS:
        exit_code = ExitCode.OK
    log.close(result="SUCCESS" if exit_code is ExitCode.OK else "FAILURE")
    if settings.show_log and log.enabled:
        services.stderr.write(log.read())
    return exit_code
