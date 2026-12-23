import tempfile
from dataclasses import replace
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.engine.api import CheckOptions, check_project
from sources.engine.forecast import (
    FROM_FILE_SIZES,
    FROM_FIX_COST,
    FROM_LAST_RUN,
    LONG_RUN_SECONDS,
    SECONDS_PER_BYTE,
    SECONDS_PER_CACHED_FILE,
    SECONDS_PER_FIX_BYTE,
    RunEstimate,
    RunForecast,
    describe_duration,
    estimate_fix,
    estimate_run,
    long_run_warning,
)
from tests.JT.helpers import suite_exit_code


# Sample C file of the forecast project.
SOURCE: str = "int main(void)\n{\n    return 0;\n}\n"


def _project(directory: str, count: int) -> Path:
    """
        Create a project with some C files under `src/` and one under `tests/`, plus files no checked language
        analyses (Markdown, Python without its addon).

        Parameters
        ----------
        directory : str
            Temporary directory.
        count : int
            Files under `src/`.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    (root / "src").mkdir()
    (root / "tests").mkdir()
    for index in range(count):
        (root / "src" / f"file_{index}.c").write_text(SOURCE, encoding="utf-8")
    (root / "tests" / "unit.c").write_text(SOURCE, encoding="utf-8")
    (root / "README.md").write_text("# Notes\n" * 500, encoding="utf-8")
    (root / "tests" / "run.py").write_text("print('no python addon')\n" * 200, encoding="utf-8")
    return root


def JT_forecast_estimate_from_sizes() -> None:
    """
        Without history, uncached files cost their size times `SECONDS_PER_BYTE` and cached files
        `SECONDS_PER_CACHED_FILE` each.

        Returns
        ----------
        None
            Nothing.
    """
    forecast: RunForecast = RunForecast(Path("/p"), 100, 2_000_000, 40)
    estimate: RunEstimate = estimate_run(forecast)
    Assertion.eq(estimate.source, FROM_FILE_SIZES, "source")
    Assertion(abs(estimate.seconds - (2_000_000 * SECONDS_PER_BYTE + 40 * SECONDS_PER_CACHED_FILE)) < 1e-9, f"seconds {estimate.seconds}")
    Assertion.eq(estimate_run(RunForecast(Path("/p"), 0, 0, 0)).seconds, 0.0, "empty run")


def JT_forecast_estimate_from_last_run() -> None:
    """
        The last recorded run raises the estimate of the uncached files when it was slower per file than the size
        model, never lowers it, and an empty or zero-length last run is ignored.

        Returns
        ----------
        None
            Nothing.
    """
    forecast: RunForecast = RunForecast(Path("/p"), 1000, 100_000, 200)
    slow: RunEstimate = estimate_run(forecast, (500, 25_000))
    Assertion.eq(slow.source, FROM_LAST_RUN, "slower last run")
    Assertion(abs(slow.seconds - (800 * 0.05 + 200 * SECONDS_PER_CACHED_FILE)) < 1e-9, f"seconds {slow.seconds}")
    Assertion.eq(estimate_run(forecast, (1000, 1)).source, FROM_FILE_SIZES, "a fast (cached) last run never lowers the estimate")
    Assertion.eq(estimate_run(forecast, (0, 5000)).source, FROM_FILE_SIZES, "last run without files")
    Assertion.eq(estimate_run(forecast, (10, 0)).source, FROM_FILE_SIZES, "last run without duration")


def JT_forecast_fix_estimate() -> None:
    """
        Plan 37 HARDEN-45: the estimate of `--fix` adds `SECONDS_PER_FIX_BYTE` per byte of every file to analyse
        (cached or not) to the check estimate, and its warning names the fixes.

        Returns
        ----------
        None
            Nothing.
    """
    forecast: RunForecast = RunForecast(Path("/p"), 10, 100_000, 5, 300_000)
    estimate: RunEstimate = estimate_fix(forecast)
    Assertion.eq(estimate.source, FROM_FIX_COST, "source")
    Assertion(abs(estimate.seconds - (estimate_run(forecast).seconds + 300_000 * SECONDS_PER_FIX_BYTE)) < 1e-9, f"seconds {estimate.seconds}")
    Assertion.eq(estimate_fix(RunForecast(Path("/p"), 0, 0, 0)).seconds, 0.0, "empty run")
    Assertion.eq(long_run_warning(forecast, RunEstimate(30, FROM_FIX_COST)),
                 "10 files to analyse: this check and its fixes may take about 30 s (estimated from the file sizes and the cost of fixing)", "text")


def JT_forecast_warning_threshold_and_text() -> None:
    """
        The warning starts at `LONG_RUN_SECONDS`, names the file count, a rounded duration and the source.

        Returns
        ----------
        None
            Nothing.
    """
    forecast: RunForecast = RunForecast(Path("/p"), 1250, 0, 0)
    Assertion.eq(long_run_warning(forecast, RunEstimate(LONG_RUN_SECONDS - 0.1, FROM_FILE_SIZES)), None, "short run")
    Assertion.eq(long_run_warning(forecast, RunEstimate(41.4, FROM_LAST_RUN)),
                 "1250 files to analyse: this check may take about 41 s (estimated from the last run)", "text")
    Assertion.eq(long_run_warning(RunForecast(Path("/p"), 1, 0, 0), RunEstimate(12, FROM_FILE_SIZES)),
                 "1 file to analyse: this check may take about 12 s (estimated from the file sizes)", "one file")
    Assertion.eq([describe_duration(value) for value in (0.2, 89, 90, 600, 3600, 4800)],
                 ["1 s", "89 s", "2 min", "10 min", "1 h", "1 h 20 min"], "durations")


def JT_forecast_check_project_callback() -> None:
    """
        `check_project` calls `on_forecast` once before the analysis with the files a checked language analyses
        (targets and `include` applied; Markdown and the files of unchecked languages left out), their size, and, with
        a warm result cache, the files it holds; never under `--stdin`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, 3)
        seen: list[RunForecast] = []
        options: CheckOptions = CheckOptions(on_forecast=seen.append, use_cache=True)
        check_project(root, options)
        check_project(root, replace(options, targets=(root / "src",)))
        check_project(root, replace(options, use_cache=False, include=("tests/*.c",)))
        check_project(root, replace(options, buffer=(root / "src" / "file_0.c", SOURCE.encode("utf-8"))))
        size: int = len(SOURCE.encode("utf-8"))
        Assertion.eq(len(seen), 3, "calls (none under --stdin)")
        Assertion.eq((seen[0].root, seen[0].files, seen[0].cached, seen[0].new_bytes), (root, 4, 0, 4 * size), "cold run")
        Assertion.eq((seen[1].files, seen[1].cached, seen[1].new_bytes), (3, 3, 0), "warm cache on the src target")
        Assertion.eq((seen[2].files, seen[2].cached, seen[2].new_bytes), (1, 0, size), "include without cache")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/forecast.py and CheckOptions.on_forecast.
JTT_JCCS_ENGINE_Forecast: JarTest = JarTest()
JTT_JCCS_ENGINE_Forecast.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Forecast.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Forecast))
