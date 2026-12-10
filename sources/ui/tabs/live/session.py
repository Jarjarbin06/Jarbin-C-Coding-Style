import asyncio
import difflib
import shlex
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual.css.query import NoMatches

from sources.ui.backend.live import (
    DEBOUNCE_RANGE,
    DEFAULT_JSON_PATH,
    INTERVAL_RANGE,
    LARGE_TREE,
    NEVER_IN_LIVE,
    EffectsResult,
    EngineStatus,
    HookResult,
    LiveDefaults,
    LiveEngine,
    LiveState,
    NotifyResult,
    PollerSpec,
    RunEffects,
    Trigger,
)
from sources.ui.jobs import Job, JobKind, JobResult, JobSpec, JobState
from sources.ui.session import (
    EVENT_CHECK_FAILED,
    EVENT_CHECK_STARTED,
    EVENT_CONFIG,
    EVENT_LIVE,
    EVENT_PROJECT,
    EVENT_REPORT,
    EVENT_RUN_SETTINGS,
)
from sources.ui.text import clock_time, plural, seconds

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Rows of the run log kept in memory (ui/05 section 9, UIL-11).
RUN_LOG_LIMIT: int = 1000

# New and fixed findings listed in the details of a run; the rest is counted.
DETAILS_LIMIT: int = 50

# Shortest time between two live toasts on screen, in seconds (ui/05 UIL-16).
TOAST_GAP: float = 2.0

# Seconds of hook run after which the user is told that live mode waits (ui/10 E75).
HOOK_LONG: float = 30.0

# Runs in a row that one path must change before for the continuous-change banner (ui/10 E68).
CONTINUOUS_RUNS: int = 5

# Paths changed at once under one directory for the build-output banner (ui/10 E69).
BURST_PATHS: int = 20

# Values of the When select of the notifications (plan 14 section 3.3), with their one-line help.
NOTIFY_CHOICES: tuple[tuple[str, str], ...] = (
    ("change", "counted findings changed, or an error appeared or went away"),
    ("new", "new counted findings only"),
    ("always", "after every run"),
)

# Run settings that change what a run analyses (ui/04 section 2.1, analysis group).
ANALYSIS_FIELDS: tuple[str, ...] = (
    "scope", "paths", "changed_ref", "list_paths", "include", "exclude", "only", "overrides", "fail_on", "strict",
    "max_errors", "cache", "cache_dir",
)

# Run settings that change what is polled (ui/05 section 4.3).
POLLER_FIELDS: tuple[str, ...] = ("scope", "paths", "list_paths", "changed_ref", "exclude")

# Display run settings used by the exports (ui/04 section 2.1, display group).
DISPLAY_FIELDS: tuple[str, ...] = ("group_by", "top", "explain", "summary_only")


def run_setting(session: Any, name: str, default: Any = None) -> Any:
    """
        One run setting of the project (ui/04 section 2.1): a key of `session.run_settings`, or an attribute of the
        RunSettings object it holds under `settings`.

        Parameters
        ----------
        session : Any
            The ProjectSession.
        name : str
            Field name.
        default : Any
            Value when unset.

        Returns
        ----------
        Any
            The value.
    """
    try:
        from sources.ui.run_settings import current
    except ModuleNotFoundError:
        current = None
    if current is not None:
        try:
            value: Any = getattr(current(session), name, None)
        except Exception:
            value = None
        return default if value is None else value
    raw: Any = session.run_settings.get(name)
    return default if raw is None else raw


@dataclass
class RunRow:
    """
        One row of the run log (ui/05 section 9).
        (dataclass)

        Attributes
        ----------
        number : int
            Run number in the session (0 for a separator).
        started : float
            Wall-clock start.
        took : float
            Seconds.
        trigger : str
            Trigger.
        result : str
            `PASSED`, `FAILED` or `ERROR`.
        message : str
            First line of the error of an error run.
        hint : str
            Hint of the error.
        counted : int | None
            Counted findings.
        new : int | None
            New shown findings, None on the first run.
        fixed : int | None
            Fixed shown findings.
        hook : str
            `-`, `...` (running), `kill`, or the exit code.
        notified : bool
            Flag `N`.
        export_failed : bool
            Flag `E`.
        changed : tuple[str, ...]
            Paths that changed.
        new_items : list[tuple[str, str, str]]
            (code, location, message) of the new findings.
        fixed_items : list[tuple[str, str, str]]
            (code, location, message) of the fixed findings.
        notification : str
            Notification line of the details.
        hook_result : HookResult | None
            Hook of the run.
        exports : list[str]
            Export lines of the details.
        effects : RunEffects | None
            What the run asked the live job (JSON line copy).
        separator : str
            Text of a separator row.
        session : int
            Live session the row belongs to.
    """

    number: int
    started: float
    took: float = 0.0
    trigger: str = ""
    result: str = ""
    message: str = ""
    hint: str = ""
    counted: int | None = None
    new: int | None = None
    fixed: int | None = None
    hook: str = "-"
    notified: bool = False
    export_failed: bool = False
    changed: tuple[str, ...] = ()
    new_items: list[tuple[str, str, str]] = field(default_factory=list)
    fixed_items: list[tuple[str, str, str]] = field(default_factory=list)
    notification: str = ""
    hook_result: HookResult | None = None
    exports: list[str] = field(default_factory=list)
    effects: RunEffects | None = None
    separator: str = ""
    session: int = 0


@dataclass
class InFlight:
    """
        The run of the session that runs now.
        (dataclass)

        Attributes
        ----------
        number : int
            Run number.
        trigger : Trigger
            Why it runs.
        changed : tuple[str, ...]
            Changed paths.
        generation : int
            Check generation of the session (plan 17 UI-05).
        wall : float
            Wall-clock start.
        clock : float
            Monotonic start.
        job : Job | None
            The check job.
    """

    number: int
    trigger: Trigger
    changed: tuple[str, ...]
    generation: int
    wall: float
    clock: float
    job: Job | None


class EngineListener:
    """
        Forwards the calls of one live engine to the controller, and drops them once that engine is replaced.
    """

    def __init__(self, controller: "LiveController", engine_id: int) -> None:
        """
            Create the listener.

            Parameters
            ----------
            controller : LiveController
                The controller.
            engine_id : int
                Number of the engine.

            Returns
            ----------
            None
                Nothing.
        """
        self.controller: LiveController = controller
        self.engine_id: int = engine_id

    def _current(self) -> bool:
        """
            Whether the engine is still the one of the session.

            Returns
            ----------
            bool
                True when current.
        """
        return self.controller.engine_id == self.engine_id and self.controller.engine is not None

    def engine_ready(self, defaults: LiveDefaults, status: EngineStatus) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            defaults : LiveDefaults
                Values.
            status : EngineStatus
                Status.

            Returns
            ----------
            None
                Nothing.
        """
        if self._current():
            self.controller.engine_ready(defaults, status)

    def engine_due(self, changed: tuple[str, ...], trigger: Trigger) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            changed : tuple[str, ...]
                Paths.
            trigger : Trigger
                Trigger.

            Returns
            ----------
            None
                Nothing.
        """
        if self._current():
            self.controller.engine_due(changed, trigger)

    def engine_status(self, status: EngineStatus) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            status : EngineStatus
                Status.

            Returns
            ----------
            None
                Nothing.
        """
        if self._current():
            self.controller.engine_status(status)

    def engine_backoff(self, effective: float, poll_seconds: float) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            effective : float
                Interval.
            poll_seconds : float
                Poll time.

            Returns
            ----------
            None
                Nothing.
        """
        if self._current():
            self.controller.engine_backoff(effective, poll_seconds)

    def engine_hook_started(self, number: int, started: float) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            number : int
                Run.
            started : float
                Clock time.

            Returns
            ----------
            None
                Nothing.
        """
        if self.controller.engine_id == self.engine_id:
            self.controller.engine_hook_started(number, started)

    def engine_effects(self, result: EffectsResult) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            result : EffectsResult
                Result.

            Returns
            ----------
            None
                Nothing.
        """
        if self.controller.engine_id == self.engine_id:
            self.controller.engine_effects(result)

    def engine_defaults(self, defaults: LiveDefaults) -> None:
        """
            See LiveListener.

            Parameters
            ----------
            defaults : LiveDefaults
                Values.

            Returns
            ----------
            None
                Nothing.
        """
        if self._current():
            self.controller.apply_defaults(defaults)


