import json
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from sources.constants import CHECK_FLAGS, GLOBAL_CONFIG_FILE_NAME, LEVEL_NORMAL, PROJECT_DIRECTORY_NAME, WATCH_SHARED_FLAGS
from sources.engine.api import CheckReport, hide_below
from sources.enums import ExitCode, FileKind, GroupBy, NotifyOn, OutputFormat, SeverityLevel
from sources.errors.base import JccsError, error_message
from sources.services import Services
from sources.ui.backend.core import CoreBackend
from sources.ui.jobs import JobContext, JobResult


# Range of the Interval field, in seconds (ui/05 section 4.4, W1).
INTERVAL_RANGE: tuple[float, float] = (0.1, 10.0)

# Range of the Debounce field, in seconds (ui/05 section 4.4, W2).
DEBOUNCE_RANGE: tuple[float, float] = (0.0, 5.0)

# Longest effective interval of the auto back-off, in seconds (ui/05 UIL-06).
BACKOFF_MAX_INTERVAL: float = 10.0

# Share of the effective interval above which a poll is slow, and slow polls in a row before the interval doubles.
BACKOFF_SLOW: tuple[float, int] = (0.25, 3)

# Share of the effective interval below which a poll is fast, and fast polls in a row before the interval halves.
BACKOFF_FAST: tuple[float, int] = (0.10, 10)

# Bytes of hook output kept per run (ui/05 section 7.2).
HOOK_OUTPUT_LIMIT: int = 64 * 1024

# Line added when the hook output was cut.
HOOK_TRUNCATED: str = "[output truncated]"

# Seconds between SIGTERM and SIGKILL when the hook is killed (ui/05 section 7.2).
HOOK_KILL_GRACE: float = 2.0

# Longest wait of the live job between two looks at its commands, in seconds.
LIVE_WAIT_SLICE: float = 0.05

# Default path of the JSON lines export, relative to the project root (ui/05 section 8.1).
DEFAULT_JSON_PATH: str = ".JCCS/live.jsonl"

# Watched files and poll seconds above which the state part suggests exclude globs (ui/05 section 4.5).
LARGE_TREE: tuple[int, float] = (5000, 0.05)

# Shell of the on-change hook: the only shell the UI runs (ui/05 section 7.2, plan 02 INVARIANT).
HOOK_SHELL: tuple[str, ...] = ("/bin/sh", "-c")

# Files and directories that mark a git operation in progress (ui/10 E40, E79).
GIT_MARKERS: tuple[str, ...] = ("index.lock", "rebase-merge", "rebase-apply", "MERGE_HEAD")

# Longest wait of a live run for a git operation, in seconds (ui/10 E79, UIE-13).
GIT_WAIT: float = 30.0

# Flags of a check command line that live runs never take: live mode never applies a fix (plan 17, FIX-11).
NEVER_IN_LIVE: frozenset[str] = frozenset({"--fix", "--diff", "-i", "--interactive", "--rollback", "--no-backup"})


class LiveState(StrEnum):
    """
        State of the live session (ui/05 section 2.2).
        (StrEnum)

        Attributes
        ----------
        OFF : str
            No session.
        STARTING : str
            Loading the settings and taking the first snapshot.
        RUNNING : str
            A run of the session is running.
        IDLE : str
            Polling.
        DEBOUNCE : str
            A change was seen; waiting for quiet.
        PAUSED : str
            No poll, no run; references kept.
        STOPPING : str
            Waiting for the hook before the session ends.
    """

    # No session.
    OFF = "OFF"
    # First snapshot.
    STARTING = "STARTING"
    # A run is running.
    RUNNING = "RUNNING"
    # Polling.
    IDLE = "IDLE"
    # Waiting for quiet.
    DEBOUNCE = "DEBOUNCE"
    # Paused.
    PAUSED = "PAUSED"
    # Waiting for the hook.
    STOPPING = "STOPPING"


class Trigger(StrEnum):
    """
        Why a live run ran (ui/05 section 9, Trigger column).
        (StrEnum)

        Attributes
        ----------
        START : str
            First run of the session.
        CHANGE : str
            A source file changed.
        CONFIG : str
            A configuration input changed.
        SETTINGS : str
            An analysis run setting changed.
        MANUAL : str
            `r` or `Run now`.
        WRITE : str
            The end of a write of the UI.
        RESUME : str
            A change seen when the session resumed.
    """

    # First run.
    START = "start"
    # Source change.
    CHANGE = "change"
    # Configuration change.
    CONFIG = "config"
    # Run settings change.
    SETTINGS = "settings"
    # Run now.
    MANUAL = "manual"
    # After a write.
    WRITE = "write"
    # After a resume.
    RESUME = "resume"


@dataclass(frozen=True, slots=True)
class LiveDefaults:
    """
        Values of `[watch]` merged as `jccs watch` merges them without flags (project, then global, then defaults),
        and where they can be saved (ui/05 section 4.4).
        (dataclass)

        Attributes
        ----------
        interval : float
            Seconds between two polls.
        debounce : float
            Quiet seconds before a run.
        notify : bool
            Whether desktop notifications are on.
        notify_on : NotifyOn
            When to notify.
        config_path : Path | None
            Project configuration file that `Save to [watch]` writes, None when there is none.
        save_reason : str
            Why `Save to [watch]` is disabled, empty when it is enabled.
        global_config : Path | None
            Global `config.ini` (tooltip of the button).
        config_error : str | None
            Message of an invalid project configuration (the session starts anyway, UIL-04).
    """

    interval: float
    debounce: float
    notify: bool
    notify_on: NotifyOn
    config_path: Path | None = None
    save_reason: str = ""
    global_config: Path | None = None
    config_error: str | None = None


@dataclass(frozen=True, slots=True)
class PollerSpec:
    """
        What the live session polls, from the run settings (ui/05 section 4.3).
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        config_file : Path | None
            Configuration given with `-c`.
        targets : tuple[Path, ...]
            Absolute paths of the `paths` and `list` scopes, empty for the whole project.
        exclude : tuple[str, ...]
            Exclude globs of the run settings.
        git_state : bool
            Whether `.git/HEAD` and `.git/index` are polled (`Changed since` scope).
    """

    root: Path
    config_file: Path | None = None
    targets: tuple[Path, ...] = ()
    exclude: tuple[str, ...] = ()
    git_state: bool = False


@dataclass(frozen=True, slots=True)
class EngineStatus:
    """
        What the live job tells the Live tab after a poll.
        (dataclass)

        Attributes
        ----------
        watched : int
            Files watched.
        poll_seconds : float
            Duration of the last poll.
        effective : float
            Effective interval (auto back-off).
        debouncing : bool
            Whether a change waits for quiet.
        debounce_started : float | None
            Clock time of the debounce start.
        waiting_git : bool
            Whether a due run waits for a git operation (E79).
    """

    watched: int = 0
    poll_seconds: float = 0.0
    effective: float = 0.0
    debouncing: bool = False
    debounce_started: float | None = None
    waiting_git: bool = False


