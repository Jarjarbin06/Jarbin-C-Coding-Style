import io
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.enums import ExitCode
from sources.errors.control import JobCancelled
from sources.errors.ui import JobRefused
from sources.services import Services
from sources.ui.jobs import (
    FREE_PARALLEL,
    Executor,
    Job,
    JobContext,
    JobInput,
    JobKind,
    JobManager,
    JobResult,
    JobSpec,
    JobState,
    LockGroup,
    OutputBuffer,
)
from tests.JT.helpers import suite_exit_code


class _Held(Executor):
    """
        Executor that holds bodies until `release` (no Textual).
    """

    def __init__(self) -> None:
        """
            Create it.

            Returns
            ----------
            None
                Nothing.
        """
        self.held: dict[int, Callable[[], None]] = {}

    def start(self, job: Job, run: Callable[[], None]) -> None:
        """
            Hold a body.

            Parameters
            ----------
            job : Job
                The job.
            run : Callable[[], None]
                The body.

            Returns
            ----------
            None
                Nothing.
        """
        self.held[job.id] = run

    def release(self, job_id: int) -> None:
        """
            Run a held body in a thread and wait for it.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        thread: threading.Thread = threading.Thread(target=self.held.pop(job_id))
        thread.start()
        thread.join(10)


def _manager() -> tuple[JobManager, _Held, list[Callable[[], None]]]:
    """
        A manager whose posted callbacks are collected (run them with `_drain`).

        Returns
        ----------
        tuple[JobManager, _Held, list[Callable[[], None]]]
            The manager, its executor, the posted callbacks.
    """
    posted: list[Callable[[], None]] = []
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), Path.cwd())
    executor: _Held = _Held()
    return JobManager(services, posted.append, executor=executor), executor, posted


def _drain(posted: list[Callable[[], None]]) -> None:
    """
        Run the posted callbacks (what the UI thread would do).

        Parameters
        ----------
        posted : list[Callable[[], None]]
            Callbacks.

        Returns
        ----------
        None
            Nothing.
    """
    while posted:
        posted.pop(0)()


def _spec(kind: JobKind, code: ExitCode = ExitCode.OK, body: Callable[[JobContext], JobResult] | None = None, **kwargs: object) -> JobSpec:
    """
        A job spec with a trivial body.

        Parameters
        ----------
        kind : JobKind
            Kind.
        code : ExitCode
            Exit code of the body.
        body : Callable[[JobContext], JobResult] | None
            Body (default: returns code).
        **kwargs : object
            Other spec fields.

        Returns
        ----------
        JobSpec
            The spec.
    """
    return JobSpec(kind, kind.value, (kind.value,), body or (lambda context: JobResult(code)), **kwargs)  # type: ignore[arg-type]


def JT_jobs_states_of_exit_codes() -> None:
    """
        0, 10 and 84 are done; 1 to 5 and exceptions are failed (UIJ-01).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    expected: dict[ExitCode, JobState] = {ExitCode.OK: JobState.DONE, ExitCode.UPDATE_AVAILABLE: JobState.DONE,
                                          ExitCode.FINDINGS: JobState.DONE, ExitCode.INTERNAL: JobState.FAILED,
                                          ExitCode.USAGE: JobState.FAILED, ExitCode.CONFIG: JobState.FAILED,
                                          ExitCode.ENVIRONMENT: JobState.FAILED, ExitCode.TIMEOUT: JobState.FAILED}
    for code, state in expected.items():
        job: Job = manager.submit(_spec(JobKind.READ, code))
        executor.release(job.id)
        Assertion.eq(job.state, state, f"exit {int(code)}")

    def boom(context: JobContext) -> JobResult:
        raise ValueError("boom")
    job = manager.submit(_spec(JobKind.READ, body=boom))
    executor.release(job.id)
    Assertion.eq(job.state, JobState.FAILED, "exception not failed")
    Assertion.eq(job.exit_code, ExitCode.INTERNAL, "exception exit code")