class LiveController:
    """
        The live session in the UI thread (ui/05): states, runs through `app.run_check`, bookkeeping shared with
        `jccs watch`, toasts, banners, session fields, notifications, hook and exports. The Live pane draws it; the
        live job (LiveEngine) polls and runs the effects.

        Attributes
        ----------
        app : JccsApp
            The application.
        refresh : Callable[[], None]
            Redraws the Live pane.
        state : LiveState
            State of the session.
        rows : list[RunRow]
            Run log, newest first.
    """

    def __init__(self, app: "JccsApp", refresh: Callable[[], None]) -> None:
        """
            Create the controller (live mode off).

            Parameters
            ----------
            app : JccsApp
                The application.
            refresh : Callable[[], None]
                Redraws the Live pane.

            Returns
            ----------
            None
                Nothing.
        """
        self.app: JccsApp = app
        self.refresh: Callable[[], None] = refresh
        self.state: LiveState = LiveState.OFF
        self.engine: LiveEngine | None = None
        self.engine_id: int = 0
        self.job: Job | None = None
        self.session_number: int = 0
        self.number: int = 0
        self.rows: list[RunRow] = []
        self.older_dropped: bool = False
        self.current: InFlight | None = None
        self.pending: tuple[tuple[str, ...], Trigger] | None = None
        self.status: EngineStatus = EngineStatus()
        self.defaults: LiveDefaults | None = None
        self.touched: set[str] = set()
        self.interval: float = 0.5
        self.debounce: float = 0.2
        self.backoff: bool = True
        self.field_errors: dict[str, str] = {}
        self.notify: bool = False
        self.notify_on: str = "change"
        self.notify_line: str = ""
        self.notify_off_reason: str = ""
        self.hook_text: str = ""
        self.hook_on: bool = False
        self.hook_wanted: bool = False
        self.hook_confirmed: set[str] = set()
        self.hook_started: float | None = None
        self.hook_warned: bool = False
        self.hook_last: HookResult | None = None
        self.json_on: bool = False
        self.json_path: str = DEFAULT_JSON_PATH
        self.targets_on: bool = False
        self.targets: list[str] = []
        self.shown_before: frozenset[str] | None = None
        self.counted_before: frozenset[str] | None = None
        self.last_error: bool = False
        self.last_passed: bool | None = None
        self.last_good: int | None = None
        self.previous_items: dict[str, tuple[str, str, str]] = {}
        self.error_since: float | None = None
        self.error_text: str = ""
        self.error_config: bool = False
        self.hook_failing: bool = False
        self.notify_failing: bool = False
        self.export_failing: set[str] = set()
        self.last_toast: tuple[float, str] | None = None
        self.user_paused: bool = False
        self.auto_pauses: set[str] = set()
        self.paused_since: float | None = None
        self.path_streaks: dict[str, int] = {}
        self.warning: str = ""
        self.session_excludes: list[str] = []
        self.analysis_key: tuple[Any, ...] | None = None
        self.poller_key: tuple[Any, ...] | None = None
        self.warning_path: str = ""
        self._keep_live: bool = False
        self._starting_run: bool = False
        self._cleared_config: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: int | None = None

    # ------------------------------------------------------------------ helpers

    @property
    def active(self) -> bool:
        """
            Whether a live session exists.

            Returns
            ----------
            bool
                True unless OFF.
        """
        return self.state is not LiveState.OFF

    @property
    def paused(self) -> bool:
        """
            Whether polling is paused (by `p`, a suspend or a tree-changing job).

            Returns
            ----------
            bool
                True when paused.
        """
        return self.user_paused or bool(self.auto_pauses)

    def post(self, callback: Callable[[], None]) -> None:
        """
            Run a callback in the UI thread, from the live job or from the UI thread itself.

            Parameters
            ----------
            callback : Callable[[], None]
                The callback.

            Returns
            ----------
            None
                Nothing.
        """
        if self._loop is None or self._loop.is_closed():
            return
        if threading.get_ident() == self._thread:
            self.app.call_later(callback)
            return
        try:
            self._loop.call_soon_threadsafe(callback)
        except RuntimeError:
            pass

    def bind_loop(self) -> None:
        """
            Remember the event loop of the UI thread (pane mount).

            Returns
            ----------
            None
                Nothing.
        """
        self._loop = asyncio.get_running_loop()
        self._thread = threading.get_ident()

    def _root(self) -> Path | None:
        """
            Project root.

            Returns
            ----------
            Path | None
                The root.
        """
        return self.app.session.root

    def spec(self) -> PollerSpec:
        """
            What the session polls, from the run settings (ui/05 section 4.3).

            Returns
            ----------
            PollerSpec
                The spec.
        """
        session: Any = self.app.session
        root: Path = session.root
        scope: str = str(run_setting(session, "scope", "whole"))
        targets: tuple[Path, ...] = ()
        if scope == "paths":
            targets = tuple(root / Path(str(path)) for path in run_setting(session, "paths", ()))
        elif scope == "list":
            targets = tuple(root / Path(str(path)) for path in run_setting(session, "list_paths", ()))
        exclude: tuple[str, ...] = tuple(str(item) for item in run_setting(session, "exclude", ())) + tuple(self.session_excludes)
        return PollerSpec(root, session.config_file, targets, exclude, scope == "changed")

    def _keys(self) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        """
            Analysis and poller run settings, to see what changed.

            Returns
            ----------
            tuple[tuple[Any, ...], tuple[Any, ...]]
                The two keys.
        """
        session: Any = self.app.session
        return (tuple(repr(run_setting(session, name)) for name in ANALYSIS_FIELDS),
                tuple(repr(run_setting(session, name)) for name in POLLER_FIELDS))

    def live_argv(self) -> tuple[str, ...]:
        """
            Command line of a live run: the run settings, never a fix, never recorded (UIL-02, FIX-11).

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = [token for token in self.app.check_argv() if token not in NEVER_IN_LIVE]
        if "--no-history" not in argv:
            argv.append("--no-history")
        return tuple(argv)

    def _display(self) -> dict[str, Any]:
        """
            Display run settings used by the exports.

            Returns
            ----------
            dict[str, Any]
                The values.
        """
        return {name: run_setting(self.app.session, name) for name in DISPLAY_FIELDS}

    def live_toast(self, text: str, severity: str = "information", action: Callable[[], Any] | None = None) -> None:
        """
            A live toast (UIL-16): the drawer keeps every one; on screen, a newer one replaces the previous live toast
            shown less than TOAST_GAP seconds ago.

            Parameters
            ----------
            text : str
                Text.
            severity : str
                Severity.
            action : Callable[[], Any] | None
                What a click does.

            Returns
            ----------
            None
                Nothing.
        """
        now: float = self.app.clock()
        if self.last_toast is not None and now - self.last_toast[0] < TOAST_GAP:
            for shown in list(getattr(self.app, "_notifications", ())):
                if getattr(shown, "message", None) == self.last_toast[1]:
                    try:
                        self.app._unnotify(shown)  # type: ignore[attr-defined]
                    except Exception:
                        pass
        self.last_toast = (now, text)
        self.app.toast(text, severity, action)

    def _set_state(self, state: LiveState) -> None:
        """
            Change the state and redraw.

            Parameters
            ----------
            state : LiveState
                New state.

            Returns
            ----------
            None
                Nothing.
        """
        self.state = state
        self._publish()

    def _idle_state(self) -> LiveState:
        """
            State without a run in flight.

            Returns
            ----------
            LiveState
                PAUSED, DEBOUNCE or IDLE.
        """
        if self.paused:
            return LiveState.PAUSED
        return LiveState.DEBOUNCE if self.status.debouncing else LiveState.IDLE

    def header_label(self) -> str:
        """
            Text of the header part (ui/05 section 2.2): `live`, `live paused`, `live error`, with a spinner while a
            run runs.

            Returns
            ----------
            str
                The text.
        """
        label: str = "live"
        if self.state is LiveState.PAUSED:
            label = "live paused"
        elif self.last_error:
            label = "live error"
        if self.state is LiveState.RUNNING:
            spinner: str = self.app.symbols["spinner"]
            label += " " + spinner[int(self.app.clock() * 10) % len(spinner)]
        return label

    def _publish(self) -> None:
        """
            Redraw the pane and the shell; the header reads `session.live` and `session.extra["live.label"]`.

            Returns
            ----------
            None
                Nothing.
        """
        self.app.session.extra["live.label"] = self.header_label() if self.active else ""
        self.app.session.extra["live.state"] = self.state.value
        try:
            self.refresh()
            self.app.refresh_shell()
        except NoMatches:
            pass

    # ------------------------------------------------------------------ start and stop

    def toggle(self) -> None:
        """
            `w`, the header part and the Start/Stop button (UIL-04).

            Returns
            ----------
            None
                Nothing.
        """
        if self.active:
            self.stop()
            return
        if self.app.session.live and self._root() is None:
            self.app.session.live = False
            self.app.broadcast(EVENT_LIVE)
            return
        self.start()

    def start(self) -> bool:
        """
            Start a session on the open project; the first run starts as soon as the first snapshot is taken.

            Returns
            ----------
            bool
                Whether it started.
        """
        if self.active:
            return True
        root: Path | None = self._root()
        if root is None:
            self.app.toast("Live mode needs an open project: open one in Projects.", "warning")
            return False
        self.session_number += 1
        self.number = 0
        self.current = None
        self.pending = None
        self.shown_before = None
        self.counted_before = None
        self.last_error = False
        self.last_passed = None
        self.last_good = None
        self.previous_items = {}
        self.error_since = None
        self.hook_failing = False
        self.notify_failing = False
        self.export_failing = set()
        self.path_streaks = {}
        self.warning = ""
        self.user_paused = False
        self.auto_pauses = set()
        self.status = EngineStatus()
        self.analysis_key, self.poller_key = self._keys()
        self.engine_id += 1
        engine: LiveEngine = self.app.backend.live.engine(self.spec(), EngineListener(self, self.engine_id), self.post,  # type: ignore[arg-type]
                                                          interval=self.interval, debounce=self.debounce, backoff=self.backoff,
                                                          clock=self.app.clock)
        self.engine = engine
        argv, _ = self.command_line()
        job: Job | None = self.app.submit(JobSpec(JobKind.LIVE, "Live mode", tuple(argv), engine.run, cwd=root, on_done=self._job_done))
        if job is None:
            self.engine = None
            return False
        self.job = job
        if self.json_on and self.field_errors.get("json") is None:
            engine.open_json(root / self.json_path)
        self.app.session.live = True
        self._set_state(LiveState.STARTING)
        self.app.broadcast(EVENT_LIVE)
        return True

    def stop(self, *, keep_live: bool = False) -> None:
        """
            Stop the session (ui/05 section 4.1): polling ends, a running check ends and is shown, a running hook is
            waited for, the JSON lines file gets its `stop` line.

            Parameters
            ----------
            keep_live : bool
                Whether live mode stays wanted (project switch, waiting for a project).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active:
            self.app.session.live = keep_live and self.app.session.live
            return
        engine: LiveEngine | None = self.engine
        self._keep_live = keep_live
        if engine is not None:
            engine.stop()
            if engine.hook_running:
                self._set_state(LiveState.STOPPING)
                return
        self._finalize(keep_live)

    def _finalize(self, keep_live: bool) -> None:
        """
            End of a session: separator row, state OFF.

            Parameters
            ----------
            keep_live : bool
                Whether live mode stays wanted.

            Returns
            ----------
            None
                Nothing.
        """
        if self.state is LiveState.OFF:
            return
        runs: int = self.number
        self._add_row(RunRow(0, self.app.wall_clock(), separator=f"session stopped at {clock_time(self.app.wall_clock())}, {plural(runs, 'run')}",
                             session=self.session_number))
        self.engine = None
        self.engine_id += 1
        self.job = None
        self.current = None
        self.pending = None
        self.hook_started = None
        self.state = LiveState.OFF
        self.app.session.live = keep_live
        self._publish()
        self.app.broadcast(EVENT_LIVE)

    def _job_done(self, job: Job) -> None:
        """
            End of the live job: after `Stop`, a cancel from the Jobs panel, or an exception (ui/05 section 11).

            Parameters
            ----------
            job : Job
                The live job.

            Returns
            ----------
            None
                Nothing.
        """
        if job is not self.job:
            return
        keep: bool = self._keep_live if self.state is LiveState.STOPPING else False
        failed: bool = job.state is JobState.FAILED
        self._finalize(keep)
        if failed:
            reason: str = str(job.error) if job.error is not None else f"exit {int(job.exit_code or 1)}"
            self.app.show_error("Live mode stopped", f"Live mode stopped: {reason}", "Press w to start it again.", log=True)

    # ------------------------------------------------------------------ runs

    def run_now(self) -> None:
        """
            `r` and `Run now` while live (ui/05 section 5.1): run at once (the debounce is dropped), or queue one run
            after the current one; while paused, one run and the session stays paused.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active:
            self.app.run_check()
            return
        if self.state is LiveState.STARTING:
            return
        self.request_run(Trigger.MANUAL, rebase=True)

    def request_run(self, trigger: Trigger, changed: tuple[str, ...] = (), *, rebase: bool = False) -> None:
        """
            Start a live run, or keep one pending run when a run is in flight (plan 14 section 2.4, ui/10 E78).

            Parameters
            ----------
            trigger : Trigger
                Why it runs.
            changed : tuple[str, ...]
                Changed paths.
            rebase : bool
                Whether the files now become the poll reference (runs the poller did not ask for).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active or self.state is LiveState.STOPPING:
            return
        if self.current is not None:
            if self.pending is None:
                self.pending = (changed, trigger)
            else:
                self.pending = (tuple(sorted(set(self.pending[0]) | set(changed))), self.pending[1])
            self._publish()
            return
        session: Any = self.app.session
        self._cleared_config = session.config_error
        session.config_error = None
        self._starting_run = True
        try:
            job: Job | None = self.app.run_check(self.live_argv(), reason="live")
        finally:
            self._starting_run = False
        if job is None:
            session.config_error = self._cleared_config
            self._cleared_config = None
            return
        self.number += 1
        self.current = InFlight(self.number, trigger, changed, session.generation, self.app.wall_clock(), self.app.clock(), job)
        if rebase and self.engine is not None:
            self.engine.rebase()
        self._set_state(LiveState.RUNNING)

    def _external_run(self) -> None:
        """
            A check started that the session did not ask for (`r` outside live, a write, the console): it is the
            live run of its trigger (ui/05 section 5.2, UIL-14).

            Returns
            ----------
            None
                Nothing.
        """
        checks: list[Job] = [job for job in self.app.jobs.jobs if job.kind is JobKind.CHECK]
        job: Job | None = max(checks, key=lambda item: item.id) if checks else None
        if self.current is not None:
            self.number = self.current.number - 1
        trigger: Trigger = Trigger.WRITE if job is not None and "(write)" in job.title else Trigger.MANUAL
        if self.number == 0 and self.state is LiveState.STARTING:
            trigger = Trigger.START
        self.number += 1
        self.current = InFlight(self.number, trigger, (), self.app.session.generation, self.app.wall_clock(), self.app.clock(), job)
        if self.engine is not None:
            self.engine.rebase()
        if self.state is not LiveState.STARTING:
            self._set_state(LiveState.RUNNING)

    def _run_ended(self, ok: bool) -> None:
        """
            A check of the session ended: bookkeeping, row, toasts, effects, then the pending run.

            Parameters
            ----------
            ok : bool
                Whether a report came (else an error run).

            Returns
            ----------
            None
                Nothing.
        """
        flight: InFlight | None = self.current
        if flight is None:
            return
        self.current = None
        if not ok and flight.job is not None and flight.job.state is JobState.CANCELLED:
            self.number = flight.number - 1
            if self._cleared_config is not None and self.app.session.config_error is None:
                self.app.session.config_error = self._cleared_config
            self._cleared_config = None
            self._after_run()
            return
        cleared: str | None = self._cleared_config
        self._cleared_config = None
        if ok:
            self._finish_success(flight)
            if cleared is not None:
                self.app.call_later(lambda: self.app.broadcast(EVENT_CONFIG))
        else:
            self._finish_error(flight)
        self._after_run()

    def _after_run(self) -> None:
        """
            Back to IDLE or PAUSED, then the pending run.

            Returns
            ----------
            None
                Nothing.
        """
        if self.state is LiveState.RUNNING:
            self.state = self._idle_state()
        self._publish()
        if self.pending is not None and self.active:
            changed, trigger = self.pending
            self.pending = None
            self.request_run(trigger, changed)

    def _items(self, analysed: Any, wanted: frozenset[str] | set[str]) -> dict[str, tuple[str, str, str]]:
        """
            (code, location, message) of the diagnostics of some fingerprints.

            Parameters
            ----------
            analysed : Any
                The report.
            wanted : frozenset[str] | set[str]
                Fingerprints.

            Returns
            ----------
            dict[str, tuple[str, str, str]]
                By fingerprint.
        """
        items: dict[str, tuple[str, str, str]] = {}
        for item in analysed.result.diagnostics:
            if item.fingerprint in wanted:
                items[item.fingerprint] = (item.code, f"{item.location.path}:{item.location.line}:{item.location.column}", item.message)
        return items

    def _finish_success(self, flight: InFlight) -> None:
        """
            Bookkeeping of a run with a report (plan 14 sections 2.6, 3.3, 2.9; ui/05 sections 9, 10, 12).

            Parameters
            ----------
            flight : InFlight
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.app.session
        analysed: Any = session.analysed
        backend: Any = self.app.backend.live
        min_severity: Any = run_setting(session, "min_severity", "info")
        shown, counted = backend.references(analysed, min_severity)
        first: bool = self.shown_before is None
        new, fixed = backend.new_and_fixed(self.shown_before, shown)
        exit_code: int = int(analysed.exit_code)
        passed: bool = exit_code == 0
        items: dict[str, tuple[str, str, str]] = self._items(analysed, shown)
        new_set: frozenset[str] = frozenset() if first else shown - (self.shown_before or frozenset())
        gone: frozenset[str] = frozenset() if first else (self.shown_before or frozenset()) - shown
        row: RunRow = RunRow(flight.number, flight.wall, self.app.clock() - flight.clock, flight.trigger.value,
                             "PASSED" if passed else "FAILED", counted=len(counted), new=None if first else new,
                             fixed=None if first else fixed, changed=flight.changed, session=self.session_number,
                             new_items=[items[key] for key in sorted(new_set, key=lambda key: items[key][1])],
                             fixed_items=[self.previous_items[key] for key in sorted(gone, key=lambda key: self.previous_items.get(key, ("", "", ""))[1]) if key in self.previous_items])
        notification: tuple[str, str, bool] | None = None
        if self.notify and self.app.backend.live.notify.enabled:
            notification = backend.notification(session.root, self.notify_on, flight.number, self.counted_before, counted,
                                                self.last_error, self.last_passed, exit_code, None)
        hook: str | None = self.hook_text if self.hook_active() and backend.hook_runs(exit_code) else None
        row.hook = "..." if hook is not None else "-"
        row.notification = f"{notification[1]} (pending)" if notification is not None else ""
        self._toasts_success(analysed, counted, passed, first)
        self.shown_before = shown
        self.counted_before = counted
        self.last_error = False
        self.last_passed = passed
        self.last_good = flight.number
        self.previous_items = items
        self.error_since = None
        session.extra["live.new"] = new_set
        session.extra["live.new_at"] = self.app.clock()
        effects: RunEffects = RunEffects(flight.number, flight.wall, row.took, flight.changed, analysed.exit_code, new, fixed, analysed,
                                         _severity(min_severity), self._display(), None, self._json_target(), self._target_list(),
                                         notification, hook, backend.hook_variables(exit_code, len(counted), new, fixed), session.root)
        row.effects = effects
        self._add_row(row)
        self._continuous(flight)
        if self.engine is not None:
            self.engine.add_effects(effects)

    def _finish_error(self, flight: InFlight) -> None:
        """
            An error run (ui/05 section 11): row, banner, toast once per streak, `error` JSON line, notification by its
            trigger, no hook, report files kept.

            Parameters
            ----------
            flight : InFlight
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.app.session
        backend: Any = self.app.backend.live
        message, hint = _error_lines(session.check_error or "The check failed.")
        exit_code: int = session.last_exit_code if session.last_exit_code is not None else 1
        row: RunRow = RunRow(flight.number, flight.wall, self.app.clock() - flight.clock, flight.trigger.value, "ERROR",
                             message=message, hint=hint, changed=flight.changed, session=self.session_number)
        notification: tuple[str, str, bool] | None = None
        if self.notify and self.app.backend.live.notify.enabled:
            notification = backend.notification(session.root, self.notify_on, flight.number, self.counted_before, None,
                                                self.last_error, self.last_passed, exit_code, message)
        row.notification = f"{notification[1]} (pending)" if notification is not None else ""
        if not self.last_error:
            self.error_since = self.app.wall_clock()
            self.live_toast(f"Live run failed: {message}", "error")
            if self.global_bell():
                self.app.bell()
        self.last_error = True
        self.error_text = message
        self.error_config = exit_code == 3
        effects: RunEffects = RunEffects(flight.number, flight.wall, row.took, flight.changed, backend_exit(exit_code), 0, 0, None,
                                         _severity("info"), self._display(), message, self._json_target(), (), notification, None, {},
                                         session.root)
        row.effects = effects
        self._add_row(row)
        if self.engine is not None:
            self.engine.add_effects(effects)

    def global_bell(self) -> bool:
        """
            Whether `[ui] bell` is on.

            Returns
            ----------
            bool
                True when the bell rings.
        """
        return bool(getattr(self.app.global_info.config.ui, "bell", False))

    def _toasts_success(self, analysed: Any, counted: frozenset[str], passed: bool, first: bool) -> None:
        """
            Toasts of a successful run (ui/05 section 12).

            Parameters
            ----------
            analysed : Any
                The report.
            counted : frozenset[str]
                Counted fingerprints.
            passed : bool
                Verdict.
            first : bool
                Whether it is the first run of the session.

            Returns
            ----------
            None
                Nothing.
        """
        if self.last_error and self.error_since is not None:
            self.live_toast(f"Live runs work again: {'PASSED' if passed else f'FAILED {len(counted)}'}", "information")
            return
        if self.last_passed is True and not passed:
            self.live_toast(f"Now FAILED: {plural(len(counted), 'finding')}", "error")
            return
        if self.last_passed is False and passed:
            self.live_toast("PASSED", "information")
            return
        if first or self.counted_before is None or self.app.active_tab == "live":
            return
        added: frozenset[str] = counted - self.counted_before
        removed: frozenset[str] = self.counted_before - counted
        if added:
            codes: Counter[str] = Counter(item.code for item in analysed.result.diagnostics if item.fingerprint in added)
            listed: str = ", ".join(f"{code} x{count}" if count > 1 else code for code, count in sorted(codes.items(), key=lambda pair: (-pair[1], pair[0])))
            self.live_toast(f"{plural(len(added), 'new finding')}: {listed}", "warning", self.open_live_new)
        elif removed:
            self.live_toast(f"{plural(len(removed), 'finding')} fixed", "information")

    def open_live_new(self) -> None:
        """
            Click on a new-findings toast: Findings with the `live new` filter (UIL-16).

            Returns
            ----------
            None
                Nothing.
        """
        self.app.session.extra["live.filter"] = True
        self.app.show_tab("findings")

    def _continuous(self, flight: InFlight) -> None:
        """
            Banners of continuous changes and build output (ui/10 E68, E69).

            Parameters
            ----------
            flight : InFlight
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        if flight.trigger not in (Trigger.CHANGE, Trigger.CONFIG, Trigger.RESUME):
            self.path_streaks = {}
            return
        self.path_streaks = {path: self.path_streaks.get(path, 0) + 1 for path in flight.changed}
        looping: list[str] = sorted(path for path, count in self.path_streaks.items() if count >= CONTINUOUS_RUNS)
        if looping:
            self.warning = (f"{looping[0]} changed before each of the last {CONTINUOUS_RUNS} runs: live mode checks continuously. "
                            "Exclude it, or raise the debounce.")
            self.warning_path = looping[0]
            return
        directories: Counter[str] = Counter(str(Path(path).parent) for path in flight.changed if "/" in path)
        burst: list[tuple[str, int]] = [(directory, count) for directory, count in directories.most_common(1) if count >= BURST_PATHS]
        if burst:
            directory, count = burst[0]
            self.warning = (f"{directory}/ changed {count} files at once: it looks like build output. "
                            f"Exclude {directory}/ so live mode ignores it.")
            self.warning_path = directory + "/"

    def _json_target(self) -> Path | None:
        """
            JSON lines file of the session, None when off.

            Returns
            ----------
            Path | None
                Absolute path.
        """
        root: Path | None = self._root()
        if not self.json_on or root is None or self.field_errors.get("json"):
            return None
        return root / self.json_path

    def _target_list(self) -> tuple[str, ...]:
        """
            Report targets of the session, empty when off.

            Returns
            ----------
            tuple[str, ...]
                `FORMAT:PATH` values.
        """
        return tuple(self.targets) if self.targets_on and not self.field_errors.get("targets") else ()

    def _add_row(self, row: RunRow) -> None:
        """
            Add a row to the run log, newest first, at most RUN_LOG_LIMIT rows.

            Parameters
            ----------
            row : RunRow
                The row.

            Returns
            ----------
            None
                Nothing.
        """
        self.rows.insert(0, row)
        if len(self.rows) > RUN_LOG_LIMIT:
            del self.rows[RUN_LOG_LIMIT:]
            self.older_dropped = True

    def row_of(self, number: int, session: int | None = None) -> RunRow | None:
        """
            Row of a run of a session.

            Parameters
            ----------
            number : int
                Run number.
            session : int | None
                Session (default: the current one).

            Returns
            ----------
            RunRow | None
                The row.
        """
        wanted: int = self.session_number if session is None else session
        return next((row for row in self.rows if row.number == number and row.session == wanted and not row.separator), None)

    # ------------------------------------------------------------------ engine events

    def engine_ready(self, defaults: LiveDefaults, status: EngineStatus) -> None:
        """
            STARTING is over: initial values, then the first run (trigger `start`).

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
        self.status = status
        self.apply_defaults(defaults)
        if self.state is LiveState.STARTING:
            self.state = LiveState.IDLE
        if self.current is not None:
            if self.current.number == 1:
                self.current.trigger = Trigger.START
            self._set_state(LiveState.RUNNING)
            return
        if self.number == 0:
            self.request_run(Trigger.START)
        self._publish()

    def apply_defaults(self, defaults: LiveDefaults) -> None:
        """
            `[watch]` values read (start, configuration event): fields the user did not change follow them.

            Parameters
            ----------
            defaults : LiveDefaults
                Values.

            Returns
            ----------
            None
                Nothing.
        """
        first: bool = self.defaults is None
        self.defaults = defaults
        if "interval" not in self.touched and self.interval != defaults.interval:
            self.interval = defaults.interval
            if self.engine is not None:
                self.engine.set_interval(self.interval)
        if "debounce" not in self.touched and self.debounce != defaults.debounce:
            self.debounce = defaults.debounce
            if self.engine is not None:
                self.engine.set_debounce(self.debounce)
        if "notify_on" not in self.touched:
            self.notify_on = defaults.notify_on.value
        if "notify" not in self.touched and self.notify != defaults.notify:
            self.set_notify(defaults.notify, user=False, warn=first)
        self._publish()

    def engine_due(self, changed: tuple[str, ...], trigger: Trigger) -> None:
        """
            The poller asks for a run.

            Parameters
            ----------
            changed : tuple[str, ...]
                Changed paths.
            trigger : Trigger
                Trigger.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active or (self.paused and trigger is not Trigger.RESUME):
            return
        self.request_run(trigger, changed)

    def engine_status(self, status: EngineStatus) -> None:
        """
            A poll ended: state DEBOUNCE or IDLE, poll time, slow-poll banner (ui/10 E70).

            Parameters
            ----------
            status : EngineStatus
                The status.

            Returns
            ----------
            None
                Nothing.
        """
        self.status = status
        if self.state in (LiveState.IDLE, LiveState.DEBOUNCE):
            self.state = self._idle_state()
        self._publish()

    def engine_backoff(self, effective: float, poll_seconds: float) -> None:
        """
            Auto back-off raised the interval (ui/05 section 4.5).

            Parameters
            ----------
            effective : float
                New effective interval.
            poll_seconds : float
                Last poll.

            Returns
            ----------
            None
                Nothing.
        """
        self.live_toast(f"Live polling slowed to {effective:g} s: one poll takes {int(round(poll_seconds * 1000))} ms", "information")

    def engine_hook_started(self, number: int, started: float) -> None:
        """
            The hook of a run started: `Hook running 12 s` and `Kill`.

            Parameters
            ----------
            number : int
                Run.
            started : float
                Clock time.

            Returns
            ----------
            None
                Nothing.
        """
        self.hook_started = started
        self.hook_warned = False
        self._publish()

    def engine_effects(self, result: EffectsResult) -> None:
        """
            The effects of a run ended: Hook column, flags, details, toasts of failures (ui/05 sections 6 to 8, 12).

            Parameters
            ----------
            result : EffectsResult
                What happened.

            Returns
            ----------
            None
                Nothing.
        """
        self.hook_started = None
        row: RunRow | None = self.row_of(result.number)
        if row is not None:
            self._notified(row, result.notification)
            self._hooked(row, result.hook)
            row.export_failed = bool(result.export_failures)
            row.exports = [f"written: {path}" for path in result.exports] + [f"not written: {path}: {reason}" for path, reason in result.export_failures]
        for path, reason in result.export_failures:
            if path not in self.export_failing:
                self.export_failing.add(path)
                self.live_toast(f"Report not written: {path}: {reason}", "warning")
        self.export_failing &= {path for path, _ in result.export_failures} | set()
        if self.state is LiveState.STOPPING:
            self._finalize(self._keep_live)
            return
        self._publish()

    def _notified(self, row: RunRow, result: NotifyResult | None) -> None:
        """
            Notification part of a run.

            Parameters
            ----------
            row : RunRow
                The row.
            result : NotifyResult | None
                The result.

            Returns
            ----------
            None
                Nothing.
        """
        if result is None:
            return
        body: str = row.notification.removesuffix(" (pending)")
        if result.sent:
            row.notified = True
            row.notification = f"sent: {body}"
            self.notify_line = f"last: {clock_time(self.app.wall_clock())}  {body}"
            self.notify_failing = False
        elif result.problem is not None and not result.dropped:
            row.notification = f"failed: {result.problem}"
            self.notify_line = f"last: {clock_time(self.app.wall_clock())}  failed: {result.problem}"
            if not self.notify_failing:
                self.notify_failing = True
                self.live_toast(f"Notification failed: {result.problem}", "warning")
            if result.turned_off:
                self.notify = False
                self.notify_off_reason = f"Turned off after 3 failures: {result.problem}"
                self.live_toast("Desktop notifications turned off after 3 failures", "warning")
        else:
            row.notification = f"not sent (rate limit): {body}" if result.problem is None else f"not sent: {result.problem}"

    def _hooked(self, row: RunRow, result: HookResult | None) -> None:
        """
            Hook part of a run (ui/05 section 7.2, ui/10 E73 to E75).

            Parameters
            ----------
            row : RunRow
                The row.
            result : HookResult | None
                The result.

            Returns
            ----------
            None
                Nothing.
        """
        if result is None:
            if row.hook == "...":
                row.hook = "-"
            return
        row.hook_result = result
        self.hook_last = result
        if result.start_error is not None:
            row.hook = "-"
            self.hook_on = False
            self.live_toast(f"Hook could not start: {result.start_error}", "error")
            return
        row.hook = "kill" if result.killed else str(result.exit_code)
        if result.exit_code != 0 and not result.killed:
            if not self.hook_failing:
                self.live_toast(f"Hook exited with {result.exit_code}", "warning")
            self.hook_failing = True
        elif result.exit_code == 0:
            self.hook_failing = False

    def tick(self) -> None:
        """
            Once a second (UI thread): hook running time and the 30 s warning (ui/10 E75), header spinner.

            Returns
            ----------
            None
                Nothing.
        """
        if self.hook_started is not None and not self.hook_warned and self.app.clock() - self.hook_started >= HOOK_LONG:
            self.hook_warned = True
            self.live_toast("The hook has run for 30 s: live mode waits for it. Stop it with Kill in Live > Hook.", "warning")
        if self.active:
            self._publish()

    # ------------------------------------------------------------------ session events

    def on_session_event(self, event: str) -> None:
        """
            Session events (ui/02 section 7).

            Parameters
            ----------
            event : str
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.app.session
        if event == EVENT_PROJECT:
            wanted: bool = session.live or self.active
            if self.active:
                self.stop(keep_live=wanted)
            session.live = wanted
            if wanted and session.root is not None:
                self.start()
            self._publish()
            return
        if not self.active:
            return
        if event == EVENT_CHECK_STARTED:
            if self._starting_run:
                return
            if self.current is None or self.current.generation != session.generation:
                self._external_run()
            return
        if event in (EVENT_REPORT, EVENT_CHECK_FAILED):
            if self.current is not None and self.current.generation == session.generation:
                self._run_ended(event == EVENT_REPORT)
            return
        if event == EVENT_RUN_SETTINGS:
            analysis, poller = self._keys()
            if analysis == self.analysis_key and poller == self.poller_key:
                return
            if poller != self.poller_key and self.engine is not None:
                self.engine.rebuild(self.spec())
            self.analysis_key, self.poller_key = analysis, poller
            self.request_run(Trigger.SETTINGS, rebase=True)
            return
        if event == EVENT_CONFIG and self.engine is not None:
            self.engine.reload_defaults()

    def on_job(self, job: Job) -> None:
        """
            Jobs that pause or stop the session (ui/05 section 5.3): maintenance and init pause it and resume with a
            new snapshot and a run; an update stops it.

            Parameters
            ----------
            job : Job
                A job that changed.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active or job is self.job:
            return
        if job.kind is JobKind.UPDATE and job.state is JobState.RUNNING:
            self.stop()
            return
        tree_changing: bool = job.kind is JobKind.MAINTENANCE or job.argv[:1] == ("init",)
        if not tree_changing:
            return
        key: str = f"job:{job.id}"
        if job.state is JobState.RUNNING and key not in self.auto_pauses:
            self.pause_for(key)
        elif job.finished and key in self.auto_pauses:
            self.resume_from(key, rebase=True)

    # ------------------------------------------------------------------ pause

    def toggle_pause(self) -> None:
        """
            `p` and the Pause/Resume button (UIL-07).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active:
            self.app.toast("Live mode is off: w starts it.", "information")
            return
        if self.user_paused:
            self.user_paused = False
            if not self.auto_pauses:
                self._resume(rebase=False)
            self._publish()
            return
        self.user_paused = True
        self._pause()

    def pause_for(self, reason: str) -> None:
        """
            Automatic pause (suspend, tree-changing job).

            Parameters
            ----------
            reason : str
                Key of the reason.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active:
            return
        was: bool = self.paused
        self.auto_pauses.add(reason)
        if not was:
            self._pause()

    def resume_from(self, reason: str, *, rebase: bool = False) -> None:
        """
            End of an automatic pause.

            Parameters
            ----------
            reason : str
                Key of the reason.
            rebase : bool
                Whether the files changed under the session (new snapshot and a run, trigger `resume`).

            Returns
            ----------
            None
                Nothing.
        """
        if reason not in self.auto_pauses:
            return
        self.auto_pauses.discard(reason)
        if self.paused:
            return
        self._resume(rebase=rebase)
        if rebase:
            self.request_run(Trigger.RESUME)

    def _pause(self) -> None:
        """
            Stop polling, keep the snapshot.

            Returns
            ----------
            None
                Nothing.
        """
        self.paused_since = self.app.wall_clock()
        if self.engine is not None:
            self.engine.pause()
        if self.current is None and self.state is not LiveState.STARTING:
            self.state = LiveState.PAUSED
        self._publish()

    def _resume(self, *, rebase: bool) -> None:
        """
            Poll again at once.

            Parameters
            ----------
            rebase : bool
                Whether a new snapshot is the reference.

            Returns
            ----------
            None
                Nothing.
        """
        self.paused_since = None
        if self.engine is not None:
            self.engine.resume(rebase)
        if self.current is None and self.state is LiveState.PAUSED:
            self.state = LiveState.IDLE
        self._publish()

    # ------------------------------------------------------------------ session fields

    def set_interval(self, text: str) -> str | None:
        """
            Interval field (W1): a valid value applies at the next poll; an invalid one keeps the previous value.

            Parameters
            ----------
            text : str
                Typed value.

            Returns
            ----------
            str | None
                The field error, None when valid.
        """
        return self._set_seconds("interval", text, INTERVAL_RANGE, "0.1 to 10 seconds")

    def set_debounce(self, text: str) -> str | None:
        """
            Debounce field (W2).

            Parameters
            ----------
            text : str
                Typed value.

            Returns
            ----------
            str | None
                The field error, None when valid.
        """
        return self._set_seconds("debounce", text, DEBOUNCE_RANGE, "0 to 5 seconds")

    def _set_seconds(self, name: str, text: str, bounds: tuple[float, float], message: str) -> str | None:
        """
            Set a seconds field.

            Parameters
            ----------
            name : str
                `interval` or `debounce`.
            text : str
                Typed value.
            bounds : tuple[float, float]
                Range.
            message : str
                Field error.

            Returns
            ----------
            str | None
                The error, None when valid.
        """
        try:
            value: float = float(text.strip())
        except ValueError:
            value = -1.0
        if not bounds[0] <= value <= bounds[1]:
            self.field_errors[name] = message
            self._publish()
            return message
        self.field_errors.pop(name, None)
        self.touched.add(name)
        setattr(self, name, value)
        if self.engine is not None:
            (self.engine.set_interval if name == "interval" else self.engine.set_debounce)(value)
        self._publish()
        return None

    def set_backoff(self, enabled: bool) -> None:
        """
            Auto back-off switch.

            Parameters
            ----------
            enabled : bool
                New value.

            Returns
            ----------
            None
                Nothing.
        """
        self.backoff = enabled
        if self.engine is not None:
            self.engine.set_backoff(enabled)
        self._publish()

    def differs(self, name: str) -> bool:
        """
            Whether a session value differs from `[watch]` (the `*` marker).

            Parameters
            ----------
            name : str
                `interval`, `debounce`, `notify`, `notify_on`.

            Returns
            ----------
            bool
                True when it differs.
        """
        if self.defaults is None:
            return False
        reference: Any = getattr(self.defaults, name)
        value: Any = getattr(self, name)
        if name == "notify_on":
            return str(value) != str(getattr(reference, "value", reference))
        return value != reference

    def save_values(self) -> list[tuple[str, str, str]]:
        """
            `[watch]` keys `Save to [watch]` writes: the session values that differ.

            Returns
            ----------
            list[tuple[str, str, str]]
                (section, key, value).
        """
        values: list[tuple[str, str, str]] = []
        for name in ("interval", "debounce", "notify", "notify_on"):
            if self.differs(name):
                value: Any = getattr(self, name)
                text: str = ("true" if value else "false") if isinstance(value, bool) else f"{value:g}" if isinstance(value, float) else str(value)
                values.append(("watch", name, text))
        return values

    def save_to_watch(self) -> None:
        """
            `Ctrl+W`: preview then write the differing values to `[watch]` of the project configuration (UIL-05).

            Returns
            ----------
            None
                Nothing.
        """
        defaults: LiveDefaults | None = self.defaults
        if defaults is None:
            self.app.toast("Start live mode first: the [watch] values are read when it starts.", "information")
            return
        if defaults.save_reason:
            self.app.toast(defaults.save_reason, "warning")
            return
        values: list[tuple[str, str, str]] = self.save_values()
        if not values:
            self.app.toast("Nothing to save: the session values are those of [watch].", "information")
            return
        assert defaults.config_path is not None
        self.write_config(defaults.config_path, list(values), "Save")

    def write_config(self, path: Path, values: list[tuple[str, str, Any]], verb: str) -> None:
        """
            Preview a configuration change in a read job, then write it in a config-write job (UI-08).

            Parameters
            ----------
            path : Path
                Configuration file.
            values : list[tuple[str, str, Any]]
                (section, key, value).
            verb : str
                Label of the confirm button.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.console.runner import RELOAD_PROJECT
        from sources.ui.modals.tools import DiffPreviewModal, Hunk

        backend: Any = self.app.backend.live
        root: Path | None = self._root()
        shown: str = str(path.relative_to(root)) if root is not None and path.is_relative_to(root) else str(path)

        def preview(context: Any) -> JobResult:
            return JobResult(result=backend.config_edit(path, values))

        def written(job: Job) -> None:
            if job.state is JobState.DONE:
                self.app.toast(f"{shown} saved", "information")
            else:
                self.app.show_error(f"{shown} not saved", str(job.error) if job.error is not None else job.output.text().strip() or "The write failed.",
                                    "Fix the configuration in Project > Configuration.", log=True)

        def answer(accepted: Any) -> None:
            if accepted is None or not accepted:
                return
            self.app.submit(JobSpec(JobKind.CONFIG_WRITE, f"Save {shown}", (), lambda context: JobResult(result=backend.write_config(path, values)),
                                    cwd=root, on_done=written, reloads=frozenset({RELOAD_PROJECT})))

        def previewed(job: Job) -> None:
            if job.state is not JobState.DONE or not isinstance(job.result, tuple):
                self.app.show_error(f"Cannot read {shown}", str(job.error) if job.error is not None else "The file cannot be read.", None, log=True)
                return
            before, after = job.result
            lines: tuple[str, ...] = tuple(line.rstrip("\n") for line in difflib.unified_diff(before.splitlines(), after.splitlines(), shown, shown, lineterm="", n=2))[2:]
            self.app.push_screen(DiffPreviewModal(f"Preview of {shown}", [Hunk(shown, lines)], confirm=verb, per_hunk=False), answer)

        self.app.submit(JobSpec(JobKind.READ, f"Preview {shown}", (), preview, cwd=root, on_done=previewed))

    def exclude_warning_path(self, in_config: bool) -> None:
        """
            Actions of the continuous-change banners (ui/10 E68, E69): exclude the path for this session (poller and
            runs of the session), or in `[jccs] exclude` of the configuration (diff preview).

            Parameters
            ----------
            in_config : bool
                Whether the configuration is changed.

            Returns
            ----------
            None
                Nothing.
        """
        path: str = self.warning_path
        if not path:
            return
        if in_config:
            defaults: LiveDefaults | None = self.defaults
            if defaults is None or defaults.config_path is None:
                self.app.toast("No configuration file: create one in Project > Configuration.", "warning")
                return
            existing: list[str] = self.app.backend.live.config_list(defaults.config_path, "jccs", "exclude")
            self.write_config(defaults.config_path, [("jccs", "exclude", [*existing, path.rstrip("/")])], "Exclude")
        else:
            self.session_excludes.append(path.rstrip("/"))
            if self.engine is not None:
                self.engine.rebuild(self.spec())
        self.warning = ""
        self.path_streaks = {}
        self._publish()

    # ------------------------------------------------------------------ notifications

    def set_notify(self, enabled: bool, *, user: bool = True, warn: bool = False) -> None:
        """
            Desktop notifications toggle (UIL-08): turning it on selects the backend in a read job.

            Parameters
            ----------
            enabled : bool
                New value.
            user : bool
                Whether the user changed it.
            warn : bool
                Whether an unavailable backend gives a toast (`[watch] notify = true`, ui/10 E76).

            Returns
            ----------
            None
                Nothing.
        """
        if user:
            self.touched.add("notify")
        self.notify = enabled
        if enabled:
            self.notify_off_reason = ""
            self.detect(warn=warn)
        self._publish()

    def set_notify_on(self, value: str) -> None:
        """
            When select (W4: disabled while the toggle is off).

            Parameters
            ----------
            value : str
                `change`, `new` or `always`.

            Returns
            ----------
            None
                Nothing.
        """
        self.touched.add("notify_on")
        self.notify_on = value
        self._publish()

    def detect(self, *, warn: bool = False) -> None:
        """
            Select the notification backend again (`Detect again`), in a read job.

            Parameters
            ----------
            warn : bool
                Whether an unavailable backend gives a toast.

            Returns
            ----------
            None
                Nothing.
        """
        channel: Any = self.app.backend.live.notify

        def done(job: Job) -> None:
            if warn and channel.backend is None:
                self.app.toast(f"Desktop notifications unavailable: {channel.reason}.", "warning")
            self._publish()
        self.app.submit(JobSpec(JobKind.READ, "Detect notifications", (), lambda context: JobResult(result=channel.detect()), on_done=done))

    def backend_line(self) -> str:
        """
            Backend line of the Notifications part.

            Returns
            ----------
            str
                `notify-send`, `gdbus`, `unavailable: <reason>`, or the reason it was turned off.
        """
        if self.notify_off_reason:
            return self.notify_off_reason
        channel: Any = self.app.backend.live.notify
        if not channel.detected:
            return "not detected yet"
        return channel.backend if channel.backend is not None else f"unavailable: {channel.reason}"

    def send_test(self) -> None:
        """
            `t` and `Send test` (ui/05 section 6.1): a read job; it bypasses the rate limit and the trigger, never the
            failure counter.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self._root()
        channel: Any = self.app.backend.live.notify
        title: str = f"JCCS: {root.name if root is not None else 'jccs'}"
        body: str = "Test notification from jccs ui"

        def done(job: Job) -> None:
            result: Any = job.result
            if isinstance(result, NotifyResult):
                if result.sent:
                    self.notify_line = f"last: {clock_time(self.app.wall_clock())}  {body}: sent"
                    self.app.toast("Test notification sent", "information")
                else:
                    problem: str = result.problem or "not sent"
                    self.notify_line = f"last: {clock_time(self.app.wall_clock())}  {body}: {problem}"
                    self.app.toast(f"Notification failed: {problem}", "warning")
                    if result.turned_off:
                        self.notify = False
                        self.notify_off_reason = f"Turned off after 3 failures: {problem}"
            self._publish()
        self.app.submit(JobSpec(JobKind.READ, "Test notification", (), lambda context: JobResult(result=channel.send(title, body, False, test=True)),
                                on_done=done))

    # ------------------------------------------------------------------ hook

    def hook_active(self) -> bool:
        """
            Whether the hook runs after the runs: checked, confirmed, not empty.

            Returns
            ----------
            bool
                True when it runs.
        """
        return self.hook_on and bool(self.hook_text.strip()) and self.hook_text in self.hook_confirmed

    def set_hook_text(self, text: str) -> None:
        """
            Hook field: a change of the text unchecks the box until the new text is confirmed (ui/05 section 7.1).

            Parameters
            ----------
            text : str
                The command.

            Returns
            ----------
            None
                Nothing.
        """
        if text == self.hook_text:
            return
        self.hook_text = text
        if self.hook_on and text not in self.hook_confirmed:
            self.hook_on = False
        self._publish()

    def set_hook_on(self, enabled: bool) -> None:
        """
            `Run after each run`: needs a command (W5) and its confirmation in this session.

            Parameters
            ----------
            enabled : bool
                New value.

            Returns
            ----------
            None
                Nothing.
        """
        self.hook_wanted = enabled
        if not enabled:
            self.hook_on = False
            self.field_errors.pop("hook", None)
            self._publish()
            return
        if not self.hook_text.strip():
            self.hook_on = False
            self.field_errors["hook"] = "Type a command first: an empty hook cannot run."
            self._publish()
            return
        self.field_errors.pop("hook", None)
        if self.hook_text in self.hook_confirmed:
            self.hook_on = True
            self._publish()
            return
        self.hook_on = False
        self._publish()
        self.confirm_hook()

    def submit_hook(self) -> None:
        """
            `Enter` in the Hook field: while the box was checked, a new text asks its confirmation (ui/05 section 7.1).

            Returns
            ----------
            None
                Nothing.
        """
        if self.hook_wanted and not self.hook_on:
            self.set_hook_on(True)

    def confirm_hook(self) -> None:
        """
            Confirmation of a hook text (ui/05 section 7.1); `Enter` cancels (UIN-07).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import ConfirmModal
        from sources.ui.text import home_relative

        text: str = self.hook_text
        root: Path | None = self._root()
        where: str = home_relative(root, self.app.services.env) if root is not None else "the project"
        body: str = (f"Command      {text}\n"
                     f"Runs with    /bin/sh -c, in {where}, stdin /dev/null, after each run of this session\n"
                     "Environment  your environment plus JCCS_EXIT, JCCS_COUNTED, JCCS_NEW, JCCS_FIXED\n"
                     "Skipped      after a run that ends in an error (exit 1 to 4)\n\n"
                     "The command runs with your rights: anything it does, it does as you. JCCS never stores it; "
                     "it is asked again in each session and whenever the text changes.")

        def answer(confirmed: Any) -> None:
            if confirmed and self.hook_text == text:
                self.hook_confirmed.add(text)
                self.hook_on = True
            self._publish()
        self.app.push_screen(ConfirmModal("Run this command after each live run?", body, "Run it after each run", destructive=True), answer)

    def kill_hook(self) -> None:
        """
            `Kill`: SIGTERM to the hook process group, SIGKILL after 2 s.

            Returns
            ----------
            None
                Nothing.
        """
        if self.engine is not None and self.hook_started is not None:
            self.engine.kill.set()

    def hook_status(self) -> str:
        """
            Status line of the Hook part.

            Returns
            ----------
            str
                The line.
        """
        if self.hook_started is not None:
            return f"Hook running {seconds(self.app.clock() - self.hook_started)}"
        result: HookResult | None = self.hook_last
        if result is None:
            return ""
        number: str = next((f"run #{row.number}: " for row in self.rows if row.hook_result is result), "")
        if result.start_error is not None:
            return f"{number}could not start: {result.start_error}"
        if result.killed:
            return f"{number}killed after {seconds(result.duration)}"
        return f"{number}exit {result.exit_code} in {seconds(result.duration)}"

    # ------------------------------------------------------------------ exports

    def set_json(self, enabled: bool, path: str | None = None) -> str | None:
        """
            JSON lines export (ui/05 section 8.1): truncated when checked, one line per run, `stop` at the end.

            Parameters
            ----------
            enabled : bool
                Whether it is on.
            path : str | None
                New path (project-relative).

            Returns
            ----------
            str | None
                The field error, None when valid.
        """
        if path is not None:
            self.json_path = path.strip() or DEFAULT_JSON_PATH
        error: str | None = self._path_error(self.json_path)
        if error is not None:
            self.field_errors["json"] = error
        else:
            self.field_errors.pop("json", None)
        was: bool = self.json_on
        self.json_on = enabled
        root: Path | None = self._root()
        if self.engine is not None and root is not None and (enabled != was or path is not None):
            self.engine.open_json(root / self.json_path if enabled and error is None else None)
        self._publish()
        return error

    def _path_error(self, path: str) -> str | None:
        """
            Refusal of an export path the poller would watch (ui/05 section 8.3).

            Parameters
            ----------
            path : str
                Project-relative path.

            Returns
            ----------
            str | None
                The refusal.
        """
        root: Path | None = self._root()
        if root is None:
            return None
        if self.app.backend.live.watched_path(root / path, root, self.spec()):
            return "This path is watched: writing it would start a run after each run."
        return None

    def set_targets(self, text: str, enabled: bool | None = None) -> str | None:
        """
            Report targets `FORMAT:PATH`, separated by spaces or commas (ui/05 section 8.2, W9).

            Parameters
            ----------
            text : str
                Typed targets.
            enabled : bool | None
                New state of the check box.

            Returns
            ----------
            str | None
                The field error, None when valid.
        """
        if enabled is not None:
            self.targets_on = enabled
        raw: list[str] = [item for item in text.replace(",", " ").split() if item]
        root: Path | None = self._root()
        error: str | None = None
        seen: set[str] = set()
        if root is not None:
            for item in raw:
                path, problem = self.app.backend.live.check_target(item, root, self.spec())
                if problem is not None:
                    error = f"{item}: {problem}"
                    break
                if path in seen:
                    error = f"Two targets write {path}: give every report its own path."
                    break
                seen.add(str(path))
        self.targets = raw
        if error is None:
            self.field_errors.pop("targets", None)
        else:
            self.field_errors["targets"] = error
        self._publish()
        return error

    # ------------------------------------------------------------------ command line

    def command_line(self) -> tuple[list[str], list[str]]:
        """
            Equivalent `jccs watch` line (ui/05 section 2.3) and the notes of what it cannot express.

            Returns
            ----------
            tuple[list[str], list[str]]
                The arguments (from `watch`), and the notes.
        """
        defaults: LiveDefaults | None = self.defaults
        extra: list[str] = []
        if defaults is None or self.interval != defaults.interval:
            if defaults is not None or self.interval != 0.5:
                extra += ["--interval", f"{self.interval:g}"]
        if defaults is None or self.debounce != defaults.debounce:
            if defaults is not None or self.debounce != 0.2:
                extra += ["--debounce", f"{self.debounce:g}"]
        if self.notify and (defaults is None or not defaults.notify or self.differs("notify_on")):
            extra.append("--notify")
        if self.notify and self.differs("notify_on"):
            extra += ["--notify-on", self.notify_on]
        if self.hook_active():
            extra += ["--on-change", self.hook_text]
        for target in self._target_list():
            extra += ["--report", target]
        if self._json_target() is not None:
            extra += ["-f", "json"]
        argv, notes = self.app.backend.live.watch_command(self.live_argv(), extra)
        if run_setting(self.app.session, "record_history", False):
            notes.append("live runs are never recorded")
        return argv, notes

    def command_text(self) -> str:
        """
            The equivalent line as typed in a shell.

            Returns
            ----------
            str
                `jccs watch ...` (with `> path` for the JSON lines export).
        """
        argv, _ = self.command_line()
        line: str = "jccs " + shlex.join(argv)
        if self._json_target() is not None:
            line += " > " + shlex.quote(self.json_path)
        return line

    # ------------------------------------------------------------------ texts

    def state_text(self) -> str:
        """
            State line of the Live tab (ui/05 section 2.2).

            Returns
            ----------
            str
                The line.
        """
        state: LiveState = self.state
        error: str = " (error)" if self.last_error and state is not LiveState.OFF else ""
        if state is LiveState.OFF:
            if self.app.session.live and self._root() is None:
                return "Live mode waits for a project: it starts when one opens."
            return "Live mode is off. w starts it."
        if state is LiveState.STARTING:
            return "Starting: scanning files..."
        if state is LiveState.STOPPING:
            return "Stopping: waiting for the hook (Kill)"
        if state is LiveState.RUNNING:
            number: int = self.current.number if self.current is not None else self.number
            suffix: str = "  changes pending" if self.pending is not None else ""
            return f"RUNNING run #{number}{error}{suffix}"
        if state is LiveState.PAUSED:
            since: str = clock_time(self.paused_since) if self.paused_since is not None else ""
            return f"PAUSED since {since}. p resumes.{error}"
        if state is LiveState.DEBOUNCE:
            if self.status.waiting_git:
                return f"Change seen: waiting for git{error}"
            waited: float = self.app.clock() - self.status.debounce_started if self.status.debounce_started is not None else 0.0
            return f"Change seen: waiting {max(0.0, self.debounce - waited):.1f} s{error}"
        last: RunRow | None = next((row for row in self.rows if row.session == self.session_number and not row.separator), None)
        if self.status.waiting_git:
            return f"IDLE  waiting for git{error}"
        if last is None:
            return f"IDLE{error}"
        return f"IDLE  run #{last.number} at {clock_time(last.started)}{error}"

    def watching_text(self) -> str:
        """
            Files watched and poll time, with the large-tree hint (ui/05 section 4.5).

            Returns
            ----------
            str
                The line.
        """
        if not self.active or self.state is LiveState.STARTING:
            return ""
        status: EngineStatus = self.status
        text: str = f"watching {plural(status.watched, 'file')}, one poll takes {int(round(status.poll_seconds * 1000))} ms"
        if status.watched > LARGE_TREE[0] or status.poll_seconds > LARGE_TREE[1]:
            text += "\nLarge tree: exclude globs (R) make polls faster"
        if self.hook_started is not None:
            text += f"\n{self.hook_status()}  (Kill)"
        return text

    def effective_text(self) -> str:
        """
            Effective interval of the auto back-off.

            Returns
            ----------
            str
                `effective 0.5 s` or `effective 2 s (one poll takes 300 ms)`.
        """
        effective: float = self.status.effective or self.interval
        if not self.active or effective == self.interval:
            return f"effective {effective:g} s"
        return f"effective {effective:g} s (one poll takes {int(round(self.status.poll_seconds * 1000))} ms)"

    def banner(self) -> tuple[str, str] | None:
        """
            Banner of the Live tab: error state (ui/10 E71), slow polls (E70), continuous changes (E68, E69).

            Returns
            ----------
            tuple[str, str] | None
                Text and severity.
        """
        if not self.active:
            return None
        if self.last_error:
            since: str = clock_time(self.error_since) if self.error_since is not None else ""
            good: str = f"run #{self.last_good}" if self.last_good is not None else "none yet"
            if self.error_config:
                return (f"Configuration invalid since {since}: {self.error_text}. The last good report ({good}) stays; "
                        "live mode checks again on each save."), "error"
            return (f"Live run failed since {since}: {self.error_text}. The last good report ({good}) stays; "
                    "live mode checks again on each change."), "error"
        if self.status.poll_seconds > self.interval and self.status.watched:
            return (f"Polling {self.status.watched} files takes {self.status.poll_seconds:.2g} s, longer than the {self.interval:g} s interval. "
                    "Raise the interval or exclude build directories."), "warning"
        if self.warning:
            return self.warning, "warning"
        return None

    def runs_title(self) -> str:
        """
            Title of the run log.

            Returns
            ----------
            str
                `7 runs, 1 error`.
        """
        runs: list[RunRow] = [row for row in self.rows if not row.separator]
        errors: int = sum(1 for row in runs if row.result == "ERROR")
        text: str = plural(len(runs), "run")
        if errors:
            text += f", {plural(errors, 'error')}"
        if self.older_dropped:
            text += ", older runs dropped"
        return text

    def details(self, row: RunRow | None) -> str:
        """
            Details of a run (ui/05 section 9).

            Parameters
            ----------
            row : RunRow | None
                The run.

            Returns
            ----------
            str
                The text.
        """
        if row is None:
            return "No run yet." if not self.active else "No run yet: the first run starts now."
        if row.separator:
            return row.separator
        lines: list[str] = [f"Run #{row.number}  {clock_time(row.started)}  {row.took:.2f} s  {row.trigger}  {row.result}"
                            + (f"  {row.counted} counted" if row.counted is not None else "")]
        if row.result == "ERROR":
            lines.append(f"Error: {row.message}")
            if row.hint:
                lines.append(f"Hint: {row.hint}")
            lines.append("Show log: J (Jobs panel)")
        lines.append(f"Changed ({len(row.changed)}): " + (", ".join(row.changed) if row.changed else "-"))
        for title, items in (("New", row.new_items), ("Fixed", row.fixed_items)):
            if not items:
                continue
            lines.append(f"{title} ({len(items)}):")
            for code, location, message in items[:DETAILS_LIMIT]:
                lines.append(f"  {location:<24} {code:<6} {message}")
            if len(items) > DETAILS_LIMIT:
                lines.append(f"  and {len(items) - DETAILS_LIMIT} more")
        if row.notification:
            lines.append(f"Notification: {row.notification}")
        result: HookResult | None = row.hook_result
        if result is not None:
            if result.start_error is not None:
                lines.append(f"Hook: could not start: {result.start_error}")
            else:
                streams: Counter[str] = Counter(stream for stream, _ in result.output)
                verb: str = "killed" if result.killed else f"exit {result.exit_code}"
                lines.append(f"Hook: {verb} in {seconds(result.duration)} (stdout {plural(streams['stdout'], 'line')}, stderr {streams['stderr']})")
                lines.extend(f"  | {line}" for _, line in result.output)
        elif row.hook == "...":
            lines.append("Hook: running")
        lines.extend(f"Export: {line}" for line in row.exports)
        return "\n".join(lines)


