import multiprocessing
import os
import re
import resource
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from sources.utils.sizes import MEMORY_UNITS, parse_memory_size
from sources.constants import FILE_PEAK_BYTES_PER_SOURCE_BYTE, MEMORY_BASE_BYTES, MEMORY_SAMPLE_SECONDS, MEMORY_STOP_RATIO, WORKER_BASE_BYTES
from sources.errors.environment import MemoryLimitError


# Line of `/proc/<pid>/smaps_rollup` that gives the proportional set size of a process, in KiB.
PSS_PATTERN: re.Pattern[bytes] = re.compile(rb"^Pss:\s+(\d+)\s+kB", re.MULTILINE)

# Re-exported for the configuration readers (`sources/configs/project.py`).
__all__: tuple[str, ...] = ("parse_memory_size",)

# The memory guard of the run in progress (`memory_guard`), asked by `checkpoint`; None when no budget is set.
_GUARD: "MemoryGuard | None" = None


def describe_size(size: int) -> str:
    """
        A memory size for a person, in MiB.

        Parameters
        ----------
        size : int
            Bytes.

        Returns
        ----------
        str
            `<n> MB`.
    """
    return f"{size // MEMORY_UNITS['M']} MB"


def read_pss(pid: int) -> int | None:
    """
        Proportional set size of a process (`Pss` of `/proc/<pid>/smaps_rollup`): its own pages plus its share of the
        pages it shares with other processes, so that the parent and its workers can be summed without counting the
        copy-on-write pages twice.

        Parameters
        ----------
        pid : int
            The process.

        Returns
        ----------
        int | None
            The size in bytes, or None when `/proc` cannot be read (another system, a process that ended).
    """
    try:
        data: bytes = Path(f"/proc/{pid}/smaps_rollup").read_bytes()
    except OSError:
        return None
    match: re.Match[bytes] | None = PSS_PATTERN.search(data)
    return int(match.group(1)) * MEMORY_UNITS["K"] if match is not None else None


def run_memory(reader: Callable[[int], int | None] = read_pss, children: Callable[[], Iterable[int]] | None = None) -> int:
    """
        Memory of the run now: the Pss of this process and of its live worker processes. Without `/proc`, the peak
        resident size of this process (`ru_maxrss`), the only measure left.

        Parameters
        ----------
        reader : Callable[[int], int | None]
            Measure of one process (`read_pss`; the tests give a fake).
        children : Callable[[], Iterable[int]] | None
            PIDs of the workers (None: the live processes of `multiprocessing`).

        Returns
        ----------
        int
            Bytes.
    """
    own: int | None = reader(os.getpid())
    if own is None:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * MEMORY_UNITS["K"]
    pids: Iterable[int] = children() if children is not None else (process.pid for process in multiprocessing.active_children() if process.pid is not None)
    return own + sum(reader(pid) or 0 for pid in pids)


def file_estimate(size: int) -> int:
    """
        Estimated peak memory of the analysis of one file of `size` bytes (`FILE_PEAK_BYTES_PER_SOURCE_BYTE`: its unit,
        plus its tokens and the temporary objects while it is built, measured on a C file of 1.6 MB).

        Parameters
        ----------
        size : int
            Bytes of source.

        Returns
        ----------
        int
            Bytes.
    """
    return size * FILE_PEAK_BYTES_PER_SOURCE_BYTE