def JT_jobs_writes_one_at_a_time() -> None:
    """
        Write jobs run one at a time, in order (ui/02 section 4).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    first: Job = manager.submit(_spec(JobKind.FIX))
    second: Job = manager.submit(_spec(JobKind.CONFIG_WRITE))
    Assertion.eq((first.state, second.state), (JobState.RUNNING, JobState.QUEUED), "second write started")
    executor.release(first.id)
    Assertion.eq(second.state, JobState.RUNNING, "second write did not start after the first")


def JT_jobs_free_limit() -> None:
    """
        At most FREE_PARALLEL free jobs run at once (UIJ-08).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    jobs: list[Job] = [manager.submit(_spec(JobKind.READ)) for _ in range(FREE_PARALLEL + 1)]
    Assertion.eq(sum(1 for job in jobs if job.state is JobState.RUNNING), FREE_PARALLEL, "free limit")
    executor.release(jobs[0].id)
    Assertion.eq(jobs[-1].state, JobState.RUNNING, "queued free job did not start")


def JT_jobs_install_exclusive() -> None:
    """
        An update waits for running jobs, and refuses new ones while it runs (ui/02 section 4).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    read: Job = manager.submit(_spec(JobKind.READ))
    update: Job = manager.submit(_spec(JobKind.UPDATE))
    Assertion.eq(update.state, JobState.QUEUED, "update started while a job runs")
    try:
        manager.submit(_spec(JobKind.READ))
        refused: bool = False
    except JobRefused:
        refused = True
    Assertion(refused, "a job was accepted while an update is queued")
    executor.release(read.id)
    Assertion.eq(update.state, JobState.RUNNING, "update did not start")


def JT_jobs_cancel_rules() -> None:
    """
        A queued job is cancelled at once; a running write cannot be cancelled; a running read becomes cancelled when
        its body returns (ui/02 section 9).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    write: Job = manager.submit(_spec(JobKind.FIX))
    queued: Job = manager.submit(_spec(JobKind.ROLLBACK))
    Assertion(not manager.cancel(write.id), "running write cancelled")
    Assertion(manager.cancel(queued.id), "queued job not cancelled")
    Assertion.eq(queued.state, JobState.CANCELLED, "queued job state")
    read: Job = manager.submit(_spec(JobKind.READ))
    Assertion(manager.cancel(read.id), "running read not cancelled")
    Assertion.eq(read.state, JobState.CANCELLING, "running read state")
    executor.release(read.id)
    Assertion.eq(read.state, JobState.CANCELLED, "cancelled read state after its end")


def JT_jobs_key_supersedes() -> None:
    """
        A new check of the same project cancels the previous one, whose on_done is not called (UI-05).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    done: list[int] = []
    first: Job = manager.submit(_spec(JobKind.CHECK, key="check:/p", on_done=lambda job: done.append(job.id)))
    second: Job = manager.submit(_spec(JobKind.CHECK, key="check:/p", on_done=lambda job: done.append(job.id)))
    Assertion(first.superseded, "first check not superseded")
    executor.release(first.id)
    executor.release(second.id)
    _drain(posted)
    Assertion.eq(done, [second.id], "on_done of a superseded check was called")


def JT_jobs_check_waits_for_write() -> None:
    """
        A check waits for a running write before it reads the files (plan 17 section 3.2).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    order: list[str] = []
    gate: threading.Event = threading.Event()

    def write(context: JobContext) -> JobResult:
        gate.wait(5)
        order.append("write")
        return JobResult()

    def check(context: JobContext) -> JobResult:
        order.append("check")
        return JobResult()
    writer: Job = manager.submit(_spec(JobKind.FIX, body=write))
    checker: Job = manager.submit(_spec(JobKind.CHECK, body=check))
    write_thread: threading.Thread = threading.Thread(target=executor.held.pop(writer.id))
    check_thread: threading.Thread = threading.Thread(target=executor.held.pop(checker.id))
    write_thread.start()
    deadline: float = time.monotonic() + 5
    while not manager._file_lock._writer and time.monotonic() < deadline:
        time.sleep(0.001)
    Assertion(manager._file_lock._writer, "the write did not take the file lock")
    check_thread.start()
    check_thread.join(0.2)
    Assertion.eq(order, [], "check ran while the write held the files")
    gate.set()
    write_thread.join(5)
    check_thread.join(5)
    Assertion.eq(order, ["write", "check"], "check read the files during a write")


