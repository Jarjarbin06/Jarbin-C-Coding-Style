import contextlib
import fnmatch
import importlib
import io
import os
import random
import signal
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Any

from sources.constants import (
    GLOB_CHARACTERS,
    INSTALL_ROOT,
    JARTEST_SUITE,
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
)
from sources.errors.control import TestTimeout


# Prefix of the JarTest group names, removed from test IDs.
JARTEST_ROOT_NAME: str = "JTT_JCCS"

# Prefix of the JarTest test function names, removed from test IDs.
JARTEST_TEST_PREFIX: str = "JT_"


@dataclass(frozen=True, slots=True)
class TestCase:
    """
        One runnable test.
        (dataclass)

        Attributes
        ----------
        id : str
            `<suite>/<group>/.../<name>`.
        suite : str
            "selftest" or "jartest".
        execute : Callable[[], tuple[str, str]]
            Runs the test and returns (status, message).
    """

    id: str
    suite: str
    execute: Callable[[], tuple[str, str]]

    @property
    def group(self) -> str:
        """
            Group of the test (its ID without the last part).

            Returns
            ----------
            str
                e.g. "jartest/CLI/Parser".
        """
        return self.id.rpartition("/")[0] or self.suite

    @property
    def name(self) -> str:
        """
            Name of the test (last part of its ID).

            Returns
            ----------
            str
                The name.
        """
        return self.id.rpartition("/")[2]


@dataclass(frozen=True, slots=True)
class TestResult:
    """
        Outcome of one test.
        (dataclass)

        Attributes
        ----------
        case : TestCase
            The test.
        status : str
            passed, failed or error.
        message : str
            Why it did not pass ("" when it passed).
        duration : float
            Duration, in seconds.
        output : str
            What the test printed (stdout and stderr).
    """

    case: TestCase
    status: str
    message: str
    duration: float
    output: str


def plain_call(function: Callable[[], None]) -> Callable[[], tuple[str, str]]:
    """
        Wrap a self-test function: an AssertionError is a failure, any other exception an error.

        Parameters
        ----------
        function : Callable[[], None]
            The test.

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The wrapped test.
    """
    def execute() -> tuple[str, str]:
        try:
            function()
        except AssertionError as error:
            return STATUS_FAILED, str(error) or "assertion failed"
        except Exception as error:  # noqa: BLE001 - every unexpected exception is a test error
            return STATUS_ERROR, f"{type(error).__name__}: {error}"
        return STATUS_PASSED, ""

    return execute


def _assertion_message(assertion: Any) -> str:
    """
        Text of a failed JarTest assertion.

        Parameters
        ----------
        assertion : Any
            A jarbin_toolkit_jartest AssertionResult.

        Returns
        ----------
        str
            The message, with the compared values when there are some.
    """
    message: str = assertion.message or assertion.name
    values: tuple[Any, ...] = tuple(assertion.values or ())
    if len(values) == 2:
        message += f" | {values[0]!r} {assertion.meta.get('operator', '?')} {values[1]!r}"
    elif len(values) == 1:
        message += f" | {values[0]!r}"
    return message


def jartest_call(benchmark: Any) -> Callable[[], tuple[str, str]]:
    """
        Wrap a JarTest test: it runs in a fresh Benchmark (so repeated runs never mix results), with the test's
        own context setup and teardown. A test its group marked skipped, or whose context setup command fails (the
        JarTest way to require a tool: `Context.Decorators.command(setup="git --version")`), is skipped.

        Parameters
        ----------
        benchmark : Any
            The jarbin_toolkit_jartest Benchmark of the test.

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The wrapped test.
    """
    def execute() -> tuple[str, str]:
        from jarbin_toolkit_jartest.benchmark import Benchmark

        if benchmark.skipped:
            return STATUS_SKIPPED, "skipped by its group"
        fresh: Any = Benchmark(benchmark.test)
        fresh.context = benchmark.context
        if not fresh.context.setup():
            _restore_environment(fresh.context)
            return STATUS_SKIPPED, f"skipped: a setup command of its context failed ({setup_commands(fresh.context)})"
        try:
            fresh(1)
        finally:
            fresh.context.teardown()
        if fresh.error is not None:
            return STATUS_ERROR, f"{type(fresh.error).__name__}: {fresh.error}"
        failed: list[Any] = [item for item in (fresh.assertion or []) if not item.passed]
        if failed:
            return STATUS_FAILED, _assertion_message(failed[0])
        return STATUS_PASSED, ""

    return execute


