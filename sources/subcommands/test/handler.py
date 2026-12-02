from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.enums import ExitCode, SelfTestFormat
from sources.errors.exceptions import ProjectEnvironmentError, UsageError
from sources.services import Services
from sources.subcommands.test.render import render_json, render_junit, render_list, render_text, summary_line
from sources.subcommands.test.runner import (
    JARTEST_SUITE,
    SELFTEST_SUITE,
    STATUS_PASSED,
    TestCase,
    TestResult,
    jartest_cases,
    matches,
    order_cases,
    plain_call,
    run_cases,
    timeout_supported,
)


# Value of `--output` meaning standard output.
STDOUT_PATH: str = "-"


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


def run_test(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs test` (plan 02 section 7, plan 11 section 8): run the self-test shipped with the program and, in a
        development checkout, the JarTest suite of tests/. Test IDs are `selftest/...` and `jartest/...`;
        `--filter` takes a glob, or a group prefix.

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
    flags: CommandArguments = arguments.command
    pattern: str | None = str(flags["filter"].value) if flags["filter"].is_called else None
    report_format: SelfTestFormat = SelfTestFormat(flags["format"].value)
    raw_output: Any = flags["output"].value
    output: Path | None = None if raw_output is None or str(raw_output) == STDOUT_PATH else Path(raw_output)
    seed: int | None = int(flags["seed"].value) if flags["seed"].is_called else None
    timeout: float | None = float(flags["timeout"].value) if flags["timeout"].is_called else None
    listing: bool = flags["list"].is_called
    if listing and report_format is SelfTestFormat.JUNIT:
        raise UsageError("--list cannot be written as JUnit.", "Use --format text or --format json with --list.")
    if timeout is not None and not timeout_supported():
        raise UsageError("--timeout is not supported on this platform.", "It needs POSIX interval timers (Linux, macOS).")
    cases, unavailable = _cases(services, pattern)
    if JARTEST_SUITE in unavailable:
        if _targets_only(pattern, JARTEST_SUITE):
            raise ProjectEnvironmentError(f"The JarTest suite is not available: {unavailable[JARTEST_SUITE]}.", "Run it from a development checkout with the dev dependencies (uv sync).")
        services.stderr.write(f"jccs: notice: JarTest suite skipped: {unavailable[JARTEST_SUITE]}\n")
    selected: list[TestCase] = [case for case in cases if pattern is None or matches(case, pattern)]
    if not selected:
        raise UsageError(f"No test matches '{pattern}'.", "List the tests with: jccs test --list")
    if listing:
        text: str = render_list(selected, report_format is SelfTestFormat.JSON, unavailable)
    else:
        results: list[TestResult] = run_cases(order_cases(selected, seed), timeout=timeout)
        if report_format is SelfTestFormat.JSON:
            text = render_json(results, seed)
        elif report_format is SelfTestFormat.JUNIT:
            text = render_junit(results)
        else:
            colored: bool = output is None and services.color_enabled(services.stdout, disabled=bool(arguments.value("no_color")))
            text = render_text(results, seed, _paint(services, colored))
    if output is not None:
        from sources.outputs.report import write_atomically

        write_atomically(services.cwd / output, text)
        if not listing:
            services.stderr.write(f"jccs: {summary_line(results, seed)}\n")
    else:
        services.stdout.write(text)
    if listing:
        return ExitCode.OK
    return ExitCode.OK if all(result.status == STATUS_PASSED for result in results) else ExitCode.FINDINGS
