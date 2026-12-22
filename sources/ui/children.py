import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sources.constants import INSTALL_ROOT, NO_UPDATE_CHECK_VARIABLE
from sources.enums import ExitCode
from sources.ui.jobs import JobContext, JobResult
from sources.utils.build_info import compiled_binary


# Seconds between the signals of a cancel: SIGINT, then SIGTERM, then SIGKILL (ui/09 UIS-04).
CANCEL_GRACE: float = 3.0


def child_command(argv: Sequence[str], home: Path = INSTALL_ROOT, executable: str = sys.executable, compiled: bool | None = None) -> list[str]:
    """
        Command line of a child jccs interpreter (ui/02 UIJ-02): the command `bin/jccs` builds, never a shell. In a
        compiled binary (`compiled_binary`), the binary itself with the jccs arguments: it takes no Python options.

        Parameters
        ----------
        argv : Sequence[str]
            jccs arguments, without the program name.
        home : Path
            Installation root put on the module path.
        executable : str
            Python interpreter, or the compiled binary.
        compiled : bool | None
            Whether JCCS runs as a compiled binary (None: `compiled_binary()`).

        Returns
        ----------
        list[str]
            The command.
    """
    if compiled_binary() if compiled is None else compiled:
        return [executable, *argv]
    code: str = f"import sys; sys.path.insert(0, {str(home)!r}); from sources.application import run; run()"
    return [executable, "-I", "-c", code, *argv]


class ChildProcess:
    """
        A running child interpreter: its output lines, its signals and its exit code.
    """

    def lines(self) -> Iterator[tuple[str, str]]:
        """
            Output lines as they come.

            Returns
            ----------
            Iterator[tuple[str, str]]
                (stream, line) pairs, line without its newline.
        """
        raise NotImplementedError

    def send_signal(self, number: int) -> None:
        """
            Send a signal to the child and its process group.

            Parameters
            ----------
            number : int
                The signal.

            Returns
            ----------
            None
                Nothing.
        """
        raise NotImplementedError

    def wait(self, timeout: float | None = None) -> int | None:
        """
            Wait for the end of the child.

            Parameters
            ----------
            timeout : float | None
                Seconds, None to wait for ever.

            Returns
            ----------
            int | None
                The exit code, or None when the time ran out.
        """
        raise NotImplementedError


class _PopenChild(ChildProcess):
    """
        ChildProcess over `subprocess.Popen`, its own session so that signals reach its children too.
    """

    def __init__(self, process: subprocess.Popen[str]) -> None:
        """
            Wrap a process.

            Parameters
            ----------
            process : subprocess.Popen[str]
                The process.

            Returns
            ----------
            None
                Nothing.
        """
        self._process: subprocess.Popen[str] = process

    def lines(self) -> Iterator[tuple[str, str]]:
        """
            Output lines of both streams, merged in arrival order.

            Returns
            ----------
            Iterator[tuple[str, str]]
                (stream, line) pairs.
        """
        import queue

        lines: queue.Queue[tuple[str, str] | None] = queue.Queue()

        def pump(name: str, stream: object) -> None:
            for line in iter(stream.readline, ""):  # type: ignore[attr-defined]
                lines.put((name, line.rstrip("\n")))
            lines.put(None)

        streams: list[tuple[str, object]] = [(name, stream) for name, stream in (("stdout", self._process.stdout), ("stderr", self._process.stderr)) if stream is not None]
        for name, stream in streams:
            threading.Thread(target=pump, args=(name, stream), daemon=True).start()
        open_streams: int = len(streams)
        while open_streams:
            item: tuple[str, str] | None = lines.get()
            if item is None:
                open_streams -= 1
                continue
            yield item

    def send_signal(self, number: int) -> None:
        """
            Send a signal to the process group of the child.

            Parameters
            ----------
            number : int
                The signal.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            os.killpg(self._process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    def wait(self, timeout: float | None = None) -> int | None:
        """
            Wait for the end of the child.

            Parameters
            ----------
            timeout : float | None
                Seconds.

            Returns
            ----------
            int | None
                The exit code, or None on timeout.
        """
        try:
            return self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            return None


class ChildLauncher:
    """
        Starts child interpreters (UIQ-15 seam); tests replace it with a fake launcher.
    """

    def launch(self, command: Sequence[str], env: Mapping[str, str], cwd: Path) -> ChildProcess:
        """
            Start a child.

            Parameters
            ----------
            command : Sequence[str]
                Full command (interpreter included).
            env : Mapping[str, str]
                Environment.
            cwd : Path
                Working directory.

            Returns
            ----------
            ChildProcess
                The child.
        """
        process: subprocess.Popen[str] = subprocess.Popen(
            list(command), env={**env, NO_UPDATE_CHECK_VARIABLE: "1"}, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True,
        )
        return _PopenChild(process)


@dataclass(frozen=True, slots=True)
class ChildOutcome:
    """
        End of a child job.
        (dataclass)

        Attributes
        ----------
        exit_code : int
            Exit code of the child (130 after a cancel).
        cancelled : bool
            Whether a cancel stopped it.
    """

    exit_code: int
    cancelled: bool


def run_child(context: JobContext, launcher: ChildLauncher, argv: Sequence[str], *,
              on_line: Callable[[str, str], None] | None = None, env: Mapping[str, str] | None = None,
              clock: Callable[[], float] = time.monotonic) -> ChildOutcome:
    """
        Run `jccs <argv>` in a child interpreter inside a job (UIJ-02): output goes to the job, a cancel sends
        SIGINT, then SIGTERM, then SIGKILL after CANCEL_GRACE seconds each (UIS-04).

        Parameters
        ----------
        context : JobContext
            The job.
        launcher : ChildLauncher
            Starts the child.
        argv : Sequence[str]
            jccs arguments.
        on_line : Callable[[str, str], None] | None
            Called with each (stream, line), for progress parsing.
        env : Mapping[str, str] | None
            Environment (default: the job one).
        clock : Callable[[], float]
            Monotonic clock.

        Returns
        ----------
        ChildOutcome
            Exit code and cancel state.
    """
    environment: dict[str, str] = dict(env if env is not None else context.services.env)
    environment["JARBIN_CONSOLE_NO_BANNER"] = "1"
    child: ChildProcess = launcher.launch(child_command(argv), environment, context.services.cwd)
    stop: threading.Event = threading.Event()

    def watchdog() -> None:
        context.job.cancel_event.wait()
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            if stop.is_set():
                return
            child.send_signal(number)
            deadline: float = clock() + CANCEL_GRACE
            while clock() < deadline:
                if stop.wait(0.05):
                    return

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        for stream, line in child.lines():
            context.services.stderr.write(line + "\n") if stream == "stderr" else context.services.stdout.write(line + "\n")
            if on_line is not None:
                on_line(stream, line)
        code: int | None = child.wait()
    finally:
        stop.set()
    cancelled: bool = context.cancelled
    return ChildOutcome(int(ExitCode.INTERRUPTED) if cancelled and code not in (0, None) else int(code or 0), cancelled)


def child_job_result(outcome: ChildOutcome, result: object | None = None) -> JobResult:
    """
        JobResult of a finished child.

        Parameters
        ----------
        outcome : ChildOutcome
            End of the child.
        result : object | None
            Structured result.

        Returns
        ----------
        JobResult
            The result; after a cancel the manager marks the job cancelled and keeps the partial result.
    """
    try:
        code: ExitCode = ExitCode(outcome.exit_code)
    except ValueError:
        code = ExitCode.INTERNAL
    return JobResult(code, result)
