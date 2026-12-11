import shlex
import sys
from collections.abc import Callable
from typing import Any

from jarbin_toolkit_jartest import Assertion, Benchmark, Context, JarTest


# Exit code when every test passed (same value as JarTest.run).
EXIT_SUCCESS: int = 0

# Exit code when at least one assertion failed (same value as JarTest.run).
EXIT_FAILURE: int = 1

# Exit code when at least one test raised an unexpected error (same value as JarTest.run).
EXIT_CRITICAL: int = 84


def program_command(name: str) -> str:
    """
        Setup command that succeeds when a program is on the PATH (`sh -c 'command -v <name>'`: a JarTest setup
        command must exist itself, and `sh` always does).

        Parameters
        ----------
        name : str
            Program name (`git`, `zsh`).

        Returns
        ----------
        str
            The command line.
    """
    return f"sh -c {shlex.quote(f'command -v {shlex.quote(name)}')}"


def module_command(name: str) -> str:
    """
        Setup command that succeeds when a Python module can be imported by this interpreter.

        Parameters
        ----------
        name : str
            Module name (`textual`).

        Returns
        ----------
        str
            The command line.
    """
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(f'import {name}')}"


def require(jartest: JarTest, test: str, *commands: str) -> None:
    """
        Skip a test when one of some setup commands fails, through its JarTest context: a missing tool shows SKIP
        (in `python -m tests` and in `jccs test`) instead of a pass that checked nothing.

        Parameters
        ----------
        jartest : JarTest
            Test group, already fetched.
        test : str
            Test function name (`JT_...`).
        *commands : str
            Setup commands (`program_command`, `module_command`).

        Returns
        ----------
        None
            Nothing.
    """
    jartest.get_tests()[test].context = Context(command=[(command, None) for command in commands])


def suite_exit_code(jartest: JarTest) -> int:
    """
        Compute the exit code of a test group and of all its sub-groups. JarTest.run only looks at the tests
        of the group it is called on, so failures inside fetched sub-groups would otherwise exit with 0.

        Parameters
        ----------
        jartest : JarTest
            Test group, already run.

        Returns
        ----------
        int
            EXIT_CRITICAL if a test raised, else EXIT_FAILURE if an assertion failed, else EXIT_SUCCESS.
    """
    worst: int = EXIT_SUCCESS
    benchmark: Benchmark
    for benchmark in jartest.get_tests().values():
        if benchmark.skipped:
            continue
        if benchmark.error is not None:
            return EXIT_CRITICAL
        if any(not result.passed for result in benchmark.assertion or []):
            worst = EXIT_FAILURE
    for child in jartest.jartests.values():
        code: int = suite_exit_code(child)
        if code == EXIT_CRITICAL:
            return EXIT_CRITICAL
        worst = max(worst, code)
    return worst


def expect_error[E: BaseException](
        expected: type[E],
        function: Callable[..., Any],
        *args: Any,
        message: str | None = None,
        **kwargs: Any
    ) -> E | None:
    """
        Call a function and assert that it raises a given error type. Any other error propagates, so the
        test is reported as critical instead of failed.

        Parameters
        ----------
        expected : type[E]
            Error type that must be raised (subclasses are accepted).
        function : Callable[..., Any]
            Function to call.
        *args : Any
            Positional arguments given to the function.
        message : str | None
            Assertion message shown when the error is not raised.
        **kwargs : Any
            Keyword arguments given to the function.

        Returns
        ----------
        E | None
            The raised error, or None when nothing was raised.
    """
    try:
        function(*args, **kwargs)
    except expected as error:
        Assertion(True, message)
        return error
    Assertion(False, message or f"{expected.__name__} was not raised")
    return None
