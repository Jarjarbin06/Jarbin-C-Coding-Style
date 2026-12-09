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


def watch_loop(poller: Polling, session: Running, keyboard: Keyboard, root: Path, interval: float, debounce: float,
               clock: Callable[[], float] = time.monotonic) -> None:
    """
        States of `jccs watch` after the first run (plan 14, sections 2.1 and 2.4): IDLE polls every `interval`
        seconds; a change starts DEBOUNCE, which polls again every `debounce` seconds until a poll sees no change or
        `debounce + WATCH_DEBOUNCE_CAP` seconds have passed; then RUNNING takes the snapshot of the run and runs.
        Returns when the user asks to quit.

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
    reference: Snapshot = poller.snapshot()
    while True:
        if keyboard.wait(interval):
            return
        current: Snapshot = poller.snapshot()
        changed: set[str] = set(changed_paths(reference, current, root))
        if not changed:
            continue
        started: float = clock()
        while True:
            if keyboard.wait(debounce):
                return
            latest: Snapshot = poller.snapshot()
            more: list[str] = changed_paths(current, latest, root)
            changed.update(more)
            current = latest
            if not more or clock() - started >= debounce + WATCH_DEBOUNCE_CAP:
                break
        reference = poller.snapshot()
        session.run(tuple(sorted(changed)))
