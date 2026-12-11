import os
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar

from textual.containers import Horizontal
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import ContentSwitcher, Static

from sources.constants import (
    COPY_LIMIT,
    EVENT_CONFIG,
    EVENT_HISTORY,
    EVENT_INSTALL,
    EVENT_PROJECT,
    EVENT_REPORT,
    STORE_BUSY,
    STORE_TIME_FORMAT,
)
from sources.ui.backend.insights import (
    CurrentNumbers,
    HistoryLoad,
    InsightsBackend,
    RecordingState,
    ScoreLoad,
    SnapshotLoad,
    StatsLoad,
)
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import TypedConfirmModal
from sources.ui.modals.tools import FilePickerModal
from sources.ui.shell.tab import PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.insights.history import HistoryView
from sources.ui.tabs.insights.keys import TAB_KEYS
from sources.ui.tabs.insights.model import (
    RUN_COLUMNS,
    HistoryRange,
    ScoreOptions,
    StatsOptions,
    command_text,
    history_argv,
    score_argv,
    stats_argv,
)
from sources.ui.tabs.insights.score import ScoreView
from sources.ui.tabs.insights.stats import StatsView


# Seconds between two checks of the store and snapshot files while the tab is shown (ui/07 section 2.4).
POLL_SECONDS: float = 5.0

# Retries of a busy store, and the seconds between them (ui/10 E81).
BUSY_RETRIES: int = 3

# Seconds between two busy retries.
BUSY_DELAY: float = 2.0

# Debounce of the Stats recomputations (ui/07 section 2.4).
RECOMPUTE_DELAY: float = 0.15

# Key of the Insights state in the per-project UI state.
STATE_KEY: str = "insights"

# Message of a store busy on a write (ui/10 E80).
BUSY_WRITE: str = "The history store is busy: another jccs process is writing to it. Try again in a moment."