@dataclass(frozen=True, slots=True)
class HookResult:
    """
        End of one run of the on-change hook (ui/05 section 7.2).
        (dataclass)

        Attributes
        ----------
        exit_code : int | None
            Exit code (negative: killed by a signal), None when it could not start.
        killed : bool
            Whether `Kill` stopped it.
        output : tuple[tuple[str, str], ...]
            (stream, line) pairs, at most HOOK_OUTPUT_LIMIT bytes.
        truncated : bool
            Whether output was dropped.
        duration : float
            Seconds.
        start_error : str | None
            Why it could not start.
    """

    exit_code: int | None
    killed: bool = False
    output: tuple[tuple[str, str], ...] = ()
    truncated: bool = False
    duration: float = 0.0
    start_error: str | None = None


@dataclass(frozen=True, slots=True)
class NotifyResult:
    """
        Result of one desktop notification (ui/05 section 6).
        (dataclass)

        Attributes
        ----------
        sent : bool
            Whether the command ran and succeeded.
        problem : str | None
            First line of the failure, None when it did not fail.
        turned_off : bool
            Whether this failure turned notifications off (3 in a row).
        dropped : bool
            Whether the rate limit or the off state dropped it.
    """

    sent: bool
    problem: str | None = None
    turned_off: bool = False
    dropped: bool = False


@dataclass(frozen=True, slots=True)
class RunEffects:
    """
        What the live job does after the bookkeeping of a run (ui/05 sections 6 to 8): JSON line, report files,
        notification, hook. Built in the UI thread, run in the live job.
        (dataclass)

        Attributes
        ----------
        number : int
            Run number in the session.
        started : float
            Wall-clock time of the start.
        duration : float
            Seconds.
        changed : tuple[str, ...]
            Paths seen changed.
        exit_code : ExitCode
            Exit code of the check.
        new : int
            Shown findings new since the previous successful run.
        fixed : int
            Shown findings gone since the previous successful run.
        analysed : CheckReport | None
            Report of every severity, None for an error run.
        min_severity : SeverityLevel
            Lowest severity shown (exports).
        display : Mapping[str, Any]
            Display run settings (`group_by`, `top`, `explain`, `summary_only`).
        error_text : str | None
            First line of the error of an error run.
        json_path : Path | None
            JSON lines file, None when off.
        targets : tuple[str, ...]
            Report targets `FORMAT:PATH`.
        notification : tuple[str, str, bool] | None
            Title, body, critical; None when nothing is sent.
        hook : str | None
            Hook command, None when it does not run.
        hook_env : Mapping[str, str]
            Variables added to the environment of the hook.
        root : Path
            Project root (working directory of the hook and the exports).
    """

    number: int
    started: float
    duration: float
    changed: tuple[str, ...]
    exit_code: ExitCode
    new: int
    fixed: int
    analysed: CheckReport | None
    min_severity: SeverityLevel
    display: Mapping[str, Any]
    error_text: str | None
    json_path: Path | None
    targets: tuple[str, ...]
    notification: tuple[str, str, bool] | None
    hook: str | None
    hook_env: Mapping[str, str]
    root: Path


@dataclass(frozen=True, slots=True)
class EffectsResult:
    """
        Outcome of the effects of one run, for its row and its details.
        (dataclass)

        Attributes
        ----------
        number : int
            Run number.
        notification : NotifyResult | None
            Notification, None when none was due.
        hook : HookResult | None
            Hook, None when it did not run.
        export_failures : tuple[tuple[str, str], ...]
            (path, reason) of each export that failed, the JSON lines file included.
        exports : tuple[str, ...]
            Paths written.
    """

    number: int
    notification: NotifyResult | None = None
    hook: HookResult | None = None
    export_failures: tuple[tuple[str, str], ...] = ()
    exports: tuple[str, ...] = ()


