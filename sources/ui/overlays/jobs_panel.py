import shlex
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import DataTable, Label, Static

from sources.constants import PROGRAM_NAME
from sources.ui.jobs import Job, JobState
from sources.ui.modals.dialogs import JccsModal
from sources.ui.overlays.jobs_keys import KEYS
from sources.ui.shell.tab import textual_bindings
from sources.ui.text import clock_time, running_clock, seconds
from sources.ui.widgets.output_view import OutputView

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Style of each job state (ui/03 section 5.15).
STATE_STYLES: dict[JobState, str] = {
    JobState.QUEUED: "dim", JobState.RUNNING: "bold", JobState.CANCELLING: "bold", JobState.DONE: "",
    JobState.FAILED: "bold", JobState.CANCELLED: "dim",
}


def job_result_text(job: Job) -> str:
    """
        Result column of a job (ui/02 section 11).

        Parameters
        ----------
        job : Job
            The job.

        Returns
        ----------
        str
            The text.
    """
    if job.state is JobState.RUNNING and job.progress is not None:
        progress = job.progress
        if progress.done is not None and progress.total:
            return f"{progress.phase} [{progress.done}/{progress.total}] {progress.done * 100 // progress.total}%".strip()
        return progress.phase
    if job.error is not None:
        message: str = str(job.error.args[0]) if job.error.args else type(job.error).__name__
        return message.splitlines()[0] if message else type(job.error).__name__
    if job.exit_code is not None and job.finished:
        summary: Any = getattr(job.result, "summary", None)
        if isinstance(summary, str) and summary:
            return summary
        return f"exit {int(job.exit_code)}"
    return ""


class JobsPanel(JccsModal):
    """
        Jobs panel (ui/02 section 11): running and finished jobs, the log of the selected one, cancel, rerun, copy
        the command line, clear finished jobs. Bottom drawer.
        (JccsModal -> JobsPanel)
    """

    BINDINGS = [Binding("escape,J", "close", "Close"), *textual_bindings(KEYS)]

    def compose(self) -> Any:
        """
            Build the drawer.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="drawer -bottom", id="jobs-drawer"):
            yield Label("Jobs", classes="drawer-title")
            table: DataTable[Any] = DataTable(id="jobs-table", cursor_type="row", zebra_stripes=False)
            table.add_columns("#", "State", "Kind", "Title", "Started", "Time", "Result")
            yield table
            yield Static("", id="jobs-log-title")
            yield OutputView(id="jobs-log")

    @property
    def jccs(self) -> "JccsApp":
        """
            The JCCS application.

            Returns
            ----------
            JccsApp
                The app.
        """
        return self.app  # type: ignore[return-value]

    def on_mount(self) -> None:
        """
            Fill the table and follow the jobs.

            Returns
            ----------
            None
                Nothing.
        """
        self._log_job: int | None = None
        self.refresh_jobs()
        self.query_one("#jobs-table", DataTable).focus()
        self.set_interval(0.5, self.refresh_jobs)

    def refresh_jobs(self) -> None:
        """
            Redraw the rows, newest first, keeping the cursor on the same job.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#jobs-table", DataTable)
        selected: int | None = self.selected_id()
        now: float = self.jccs.jobs.now()
        table.clear()
        jobs: list[Job] = list(reversed(self.jccs.jobs.jobs))
        for job in jobs:
            duration: float | None = job.duration(now)
            elapsed: str = "" if duration is None else (running_clock(duration) if not job.finished else seconds(duration))
            started: str = clock_time(self.jccs.wall_time(job.started)) if job.started is not None else ""
            table.add_row(str(job.id), Text(job.state.value, style=STATE_STYLES[job.state]), job.kind.value, job.title,
                          started, elapsed, job_result_text(job), key=str(job.id))
        if not jobs:
            self.query_one("#jobs-log-title", Static).update("No job yet. Every action of the UI runs as a job here.")
        ids: list[int] = [job.id for job in jobs]
        if selected in ids:
            table.move_cursor(row=ids.index(selected))
        if self._log_job is None and jobs:
            self._show_log(jobs[0].id)
        elif self._log_job is not None:
            self.query_one("#jobs-log", OutputView).sync()

    def selected_id(self) -> int | None:
        """
            Job under the cursor.

            Returns
            ----------
            int | None
                Its id.
        """
        table: DataTable[Any] = self.query_one("#jobs-table", DataTable)
        if not table.row_count:
            return None
        try:
            key: Any = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        except Exception:
            return None
        return int(key.value) if key is not None and key.value is not None else None

    def _show_log(self, job_id: int) -> None:
        """
            Follow the log of a job.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self.jccs.jobs.get(job_id)
        self._log_job = job_id
        self.query_one("#jobs-log-title", Static).update(f"log of #{job_id}" + (f": {PROGRAM_NAME} {shlex.join(job.argv)}" if job is not None and job.argv else ""))
        self.query_one("#jobs-log", OutputView).show_buffer(job.output if job is not None else None)

    @on(DataTable.RowHighlighted, "#jobs-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Show the log of the highlighted job.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if event.row_key is not None and event.row_key.value is not None and int(event.row_key.value) != self._log_job:
            self._show_log(int(event.row_key.value))

    @on(DataTable.RowSelected, "#jobs-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` on a row: focus its log.

            Parameters
            ----------
            event : DataTable.RowSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_show_log()

    def action_show_log(self) -> None:
        """
            `Enter`: focus the log of the selected job.

            Returns
            ----------
            None
                Nothing.
        """
        job_id: int | None = self.selected_id()
        if job_id is not None:
            self._show_log(job_id)
            self.query_one("#jobs-log", OutputView).focus()

    def action_cancel_job(self) -> None:
        """
            `c`: cancel the selected job (ui/02 section 9).

            Returns
            ----------
            None
                Nothing.
        """
        job_id: int | None = self.selected_id()
        if job_id is None:
            return
        if not self.jccs.jobs.cancel(job_id):
            job: Job | None = self.jccs.jobs.get(job_id)
            if job is not None and not job.finished:
                self.jccs.toast("A write cannot be cancelled once started.", "warning")
        self.refresh_jobs()

    def action_rerun_job(self) -> None:
        """
            `t`: run the selected job again.

            Returns
            ----------
            None
                Nothing.
        """
        job_id: int | None = self.selected_id()
        if job_id is not None:
            self.jccs.rerun_job(job_id)
            self.refresh_jobs()

    def action_copy_command(self) -> None:
        """
            `y`: copy the command line of the selected job.

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self.jccs.jobs.get(self.selected_id() or -1)
        if job is not None:
            self.jccs.copy(f"{PROGRAM_NAME} {shlex.join(job.argv)}")

    def action_clear_finished(self) -> None:
        """
            `D`: forget the finished jobs.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.jobs.clear_finished()
        self._log_job = None
        self.query_one("#jobs-log", OutputView).show_buffer(None)
        self.refresh_jobs()
