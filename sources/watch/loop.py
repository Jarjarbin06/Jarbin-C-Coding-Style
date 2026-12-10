import io
import select
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, TextIO

from sources.constants import WATCH_DEBOUNCE_CAP, WATCH_QUIT_WORDS
from sources.watch.poller import Snapshot, changed_paths


class Polling(Protocol):
    """
        What the loop polls (sources.watch.poller.Poller, or a test double).
        (Protocol)
    """

    def snapshot(self) -> Snapshot:
        """
            Poll once.

            Returns
            ----------
            Snapshot
                Stamp of every polled path.
        """
        ...


class Running(Protocol):
    """
        What the loop runs after a change (sources.watch.session.WatchSession, or a test double).
        (Protocol)
    """

    def run(self, changed: tuple[str, ...] = ()) -> object:
        """
            One run.

            Parameters
            ----------
            changed : tuple[str, ...]
                Paths seen changed since the previous run.

            Returns
            ----------
            object
                The result.
        """
        ...


@dataclass(slots=True)
class Keyboard:
    """
        Waits between two polls while listening for `q` + Enter on a terminal (plan 14, section 2.8). When stdin is not
        a terminal it is never read (EOF does not stop watch, so it runs under nohup or `< /dev/null`).
        (dataclass)

        Attributes
        ----------
        stdin : TextIO
            Standard input.
        terminal : bool
            Whether stdin is a terminal.
        sleep : Callable[[float], None]
            Sleeps (time.sleep).
    """

    stdin: TextIO
    terminal: bool
    sleep: Callable[[float], None] = field(default=time.sleep)

    def wait(self, timeout: float) -> bool:
        """
            Wait up to `timeout` seconds.

            Parameters
            ----------
            timeout : float
                Seconds.

            Returns
            ----------
            bool
                True when the user asked to quit.
        """
        if not self.terminal:
            self.sleep(timeout)
            return False
        try:
            descriptor: int = self.stdin.fileno()
        except (OSError, ValueError, io.UnsupportedOperation):
            line: str = self.stdin.readline()
            if line.strip().lower() in WATCH_QUIT_WORDS:
                return True
            self.sleep(timeout)
            return False
        ready, _, _ = select.select([descriptor], [], [], timeout)
        if not ready:
            return False
        line = self.stdin.readline()
        return line.strip().lower() in WATCH_QUIT_WORDS


@dataclass(slots=True)
class WatchStepper:
    """
        The polling states of plan 14 (sections 2.1 and 2.4) as steps, shared by `jccs watch` and the live mode of
        `jccs ui` (ui/05 UIL-01, UIJ-07): IDLE compares each poll with the reference snapshot; a change starts
        DEBOUNCE, which polls again until a poll sees no change or `debounce + WATCH_DEBOUNCE_CAP` seconds have passed;
        then the reference becomes a new snapshot and the run is due. The caller waits `delay(interval)` between two
        steps.
        (dataclass)

        Attributes
        ----------
        poller : Polling
            What is polled.
        root : Path
            Project root (changed paths are relative to it).
        debounce : float
            Quiet seconds before a run.
        clock : Callable[[], float]
            Monotonic clock.
        reference : Snapshot | None
            Snapshot of the last run (None before `start`).
        current : Snapshot | None
            Latest snapshot of the debounce, None in IDLE.
        changed : set[str]
            Paths seen changed during the debounce.
        started : float | None
            Clock time of the debounce start, None in IDLE.
    """

    poller: Polling
    root: Path
    debounce: float
    clock: Callable[[], float] = time.monotonic
    reference: Snapshot | None = None
    current: Snapshot | None = None
    changed: set[str] = field(default_factory=set)
    started: float | None = None

    @property
    def debouncing(self) -> bool:
        """
            Whether a change was seen and the run waits for quiet.

            Returns
            ----------
            bool
                True in DEBOUNCE.
        """
        return self.started is not None

    def start(self) -> Snapshot:
        """
            Take the reference snapshot (STARTING) and drop any debounce.

            Returns
            ----------
            Snapshot
                The reference.
        """
        self.reference = self.poller.snapshot()
        self.current = None
        self.changed = set()
        self.started = None
        return self.reference

    def delay(self, interval: float) -> float:
        """
            Seconds to wait before the next step.

            Parameters
            ----------
            interval : float
                Seconds between two polls in IDLE.

            Returns
            ----------
            float
                `debounce` in DEBOUNCE, else `interval`.
        """
        return self.debounce if self.debouncing else interval

    def step(self) -> tuple[str, ...] | None:
        """
            Poll once and move between IDLE and DEBOUNCE.

            Returns
            ----------
            tuple[str, ...] | None
                The changed paths (sorted) when a run is due, else None.
        """
        if self.reference is None:
            self.start()
            return None
        if self.current is None or self.started is None:
            current: Snapshot = self.poller.snapshot()
            changed: list[str] = changed_paths(self.reference, current, self.root)
            if not changed:
                return None
            self.current = current
            self.changed = set(changed)
            self.started = self.clock()
            return None
        latest: Snapshot = self.poller.snapshot()
        more: list[str] = changed_paths(self.current, latest, self.root)
        self.changed.update(more)
        self.current = latest
        if more and self.clock() - self.started < self.debounce + WATCH_DEBOUNCE_CAP:
            return None
        due: tuple[str, ...] = tuple(sorted(self.changed))
        self.start()
        return due


def watch_loop(poller: Polling, session: Running, keyboard: Keyboard, root: Path, interval: float, debounce: float,
               clock: Callable[[], float] = time.monotonic) -> None:
    """
        States of `jccs watch` after the first run (plan 14, sections 2.1 and 2.4), driven by WatchStepper: IDLE polls
        every `interval` seconds; a change starts DEBOUNCE, which polls again every `debounce` seconds until a poll sees
        no change or `debounce + WATCH_DEBOUNCE_CAP` seconds have passed; then RUNNING takes the snapshot of the run
        and runs. Returns when the user asks to quit.

        Parameters
        ----------
        poller : Polling
            What is polled.
        session : Running
            What runs.
        keyboard : Keyboard
            Wait and quit detection.
        root : Path
            Project root (changed paths are shown relative to it).
        interval : float
            Seconds between two polls.
        debounce : float
            Quiet seconds before a run.
        clock : Callable[[], float]
            Monotonic clock.

        Returns
        ----------
        None
            Nothing.
    """
    stepper: WatchStepper = WatchStepper(poller, root, debounce, clock)
    stepper.start()
    while True:
        if keyboard.wait(stepper.delay(interval)):
            return
        due: tuple[str, ...] | None = stepper.step()
        if due is not None:
            session.run(due)