class LiveListener(Protocol):
    """
        What the live job tells the Live tab; every method is called in the UI thread.
        (Protocol)
    """

    def engine_ready(self, defaults: LiveDefaults, status: EngineStatus) -> None:
        """
            STARTING is over: defaults read and first snapshot taken.

            Parameters
            ----------
            defaults : LiveDefaults
                `[watch]` values.
            status : EngineStatus
                First status.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_due(self, changed: tuple[str, ...], trigger: Trigger) -> None:
        """
            A debounced change asks for a run.

            Parameters
            ----------
            changed : tuple[str, ...]
                Changed paths.
            trigger : Trigger
                `change`, `config` or `resume`.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_status(self, status: EngineStatus) -> None:
        """
            A poll ended.

            Parameters
            ----------
            status : EngineStatus
                The status.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_backoff(self, effective: float, poll_seconds: float) -> None:
        """
            The auto back-off raised the effective interval.

            Parameters
            ----------
            effective : float
                New effective interval.
            poll_seconds : float
                Duration of the last poll.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_hook_started(self, number: int, started: float) -> None:
        """
            The hook of a run started.

            Parameters
            ----------
            number : int
                Run number.
            started : float
                Clock time.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_effects(self, result: EffectsResult) -> None:
        """
            The effects of a run ended.

            Parameters
            ----------
            result : EffectsResult
                What happened.

            Returns
            ----------
            None
                Nothing.
        """
        ...

    def engine_defaults(self, defaults: LiveDefaults) -> None:
        """
            `[watch]` was read again (configuration event).

            Parameters
            ----------
            defaults : LiveDefaults
                Values.

            Returns
            ----------
            None
                Nothing.
        """
        ...


class Polling(Protocol):
    """
        What the live job polls (sources.watch.poller.Poller, or a test double).
        (Protocol)
    """

    def snapshot(self) -> Mapping[str, tuple[int, int]]:
        """
            Poll once.

            Returns
            ----------
            Mapping[str, tuple[int, int]]
                Stamp of each polled path.
        """
        ...


@dataclass(slots=True)
class BackOff:
    """
        Auto back-off of the poll interval (ui/05 section 4.5, UIL-06): the effective interval doubles after
        BACKOFF_SLOW polls that took more than a share of it, up to BACKOFF_MAX_INTERVAL, and halves after BACKOFF_FAST
        fast polls, down to the field value.
        (dataclass)

        Attributes
        ----------
        base : float
            Interval field.
        enabled : bool
            Whether the back-off adapts the interval.
        effective : float
            Interval used.
        slow : int
            Slow polls in a row.
        fast : int
            Fast polls in a row.
    """

    base: float
    enabled: bool = True
    effective: float = 0.0
    slow: int = 0
    fast: int = 0

    def __post_init__(self) -> None:
        """
            Start at the field value.

            Returns
            ----------
            None
                Nothing.
        """
        self.effective = self.base

    def reset(self, base: float | None = None, enabled: bool | None = None) -> None:
        """
            Change the field value or the switch; the effective interval starts again from the field value.

            Parameters
            ----------
            base : float | None
                New field value.
            enabled : bool | None
                New switch.

            Returns
            ----------
            None
                Nothing.
        """
        if base is not None:
            self.base = base
        if enabled is not None:
            self.enabled = enabled
        self.effective = self.base
        self.slow = 0
        self.fast = 0

    def observe(self, took: float) -> bool:
        """
            Account for one poll.

            Parameters
            ----------
            took : float
                Seconds the poll took.

            Returns
            ----------
            bool
                True when the effective interval increased.
        """
        if not self.enabled:
            self.effective = self.base
            return False
        if took > BACKOFF_SLOW[0] * self.effective:
            self.slow += 1
            self.fast = 0
            if self.slow >= BACKOFF_SLOW[1] and self.effective < BACKOFF_MAX_INTERVAL:
                self.slow = 0
                self.effective = min(BACKOFF_MAX_INTERVAL, self.effective * 2)
                return True
            return False
        if took < BACKOFF_FAST[0] * self.effective:
            self.fast += 1
            self.slow = 0
            if self.fast >= BACKOFF_FAST[1]:
                self.fast = 0
                self.effective = max(self.base, self.effective / 2)
            return False
        self.slow = 0
        self.fast = 0
        return False


class HookRunner:
    """
        Runs the on-change hook (ui/05 section 7.2): `/bin/sh -c COMMAND` in its own process group, stdin
        `/dev/null`, output captured up to HOOK_OUTPUT_LIMIT bytes, `Kill` = SIGTERM then SIGKILL after HOOK_KILL_GRACE
        seconds. Tests replace it.
    """

    def run(self, command: str, cwd: Path, env: Mapping[str, str], kill: threading.Event,
            clock: Callable[[], float] = time.monotonic) -> HookResult:
        """
            Run the hook until it exits.

            Parameters
            ----------
            command : str
                The command line typed in the Hook field.
            cwd : Path
                Project root.
            env : Mapping[str, str]
                Full environment.
            kill : threading.Event
                Set by `Kill`.
            clock : Callable[[], float]
                Monotonic clock.

            Returns
            ----------
            HookResult
                What happened.
        """
        started: float = clock()
        try:
            process: subprocess.Popen[bytes] = subprocess.Popen([*HOOK_SHELL, command], cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL,
                                                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError as error:
            return HookResult(None, start_error=error.strerror or str(error))
        term_sent: float | None = None
        killed: bool = False
        while True:
            try:
                stdout, stderr = process.communicate(timeout=LIVE_WAIT_SLICE)
                break
            except subprocess.TimeoutExpired:
                pass
            if kill.is_set():
                killed = True
                if term_sent is None:
                    term_sent = clock()
                    _signal_group(process.pid, signal.SIGTERM)
                elif clock() - term_sent >= HOOK_KILL_GRACE:
                    _signal_group(process.pid, signal.SIGKILL)
        output, truncated = capture_output(stdout, stderr)
        return HookResult(process.returncode, killed, output, truncated, clock() - started)


def _signal_group(pid: int, number: int) -> None:
    """
        Send a signal to the process group of the hook.

        Parameters
        ----------
        pid : int
            Process id (also the group id: the hook starts a new session).
        number : int
            Signal.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        os.killpg(pid, number)
    except (ProcessLookupError, PermissionError):
        pass


def capture_output(stdout: bytes, stderr: bytes) -> tuple[tuple[tuple[str, str], ...], bool]:
    """
        Lines of the hook output, tagged by stream, cut at HOOK_OUTPUT_LIMIT bytes.

        Parameters
        ----------
        stdout : bytes
            Standard output.
        stderr : bytes
            Standard error.

        Returns
        ----------
        tuple[tuple[tuple[str, str], ...], bool]
            (stream, line) pairs, and whether some were dropped.
    """
    lines: list[tuple[str, str]] = []
    used: int = 0
    truncated: bool = False
    for stream, data in (("stdout", stdout), ("stderr", stderr)):
        for line in data.decode("utf-8", "replace").splitlines():
            size: int = len(line.encode("utf-8")) + 1
            if used + size > HOOK_OUTPUT_LIMIT:
                truncated = True
                break
            used += size
            lines.append((stream, line))
    if truncated:
        lines.append(("stderr", HOOK_TRUNCATED))
    return tuple(lines), truncated