def _restore_environment(context: Any) -> None:
    """
        Put back the environment a context setup saved, after a setup that failed (its teardown is not run, as in
        JarTest itself, but the variables it set must not leak into the next tests).

        Parameters
        ----------
        context : Any
            The jarbin_toolkit_jartest Context.

        Returns
        ----------
        None
            Nothing.
    """
    saved: Any = getattr(context, "_save", {}).get("env")
    if isinstance(saved, dict):
        os.environ.clear()
        os.environ.update(saved)


def setup_commands(context: Any) -> str:
    """
        Setup commands of a JarTest context, for the message of a skipped test.

        Parameters
        ----------
        context : Any
            The jarbin_toolkit_jartest Context.

        Returns
        ----------
        str
            The commands joined with `; `, or `no command`.
    """
    commands: list[str] = [setup for setup, _ in getattr(context, "_command", ()) if setup]
    return "; ".join(commands) or "no command"


def _segment(name: str, parent: str) -> str:
    """
        ID segment of a JarTest group: its name without the parent's name.

        Parameters
        ----------
        name : str
            Group name (e.g. "JTT_JCCS_CLI_Parser").
        parent : str
            Parent group name (e.g. "JTT_JCCS_CLI").

        Returns
        ----------
        str
            e.g. "Parser".
    """
    return name.removeprefix(parent + "_") or name


def _walk(group: Any, raw: str, path: str, cases: list[TestCase], visited: set[int]) -> None:
    """
        Collect the tests of a JarTest group and its sub-groups, in declaration order.

        Parameters
        ----------
        group : Any
            A JarTest instance.
        raw : str
            Its name.
        path : str
            Its ID prefix.
        cases : list[TestCase]
            Where the tests go.
        visited : set[int]
            Groups already walked.

        Returns
        ----------
        None
            Nothing.
    """
    if id(group) in visited:
        return
    visited.add(id(group))
    for name, benchmark in group.tests.items():
        cases.append(TestCase(f"{path}/{name.removeprefix(JARTEST_TEST_PREFIX)}", JARTEST_SUITE, jartest_call(benchmark)))
    for name, child in group.jartests.items():
        _walk(child, name, f"{path}/{_segment(name, raw)}", cases, visited)


def jartest_cases(root: Path = INSTALL_ROOT) -> tuple[list[TestCase], str | None]:
    """
        Tests of the development JarTest suite (tests/), when this installation has it.

        Parameters
        ----------
        root : Path
            JCCS installation root.

        Returns
        ----------
        tuple[list[TestCase], str | None]
            The tests, and why the suite is unavailable (None when it is available).
    """
    if not (root / "tests" / "__main__.py").is_file():
        return [], "tests/ is not part of this installation"
    try:
        importlib.import_module("jarbin_toolkit_jartest")
    except ImportError:
        return [], "jarbin-toolkit-jartest is not installed (development dependency)"
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            module: Any = importlib.import_module("tests.__main__")
    except Exception as error:  # noqa: BLE001 - any import failure makes the suite unavailable
        return [], f"cannot load tests/: {type(error).__name__}: {error}"
    cases: list[TestCase] = []
    _walk(module.JTT_JCCS, JARTEST_ROOT_NAME, JARTEST_SUITE, cases, set())
    return cases, None


