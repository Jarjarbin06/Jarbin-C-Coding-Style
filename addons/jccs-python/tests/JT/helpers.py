import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Benchmark, JarTest

from jccs_api.analysis import SourceFile, build_source_file


# Exit code when every test passed (same value as JarTest.run).
EXIT_SUCCESS: int = 0

# Exit code when at least one assertion failed (same value as JarTest.run).
EXIT_FAILURE: int = 1

# Exit code when at least one test raised an unexpected error (same value as JarTest.run).
EXIT_CRITICAL: int = 84

# Folder of the Python files written for these tests (plan 23, section 10.2).
CORPUS_DIRECTORY: Path = Path(__file__).resolve().parent.parent / "corpus"


def suite_exit_code(jartest: JarTest) -> int:
    """
        Exit code of a test group and of all its sub-groups (JarTest.run only looks at the tests of the group it is
        called on, so failures inside fetched sub-groups would otherwise exit with 0).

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


def corpus() -> dict[str, bytes]:
    """
        Files of the corpus, by name.

        Returns
        ----------
        dict[str, bytes]
            Content by file name, sorted by name.
    """
    return {path.name: path.read_bytes() for path in sorted(CORPUS_DIRECTORY.iterdir()) if path.is_file()}


def source(text: str | bytes, path: str = "a.py") -> SourceFile:
    """
        A Python source file held in memory, as JCCS builds it.

        Parameters
        ----------
        text : str | bytes
            Content (text is encoded as UTF-8).
        path : str
            Relative path.

        Returns
        ----------
        SourceFile
            The file, of kind `python:stub` for `*.pyi`, else `python:source`.
    """
    raw: bytes = text.encode("utf-8", "surrogateescape") if isinstance(text, str) else text
    return build_source_file(path, raw, kind="python:stub" if path.endswith(".pyi") else "python:source", language="python")


def analyse(text: str | bytes, path: str = "a.py", hints: Any = None) -> Any:
    """
        Analyse a text with the Python frontend.

        Parameters
        ----------
        text : str | bytes
            Content.
        path : str
            Relative path.
        hints : Any
            Hints (None: none, the running interpreter is the target).

        Returns
        ----------
        Any
            The PythonUnit.
    """
    from jccs_python.frontend import PythonFrontend

    return PythonFrontend().analyse(source(text, path), hints or {})


# Runs of a timed test at most: a run over its budget is measured again, so that one slow run of a loaded machine
# does not fail it while a real slowdown, slow on every run, still does.
TIMED_RUNS: int = 3


def best_time(call: Callable[[], Any], budget: float, runs: int = TIMED_RUNS) -> tuple[float, Any]:
    """
        Shortest wall time of a call over up to `runs` runs, stopping at the first run under the budget.

        Parameters
        ----------
        call : Callable[[], Any]
            The work to time (each run must start cold: build every object inside the call).
        budget : float
            Budget in seconds.
        runs : int
            Runs at most.

        Returns
        ----------
        tuple[float, Any]
            The shortest time, in seconds, and the result of the last run.
    """
    best: float = float("inf")
    result: Any = None
    for _ in range(runs):
        start: float = time.perf_counter()
        result = call()
        best = min(best, time.perf_counter() - start)
        if best < budget:
            break
    return best, result
