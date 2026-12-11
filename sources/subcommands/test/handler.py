from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from sources.cli.context import CommandArguments, ParsedArguments
from sources.constants import JARTEST_SUITE, SELFTEST_SUITE, STATUS_PASSED, STATUS_SKIPPED, STDOUT_PATH
from sources.enums import ExitCode, SelfTestFormat
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.services import Services
from sources.subcommands.test.render import render_json, render_junit, render_list, render_text, result_line, summary_line
from sources.subcommands.test.runner import (
    TestCase,
    TestResult,
    jartest_cases,
    matches,
    order_cases,
    plain_call,
    run_cases,
    timeout_supported,
)


def _targets_only(pattern: str | None, suite: str) -> bool:
    """
        Whether a --filter pattern can only select tests of one suite.

        Parameters
        ----------
        pattern : str | None
            The pattern.
        suite : str
            Suite name.

        Returns
        ----------
        bool
            True when the pattern starts with "<suite>/" or is the suite name.
    """
    return pattern is not None and (pattern == suite or pattern.startswith(suite + "/"))


def _cases(services: Services, pattern: str | None) -> tuple[list[TestCase], dict[str, str]]:
    """
        Every available test, and the suites that are not available (with the reason). The JarTest suite is not
        loaded when the filter can only select self-tests.

        Parameters
        ----------
        services : Services
            Process seams.
        pattern : str | None
            --filter pattern.

        Returns
        ----------
        tuple[list[TestCase], dict[str, str]]
            The tests (self-tests first) and the unavailable suites.
    """
    from sources.selftest.cases import selftest_cases

    cases: list[TestCase] = [TestCase(f"{SELFTEST_SUITE}/{name}", SELFTEST_SUITE, plain_call(test)) for name, test in selftest_cases(services)]
    unavailable: dict[str, str] = {}
    if not _targets_only(pattern, SELFTEST_SUITE):
        development, reason = jartest_cases()
        cases.extend(development)
        if reason is not None:
            unavailable[JARTEST_SUITE] = reason
    return cases, unavailable


def _paint(services: Services, enabled: bool) -> Any:
    """
        Colour function of the text report (the styling library is imported only when colours are on).

        Parameters
        ----------
        services : Services
            Process seams.
        enabled : bool
            Whether colours are wanted.

        Returns
        ----------
        Any
            Callable (style name, text) -> text.
    """
    if not enabled:
        return lambda kind, text: text
    from sources.outputs.terminal.style import Style

    style: Style = Style(True)
    return lambda kind, text: getattr(style, kind)(text)


@dataclass(frozen=True, slots=True)
class TestOptions:
    """
        Flags of a test run, shared by `jccs test` and `jccs addons --test` (plan 18, section 12.3).
        (dataclass)

        Attributes
        ----------
        pattern : str | None
            `--filter` pattern, or None.
        report_format : SelfTestFormat
            `--format`.
        output : Path | None
            `--output` file, or None for stdout.
        seed : int | None
            `--seed`, or None.
        timeout : float | None
            `--timeout` in seconds, or None.
        listing : bool
            `--list`: list the tests without running them.
    """

    pattern: str | None
    report_format: SelfTestFormat
    output: Path | None
    seed: int | None
    timeout: float | None
    listing: bool


def test_options(flags: CommandArguments, report_format: SelfTestFormat | None = None) -> TestOptions:
    """
        Options of a test run from the flags of a command (`filter`, `format`, `output`, `seed`, `timeout`, `list`).

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        report_format : SelfTestFormat | None
            Format replacing `--format` (`jccs addons --test --json`), or None.

        Returns
        ----------
        TestOptions
            The options.

        Raises
        ----------
        UsageError
            `--list` asked as JUnit, or `--timeout` on a platform without interval timers.
    """
    raw_output: Any = flags["output"].value
    options: TestOptions = TestOptions(
        pattern=str(flags["filter"].value) if flags["filter"].is_called else None,
        report_format=report_format if report_format is not None else SelfTestFormat(flags["format"].value),
        output=None if raw_output is None or str(raw_output) == STDOUT_PATH else Path(raw_output),
        seed=int(flags["seed"].value) if flags["seed"].is_called else None,
        timeout=float(flags["timeout"].value) if flags["timeout"].is_called else None,
        listing=flags["list"].is_called,
    )
    if options.listing and options.report_format is SelfTestFormat.JUNIT:
        raise UsageError("--list cannot be written as JUnit.", "Use --format text or --format json with --list.")
    if options.timeout is not None and not timeout_supported():
        raise UsageError("--timeout is not supported on this platform.", "It needs POSIX interval timers (Linux, macOS).")
    return options