def matches(case: TestCase, pattern: str) -> bool:
    """
        Whether a test matches a --filter pattern: a glob on the test ID, or, without glob characters, the ID
        itself or any group above it (`jartest/CLI` selects every CLI test).

        Parameters
        ----------
        case : TestCase
            The test.
        pattern : str
            The pattern.

        Returns
        ----------
        bool
            True when selected.
    """
    if GLOB_CHARACTERS & set(pattern):
        return fnmatch.fnmatchcase(case.id, pattern)
    prefix: str = pattern.rstrip("/")
    return case.id == prefix or case.id.startswith(prefix + "/")


def timeout_supported() -> bool:
    """
        Whether per-test timeouts can be enforced (POSIX interval timer, main thread).

        Returns
        ----------
        bool
            True when supported.
    """
    return hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()


@contextlib.contextmanager
def _time_budget(seconds: float | None) -> Iterator[None]:
    """
        Raise TestTimeout in the running test after `seconds`.

        Parameters
        ----------
        seconds : float | None
            Budget, or None for none.

        Returns
        ----------
        Iterator[None]
            Context manager.
    """
    if seconds is None:
        yield
        return

    def expire(signum: int, frame: FrameType | None) -> None:
        raise TestTimeout()

    previous: Any = signal.signal(signal.SIGALRM, expire)
    outer, _ = signal.setitimer(signal.ITIMER_REAL, seconds)
    start: float = time.monotonic()
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if outer > 0:
            signal.setitimer(signal.ITIMER_REAL, max(outer - (time.monotonic() - start), 0.001))


def run_case(case: TestCase, timeout: float | None = None) -> TestResult:
    """
        Run one test with its output captured and its time budget enforced.

        Parameters
        ----------
        case : TestCase
            The test.
        timeout : float | None
            Time budget in seconds, or None.

        Returns
        ----------
        TestResult
            The outcome.
    """
    captured: io.StringIO = io.StringIO()
    start: float = time.perf_counter()
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured), _time_budget(timeout):
            status, message = case.execute()
    except TestTimeout:
        status, message = STATUS_FAILED, f"exceeded the time budget of {timeout:g} s"
    except KeyboardInterrupt:
        raise
    except BaseException as error:  # noqa: BLE001 - SystemExit and friends from a test are test errors
        status, message = STATUS_ERROR, f"{type(error).__name__}: {error}"
    return TestResult(case, status, message, time.perf_counter() - start, captured.getvalue())


def order_cases(cases: list[TestCase], seed: int | None) -> list[TestCase]:
    """
        Order of execution: declaration order, or a reproducible shuffle with a seed.

        Parameters
        ----------
        cases : list[TestCase]
            Selected tests.
        seed : int | None
            Shuffle seed, or None.

        Returns
        ----------
        list[TestCase]
            The tests in execution order.
    """
    ordered: list[TestCase] = list(cases)
    if seed is not None:
        random.Random(seed).shuffle(ordered)
    return ordered


def run_cases(
        cases: list[TestCase],
        *,
        timeout: float | None = None,
        working_directory: Path = INSTALL_ROOT,
        on_result: Callable[[int, int, TestResult], None] | None = None,
    ) -> list[TestResult]:
    """
        Run tests one after the other, from the JCCS installation root (the JarTest suite relies on it); the
        previous working directory is restored afterwards. `on_result` is called after each test, so that progress
        can be shown while the suite runs.

        Parameters
        ----------
        cases : list[TestCase]
            Tests, in execution order.
        timeout : float | None
            Per-test time budget, or None.
        working_directory : Path
            Directory the tests run in.
        on_result : Callable[[int, int, TestResult], None] | None
            Called with (1-based position, number of tests, result) after each test, or None.

        Returns
        ----------
        list[TestResult]
            One result per test, in execution order.
    """
    previous: str = os.getcwd()
    os.chdir(working_directory)
    results: list[TestResult] = []
    try:
        for index, case in enumerate(cases, start=1):
            result: TestResult = run_case(case, timeout)
            results.append(result)
            if on_result is not None:
                on_result(index, len(cases), result)
        return results
    finally:
        os.chdir(previous)
