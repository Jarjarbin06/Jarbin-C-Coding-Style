from pathlib import Path
from typing import Any, ClassVar

from textual.widget import Widget
from textual.widgets import ContentSwitcher

from sources.constants import EVENT_CHECK_FAILED, EVENT_INSTALL, EVENT_REPORT
from sources.enums import ExitCode
from sources.ui.backend.system import DoctorRun, LogEntry
from sources.ui.jobs import Job, JobKind, JobResult, JobSpec, JobState
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import PaletteEntry, TabPane
from sources.ui.tabs.system.common import SystemView
from sources.ui.tabs.system.doctor import DoctorView
from sources.ui.tabs.system.info import InfoView
from sources.ui.tabs.system.logs import LogsView
from sources.ui.tabs.system.selftest import SelfTestView
from sources.ui.tabs.system.shell import ShellView
from sources.ui.tabs.system.update import UpdateView


# Sub-tabs of System, in order (ui/09 section 2.1).
SYSTEM_SUB_TABS: tuple[tuple[str, str], ...] = (
    ("doctor", "Doctor"), ("update", "Update"), ("selftest", "Self-test"), ("info", "Info"), ("shell", "Shell"), ("logs", "Logs"),
)

# Seconds after start without a project before the start-up doctor runs (ui/09 UIS-02).
STARTUP_DOCTOR_DELAY: float = 2.0

# Key of the UI state holding the start of the previous session (crash log detection, ui/09 section 8.5).
SESSION_START_KEY: str = "session_start"

# Mark appended to the title of a sub-tab that needs attention (ui/01 section 2, UIS-01).
MARK: str = "•"