def admit_workers(workers: int, budget: int, current: int, largest: int) -> int:
    """
        Worker count a budget admits (plan 38, MEM-08): each worker costs `WORKER_BASE_BYTES` plus the estimate of the
        largest file it may analyse, on top of what the run holds now; at least one.

        Parameters
        ----------
        workers : int
            Worker count asked (`-p`, `-p auto`).
        budget : int
            Budget in bytes.
        current : int
            Memory of the run now.
        largest : int
            Bytes of the largest file to analyse.

        Returns
        ----------
        int
            The worker count.
    """
    if workers <= 1:
        return workers
    each: int = WORKER_BASE_BYTES + file_estimate(largest)
    return max(1, min(workers, (budget - current) // each))


def refuse_large_files(sizes: Iterable[tuple[str, int]], budget: int) -> None:
    """
        Refuse a run whose largest file alone needs more than the budget leaves after the base of the process (plan 38,
        MEM-08).

        Parameters
        ----------
        sizes : Iterable[tuple[str, int]]
            (path, bytes) of the files to analyse.
        budget : int
            Budget in bytes.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        MemoryLimitError
            A file needs more than the budget allows.
    """
    for path, size in sizes:
        need: int = file_estimate(size)
        if need > budget - MEMORY_BASE_BYTES:
            raise MemoryLimitError(f"{path} needs about {describe_size(need)}, more than [jccs] max_memory = {describe_size(budget)}.",
                                   "Raise max_memory (or --max-memory), exclude the file, or lower [jccs] max_file_size.")


class MemoryGuard:
    """
        Watchdog of the memory of a run (plan 38, MEM-08): a thread samples `run_memory` every `MEMORY_SAMPLE_SECONDS`;
        past `MEMORY_STOP_RATIO` of the budget it marks the run as stopped, and the next `checkpoint` of the run raises
        `MemoryLimitError` (exit 4, no report written).

        Attributes
        ----------
        budget : int
            Budget in bytes.
        peak : int
            Highest measure seen.
        stopped : bool
            Whether the budget was reached.
    """

    def __init__(self, budget: int, measure: Callable[[], int] = run_memory, interval: float = MEMORY_SAMPLE_SECONDS) -> None:
        """
            Prepare the guard (not started).

            Parameters
            ----------
            budget : int
                Budget in bytes.
            measure : Callable[[], int]
                Memory of the run now (`run_memory`; the tests give a fake).
            interval : float
                Seconds between two samples.

            Returns
            ----------
            None
                Nothing.
        """
        self.budget: int = budget
        self.peak: int = 0
        self.stopped: bool = False
        self._measure: Callable[[], int] = measure
        self._interval: float = interval
        self._done: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None

    def sample(self) -> None:
        """
            Take one measure and mark the run as stopped past the limit.

            Returns
            ----------
            None
                Nothing.
        """
        current: int = self._measure()
        self.peak = max(self.peak, current)
        if current >= self.budget * MEMORY_STOP_RATIO:
            self.stopped = True

    def _loop(self) -> None:
        """
            Body of the watchdog thread.

            Returns
            ----------
            None
                Nothing.
        """
        while not self._done.wait(self._interval):
            self.sample()

    def start(self) -> None:
        """
            Start the watchdog thread (a daemon: it never keeps the process alive).

            Returns
            ----------
            None
                Nothing.
        """
        self.sample()
        self._thread = threading.Thread(target=self._loop, name="jccs-memory", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """
            Stop the watchdog thread.

            Returns
            ----------
            None
                Nothing.
        """
        self._done.set()
        if self._thread is not None:
            self._thread.join()

    def check(self) -> None:
        """
            Raise when the budget was reached.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            MemoryLimitError
                The run used `MEMORY_STOP_RATIO` of its budget.
        """
        if self.stopped:
            raise MemoryLimitError(f"The check stopped at {describe_size(self.peak)}, near its budget [jccs] max_memory = {describe_size(self.budget)}.",
                                   "Raise max_memory (or --max-memory), check fewer files at once, or use fewer workers (-p).")


@contextmanager
def memory_guard(budget: int | None, measure: Callable[[], int] = run_memory) -> Iterator[MemoryGuard | None]:
    """
        Watch the memory of the run inside the block when a budget is set; `checkpoint` then raises past it.

        Parameters
        ----------
        budget : int | None
            Budget in bytes, or None for no watchdog.
        measure : Callable[[], int]
            Memory of the run now.

        Returns
        ----------
        Iterator[MemoryGuard | None]
            The guard, or None without budget.
    """
    global _GUARD
    if budget is None:
        yield None
        return
    guard: MemoryGuard = MemoryGuard(budget, measure)
    previous: MemoryGuard | None = _GUARD
    _GUARD = guard
    guard.start()
    try:
        yield guard
    finally:
        guard.stop()
        _GUARD = previous


def checkpoint() -> None:
    """
        Point of a run where it may stop for memory: before each file to lex, parse, check or fix, and before each fix
        proof. Does nothing without a guard.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        MemoryLimitError
            The guard of the run saw it reach its budget.
    """
    if _GUARD is not None:
        _GUARD.check()


def current_guard() -> MemoryGuard | None:
    """
        The guard of the run in progress.

        Returns
        ----------
        MemoryGuard | None
            The guard, or None without budget.
    """
    return _GUARD