def utc_epoch(started_at: str) -> float | None:
    """
        Seconds since the epoch of a stored UTC time.

        Parameters
        ----------
        started_at : str
            UTC ISO 8601 time with Z.

        Returns
        ----------
        float | None
            The time, None when it cannot be read.
    """
    try:
        return datetime.strptime(started_at, STORE_TIME_FORMAT).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class Pane(TabPane):
    """
        The Insights tab (ui/07): History, Stats and Score of the last recorded full check, read from the history
        store and the snapshot in `read` jobs; forget, exports and `Record a full check`.
        (TabPane -> Pane)

        Attributes
        ----------
        history_range : HistoryRange
            Range of History (kept per project).
        metric : str
            Chart metric.
        stats_options : StatsOptions
            Stats toolbar.
        score_options : ScoreOptions
            Score toolbar (fail under kept per project).
        columns : tuple[str, ...]
            Shown run table columns (kept per project).
        history : HistoryLoad | None
            Last History load.
        recording : RecordingState
            Whether a full check can record.
        snapshot : SnapshotLoad | None
            Last snapshot read.
        stats : StatsLoad | None
            Last Stats result.
        score : ScoreLoad | None
            Last Score result.
        current : CurrentNumbers | None
            Numbers of the session report.
        forgetting : bool
            Whether a forget job runs.
        busy_tries : int
            Retries of a busy store done.
        stale : bool
            Whether a reload is due when the tab is shown.
    """

    LAZY: ClassVar[bool] = True

    SUB_TABS = (("history", "History"), ("stats", "Stats"), ("score", "Score"))

    BINDINGS = textual_bindings(TAB_KEYS)

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the pane.

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(**kwargs)
        self.history_range: HistoryRange = HistoryRange()
        self.metric: str = "counted"
        self.stats_options: StatsOptions = StatsOptions()
        self.score_options: ScoreOptions = ScoreOptions()
        self.columns: tuple[str, ...] = tuple(column.key for column in RUN_COLUMNS if column.shown)
        self.history: HistoryLoad | None = None
        self.recording: RecordingState = RecordingState()
        self.snapshot: SnapshotLoad | None = None
        self.stats: StatsLoad | None = None
        self.score: ScoreLoad | None = None
        self.current: CurrentNumbers | None = None
        self.forgetting: bool = False
        self.busy_tries: int = 0
        self.stale: bool = True
        self._generation: int = 0
        self._current_run: int = -1
        self._signature: tuple[Any, ...] | None = None
        self._record_job: Job | None = None
        self._recompute: Timer | None = None
        self._retry: Timer | None = None
        self.history_view: HistoryView = HistoryView(self)
        self.stats_view: StatsView = StatsView(self)
        self.score_view: ScoreView = ScoreView(self)

    # ------------------------------------------------------------------ helpers

    @property
    def backend(self) -> InsightsBackend:
        """
            The insights backend.

            Returns
            ----------
            InsightsBackend
                The backend.
        """
        return self.jccs.backend.insights

    @property
    def root(self) -> Path | None:
        """
            Project root of the session.

            Returns
            ----------
            Path | None
                The root.
        """
        return self.jccs.session.root

    def project_name(self) -> str:
        """
            Name of the root directory (default export names).

            Returns
            ----------
            str
                The name.
        """
        return self.root.name if self.root is not None else "project"

    def saved(self) -> dict[str, Any]:
        """
            Insights entry of the per-project UI state.

            Returns
            ----------
            dict[str, Any]
                The entry (created).
        """
        if self.root is None:
            return {}
        project: dict[str, Any] = self.jccs.state.project(self.root)
        entry: Any = project.get(STATE_KEY)
        if not isinstance(entry, dict):
            entry = project[STATE_KEY] = {}
        return entry

    def save_state(self) -> None:
        """
            Keep the range, metric, columns, fail under and sub-tab in the UI state (UIN-08).

            Returns
            ----------
            None
                Nothing.
        """
        entry: dict[str, Any] = self.saved()
        if self.root is None:
            return
        entry.update({"range": self.history_range.to_state(), "metric": self.metric, "columns": list(self.columns),
                      "fail_under": self.score_options.fail_under, "sub_tab": self.sub_tab})

    def load_state(self) -> None:
        """
            Restore the saved values of the project.

            Returns
            ----------
            None
                Nothing.
        """
        entry: dict[str, Any] = self.saved()
        self.history_range = HistoryRange.from_state(entry.get("range"))
        metric: Any = entry.get("metric")
        self.metric = metric if metric in ("counted", "score", "severity") else "counted"
        columns: Any = entry.get("columns")
        known: set[str] = {column.key for column in RUN_COLUMNS}
        if isinstance(columns, list) and columns and all(item in known for item in columns):
            self.columns = tuple(columns)
        else:
            self.columns = tuple(column.key for column in RUN_COLUMNS if column.shown)
        fail_under: Any = entry.get("fail_under")
        self.score_options = ScoreOptions(False, fail_under if isinstance(fail_under, int) and 0 <= fail_under <= 100 else None)
        self.stats_options = StatsOptions()
        sub_tab: Any = entry.get("sub_tab")
        if sub_tab in ("history", "stats", "score"):
            self.sub_tab = sub_tab

    def is_shown(self) -> bool:
        """
            Whether the Insights tab is the visible one.

            Returns
            ----------
            bool
                True when shown.
        """
        return self.is_mounted and self.jccs.active_tab == self.TAB_ID

    def install_running(self) -> bool:
        """
            Whether an update runs (write actions are disabled, ui/07 section 7).

            Returns
            ----------
            bool
                True during an update.
        """
        return any(job.group is LockGroup.INSTALL and not job.finished for job in self.jccs.jobs.jobs)

    def snapshot_epoch(self) -> float | None:
        """
            Start time of the snapshot run.

            Returns
            ----------
            float | None
                Seconds since the epoch, None without snapshot.
        """
        if self.snapshot is None or not self.snapshot.started_at:
            return None
        return utc_epoch(self.snapshot.started_at)

    def report_newer(self) -> bool:
        """
            Whether the session report is newer than the recorded check (ui/07 section 2.2): it comes from a check
            that did not record (`--no-history`) and started after the recorded one.

            Returns
            ----------
            bool
                True when it is.
        """
        last: float | None = self.jccs.session.last_run_time
        if last is None or self.jccs.session.report is None:
            return False
        if "--no-history" not in self.last_check_argv():
            return False
        recorded: float | None = self.snapshot_epoch()
        started: float = last - (self.jccs.session.last_run_duration or 0.0)
        return recorded is None or started > recorded

    def stale_strip(self) -> str | None:
        """
            Strip of Stats and Score when the session report is newer (ui/07 section 2.2, ui/10 E87).

            Returns
            ----------
            str | None
                The text, None when the recorded check is current.
        """
        if not self.report_newer() or self.jccs.session.last_run_time is None:
            return None
        clock: str = datetime.fromtimestamp(self.jccs.session.last_run_time).strftime("%H:%M")
        return f"The current report (run #{self.jccs.session.run_number}, {clock}) is newer and not recorded."

    # ------------------------------------------------------------------ layout

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="insights-top"):
            yield Static("", id="insights-freshness", markup=False)
        with ContentSwitcher(id="insights-switcher", initial="insights-history"):
            yield self.history_view
            yield self.stats_view
            yield self.score_view

    def on_mount(self) -> None:
        """
            Start the file poller (ui/07 section 2.4).

            Returns
            ----------
            None
                Nothing.
        """
        self.set_interval(POLL_SECONDS, self._poll)

    def default_focus(self) -> Widget | None:
        """
            First focus: the run table, the first Stats section, the strict toggle (ui/07 section 3).

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.current_view().default_focus()

    def current_view(self) -> Any:
        """
            View of the shown sub-tab.

            Returns
            ----------
            Any
                The view.
        """
        return {"history": self.history_view, "stats": self.stats_view, "score": self.score_view}.get(self.sub_tab or "history", self.history_view)

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show a sub-tab and keep it (UIN-08).

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        super().select_sub_tab(sub_tab)
        if self.is_mounted:
            self.query_one("#insights-switcher", ContentSwitcher).current = f"insights-{sub_tab}"
            self.save_state()
            self.refresh_views()
            target: Widget | None = self.current_view().default_focus()
            if target is not None and self.is_shown():
                self.call_later(target.focus)

    def refresh_views(self) -> None:
        """
            Redraw the freshness line and every sub-tab from the loaded data.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        freshness: Static = self.query_one("#insights-freshness", Static)
        if self.snapshot is not None and self.snapshot.snapshot is not None:
            run: dict[str, Any] = self.snapshot.snapshot.run
            commit: str = "-"
            if self.history is not None:
                for row in self.history.rows:
                    if row.id == run.get("id"):
                        commit = str(row.payload["git"]["commit"])[:7]
            freshness.update(f"recorded full check {self.snapshot.described.removeprefix('last check ').split(',')[0]}")
            freshness.tooltip = (f"{self.snapshot.described}; fail on {run.get('fail_on', '?')}; strict "
                                 f"{'on' if run.get('strict') else 'off'}; commit {commit}")
        else:
            freshness.update("no recorded full check")
            freshness.tooltip = None
        for view in (self.history_view, self.stats_view, self.score_view):
            view.refresh_view()
        badge: bool = any(view.in_error() for view in (self.history_view, self.stats_view, self.score_view))
        if badge != self.badge:
            self.badge = badge
            self.jccs.refresh_shell()

    # ------------------------------------------------------------------ session

    def on_session_event(self, event: str) -> None:
        """
            Reload after a recorded check, a forget, a configuration change or a project switch (ui/07 section 2.4).

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """
        if event == EVENT_PROJECT:
            self._generation += 1
            self.history = self.snapshot = None
            self.stats = self.score = None
            self.current = None
            self.recording = RecordingState()
            self.forgetting = False
            self._signature = None
            self.load_state()
            if self.is_mounted and self.sub_tab:
                self.query_one("#insights-switcher", ContentSwitcher).current = f"insights-{self.sub_tab}"
            self.mark_stale()
            return
        if event == EVENT_REPORT:
            self._check_recording()
            if "--no-history" in self.last_check_argv():
                if self.is_shown():
                    self.load_current()
                self.refresh_views()
                return
            self.mark_stale()
            return
        if event in (EVENT_HISTORY, EVENT_CONFIG):
            self.mark_stale()
            return
        if event == EVENT_INSTALL:
            self.refresh_views()
            return
        self.refresh_views()

    def mark_stale(self) -> None:
        """
            Reload now when shown, else when the tab is shown next.

            Returns
            ----------
            None
                Nothing.
        """
        self.stale = True
        if self.is_shown():
            self.reload()
        else:
            self.refresh_views()

    def on_tab_shown(self) -> None:
        """
            Reload when something changed while hidden, else check the files.

            Returns
            ----------
            None
                Nothing.
        """
        if self.sub_tab and self.is_mounted:
            self.query_one("#insights-switcher", ContentSwitcher).current = f"insights-{self.sub_tab}"
        if self.stale:
            self.reload()
        else:
            self._poll()

    def _poll(self) -> None:
        """
            Every 5 s while shown: reload when the size or time of the store or snapshot files changed.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_shown() or self.root is None:
            return
        signature: tuple[Any, ...] = self.files_signature()
        if self._signature is not None and signature != self._signature:
            self.reload()
        self._signature = signature

    def files_signature(self) -> tuple[Any, ...]:
        """
            Size and modification time of the watched files (a stat, no JCCS call).

            Returns
            ----------
            tuple[Any, ...]
                One (size, mtime) per file, None for a missing one.
        """
        if self.root is None:
            return ()
        result: list[Any] = []
        for path in self.backend.watched_files(self.root):
            try:
                status: os.stat_result = path.stat()
                result.append((status.st_size, status.st_mtime_ns))
            except OSError:
                result.append(None)
        return tuple(result)

    def _check_recording(self) -> None:
        """
            After a `Record a full check` job: a recording warning becomes a toast (ui/10 E88).

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self._record_job
        if job is None or not job.finished:
            return
        self._record_job = None
        for line in job.output.text("stderr").splitlines():
            marker: str = "history not recorded: "
            if marker in line:
                self.jccs.toast(f"History not recorded: {line.split(marker, 1)[1].rstrip('.')}. The check result is unchanged.", "warning")

    # ------------------------------------------------------------------ loading

    def reload(self) -> None:
        """
            Load History, Stats and Score in `read` jobs; the old data stays until the new data is ready.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.root
        self.stale = False
        if root is None:
            self.refresh_views()
            return
        self._signature = self.files_signature()
        self.load_history()
        self.load_snapshot_views()
        self.load_current()
        self.refresh_views()

    def deferred(self, callback: Callable[[Job], None]) -> Callable[[Job], None]:
        """
            Job callback that runs through the message queue of the pane, so that timers, screens and workers it
            starts belong to the app (a job end is delivered from `call_soon_threadsafe`, outside the app context).

            Parameters
            ----------
            callback : Callable[[Job], None]
                The callback.

            Returns
            ----------
            Callable[[Job], None]
                The wrapped callback.
        """
        def run(job: Job) -> None:
            if self.is_attached:
                self.call_later(callback, job)
        return run

    def submit_read(self, title: str, argv: tuple[str, ...], load: Callable[[], Any], done: Callable[[Any], None], key: str) -> Job | None:
        """
            Submit a `read` job whose result goes to a callback, dropped after a project switch.

            Parameters
            ----------
            title : str
                Job title.
            argv : tuple[str, ...]
                Equivalent command line.
            load : Callable[[], Any]
                The call, in the worker.
            done : Callable[[Any], None]
                Called with the result (UI thread).
            key : str
                Exclusive key (a newer load supersedes an older one).

            Returns
            ----------
            Job | None
                The job.
        """
        generation: int = self._generation

        def finished(job: Job) -> None:
            if generation != self._generation:
                return
            if job.state is JobState.DONE:
                done(job.result)
            else:
                self.jccs.toast(f"{title} failed: {job.error or job.output.text('stderr').strip() or 'unknown error'}", "error")
            self.refresh_views()
        return self.jccs.submit(JobSpec(JobKind.READ, title, argv, self.backend.read_body(load), cwd=self.root,
                                        key=f"{key}:{self.root}", on_done=self.deferred(finished)))

    def load_history(self) -> None:
        """
            Load the History rows and the recording state (`jccs history` with the range flags).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.root
        if root is None:
            return
        history_range: HistoryRange = self.history_range
        session: Any = self.jccs.session
        info: Any = self.jccs.global_info
        backend: InsightsBackend = self.backend

        def load() -> tuple[HistoryLoad, RecordingState]:
            loaded: HistoryLoad = backend.load_history(root, limit=history_range.limit, since=history_range.since, all_scopes=history_range.all_scopes)
            state: RecordingState = backend.recording_state(root, session.config_file, info.config.history, backend.global_config_file(), session.report)
            return loaded, state
        self.history_view.fetching = True
        self.submit_read("Load history", history_argv(root, history_range, metric=self.metric), load, self._history_done, "insights-history")

    def _history_done(self, result: Any) -> None:
        """
            History loaded: show it; a busy store retries (ui/10 E81).

            Parameters
            ----------
            result : Any
                (HistoryLoad, RecordingState).

            Returns
            ----------
            None
                Nothing.
        """
        loaded, state = result
        self.history_view.fetching = False
        self.history, self.recording = loaded, state
        if loaded.problem is not None and loaded.problem.kind == STORE_BUSY:
            if self.busy_tries < BUSY_RETRIES:
                self.busy_tries += 1
                self._retry = self.set_timer(BUSY_DELAY, self.load_history)
        else:
            self.busy_tries = 0
        self.history_view.data_changed()

    def retry_history(self) -> None:
        """
            `Retry` of the error states: reset the busy retries and reload everything.

            Returns
            ----------
            None
                Nothing.
        """
        self.busy_tries = 0
        self.reload()

    def load_snapshot_views(self) -> None:
        """
            Read the snapshot, then build Stats and Score (`jccs stats`, `jccs score` with the toolbar flags).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.root
        if root is None:
            return
        backend: InsightsBackend = self.backend
        self.stats_view.fetching = self.score_view.fetching = True
        self.submit_read("Load stats", stats_argv(root, self.stats_options), lambda: backend.load_snapshot(root), self._snapshot_done, "insights-snapshot")

    def _snapshot_done(self, result: Any) -> None:
        """
            Snapshot read: build Stats and Score from it.

            Parameters
            ----------
            result : Any
                SnapshotLoad.

            Returns
            ----------
            None
                Nothing.
        """
        self.snapshot = result
        if self.snapshot is None or self.snapshot.snapshot is None:
            self.stats = self.score = None
            self.stats_view.fetching = self.score_view.fetching = False
            self.current_snapshot_changed()
            return
        self.recompute_stats(now=True)
        self.recompute_score()
        self.current_snapshot_changed()

    def current_snapshot_changed(self) -> None:
        """
            Tell the views that the snapshot changed.

            Returns
            ----------
            None
                Nothing.
        """
        self.stats_view.data_changed()
        self.score_view.data_changed()
        self.history_view.data_changed()

    def recompute_stats(self, *, now: bool = False) -> None:
        """
            Rebuild Stats from the snapshot already read, in a `read` job debounced 150 ms (ui/07 section 2.4).

            Parameters
            ----------
            now : bool
                Whether the debounce is skipped.

            Returns
            ----------
            None
                Nothing.
        """
        if self._recompute is not None:
            self._recompute.stop()
            self._recompute = None
        if now:
            self._run_stats()
        else:
            self._recompute = self.set_timer(RECOMPUTE_DELAY, self._run_stats)
        self.stats_view.refresh_view()

    def _run_stats(self) -> None:
        """
            Submit the Stats job.

            Returns
            ----------
            None
                Nothing.
        """
        self._recompute = None
        root: Path | None = self.root
        if root is None or self.snapshot is None or self.snapshot.snapshot is None:
            return
        snapshot: Any = self.snapshot.snapshot
        options: StatsOptions = self.stats_options
        backend: InsightsBackend = self.backend
        self.stats_view.fetching = True

        def load() -> StatsLoad:
            return backend.build_stats(snapshot, sections=options.sections, top=options.top, all_rows=options.all_rows,
                                       fail_on=options.fail_on, min_severity=options.min_severity)

        def done(result: Any) -> None:
            self.stats_view.fetching = False
            if options == self.stats_options:
                self.stats = result
            self.stats_view.data_changed()
        self.submit_read("Recompute stats", stats_argv(root, options), load, done, "insights-stats")

    def recompute_score(self) -> None:
        """
            Rebuild Score from the snapshot already read (`jccs score` with strict and fail under).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.root
        if root is None or self.snapshot is None or self.snapshot.snapshot is None:
            return
        snapshot: Any = self.snapshot.snapshot
        options: ScoreOptions = self.score_options
        backend: InsightsBackend = self.backend
        self.score_view.fetching = True

        def load() -> ScoreLoad:
            return backend.build_score(root, snapshot, strict=options.strict, fail_under=options.fail_under)

        def done(result: Any) -> None:
            self.score_view.fetching = False
            if options == self.score_options:
                self.score = result
            self.score_view.data_changed()
        self.submit_read("Load score", score_argv(root, options), load, done, "insights-score")

    def load_current(self, then: Callable[[], Any] | None = None) -> None:
        """
            Numbers of the session report (Compare, current score line), in a `read` job.

            Parameters
            ----------
            then : Callable[[], Any] | None
                Called once they are ready.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.jccs.session
        root: Path | None = self.root
        if root is None or session.analysed is None:
            self.current = None
            return
        if self.current is not None and self._current_run == session.run_number:
            if then is not None:
                then()
            return
        analysed: Any = session.analysed
        argv: tuple[str, ...] = self.last_check_argv()
        backend: InsightsBackend = self.backend
        run_number: int = session.run_number

        def done(result: Any) -> None:
            self.current = result
            self._current_run = run_number
            self.score_view.data_changed()
            if then is not None:
                then()
        self.submit_read("Score of the current report", tuple(argv), lambda: backend.current_numbers(analysed, argv), done, "insights-current")

    def last_check_argv(self) -> tuple[str, ...]:
        """
            Command line of the check that built the session report.

            Returns
            ----------
            tuple[str, ...]
                The arguments (`check_argv()` when unknown).
        """
        for job in reversed(self.jccs.jobs.jobs):
            if job.kind is JobKind.CHECK and job.state is JobState.DONE:
                return job.argv
        return self.jccs.check_argv()

    # ------------------------------------------------------------------ actions

    def record_argv(self) -> tuple[str, ...]:
        """
            Command line of `Record a full check` (ui/07 section 2.3): no PATH, no selector, no `--no-history`.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        argv: list[str] = ["check", "-r", str(self.root)]
        if self.jccs.session.config_file is not None:
            argv += ["-c", str(self.jccs.session.config_file)]
        return tuple(argv)

    def record_disabled(self) -> str | None:
        """
            Why `Record a full check` is disabled, None when enabled.

            Returns
            ----------
            str | None
                The reason.
        """
        if self.root is None:
            return "Open or create a project first."
        if self.recording.reason is not None:
            return self.recording.reason
        if self.history is not None and self.history.problem is not None and self.history.problem.kind != STORE_BUSY:
            return f"The history store cannot be used: {self.history.problem.message}"
        return None

    def action_record(self) -> None:
        """
            `!`: Record a full check (a recording `check` job, UIC-08).

            Returns
            ----------
            None
                Nothing.
        """
        reason: str | None = self.record_disabled()
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return
        job: Job | None = self.jccs.run_check(self.record_argv(), reason="manual")
        if job is not None:
            self._record_job = job

    def action_copy_json(self) -> None:
        """
            `c`: copy the JSON of the shown sub-tab (`history`, `stats` or `score` `--json`).

            Returns
            ----------
            None
                Nothing.
        """
        export: tuple[str, Any, str] | None = self.current_view().export()
        if export is None:
            self.jccs.toast("Nothing to copy yet.", "warning")
            return
        name, payload, what = export
        self.copy_text(InsightsBackend.to_json(payload), what, name)

    def action_save_json(self) -> None:
        """
            `Ctrl+S`: save the JSON of the shown sub-tab.

            Returns
            ----------
            None
                Nothing.
        """
        export: tuple[str, Any, str] | None = self.current_view().export()
        if export is None:
            self.jccs.toast("Nothing to save yet.", "warning")
            return
        name, payload, what = export
        self.save_text(InsightsBackend.to_json(payload), name, f"Save {what}", self.current_view().export_argv())

    def action_copy_command(self) -> None:
        """
            `K`: copy the equivalent command of the shown sub-tab (or of the focused Next line).

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.copy(self.current_view().command())

    def copy_text(self, text: str, what: str, name: str) -> None:
        """
            Copy a text; above 64 KiB it turns into a save (ui/07 section 11).

            Parameters
            ----------
            text : str
                Text.
            what : str
                What it is (toast).
            name : str
                Default file name of the save.

            Returns
            ----------
            None
                Nothing.
        """
        if len(text.encode("utf-8")) > COPY_LIMIT:
            self.jccs.toast(f"{what} is larger than 64 KiB: save it to a file instead.", "information")
            self.save_text(text, name, f"Save {what}", ())
            return
        self.jccs.copy(text, what)

    def save_text(self, text: str, name: str, title: str, argv: tuple[str, ...], *,
                  done: Callable[[Path], Any] | None = None, failed: Callable[[str], Any] | None = None, path: Path | None = None) -> None:
        """
            Save a text: pick the file (default in the project root), ask before replacing, then an `export` job
            writes it atomically.

            Parameters
            ----------
            text : str
                Content.
            name : str
                Default file name.
            title : str
                Title of the picker and of the job.
            argv : tuple[str, ...]
                Equivalent command line.
            done : Callable[[Path], Any] | None
                Called with the path once written.
            failed : Callable[[str], Any] | None
                Called with the message of a failed write.
            path : Path | None
                Path already chosen (no picker).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path = self.root or Path.home()

        def write(target: Path) -> None:
            def finished(job: Job) -> None:
                if job.state is JobState.DONE:
                    self.jccs.toast(f"Saved {target}")
                    if done is not None:
                        done(target)
                    return
                message: str = str(job.result or job.error or "the file cannot be written")
                if failed is not None:
                    failed(message)
                self.jccs.show_error(f"Cannot save {target.name}", message, "Pick another path.")
            self.jccs.submit(JobSpec(JobKind.EXPORT, title, argv, self.backend.write_body(target, text), cwd=root, on_done=self.deferred(finished)))

        def chosen(target: Path | None) -> None:
            if target is None:
                return
            if target.exists():
                self.jccs.confirm(f"Replace {target.name}?", f"{target} already exists; it is replaced.", "Replace", lambda: write(target),
                                  destructive=True)
                return
            write(target)
        if path is not None:
            chosen(path)
            return
        self.jccs.push_screen(FilePickerModal(title, root, value=str(root / name), confirm="Save"), chosen)

    # ------------------------------------------------------------------ forget

    def forget_disabled(self, every: bool = False) -> str | None:
        """
            Why a forget action is disabled, None when enabled (ui/07 section 4.5).

            Parameters
            ----------
            every : bool
                Forget all projects.

            Returns
            ----------
            str | None
                The reason.
        """
        if self.forgetting:
            return "Forgetting..."
        if self.install_running():
            return "Update in progress: wait for it to end."
        history: HistoryLoad | None = self.history
        if history is None:
            return "Loading..."
        if history.problem is not None:
            return f"The history store cannot be used: {history.problem.message}"
        if not history.store_exists or (history.every_run == 0 if every else history.project_runs == 0):
            return "Nothing to forget"
        return None

    def forget_project(self) -> None:
        """
            Forget this project (`F`): asked with the run count, `Enter` cancels (UII-08).

            Returns
            ----------
            None
                Nothing.
        """
        reason: str | None = self.forget_disabled()
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return
        assert self.history is not None and self.root is not None
        runs: int = self.history.project_runs
        self.jccs.confirm(
            f"Forget {runs} runs of {self.root}?",
            "The runs and the snapshot are deleted; Stats and Score stay empty until the next recorded check. This cannot be undone.",
            "Forget", lambda: self._forget(self.root), destructive=True,
        )

    def forget_all(self) -> None:
        """
            Forget all projects: typed confirmation `all` (UII-08).

            Returns
            ----------
            None
                Nothing.
        """
        reason: str | None = self.forget_disabled(every=True)
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return
        assert self.history is not None
        body: str = (f"Forget {self.history.projects} projects ({self.history.every_run} runs)? Every project and snapshot is deleted; "
                     "config.ini and the database file stay.")

        def answer(confirmed: bool | None) -> None:
            if confirmed:
                self._forget(None)
        self.jccs.push_screen(TypedConfirmModal("Forget all projects?", body, "Forget all", "all"), answer)

    def _forget(self, root: Path | None) -> None:
        """
            Run the forget job (`maintenance`, group `write`), then reload every sub-tab.

            Parameters
            ----------
            root : Path | None
                Project root, None for every project.

            Returns
            ----------
            None
                Nothing.
        """
        argv: tuple[str, ...] = ("history", "-r", str(root), "--forget", "-y") if root is not None else ("history", "--forget", "--all", "-y")
        self.forgetting = True
        self.refresh_views()

        def finished(job: Job) -> None:
            self.forgetting = False
            if job.state is JobState.DONE:
                line: str = job.output.text("stdout").strip().splitlines()[-1] if job.output.text("stdout").strip() else "nothing to forget"
                self.jccs.toast(line)
            else:
                message: str = str(job.result if job.result is not None else job.error)
                if "locked" in message or "busy" in message:
                    self.jccs.confirm("History store busy", BUSY_WRITE, "Retry", lambda: self._forget(root))
                else:
                    self.jccs.show_error("Forget failed", message, "Run doctor to check the history store.", log=True, doctor=True)
            self.refresh_views()
        self.jccs.submit(JobSpec(JobKind.MAINTENANCE, "Forget all projects" if root is None else "Forget this project", argv,
                                 self.backend.forget_body(root), cwd=root, on_done=self.deferred(finished), reloads=frozenset({"history"})))

    # ------------------------------------------------------------------ palette

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Entries of the command palette (ui/07 section 8).

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        if self.root is None:
            return []
        def ready(action: Callable[[], Any]) -> Callable[[], Any]:
            return lambda: self.jccs.when_pane_ready(self.TAB_ID, action)
        return [
            PaletteEntry("Insights: Record a full check", ready(self.action_record), command_text(self.record_argv())),
            PaletteEntry("Insights: Forget this project", ready(self.forget_project), "jccs history --forget -y"),
            PaletteEntry("Insights: Forget all projects", ready(self.forget_all), "jccs history --forget --all -y"),
            PaletteEntry("Insights: Save shields JSON", ready(lambda: self.score_view.save_shields()), "jccs score --shields"),
            PaletteEntry("Insights: Save badge", ready(lambda: self.score_view.action_badge()), "jccs score --badge coding-style.svg"),
            PaletteEntry("Insights: Copy JSON", ready(self.action_copy_json), "history, stats or score --json"),
        ]

    def selected_code(self) -> str | None:
        """
            Rule code under the cursor of Stats (global `E`).

            Returns
            ----------
            str | None
                The code, None elsewhere.
        """
        return self.stats_view.selected_code() if self.sub_tab == "stats" else None

    def on_resize(self, event: Any) -> None:
        """
            Below 120 columns the panes of a sub-tab stack (ui/07 section 3); the tables keep their narrow columns.

            Parameters
            ----------
            event : Any
                The resize.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_class(self.size.width < 120, "-narrow")
        self.refresh_views()