class Pane(TabPane):
    """
        Tab 8, System (ui/09): Doctor, Update, Self-test, Info, Shell and Logs, the start-up doctor and the attention
        marks.
        (TabPane -> Pane)

        Attributes
        ----------
        marks : dict[str, bool]
            Attention mark of each sub-tab.
        startup_started : bool
            Whether the start-up doctor was submitted.
        previous_session_start : float | None
            Start of the previous session (from the UI state).
    """

    LAZY: ClassVar[bool] = True

    SUB_TABS = SYSTEM_SUB_TABS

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
        self.marks: dict[str, bool] = {sub: False for sub, _ in SYSTEM_SUB_TABS}
        self.startup_started: bool = False
        self.previous_session_start: float | None = None

    def compose(self) -> Any:
        """
            Build the pane: the update notice banner (plan 35, NOTICE-07), then the sub-tabs.

            Returns
            ----------
            Any
                The widgets.
        """
        notice: str | None = getattr(self.jccs, "update_notice", None)
        yield Banner(f"{notice} (Update sub-tab)." if notice else "", "information", id="system-update-notice")
        with ContentSwitcher(id="system-switcher", initial="system-doctor"):
            yield DoctorView()
            yield UpdateView()
            yield SelfTestView()
            yield InfoView()
            yield ShellView()
            yield LogsView()

    def on_app_start(self) -> None:
        """
            Record the session start, look for a crash log, plan the start-up doctor (the pane may not be mounted).

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        previous: Any = app.state.get(SESSION_START_KEY)
        self.previous_session_start = float(previous) if isinstance(previous, (int, float)) else None
        app.state.data[SESSION_START_KEY] = app.wall_clock()
        self.look_for_crash(self.previous_session_start)
        app.set_timer(STARTUP_DOCTOR_DELAY, self._startup_timer)

    def look_for_crash(self, previous_start: float | None) -> None:
        """
            Compare the newest crash log with the start of the previous session (ui/09 section 8.5); a newer one
            mounts the pane and marks Logs.

            Parameters
            ----------
            previous_start : float | None
                Start of the previous session, None when unknown.

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        directory: Path | None = app.global_info.directory
        if directory is None or previous_start is None:
            return
        backend: Any = app.backend.system

        def body(context: Any) -> JobResult:
            return JobResult(ExitCode.OK, backend.newest_crash_log(directory))

        def done(job: Job) -> None:
            crash: Any = job.result
            if isinstance(crash, LogEntry) and crash.modified > previous_start:
                app.when_pane_ready("system", lambda: self.view("logs").crash_found(crash))
        app.submit(JobSpec(JobKind.READ, "Crash logs", (), body, on_done=done))

    # ------------------------------------------------------------------ sub-tabs

    def view(self, sub_tab: str) -> Any:
        """
            The view of a sub-tab.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            Any
                The SystemView.
        """
        return self.query_one(f"#system-{sub_tab}", SystemView)

    def current_view(self) -> SystemView:
        """
            The visible view.

            Returns
            ----------
            SystemView
                The view.
        """
        return self.view(self.sub_tab or "doctor")

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show a sub-tab and tell its view.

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
        if not self.is_mounted:
            return
        self.query_one("#system-switcher", ContentSwitcher).current = f"system-{sub_tab}"
        view: SystemView = self.view(sub_tab)
        if self.jccs.active_tab == "system":
            view.on_shown()
        target: Widget | None = view.default_focus()
        if target is not None and self.jccs.active_tab == "system":
            self.call_later(target.focus)

    def on_tab_shown(self) -> None:
        """
            Tell the visible view.

            Returns
            ----------
            None
                Nothing.
        """
        if self.is_mounted:
            self.current_view().on_shown()

    def default_focus(self) -> Widget | None:
        """
            Default focus of the visible view.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.current_view().default_focus() if self.is_mounted else None

    def set_mark(self, sub_tab: str, on: bool) -> None:
        """
            Set the attention mark of a sub-tab; the tab badge is on while any is (UIS-01).

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.
            on : bool
                Whether marked.

            Returns
            ----------
            None
                Nothing.
        """
        self.marks[sub_tab] = on
        self.badge = any(self.marks.values())
        self.SUB_TABS = tuple((sub, title + (MARK if self.marks.get(sub) else "")) for sub, title in SYSTEM_SUB_TABS)  # type: ignore[misc]
        self.jccs.refresh_shell()

    # ------------------------------------------------------------------ session

    def on_session_event(self, event: str) -> None:
        """
            Start-up doctor after the first check; install events; forward to the views.

            Parameters
            ----------
            event : str
                Event name.

            Returns
            ----------
            None
                Nothing.
        """
        if event in (EVENT_REPORT, EVENT_CHECK_FAILED):
            self.start_startup_doctor()
        if event == EVENT_INSTALL:
            self.set_mark("update", True)
        if not self.is_mounted:
            return
        for sub, _ in SYSTEM_SUB_TABS:
            self.view(sub).on_session_event(event)

    def _startup_timer(self) -> None:
        """
            2 s after start: run the start-up doctor when no check is pending.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.jccs.session
        if session.root is None or session.report is not None or session.check_error is not None or not session.running:
            self.start_startup_doctor()

    def start_startup_doctor(self) -> None:
        """
            Once per session: `doctor --offline` in the `free` group (UIS-02); no toast unless an error. Mounts the
            pane when it is not yet.

            Returns
            ----------
            None
                Nothing.
        """
        if self.startup_started or not self.jccs.options.startup_doctor:
            return
        self.startup_started = True

        def start() -> None:
            view: DoctorView = self.view("doctor")
            if not view.doctor_running():
                view.start(fix=False, startup=True)
        self.jccs.when_pane_ready("system", start)

    # ------------------------------------------------------------------ shared actions

    def export(self, path: Path, text: str, argv: tuple[str, ...], what: str) -> Job | None:
        """
            Write an export in an `export` job; a toast names the file, an ErrorModal shows a failure.

            Parameters
            ----------
            path : Path
                Destination.
            text : str
                Content.
            argv : tuple[str, ...]
                Equivalent command line.
            what : str
                What is exported (job title).

            Returns
            ----------
            Job | None
                The job.
        """
        def done(job: Job) -> None:
            if job.state is JobState.DONE:
                self.jccs.toast(f"Saved {path}", "information")
            elif job.state is JobState.FAILED:
                self.jccs.show_error(f"Cannot save {what}", str(job.result or job.error), "Choose another path.")
        spec: JobSpec = JobSpec(JobKind.EXPORT, f"Export {what}", argv, self.jccs.backend.system.write_body(path, text),
                                cwd=self.jccs.session.root, on_done=done)
        return self.jccs.submit(spec)

    def open_log(self, path: Path) -> None:
        """
            Show a log file in System > Logs.

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.show_tab("system", "logs", then=lambda: self.view("logs").open_path(path))

    def after_repair(self, run: DoctorRun) -> None:
        """
            Reload after a repair (ui/09 section 3.3): Shell, and the project when `project.directory` was repaired.

            Parameters
            ----------
            run : DoctorRun
                The repair run.

            Returns
            ----------
            None
                Nothing.
        """
        self.view("shell").refresh_status()
        if any(item["id"].startswith("project.") and item["result"] == "done" for item in run.repairs):
            self.jccs.reload({"project"})

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Entries of System in the command palette.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        def go(sub: str, action: str | None = None) -> Any:
            def run() -> None:
                self.jccs.show_tab("system", sub, then=None if action is None else lambda: getattr(self.view(sub), f"action_{action}")())
            return run
        return [
            PaletteEntry("System: run doctor", go("doctor", "run_doctor"), "jccs doctor"),
            PaletteEntry("System: check for updates", go("update", "check_update"), "jccs update --check"),
            PaletteEntry("System: run the self-test", go("selftest", "run_tests"), "jccs test"),
            PaletteEntry("System: info", go("info"), "jccs info"),
            PaletteEntry("System: shell completion and prompt", go("shell"), "jccs --completion, jccs prompt"),
            PaletteEntry("System: logs", go("logs"), "run, doctor and crash logs"),
        ]
