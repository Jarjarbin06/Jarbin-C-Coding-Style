from dataclasses import dataclass
from pathlib import Path


# Seconds of analysis per byte of source whose results are not in the result cache. Measured on a JCCS benchmark
# project (400 C files of 1.6 kB each, 3.5 s without cache, Python 3.12): about 5.5 s per MB of source.
SECONDS_PER_BYTE: float = 5.5e-6

# Seconds of `--fix` per byte of the files to analyse, on top of the check (plan 37, HARDEN-45): a fix pass proves
# each batch by analysing the file again, so its cost follows the size of the files, not the check estimate. Measured
# on the field projects of 3.9.1 (see `SECONDS_PER_FIX_BYTE` in devs/docs/sources/engine.md).
SECONDS_PER_FIX_BYTE: float = 1.0e-4

# Seconds per file whose diagnostics come from the result cache (same benchmark, warm cache).
SECONDS_PER_CACHED_FILE: float = 0.001

# Estimated duration (seconds) from which `jccs check` warns that the run may take a while.
LONG_RUN_SECONDS: float = 10.0

# Source of an estimate based on the history of the project.
FROM_LAST_RUN: str = "the last run"

# Source of an estimate based on the size of the files.
FROM_FILE_SIZES: str = "the file sizes"

# Source of the estimate of a `--fix` run.
FROM_FIX_COST: str = "the file sizes and the cost of fixing"


@dataclass(frozen=True)
class RunForecast:
    """
        What a check is about to analyse, known before the analysis starts (`CheckOptions.on_forecast`).
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        files : int
            Files to analyse.
        new_bytes : int
            Size of the files to analyse that have no entry in the result cache.
        cached : int
            Files to analyse that have an entry in the result cache (likely reused).
        total_bytes : int
            Size of every file to analyse, cached or not (the cost of `--fix`, which re-analyses them all).
    """

    root: Path
    files: int
    new_bytes: int
    cached: int
    total_bytes: int = 0


@dataclass(frozen=True)
class RunEstimate:
    """
        Estimated duration of a check.
        (dataclass)

        Attributes
        ----------
        seconds : float
            Estimated seconds.
        source : str
            What it is based on (`FROM_LAST_RUN` or `FROM_FILE_SIZES`).
    """

    seconds: float
    source: str


def estimate_run(forecast: RunForecast, last_run: tuple[int, int] | None = None) -> RunEstimate:
    """
        Estimate the duration of a check: files in the result cache cost `SECONDS_PER_CACHED_FILE`; the others cost
        the larger of their size times `SECONDS_PER_BYTE` and the seconds per file of the last recorded run of the
        project (so that a slower machine raises the estimate, while a last run served by the cache never lowers
        it).

        Parameters
        ----------
        forecast : RunForecast
            What the check is about to analyse.
        last_run : tuple[int, int] | None
            (files, duration in milliseconds) of the last recorded run of the project, None when there is none.

        Returns
        ----------
        RunEstimate
            The estimate; its source names the term that won.
    """
    new_files: int = forecast.files - forecast.cached
    by_size: float = forecast.new_bytes * SECONDS_PER_BYTE
    by_history: float = 0.0
    if last_run is not None and last_run[0] > 0 and last_run[1] > 0:
        by_history = last_run[1] / 1000 / last_run[0] * new_files
    cached: float = forecast.cached * SECONDS_PER_CACHED_FILE
    if by_history > by_size:
        return RunEstimate(by_history + cached, FROM_LAST_RUN)
    return RunEstimate(by_size + cached, FROM_FILE_SIZES)


def estimate_fix(forecast: RunForecast, last_run: tuple[int, int] | None = None) -> RunEstimate:
    """
        Estimate the duration of `check --fix` (plan 37, HARDEN-45): the check (`estimate_run`), then the fix passes,
        whose cost is `SECONDS_PER_FIX_BYTE` per byte of the files to analyse.

        Parameters
        ----------
        forecast : RunForecast
            What the check is about to analyse.
        last_run : tuple[int, int] | None
            (files, duration in milliseconds) of the last recorded run of the project, None when there is none.

        Returns
        ----------
        RunEstimate
            The estimate, from `FROM_FIX_COST`.
    """
    check: RunEstimate = estimate_run(forecast, last_run)
    return RunEstimate(check.seconds + forecast.total_bytes * SECONDS_PER_FIX_BYTE, FROM_FIX_COST)


def describe_duration(seconds: float) -> str:
    """
        Rounded duration for a person: `40 s`, `3 min`, `1 h 20 min`.

        Parameters
        ----------
        seconds : float
            Seconds.

        Returns
        ----------
        str
            The text.
    """
    if seconds < 90:
        return f"{max(1, round(seconds))} s"
    minutes: int = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min" if minutes % 60 else f"{minutes // 60} h"


def long_run_warning(forecast: RunForecast, estimate: RunEstimate) -> str | None:
    """
        Warning of a check estimated to last at least `LONG_RUN_SECONDS`.

        Parameters
        ----------
        forecast : RunForecast
            What the check is about to analyse.
        estimate : RunEstimate
            Its estimated duration.

        Returns
        ----------
        str | None
            The warning, None for a shorter run.
    """
    if estimate.seconds < LONG_RUN_SECONDS:
        return None
    files: str = f"{forecast.files} file{'s' if forecast.files != 1 else ''}"
    what: str = "this check and its fixes" if estimate.source == FROM_FIX_COST else "this check"
    return f"{files} to analyse: {what} may take about {describe_duration(estimate.seconds)} (estimated from {estimate.source})"