def JT_jobs_output_and_streams() -> None:
    """
        A body writes to its job streams; stdout is not a TTY and FORCE_COLOR is set (UIJ-03).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    seen: dict[str, object] = {}

    def body(context: JobContext) -> JobResult:
        context.services.stdout.write("out 1\nout")
        context.services.stderr.write("err\n")
        seen["tty"] = context.services.is_tty(context.services.stdout)
        seen["force"] = context.services.env.get("FORCE_COLOR")
        return JobResult()
    job: Job = manager.submit(_spec(JobKind.READ, body=body))
    executor.release(job.id)
    Assertion.eq(job.output.lines(), [("stdout", "out 1"), ("stderr", "err"), ("stdout", "out")], "captured output")
    Assertion.eq(seen, {"tty": False, "force": "1"}, "stream seams")


def JT_jobs_output_limit() -> None:
    """
        The output keeps the last lines only and counts the dropped ones.

        Returns
        ----------
        None
            Nothing.
    """
    buffer: OutputBuffer = OutputBuffer(limit=3)
    buffer.write("stdout", "a\nb\nc\nd\ne\n")
    Assertion.eq([line for _, line in buffer.lines()], ["c", "d", "e"], "kept lines")
    Assertion.eq(buffer.dropped, 2, "dropped count")


def JT_jobs_input_channel() -> None:
    """
        The input channel answers questions line by line and ends with close_input (ui/02 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    channel: JobInput = JobInput(interactive=True)
    channel.feed("yes")
    channel.close_input()
    Assertion(channel.isatty(), "interactive channel is not a TTY")
    Assertion.eq(channel.readline(), "yes\n", "first line")
    Assertion.eq(channel.readline(), "", "end of input")


def JT_jobs_finished_kept() -> None:
    """
        clear_finished keeps only the running jobs.

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    done: Job = manager.submit(_spec(JobKind.READ))
    executor.release(done.id)
    running: Job = manager.submit(_spec(JobKind.READ))
    manager.clear_finished()
    Assertion.eq([job.id for job in manager.jobs], [running.id], "finished job kept")


def JT_jobs_group_override() -> None:
    """
        A console job takes the group of its command (ui/02 section 4).

        Returns
        ----------
        None
            Nothing.
    """
    manager, executor, posted = _manager()
    job: Job = manager.submit(_spec(JobKind.CONSOLE, group=LockGroup.WRITE))
    Assertion.eq(job.group, LockGroup.WRITE, "console job group")


def JT_jobs_check_progress() -> None:
    """
        A check job reports its file progress only when the step or the percentage changes; the header shows the
        progress of the running check (`Checking 200/200 files (100%)`), not of other jobs or of a phase without
        files, and the jobs panel adds the percentage. Once the job is cancelled, the next report stops the check
        (`JobCancelled`).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import PROGRESS_CHECKING, PROGRESS_PARSING
    from sources.engine.progress import CheckProgress
    from sources.ui.backend.check import _job_progress
    from sources.ui.jobs import JobProgress
    from sources.ui.overlays.jobs_panel import job_result_text
    from sources.ui.shell.bars import check_progress_text

    job: Job = Job(1, _spec(JobKind.CHECK), LockGroup.ANALYSIS, JobState.RUNNING)
    changes: list[JobProgress | None] = []
    report: Callable[[CheckProgress], None] = _job_progress(JobContext(job, Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), Path.cwd()),
                                                                       lambda changed: changes.append(changed.progress)))
    for done in range(1, 201):
        report(CheckProgress(PROGRESS_PARSING if done <= 100 else PROGRESS_CHECKING, done if done <= 100 else done - 100, 100))
    Assertion.eq(len(changes), 200, "one change per percentage")
    for done in (1, 1, 1):
        report(CheckProgress(PROGRESS_CHECKING, 100, 100))
    Assertion.eq(len(changes), 200, "same state reported again")
    Assertion.eq(check_progress_text([job]), "Checking 100/100 files (100%)", "header")
    Assertion.eq(job_result_text(job), "Checking [100/100] 100%", "jobs panel")
    job.cancel_event.set()
    try:
        report(CheckProgress(PROGRESS_CHECKING, 1, 100))
        stopped: bool = False
    except JobCancelled:
        stopped = True
    Assertion(stopped, "a cancelled check job goes on")
    other: Job = Job(2, _spec(JobKind.READ), LockGroup.ANALYSIS, JobState.RUNNING, JobProgress("Checking", 1, 2))
    phase: Job = Job(3, _spec(JobKind.CHECK), LockGroup.ANALYSIS, JobState.RUNNING, JobProgress("analyze"))
    Assertion.eq((check_progress_text([other, phase]), check_progress_text([])), (None, None), "no file progress")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/ui/jobs.py (ui/11 section 8, model part; no Textual).
JTT_JCCS_UI_JobsModel: JarTest = JarTest()
JTT_JCCS_UI_JobsModel.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_JobsModel.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_JobsModel))