def run_test_cases(cases: list[TestCase], options: TestOptions, services: Services, *, no_color: bool, unavailable: dict[str, str] | None = None,
                   list_command: str = "jccs test --list", allow_empty: bool = False) -> ExitCode:
    """
        Select, list or run tests and write the report: the runner and the output of `jccs test`, reused by
        `jccs addons --test`. A failing test never stops the others.

        Parameters
        ----------
        cases : list[TestCase]
            Every available test.
        options : TestOptions
            Flags of the run.
        services : Services
            Process seams.
        no_color : bool
            Whether `--no-color` was given.
        unavailable : dict[str, str] | None
            Suites that are not available, with the reason (shown by `--list`).
        list_command : str
            Command that lists the tests, for the hint of an empty selection.
        allow_empty : bool
            Whether a run without any test is accepted (an empty report, exit 0) when no filter is given.

        Returns
        ----------
        ExitCode
            OK when every test passed or was skipped (or for `--list`), FINDINGS (84) otherwise.

        Raises
        ----------
        UsageError
            Nothing matches the filter, or there is no test at all and `allow_empty` is False.
    """
    pattern: str | None = options.pattern
    selected: list[TestCase] = [case for case in cases if pattern is None or matches(case, pattern)]
    if not selected and (pattern is not None or not allow_empty):
        raise UsageError(f"No test matches '{pattern}'.", f"List the tests with: {list_command}")
    results: list[TestResult] = []
    if options.listing:
        text: str = render_list(selected, options.report_format is SelfTestFormat.JSON, unavailable or {})
    else:
        streamed: bool = options.report_format is SelfTestFormat.TEXT and options.output is None
        stream: TextIO | None = services.stdout if streamed else services.stderr if services.is_tty(services.stderr) else None
        progress_paint: Any = _paint(services, stream is not None and services.color_enabled(stream, disabled=no_color))

        def show(index: int, total: int, result: TestResult) -> None:
            assert stream is not None
            stream.write(result_line(result, index, total, progress_paint) + "\n")
            stream.flush()

        results = run_cases(order_cases(selected, options.seed), timeout=options.timeout, on_result=show if stream is not None else None)
        if options.report_format is SelfTestFormat.JSON:
            text = render_json(results, options.seed)
        elif options.report_format is SelfTestFormat.JUNIT:
            text = render_junit(results)
        else:
            colored: bool = options.output is None and services.color_enabled(services.stdout, disabled=no_color)
            text = render_text(results, options.seed, _paint(services, colored), with_lines=not streamed)
    if options.output is not None:
        from sources.outputs.report import write_atomically

        write_atomically(services.cwd / options.output, text)
        if not options.listing:
            services.stderr.write(f"jccs: {summary_line(results, options.seed)}\n")
    else:
        services.stdout.write(text)
    if options.listing:
        return ExitCode.OK
    return ExitCode.OK if all(result.status in (STATUS_PASSED, STATUS_SKIPPED) for result in results) else ExitCode.FINDINGS


def run_test(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs test` (plan 02 section 7, plan 11 section 8): run the self-test shipped with the program and, in a
        development checkout, the JarTest suite of tests/. Test IDs are `selftest/...` and `jartest/...`;
        `--filter` takes a glob, or a group prefix. It never loads an addon (`jccs addons --test` tests them).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK when every test passed, FINDINGS (84) otherwise.

        Raises
        ----------
        UsageError
            Invalid combination, unsupported --timeout, or nothing matches the filter.
        ProjectEnvironmentError
            The filter targets the JarTest suite and it is not available here.
    """
    options: TestOptions = test_options(arguments.command)
    cases, unavailable = _cases(services, options.pattern)
    if JARTEST_SUITE in unavailable:
        if _targets_only(options.pattern, JARTEST_SUITE):
            raise ProjectEnvironmentError(f"The JarTest suite is not available: {unavailable[JARTEST_SUITE]}.", "Run it from a development checkout with the dev dependencies (uv sync).")
        services.stderr.write(f"jccs: notice: JarTest suite skipped: {unavailable[JARTEST_SUITE]}\n")
    return run_test_cases(cases, options, services, no_color=bool(arguments.value("no_color")), unavailable=unavailable)