class NotifyChannel:
    """
        Desktop notifications of the live session (ui/05 section 6, UIL-08): the backend is selected on the UI
        environment, the rate limit and the failure counter are those of `sources/integrations/notify/notifier.py`.
        Thread-safe: the live job and the test notification job share it.

        Attributes
        ----------
        backend : str | None
            Selected backend, None when unavailable.
        reason : str
            Why there is no backend.
        notifier : Any
            Notifier of the backend (sources.integrations.notify.notifier.Notifier or a test double).
        detected : bool
            Whether a selection ran.
    """

    def __init__(self, env: Mapping[str, str], selector: Callable[[Mapping[str, str]], tuple[str | None, str]] | None = None,
                 factory: Callable[[str], Any] | None = None) -> None:
        """
            Create the channel (no selection yet).

            Parameters
            ----------
            env : Mapping[str, str]
                Environment of the UI process.
            selector : Callable[[Mapping[str, str]], tuple[str | None, str]] | None
                Backend selection (default: select_backend).
            factory : Callable[[str], Any] | None
                Builds the notifier of a backend (default: Notifier).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.integrations.notify.notifier import Notifier, select_backend

        self._env: Mapping[str, str] = env
        self._selector: Callable[[Mapping[str, str]], tuple[str | None, str]] = selector or select_backend
        self._factory: Callable[[str], Any] = factory or Notifier
        self._lock: threading.Lock = threading.Lock()
        self.backend: str | None = None
        self.reason: str = ""
        self.notifier: Any = None
        self.detected: bool = False

    def detect(self) -> tuple[str | None, str]:
        """
            Select the backend again; a new notifier starts with no failure.

            Returns
            ----------
            tuple[str | None, str]
                The backend and, without one, the reason.
        """
        with self._lock:
            self.backend, self.reason = self._selector(self._env)
            self.notifier = self._factory(self.backend) if self.backend is not None else None
            self.detected = True
            return self.backend, self.reason

    def send(self, title: str, body: str, critical: bool, *, test: bool = False) -> NotifyResult:
        """
            Send one notification; a test bypasses the rate limit, never the failure counter.

            Parameters
            ----------
            title : str
                Title.
            body : str
                Body.
            critical : bool
                Urgency.
            test : bool
                Whether it is the `Send test` notification.

            Returns
            ----------
            NotifyResult
                What happened.
        """
        if not self.detected:
            self.detect()
        with self._lock:
            notifier: Any = self.notifier
            if notifier is None:
                return NotifyResult(False, self.reason or "no backend", dropped=True)
            if not notifier.enabled:
                return NotifyResult(False, None, dropped=True)
            saved: float | None = notifier.last
            if test:
                notifier.last = None
            warnings: list[str] = notifier.send(title, body, critical)
            dropped: bool = not warnings and notifier.last == saved and not test
            if test:
                notifier.last = saved
        if not warnings:
            return NotifyResult(not dropped, None, dropped=dropped)
        problem: str = warnings[0].removeprefix("notification failed: ")
        return NotifyResult(False, problem, turned_off=not notifier.enabled)

    @property
    def enabled(self) -> bool:
        """
            Whether notifications are still sent (False after 3 failures).

            Returns
            ----------
            bool
                True while the notifier is on.
        """
        return self.notifier is not None and bool(self.notifier.enabled)


class LiveEngine:
    """
        Worker side of the live session (ui/05 section 2.1, UIL-01): polls with WatchStepper on the effective interval,
        posts a due run to the UI thread (it never runs the check itself), and runs the effects of each run (JSON
        line, report files, notification, hook) while polling waits, as `jccs watch` does. The UI thread talks to it
        through `send` only; its state belongs to the thread that calls `tick`.

        Attributes
        ----------
        backend : LiveBackend
            Calls to JCCS code.
        spec : PollerSpec
            What is polled.
        clock : Callable[[], float]
            Monotonic clock.
        backoff : BackOff
            Effective interval.
        debounce : float
            Quiet seconds before a run.
        paused : bool
            Whether polling is paused.
        ready : bool
            Whether STARTING is over.
        stopped : bool
            Whether the session ended.
        runs : int
            Runs whose effects ran (`stop` JSON line).
        json_path : Path | None
            JSON lines file of the session.
        kill : threading.Event
            Set by `Kill` (read by the hook runner).
        hook_running : bool
            Whether the hook runs now.
    """

    def __init__(self, backend: "LiveBackend", spec: PollerSpec, listener: LiveListener, post: Callable[[Callable[[], None]], None], *,
                 interval: float, debounce: float, backoff: bool = True, clock: Callable[[], float] = time.monotonic) -> None:
        """
            Create the engine (nothing is read yet).

            Parameters
            ----------
            backend : LiveBackend
                Calls to JCCS code.
            spec : PollerSpec
                What is polled.
            listener : LiveListener
                The Live tab.
            post : Callable[[Callable[[], None]], None]
                Runs a callback in the UI thread.
            interval : float
                Interval field.
            debounce : float
                Debounce field.
            backoff : bool
                Auto back-off.
            clock : Callable[[], float]
                Monotonic clock.

            Returns
            ----------
            None
                Nothing.
        """
        self.backend: LiveBackend = backend
        self.spec: PollerSpec = spec
        self.listener: LiveListener = listener
        self._post: Callable[[Callable[[], None]], None] = post
        self.clock: Callable[[], float] = clock
        self.backoff: BackOff = BackOff(interval, backoff)
        self.debounce: float = debounce
        self.paused: bool = False
        self.ready: bool = False
        self.stopped: bool = False
        self.runs: int = 0
        self.json_path: Path | None = None
        self.kill: threading.Event = threading.Event()
        self.hook_running: bool = False
        self.services: Services = backend.services
        self._commands: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._effects: list[RunEffects] = []
        self._stepper: Any = None
        self._inputs: tuple[str, ...] = ()
        self._input_prefixes: tuple[str, ...] = ()
        self._next_poll: float = 0.0
        self._resumed: bool = False
        self._watched: int = 0
        self._poll_seconds: float = 0.0
        self._finished: bool = False
        self._held: tuple[tuple[str, ...], Trigger, float] | None = None

    # ------------------------------------------------------------------ UI thread

    def send(self, command: Callable[[], None]) -> None:
        """
            Queue a command for the live job (UI thread); it runs at the next tick.

            Parameters
            ----------
            command : Callable[[], None]
                What to run in the live job.

            Returns
            ----------
            None
                Nothing.
        """
        self._commands.put(command)

    def set_interval(self, interval: float) -> None:
        """
            Interval field changed: applies at the next poll.

            Parameters
            ----------
            interval : float
                Seconds.

            Returns
            ----------
            None
                Nothing.
        """
        self.send(lambda: self.backoff.reset(base=interval))

    def set_debounce(self, debounce: float) -> None:
        """
            Debounce field changed.

            Parameters
            ----------
            debounce : float
                Seconds.

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            self.debounce = debounce
            if self._stepper is not None:
                self._stepper.debounce = debounce
        self.send(apply)

    def set_backoff(self, enabled: bool) -> None:
        """
            Auto back-off switched.

            Parameters
            ----------
            enabled : bool
                New value.

            Returns
            ----------
            None
                Nothing.
        """
        self.send(lambda: self.backoff.reset(enabled=enabled))

    def pause(self) -> None:
        """
            Pause polling; the snapshot is kept (UIL-07).

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            self.paused = True
            if self._stepper is not None:
                self._stepper.current = None
                self._stepper.started = None
        self.send(apply)

    def resume(self, rebase: bool = False) -> None:
        """
            Resume: one poll at once against the kept snapshot (or a new one after a tree-changing job); a difference
            runs with the trigger `resume`.

            Parameters
            ----------
            rebase : bool
                Whether a new snapshot is the reference.

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            self.paused = False
            self._resumed = True
            self._next_poll = self.clock()
            if rebase and self._stepper is not None:
                self._stepper.start()
        self.send(apply)

    def rebase(self) -> None:
        """
            A run starts that the poller did not ask for (manual, settings, write): the files now are the reference,
            and a debounce in progress is dropped (UIL-14).

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            if self._stepper is not None:
                self._stepper.start()
        self.send(apply)

    def rebuild(self, spec: PollerSpec) -> None:
        """
            Scope or exclude globs changed: a new poller whose first snapshot is the reference.

            Parameters
            ----------
            spec : PollerSpec
                What is polled now.

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            self.spec = spec
            if self.ready:
                self._build()
        self.send(apply)

    def add_effects(self, effects: RunEffects) -> None:
        """
            Run the effects of a run at the next tick.

            Parameters
            ----------
            effects : RunEffects
                What to do.

            Returns
            ----------
            None
                Nothing.
        """
        self.send(lambda: self._effects.append(effects))

    def open_json(self, path: Path | None) -> None:
        """
            Start (truncate) or stop the JSON lines export.

            Parameters
            ----------
            path : Path | None
                The file, None to stop.

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            self.json_path = path
            if path is not None:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("", encoding="utf-8")
                except OSError:
                    pass
        self.send(apply)

    def reload_defaults(self) -> None:
        """
            Read `[watch]` again (configuration event) and tell the Live tab.

            Returns
            ----------
            None
                Nothing.
        """
        def apply() -> None:
            defaults, _ = self.backend.defaults(self.spec.root, self.spec.config_file, self.services)
            self._post(lambda: self.listener.engine_defaults(defaults))
        self.send(apply)

    def stop(self) -> None:
        """
            End the session at the next tick (the `stop` JSON line is written).

            Returns
            ----------
            None
                Nothing.
        """
        self.send(self.finish)

    # ------------------------------------------------------------------ live job

    def run(self, context: JobContext) -> JobResult:
        """
            Body of the live job: tick until the job is cancelled or the session stops.

            Parameters
            ----------
            context : JobContext
                Job context.

            Returns
            ----------
            JobResult
                OK when stopped.
        """
        self.services = context.services
        try:
            while not context.cancelled and not self.stopped:
                delay: float = self.tick()
                if delay > 0:
                    context.job.cancel_event.wait(min(delay, LIVE_WAIT_SLICE))
        finally:
            self.finish()
        return JobResult(ExitCode.OK, None)

    def tick(self) -> float:
        """
            One step of the live job: commands, STARTING, effects, then one poll when it is due.

            Returns
            ----------
            float
                Seconds before the next useful tick.
        """
        while True:
            try:
                command: Callable[[], None] = self._commands.get_nowait()
            except queue.Empty:
                break
            command()
        if self.stopped:
            return 0.0
        if not self.ready:
            self._setup()
            return 0.0
        if self._effects:
            self._run_effects(self._effects.pop(0))
            return 0.0
        if self.paused:
            return LIVE_WAIT_SLICE
        if self._held is not None:
            return self._release_held()
        now: float = self.clock()
        if now < self._next_poll:
            return self._next_poll - now
        began: float = self.clock()
        due: tuple[str, ...] | None = self._stepper.step()
        took: float = self.clock() - began
        self._poll_seconds = took
        if due is not None and self._stepper.reference is not None:
            self._watched = _watched(self._stepper.reference)
        increased: bool = self.backoff.observe(took)
        self._next_poll = self.clock() + self._stepper.delay(self.backoff.effective)
        status: EngineStatus = self.status()
        self._post(lambda: self.listener.engine_status(status))
        if increased:
            effective: float = self.backoff.effective
            self._post(lambda: self.listener.engine_backoff(effective, took))
        if due is not None:
            trigger: Trigger = Trigger.RESUME if self._resumed else Trigger.CONFIG if any(path in self._inputs or path.startswith(self._input_prefixes) for path in due) else Trigger.CHANGE
            self._resumed = False
            self._held = (due, trigger, self.clock())
            return self._release_held()
        if not self._stepper.debouncing:
            self._resumed = False
        return max(0.0, self._next_poll - self.clock())

    def _release_held(self) -> float:
        """
            Post the due run, unless a git operation runs: then it waits up to GIT_WAIT seconds (ui/10 E79).

            Returns
            ----------
            float
                Seconds before the next tick.
        """
        assert self._held is not None
        due, trigger, since = self._held
        if self.backend.git_busy(self.spec.root) and self.clock() - since < GIT_WAIT:
            status: EngineStatus = replace(self.status(), waiting_git=True)
            self._post(lambda: self.listener.engine_status(status))
            return LIVE_WAIT_SLICE * 4
        self._held = None
        self._post(lambda: self.listener.engine_due(due, trigger))
        return max(0.0, self._next_poll - self.clock())

    def status(self) -> EngineStatus:
        """
            Current status.

            Returns
            ----------
            EngineStatus
                Watched files, poll time, effective interval, debounce.
        """
        stepper: Any = self._stepper
        return EngineStatus(self._watched, self._poll_seconds, self.backoff.effective,
                            bool(stepper is not None and stepper.debouncing), stepper.started if stepper is not None else None)

    def finish(self) -> None:
        """
            End of the session: the `stop` JSON line (once).

            Returns
            ----------
            None
                Nothing.
        """
        self.stopped = True
        if self._finished:
            return
        self._finished = True
        if self.json_path is not None:
            self.backend.append_json(self.json_path, self.backend.stop_line(self.runs))

    def _setup(self) -> None:
        """
            STARTING: read `[watch]`, build the poller, take the first snapshot.

            Returns
            ----------
            None
                Nothing.
        """
        defaults, _ = self.backend.defaults(self.spec.root, self.spec.config_file, self.services)
        began: float = self.clock()
        self._build()
        self._poll_seconds = self.clock() - began
        self.ready = True
        self._next_poll = self.clock() + self.backoff.effective
        status: EngineStatus = self.status()
        self._post(lambda: self.listener.engine_ready(defaults, status))

    def _build(self) -> None:
        """
            Build the poller of the spec and take its reference snapshot.

            Returns
            ----------
            None
                Nothing.
        """
        poller, inputs, prefixes = self.backend.poller(self.spec, self.services)
        self._inputs = inputs
        self._input_prefixes = prefixes
        self._stepper = self.backend.stepper(poller, self.spec.root, self.debounce, self.clock)
        self._watched = _watched(self._stepper.start())

    def _run_effects(self, effects: RunEffects) -> None:
        """
            JSON line, report files, notification, then the hook (polling waits for it, plan 14 section 2.9).

            Parameters
            ----------
            effects : RunEffects
                What to do.

            Returns
            ----------
            None
                Nothing.
        """
        self.runs = max(self.runs, effects.number)
        failures: list[tuple[str, str]] = []
        written: list[str] = []
        if self.json_path is not None:
            try:
                line: dict[str, Any] = self.backend.json_line(effects)
                problem: str | None = self.backend.append_json(self.json_path, line)
            except JccsError as error:
                problem = error_message(error).splitlines()[0]
            if problem is not None:
                failures.append((str(self.json_path), problem))
            else:
                written.append(str(self.json_path))
        if effects.analysed is not None and effects.targets:
            report_failures, report_written = self.backend.write_targets(effects)
            failures.extend(report_failures)
            written.extend(report_written)
        notified: NotifyResult | None = None
        if effects.notification is not None:
            notified = self.backend.notify.send(*effects.notification)
        hook: HookResult | None = None
        if effects.hook is not None:
            self.kill.clear()
            self.hook_running = True
            started: float = self.clock()
            number: int = effects.number
            self._post(lambda: self.listener.engine_hook_started(number, started))
            try:
                hook = self.backend.hook_runner.run(effects.hook, effects.root, {**os.environ, **self.services.env, **effects.hook_env}, self.kill, self.clock)
            finally:
                self.hook_running = False
            if self._stepper is not None:
                self._next_poll = self.clock()
        result: EffectsResult = EffectsResult(effects.number, notified, hook, tuple(failures), tuple(written))
        self._post(lambda: self.listener.engine_effects(result))


def _watched(snapshot: Mapping[str, tuple[int, int]]) -> int:
    """
        Files that exist in a snapshot.

        Parameters
        ----------
        snapshot : Mapping[str, tuple[int, int]]
            The snapshot.

        Returns
        ----------
        int
            Count of present files.
    """
    return sum(1 for stamp in snapshot.values() if stamp[0] >= 0)


class LiveBackend:
    """
        Calls of the live screens to JCCS code (ui/05-live-mode.md, ui/02 section 10): `[watch]` values, the poller,
        the shared bookkeeping of `jccs watch` (sources/watch/session.py), exports, notifications and the hook.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
        hook_runner : HookRunner
            Runs the on-change hook (tests replace it).
        notify : NotifyChannel
            Desktop notifications of the session.
        poller_factory : Callable[[PollerSpec, Services], Polling] | None
            Builds the poller (default: the one of `jccs watch`); tests give a fake poller.
    """

    def __init__(self, services: Services, core: CoreBackend, *, hook_runner: HookRunner | None = None,
                 notify: NotifyChannel | None = None, poller_factory: Callable[[PollerSpec, Services], Polling] | None = None) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.
            hook_runner : HookRunner | None
                Runs the hook (default: subprocess).
            notify : NotifyChannel | None
                Notification channel (default: the backends of `jccs watch` on the UI environment).
            poller_factory : Callable[[PollerSpec, Services], Polling] | None
                Builds the poller (default: `build_poller` of `jccs watch`).

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core
        self.hook_runner: HookRunner = hook_runner or HookRunner()
        self.notify: NotifyChannel = notify or NotifyChannel(services.env)
        self.poller_factory: Callable[[PollerSpec, Services], Polling] | None = poller_factory

    # ------------------------------------------------------------------ settings

    def defaults(self, root: Path, config_file: Path | None, services: Services | None = None) -> tuple[LiveDefaults, Any]:
        """
            `[watch]` values of the project as `jccs watch` merges them without flags (live job only: it reads files).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Configuration given with `-c`.
            services : Services | None
                Seams (warnings go to their stderr).

            Returns
            ----------
            tuple[LiveDefaults, Any]
                The values and the project config (a default one when invalid).
        """
        from sources.configs.project import GlobalConfig, ProjectConfig, load_global_config
        from sources.insights.store import global_directory
        from sources.subcommands.watch.handler import load_watch_configs, merge_watch_settings

        seams: Services = services or self.services
        error_text: str | None = None
        try:
            project, global_config = load_watch_configs(root, config_file, seams)
        except JccsError as error:
            error_text = error_message(error).splitlines()[0]
            project = ProjectConfig()
            try:
                home: Path | None = global_directory(seams.env)
                global_config = load_global_config(home / GLOBAL_CONFIG_FILE_NAME if home is not None else None)
            except JccsError:
                global_config = GlobalConfig()
        settings = merge_watch_settings(project.watch, global_config.watch)
        path: Path | None = Path(project.source) if project.source else (config_file if config_file is not None else None)
        if path is None:
            candidate: Path = root / PROJECT_DIRECTORY_NAME / ".jccs.ini"
            path = candidate if candidate.is_file() else None
        reason: str = ""
        if error_text is not None:
            reason = "The configuration is invalid: fix it in Project > Configuration."
        elif path is None:
            reason = "No configuration file: create one in Project > Configuration."
        elif project.version < 2:
            reason = "[watch] needs version = 2 in [jccs] (Project > Configuration)"
        try:
            home = global_directory(seams.env)
        except JccsError:
            home = None
        return LiveDefaults(settings.interval, settings.debounce, settings.notify, settings.notify_on, path, reason,
                            home / GLOBAL_CONFIG_FILE_NAME if home is not None else None, error_text), project

    def poller(self, spec: PollerSpec, services: Services | None = None) -> tuple[Polling, tuple[str, ...], tuple[str, ...]]:
        """
            Poller of a spec (`build_poller` of `jccs watch`), with its configuration inputs relative to the root.

            Parameters
            ----------
            spec : PollerSpec
                What is polled.
            services : Services | None
                Seams.

            Returns
            ----------
            tuple[Polling, tuple[str, ...], tuple[str, ...]]
                The poller, its configuration input files, and the prefixes of its rule directories.
        """
        seams: Services = services or self.services
        if self.poller_factory is not None:
            fake: Polling = self.poller_factory(spec, seams)
            inputs: tuple[Path, ...] = tuple(getattr(fake, "inputs", ()))
            directories: tuple[Path, ...] = tuple(getattr(fake, "input_directories", ()))
        else:
            from sources.subcommands.watch.handler import build_poller

            _, project = self.defaults(spec.root, spec.config_file, seams)
            real: Any = build_poller(spec.root, spec.targets, spec.exclude, project, seams, git_state=spec.git_state)
            fake = real
            inputs = real.inputs
            directories = real.input_directories
        return fake, tuple(_relative(path, spec.root) for path in inputs), tuple(_relative(path, spec.root).rstrip("/") + "/" for path in directories)

    @staticmethod
    def stepper(poller: Polling, root: Path, debounce: float, clock: Callable[[], float]) -> Any:
        """
            The shared stepper of `jccs watch` (sources/watch/loop.py:WatchStepper).

            Parameters
            ----------
            poller : Polling
                What is polled.
            root : Path
                Project root.
            debounce : float
                Quiet seconds.
            clock : Callable[[], float]
                Monotonic clock.

            Returns
            ----------
            Any
                The WatchStepper.
        """
        from sources.watch.loop import WatchStepper

        return WatchStepper(poller, root, debounce, clock)  # type: ignore[arg-type]

    def engine(self, spec: PollerSpec, listener: LiveListener, post: Callable[[Callable[[], None]], None], *, interval: float,
               debounce: float, backoff: bool, clock: Callable[[], float]) -> LiveEngine:
        """
            A new live engine.

            Parameters
            ----------
            spec : PollerSpec
                What is polled.
            listener : LiveListener
                The Live tab.
            post : Callable[[Callable[[], None]], None]
                Runs a callback in the UI thread.
            interval : float
                Interval field.
            debounce : float
                Debounce field.
            backoff : bool
                Auto back-off.
            clock : Callable[[], float]
                Monotonic clock.

            Returns
            ----------
            LiveEngine
                The engine.
        """
        return LiveEngine(self, spec, listener, post, interval=interval, debounce=debounce, backoff=backoff, clock=clock)

    # ------------------------------------------------------------------ bookkeeping (in memory, UI thread)

    @staticmethod
    def references(analysed: CheckReport, min_severity: str | SeverityLevel) -> tuple[frozenset[str], frozenset[str]]:
        """
            Shown and counted fingerprints of a run (plan 14 section 2.6): shown after `--min-severity`, never after
            `--since-last` (watch refuses it).

            Parameters
            ----------
            analysed : CheckReport
                Report of every severity.
            min_severity : str | SeverityLevel
                Lowest severity shown.

            Returns
            ----------
            tuple[frozenset[str], frozenset[str]]
                Shown and counted fingerprints.
        """
        from sources.watch.session import counted_fingerprints, fingerprints

        return fingerprints(hide_below(analysed, SeverityLevel(min_severity))), counted_fingerprints(analysed)

    @staticmethod
    def new_and_fixed(shown_before: frozenset[str] | None, shown: frozenset[str]) -> tuple[int, int]:
        """
            New and fixed counts of `jccs watch`.

            Parameters
            ----------
            shown_before : frozenset[str] | None
                Shown fingerprints of the previous successful run.
            shown : frozenset[str]
                Shown fingerprints of this run.

            Returns
            ----------
            tuple[int, int]
                New and fixed.
        """
        from sources.watch.session import new_and_fixed

        return new_and_fixed(shown_before, shown)

    @staticmethod
    def notification(root: Path, mode: str, number: int, counted_before: frozenset[str] | None, counted: frozenset[str] | None,
                     last_error: bool, last_passed: bool | None, exit_code: int, error_text: str | None) -> tuple[str, str, bool] | None:
        """
            Notification of a run, as `jccs watch --notify` decides and words it (plan 14 section 3.3).

            Parameters
            ----------
            root : Path
                Project root.
            mode : str
                `change`, `new` or `always`.
            number : int
                Run number.
            counted_before : frozenset[str] | None
                Counted fingerprints of the previous successful run.
            counted : frozenset[str] | None
                Counted fingerprints of this run, None for an error run.
            last_error : bool
                Whether the previous run was an error run.
            last_passed : bool | None
                Verdict of the previous successful run.
            exit_code : int
                Exit code of this run.
            error_text : str | None
                First line of the error.

            Returns
            ----------
            tuple[str, str, bool] | None
                Title, body, critical; None when nothing is sent.
        """
        from sources.watch.session import notification

        return notification(root, NotifyOn(mode), number, counted_before, counted, last_error, last_passed, exit_code_of(exit_code), error_text)

    @staticmethod
    def hook_runs(exit_code: int) -> bool:
        """
            Whether the hook runs after a run (not after exit 1 to 4, W20).

            Parameters
            ----------
            exit_code : int
                Exit code of the run.

            Returns
            ----------
            bool
                True after exit 0 or 84.
        """
        from sources.watch.session import hook_runs

        return hook_runs(exit_code_of(exit_code))

    @staticmethod
    def hook_variables(exit_code: int, counted: int, new: int, fixed: int) -> dict[str, str]:
        """
            JCCS_* variables of the hook (plan 14 section 2.9).

            Parameters
            ----------
            exit_code : int
                Exit code.
            counted : int
                Counted findings.
            new : int
                New findings.
            fixed : int
                Fixed findings.

            Returns
            ----------
            dict[str, str]
                The variables.
        """
        from sources.watch.session import hook_environment

        return hook_environment({}, exit_code_of(exit_code), counted, new, fixed)

    # ------------------------------------------------------------------ exports (live job)

    @staticmethod
    def check_settings(display: Mapping[str, Any], targets: Sequence[str] = ()) -> Any:
        """
            Output settings of the exports of a run, from the display run settings (Report-mode export, ui/04 5.10).

            Parameters
            ----------
            display : Mapping[str, Any]
                `group_by`, `top`, `explain`, `summary_only`.
            targets : Sequence[str]
                Report targets `FORMAT:PATH`.

            Returns
            ----------
            Any
                The CheckSettings.
        """
        from sources.outputs.registry import parse_report_target
        from sources.subcommands.check.handler import CheckSettings

        group_by: Any = display.get("group_by")
        top: Any = display.get("top")
        return CheckSettings(level=LEVEL_NORMAL, verbosity=0, output_format=OutputFormat.JSON, output=None,
                             reports=tuple(parse_report_target(target) for target in targets), ci=False, no_color=True,
                             summary_only=bool(display.get("summary_only")), exit_zero=False, log_enabled=False, json_log=False,
                             show_log=False, explain=bool(display.get("explain")),
                             group_by=GroupBy(group_by) if group_by in tuple(item.value for item in GroupBy) else None,
                             top=int(top) if top else None)

    def json_line(self, effects: RunEffects) -> dict[str, Any]:
        """
            JSON line of a run (plan 14 section 2.10).

            Parameters
            ----------
            effects : RunEffects
                The run.

            Returns
            ----------
            dict[str, Any]
                The object.
        """
        from sources.watch.session import run_json_line

        shown: CheckReport | None = hide_below(effects.analysed, effects.min_severity) if effects.analysed is not None else None
        return run_json_line(effects.number, effects.started, effects.duration, effects.changed, effects.exit_code, effects.new,
                             effects.fixed, shown, effects.error_text, self.check_settings(effects.display))

    @staticmethod
    def stop_line(runs: int) -> dict[str, Any]:
        """
            `stop` JSON line.

            Parameters
            ----------
            runs : int
                Runs of the session.

            Returns
            ----------
            dict[str, Any]
                The object.
        """
        from sources.watch.session import stop_json_line

        return stop_json_line(runs)

    @staticmethod
    def append_json(path: Path, line: Mapping[str, Any]) -> str | None:
        """
            Append one JSON line and flush it.

            Parameters
            ----------
            path : Path
                The file.
            line : Mapping[str, Any]
                The object.

            Returns
            ----------
            str | None
                Why the write failed, None when written.
        """
        try:
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(line, separators=(", ", ": ")) + "\n")
                stream.flush()
        except OSError as error:
            return error.strerror or str(error)
        return None

    def write_targets(self, effects: RunEffects) -> tuple[list[tuple[str, str]], list[str]]:
        """
            Rewrite every report target of a successful run atomically (plan 14 section 2.11).

            Parameters
            ----------
            effects : RunEffects
                The run.

            Returns
            ----------
            tuple[list[tuple[str, str]], list[str]]
                Failures (path, reason) and the paths written.
        """
        from sources.watch.session import write_report_targets

        assert effects.analysed is not None
        settings: Any = self.check_settings(effects.display, effects.targets)
        failures: list[tuple[str, str]] = write_report_targets(hide_below(effects.analysed, effects.min_severity), settings, effects.root)
        failed: set[str] = {path for path, _ in failures}
        return failures, [target.path for target in settings.reports if target.path not in failed]

    @staticmethod
    def check_target(raw: str, root: Path, spec: PollerSpec) -> tuple[str | None, str | None]:
        """
            Validate one report target of the Export part (ui/05 section 8.3).

            Parameters
            ----------
            raw : str
                `FORMAT:PATH` as typed.
            root : Path
                Project root.
            spec : PollerSpec
                What is polled.

            Returns
            ----------
            tuple[str | None, str | None]
                The path, and the refusal (None when valid).
        """
        from sources.outputs.registry import parse_report_target

        try:
            target: Any = parse_report_target(raw.strip())
        except JccsError as error:
            return None, error_message(error).splitlines()[0]
        if LiveBackend.watched_path(root / target.path, root, spec):
            return target.path, "This path is watched: writing it would start a run after each run."
        return target.path, None

    @staticmethod
    def watched_path(path: Path, root: Path, spec: PollerSpec) -> bool:
        """
            Whether the poller would see a file: a kind `detect_file_kind` accepts, inside a watched directory, not
            under a hidden directory (ui/05 section 8.3).

            Parameters
            ----------
            path : Path
                Absolute path.
            root : Path
                Project root.
            spec : PollerSpec
                What is polled.

            Returns
            ----------
            bool
                True when a write would start a run.
        """
        from sources.analysis.source import detect_file_kind

        if detect_file_kind(path.name) == FileKind.OTHER:
            return False
        resolved: Path = Path(os.path.normpath(path))
        for target in spec.targets or (root,):
            if resolved == target:
                return True
            try:
                relative: Path = resolved.relative_to(target)
            except ValueError:
                continue
            if not any(part.startswith(".") for part in relative.parts[:-1]):
                return True
        return False

    @staticmethod
    def git_busy(root: Path) -> bool:
        """
            Whether a git operation runs in the project (ui/10 E40 markers).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            bool
                True when a marker exists.
        """
        return any((root / ".git" / marker).exists() for marker in GIT_MARKERS)

    # ------------------------------------------------------------------ configuration writes

    @staticmethod
    def config_edit(path: Path, values: Sequence[tuple[str, str, str | list[str]]]) -> tuple[str, str]:
        """
            Text of a configuration file before and after setting some keys (preview of `Save to [watch]` and
            `Exclude in configuration`, read job).

            Parameters
            ----------
            path : Path
                Configuration file.
            values : Sequence[tuple[str, str, str | list[str]]]
                (section, key, value) to set.

            Returns
            ----------
            tuple[str, str]
                The text before and after.

            Raises
            ----------
            ProjectEnvironmentError
                The file cannot be read.
        """
        from sources.configs.editor import IniEditor
        from sources.errors.environment import ProjectEnvironmentError

        try:
            before: str = path.read_text(encoding="utf-8")
        except OSError as error:
            raise ProjectEnvironmentError(f"Cannot read '{path}': {error.strerror}.") from None
        editor: IniEditor = IniEditor(before)
        for section, key, value in values:
            editor.set(section, key, value)
        return before, editor.text()

    @staticmethod
    def config_list(path: Path, section: str, key: str) -> list[str]:
        """
            Items of a list key of a configuration file (one per line or comma separated).

            Parameters
            ----------
            path : Path
                Configuration file.
            section : str
                Section.
            key : str
                Key.

            Returns
            ----------
            list[str]
                The items.
        """
        from sources.configs.editor import IniEditor

        try:
            raw: str | None = IniEditor(path.read_text(encoding="utf-8")).get(section, key)
        except OSError:
            return []
        if not raw:
            return []
        return [item.strip() for line in raw.splitlines() for item in line.split(",") if item.strip()]

    @staticmethod
    def write_config(path: Path, values: Sequence[tuple[str, str, str | list[str]]]) -> str:
        """
            Set some keys of a configuration file with `edit_config_file` (UI-08; write job).

            Parameters
            ----------
            path : Path
                Configuration file.
            values : Sequence[tuple[str, str, str | list[str]]]
                (section, key, value) to set.

            Returns
            ----------
            str
                The text written.

            Raises
            ----------
            ConfigError
                The result is invalid (the file is left unchanged).
        """
        from sources.configs.editor import edit_config_file

        def change(editor: Any) -> None:
            for section, key, value in values:
                editor.set(section, key, value)
        return edit_config_file(path, change)

    # ------------------------------------------------------------------ command line

    @staticmethod
    def watch_command(check_argv: Sequence[str], extra: Sequence[str]) -> tuple[list[str], list[str]]:
        """
            Equivalent `jccs watch` line (ui/05 section 2.3): the shared check flags and the positional paths of a
            check line, then the watch flags; and what watch cannot express.

            Parameters
            ----------
            check_argv : Sequence[str]
                `check ...` arguments of the run settings.
            extra : Sequence[str]
                Watch flags (`--interval 1`, `--notify`...).

            Returns
            ----------
            tuple[list[str], list[str]]
                The arguments (from `watch`), and the notes.
        """
        by_token: dict[str, Any] = {}
        for flag in CHECK_FLAGS:
            for token in (flag.short, flag.long):
                if token:
                    by_token[token] = flag
        argv: list[str] = ["watch"]
        notes: list[str] = []
        tokens: list[str] = list(check_argv[1:] if check_argv[:1] == ("check",) or list(check_argv[:1]) == ["check"] else check_argv)
        index: int = 0
        while index < len(tokens):
            token: str = tokens[index]
            index += 1
            if not token.startswith("-") or token == "-":
                argv.append(token)
                continue
            name, equal, _ = token.partition("=")
            flag: Any = by_token.get(name)
            values: list[str] = []
            if flag is not None and not equal:
                if flag.variadic:
                    while index < len(tokens) and not tokens[index].startswith("-"):
                        values.append(tokens[index])
                        index += 1
                else:
                    values = tokens[index:index + len(flag.values)]
                    index += len(flag.values)
            if flag is None:
                continue
            if flag.name == "override":
                if "not expressible: -S (applied by the UI)" not in notes:
                    notes.append("not expressible: -S (applied by the UI)")
                continue
            if flag.name in WATCH_SHARED_FLAGS and flag.name not in ("root",):
                argv.append(token)
                argv.extend(values)
        argv.extend(extra)
        return argv, notes


def _relative(path: Path, root: Path) -> str:
    """
        Path relative to the root when inside it, else absolute (as `changed_paths` shows them).

        Parameters
        ----------
        path : Path
            The path.
        root : Path
            Project root.

        Returns
        ----------
        str
            The text.
    """
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return str(path)


def exit_code_of(code: int) -> ExitCode:
    """
        ExitCode of a number (unknown numbers are internal errors).

        Parameters
        ----------
        code : int
            The number.

        Returns
        ----------
        ExitCode
            The exit code.
    """
    try:
        return ExitCode(code)
    except ValueError:
        return ExitCode.INTERNAL



def severity_of(value: Any) -> SeverityLevel:
    """
        SeverityLevel of a run setting value.

        Parameters
        ----------
        value : Any
            `info`, `minor`, `major`, `fatal`, or a SeverityLevel.

        Returns
        ----------
        SeverityLevel
            The level (info when unknown).
    """
    try:
        return SeverityLevel(getattr(value, "value", value))
    except ValueError:
        return SeverityLevel.INFO