def _error_lines(text: str) -> tuple[str, str]:
    """
        Message and hint of a failed check, from its error output (`jccs: error: ...`, `hint: ...`).

        Parameters
        ----------
        text : str
            Output of the check job, or the error.

        Returns
        ----------
        tuple[str, str]
            First line of the message, and the hint.
    """
    message: str = ""
    hint: str = ""
    for line in text.splitlines():
        stripped: str = line.strip()
        if not stripped:
            continue
        if stripped.startswith("hint:"):
            hint = hint or stripped.removeprefix("hint:").strip()
        elif not message:
            message = stripped.removeprefix("jccs: error: ").removeprefix("jccs: ")
    return message or "The check failed.", hint


def _severity(value: Any) -> Any:
    """
        SeverityLevel of a run setting value (through the backend module's enum).

        Parameters
        ----------
        value : Any
            `info`, `minor`... or a SeverityLevel.

        Returns
        ----------
        Any
            The SeverityLevel.
    """
    from sources.ui.backend.live import severity_of

    return severity_of(value)


def backend_exit(code: int) -> Any:
    """
        ExitCode of a number, through the backend module.

        Parameters
        ----------
        code : int
            The number.

        Returns
        ----------
        Any
            The ExitCode.
    """
    from sources.ui.backend.live import exit_code_of

    return exit_code_of(code)

