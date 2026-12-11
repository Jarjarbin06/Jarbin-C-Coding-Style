import io
import itertools
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from sources.enums import ExitCode
from sources.errors.control import JobCancelled
from sources.errors.ui import JobRefused
from sources.services import Services


# Finished jobs kept for the session (ui/02 section 11).
FINISHED_JOBS_KEPT: int = 100

# Lines kept in the output of one job (ui/01 section 8: 5 000 lines of console output).
OUTPUT_LINES_KEPT: int = 5000

# Jobs of the free group that run at once; others wait (ui/02 UIJ-08).
FREE_PARALLEL: int = 4

# Exit codes that are results, not failures (ui/02 UIJ-01).
RESULT_EXIT_CODES: frozenset[ExitCode] = frozenset({ExitCode.OK, ExitCode.UPDATE_AVAILABLE, ExitCode.FINDINGS})


class JobKind(StrEnum):
    """
        What a job does (ui/02 section 3).
        (StrEnum)

        Attributes
        ----------
        CHECK : str
            Analysis of a project.
        FIX : str
            `check --fix`, `--diff`, fix sessions.
        ROLLBACK : str
            `check --rollback`.
        LIVE : str
            Live mode (each run is a check job).
        CONFIG_WRITE : str
            Writes of configuration and rule files, `init`, presets.
        MAINTENANCE : str
            `--clean`, `--clean-all`, `--restore`, `--clean-backups`, `history --forget`.
        READ : str
            Commands that only read (rule listings, explain, stats, score, history, info, prompt, paths...).
        DOCTOR : str
            `doctor` (and `doctor --fix`, which is a write).
        SELFTEST : str
            `test`, in a child interpreter.
        UPDATE : str
            `update` installs, in a child interpreter.
        EXPORT : str
            Report, badge and JSON exports, completion scripts, prompt snippets.
        CONSOLE : str
            A command line typed in the console.
    """

    # Analysis of a project.
    CHECK = "check"
    # Fixes.
    FIX = "fix"
    # Rollback of a fix journal.
    ROLLBACK = "rollback"
    # Live mode.
    LIVE = "live"
    # Configuration writes.
    CONFIG_WRITE = "config-write"
    # Clean, restore, backups, forget.
    MAINTENANCE = "maintenance"
    # Read-only commands.
    READ = "read"
    # Doctor.
    DOCTOR = "doctor"
    # Self-test.
    SELFTEST = "selftest"
    # Update.
    UPDATE = "update"
    # Exports.
    EXPORT = "export"
    # Console command line.
    CONSOLE = "console"


class LockGroup(StrEnum):
    """
        Lock group of a job (ui/02 section 4, UIJ-08).
        (StrEnum)

        Attributes
        ----------
        ANALYSIS : str
            Checks: shared read lock on the files; a new check of the project drops the previous one's result.
        WRITE : str
            Writes: one at a time, exclusive lock on the files, never cancelled once started.
        INSTALL : str
            Update: exclusive with everything.
        FREE : str
            Read-only jobs: at most FREE_PARALLEL at once.
    """

    # Checks.
    ANALYSIS = "analysis"
    # Writes.
    WRITE = "write"
    # Update.
    INSTALL = "install"
    # Read-only jobs.
    FREE = "free"


class JobState(StrEnum):
    """
        State of a job (ui/02 section 2).
        (StrEnum)

        Attributes
        ----------
        QUEUED : str
            Waiting for its lock group.
        RUNNING : str
            Running.
        CANCELLING : str
            Cancel asked, the body has not returned yet.
        DONE : str
            Ended with a result (exit 0, 10 or 84).
        FAILED : str
            Ended with an exception or an exit code of 1 to 5.
        CANCELLED : str
            Cancelled.
    """

    # Waiting.
    QUEUED = "queued"
    # Running.
    RUNNING = "running"
    # Cancel asked.
    CANCELLING = "cancelling"
    # Ended with a result.
    DONE = "done"
    # Ended with an error.
    FAILED = "failed"
    # Cancelled.
    CANCELLED = "cancelled"


# Lock group of each kind (ui/02 section 4); a console job takes the group of its command.
KIND_GROUPS: MappingProxyType[JobKind, LockGroup] = MappingProxyType({
    JobKind.CHECK: LockGroup.ANALYSIS,
    JobKind.LIVE: LockGroup.FREE,
    JobKind.FIX: LockGroup.WRITE,
    JobKind.ROLLBACK: LockGroup.WRITE,
    JobKind.CONFIG_WRITE: LockGroup.WRITE,
    JobKind.MAINTENANCE: LockGroup.WRITE,
    JobKind.READ: LockGroup.FREE,
    JobKind.DOCTOR: LockGroup.FREE,
    JobKind.SELFTEST: LockGroup.FREE,
    JobKind.UPDATE: LockGroup.INSTALL,
    JobKind.EXPORT: LockGroup.FREE,
    JobKind.CONSOLE: LockGroup.FREE,
})

# States of a finished job.
FINISHED_STATES: frozenset[JobState] = frozenset({JobState.DONE, JobState.FAILED, JobState.CANCELLED})



@dataclass(slots=True)
class JobProgress:
    """
        Progress of a running job (ui/02 section 6).
        (dataclass)

        Attributes
        ----------
        phase : str
            Current phase or step (`discover`, `analyze`, `[312/549]`...).
        done : int | None
            Units done, None for an indeterminate progress.
        total : int | None
            Units in all, None when unknown.
    """

    phase: str = ""
    done: int | None = None
    total: int | None = None

    def fraction(self) -> float | None:
        """
            Done units over total units.

            Returns
            ----------
            float | None
                Between 0 and 1, or None when indeterminate.
        """
        if self.done is None or not self.total:
            return None
        return max(0.0, min(1.0, self.done / self.total))


class OutputBuffer:
    """
        Captured output of a job: lines tagged by stream, ANSI kept, at most OUTPUT_LINES_KEPT lines. Thread-safe.

        Attributes
        ----------
        dropped : int
            Lines dropped from the start because of the limit.
    """

    def __init__(self, limit: int = OUTPUT_LINES_KEPT) -> None:
        """
            Create an empty buffer.

            Parameters
            ----------
            limit : int
                Lines kept.

            Returns
            ----------
            None
                Nothing.
        """
        self._lines: deque[tuple[str, str]] = deque(maxlen=limit)
        self._partial: dict[str, str] = {}
        self._lock: threading.Lock = threading.Lock()
        self.dropped: int = 0
        self.version: int = 0

    def write(self, stream: str, text: str) -> None:
        """
            Append text of a stream; complete lines are stored, the rest waits for its newline.

            Parameters
            ----------
            stream : str
                `stdout` or `stderr`.
            text : str
                The text.

            Returns
            ----------
            None
                Nothing.
        """
        with self._lock:
            pending: str = self._partial.get(stream, "") + text
            *complete, rest = pending.split("\n")
            for line in complete:
                if len(self._lines) == self._lines.maxlen:
                    self.dropped += 1
                self._lines.append((stream, line))
            self._partial[stream] = rest
            self.version += 1

    def flush(self) -> None:
        """
            Store the unfinished lines (end of the job).

            Returns
            ----------
            None
                Nothing.
        """
        with self._lock:
            for stream, rest in list(self._partial.items()):
                if rest:
                    self._lines.append((stream, rest))
            self._partial.clear()
            self.version += 1

    def lines(self) -> list[tuple[str, str]]:
        """
            Stored lines and the unfinished ones, in order.

            Returns
            ----------
            list[tuple[str, str]]
                (stream, line) pairs.
        """
        with self._lock:
            result: list[tuple[str, str]] = list(self._lines)
            result.extend((stream, rest) for stream, rest in self._partial.items() if rest)
            return result

    def complete_lines(self) -> list[tuple[str, str]]:
        """
            Stored lines only (without the unfinished ones).

            Returns
            ----------
            list[tuple[str, str]]
                (stream, line) pairs.
        """
        with self._lock:
            return list(self._lines)

    def text(self, stream: str | None = None) -> str:
        """
            Output as one string.

            Parameters
            ----------
            stream : str | None
                Only this stream, or every stream.

            Returns
            ----------
            str
                The lines joined with newlines.
        """
        return "\n".join(line for name, line in self.lines() if stream is None or name == stream)


class JobStream(io.TextIOBase):
    """
        Writable stream of a thread job (UIJ-03): what a command writes goes to the job output.
        (TextIOBase -> JobStream)
    """

    def __init__(self, buffer: OutputBuffer, name: str, on_write: Callable[[], None] | None = None) -> None:
        """
            Create the stream.

            Parameters
            ----------
            buffer : OutputBuffer
                Output of the job.
            name : str
                `stdout` or `stderr`.
            on_write : Callable[[], None] | None
                Called after each write (the manager throttles the UI refresh).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._buffer: OutputBuffer = buffer
        self._name: str = name
        self._on_write: Callable[[], None] | None = on_write

    @property
    def encoding(self) -> str:
        """
            Encoding of the stream.

            Returns
            ----------
            str
                Always utf-8.
        """
        return "utf-8"

    def writable(self) -> bool:
        """
            Whether the stream accepts writes.

            Returns
            ----------
            bool
                Always True.
        """
        return True

    def isatty(self) -> bool:
        """
            Whether the stream is a terminal: never, so no cursor sequences are captured (ui/02 section 5).

            Returns
            ----------
            bool
                Always False.
        """
        return False

    def write(self, text: str) -> int:
        """
            Append text to the job output.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            int
                Characters written.
        """
        self._buffer.write(self._name, text)
        if self._on_write is not None:
            self._on_write()
        return len(text)


class JobInput(io.TextIOBase):
    """
        Input channel of a job (ui/02 section 8): lines typed in the console or answered in a modal. `close` sends
        the end of input (`Ctrl+D`).
        (TextIOBase -> JobInput)
    """

    def __init__(self, interactive: bool = False) -> None:
        """
            Create an empty channel.

            Parameters
            ----------
            interactive : bool
                Whether the channel answers questions (then it reports itself as a terminal).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._interactive: bool = interactive
        self._closed_input: bool = False
        self._pending: str = ""
        self.waiting: bool = False

    @property
    def encoding(self) -> str:
        """
            Encoding of the stream.

            Returns
            ----------
            str
                Always utf-8.
        """
        return "utf-8"

    def readable(self) -> bool:
        """
            Whether the stream can be read.

            Returns
            ----------
            bool
                Always True.
        """
        return True

    def isatty(self) -> bool:
        """
            Whether the channel answers questions like a terminal.

            Returns
            ----------
            bool
                True for an interactive channel.
        """
        return self._interactive

    def feed(self, line: str) -> None:
        """
            Send one line.

            Parameters
            ----------
            line : str
                The line, without its newline.

            Returns
            ----------
            None
                Nothing.
        """
        self._queue.put(line + "\n")

    def close_input(self) -> None:
        """
            Send the end of input.

            Returns
            ----------
            None
                Nothing.
        """
        self._queue.put(None)

    def _next(self) -> str | None:
        """
            Next chunk sent, waiting for it.

            Returns
            ----------
            str | None
                The chunk, or None at the end of input.
        """
        if self._closed_input:
            return None
        self.waiting = True
        try:
            item: str | None = self._queue.get()
        finally:
            self.waiting = False
        if item is None:
            self._closed_input = True
        return item

    def readline(self, size: int | None = -1) -> str:
        """
            Read one line, waiting for it.

            Parameters
            ----------
            size : int | None
                Ignored.

            Returns
            ----------
            str
                The line with its newline, or an empty string at the end of input.
        """
        if self._pending:
            line, self._pending = self._pending, ""
            return line
        item: str | None = self._next()
        return item or ""

    def read(self, size: int | None = -1) -> str:
        """
            Read everything until the end of input.

            Parameters
            ----------
            size : int | None
                Ignored.

            Returns
            ----------
            str
                The text.
        """
        chunks: list[str] = [self._pending]
        self._pending = ""
        while True:
            item: str | None = self._next()
            if item is None:
                return "".join(chunks)
            chunks.append(item)


@dataclass(slots=True)
class JobResult:
    """
        What a job body returns.
        (dataclass)

        Attributes
        ----------
        exit_code : ExitCode
            The exit code the command line would return.
        result : object | None
            Structured result for the screen.
    """

    exit_code: ExitCode = ExitCode.OK
    result: object | None = None


@dataclass(slots=True)
class JobSpec:
    """
        Everything needed to start (and rerun) a job.
        (dataclass)

        Attributes
        ----------
        kind : JobKind
            What the job does.
        title : str
            Short title (`Check`, `Self-test`).
        argv : tuple[str, ...]
            Equivalent jccs command line, without the program name.
        body : Callable[[JobContext], JobResult]
            The work, run in a worker thread.
        group : LockGroup | None
            Lock group, None for the group of the kind.
        cwd : Path | None
            Working directory of the command (the project root).
        interactive : bool
            Whether the job reads answers from its input channel.
        key : str | None
            Exclusive key: a new job with the same key cancels the previous one (checks of a project).
        on_done : Callable[[Job], None] | None
            Called in the UI thread when the job ends.
        reloads : frozenset[str]
            What the app reloads when the job ends (ui/02 section 7).
    """

    kind: JobKind
    title: str
    argv: tuple[str, ...]
    body: Callable[["JobContext"], JobResult]
    group: LockGroup | None = None
    cwd: Path | None = None
    interactive: bool = False
    key: str | None = None
    on_done: Callable[["Job"], None] | None = None
    reloads: frozenset[str] = frozenset()


@dataclass(eq=False)
class Job:
    """
        One action of the UI (ui/02 section 2).
        (dataclass)

        Attributes
        ----------
        id : int
            Session-unique, increasing.
        spec : JobSpec
            How the job was asked.
        group : LockGroup
            Lock group.
        state : JobState
            Current state.
        progress : JobProgress | None
            Progress, None for an indeterminate one.
        output : OutputBuffer
            Captured output.
        stdin : JobInput
            Input channel.
        exit_code : ExitCode | None
            Exit code once finished.
        result : object | None
            Structured result.
        error : BaseException | None
            Exception of a failed job.
        started : float | None
            Start time (clock of the manager).
        ended : float | None
            End time.
        cancel_event : threading.Event
            Set when a cancel is asked.
        notice : str | None
            Warning the job gave while running (`JobContext.notice`), shown once as a toast.
    """

    id: int
    spec: JobSpec
    group: LockGroup
    state: JobState = JobState.QUEUED
    progress: JobProgress | None = None
    output: OutputBuffer = field(default_factory=OutputBuffer)
    stdin: JobInput = field(default_factory=JobInput)
    exit_code: ExitCode | None = None
    result: object | None = None
    error: BaseException | None = None
    started: float | None = None
    ended: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    superseded: bool = False
    notice: str | None = None

    @property
    def kind(self) -> JobKind:
        """
            Kind of the job.

            Returns
            ----------
            JobKind
                The kind.
        """
        return self.spec.kind

    @property
    def title(self) -> str:
        """
            Title of the job.

            Returns
            ----------
            str
                The title.
        """
        return self.spec.title

    @property
    def argv(self) -> tuple[str, ...]:
        """
            Equivalent command line.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        return self.spec.argv

    @property
    def finished(self) -> bool:
        """
            Whether the job ended.

            Returns
            ----------
            bool
                True when done, failed or cancelled.
        """
        return self.state in FINISHED_STATES

    def duration(self, now: float) -> float | None:
        """
            Running time.

            Parameters
            ----------
            now : float
                Current time of the manager clock.

            Returns
            ----------
            float | None
                Seconds, None before the start.
        """
        if self.started is None:
            return None
        return (self.ended if self.ended is not None else now) - self.started


class JobContext:
    """
        What a job body receives: its job, process seams bound to the job streams, progress and cancellation.
    """

    def __init__(self, job: Job, services: Services, changed: Callable[[Job], None]) -> None:
        """
            Create the context.

            Parameters
            ----------
            job : Job
                The job.
            services : Services
                Seams whose streams are the job streams.
            changed : Callable[[Job], None]
                Called when the progress changes.

            Returns
            ----------
            None
                Nothing.
        """
        self.job: Job = job
        self.services: Services = services
        self._changed: Callable[[Job], None] = changed

    @property
    def cancelled(self) -> bool:
        """
            Whether a cancel was asked.

            Returns
            ----------
            bool
                True after `JobManager.cancel`.
        """
        return self.job.cancel_event.is_set()

    def check_cancelled(self) -> None:
        """
            Stop the body at a safe point when a cancel was asked.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            JobCancelled
                A cancel was asked.
        """
        if self.cancelled:
            raise JobCancelled()

    def progress(self, phase: str, done: int | None = None, total: int | None = None) -> None:
        """
            Report the progress.

            Parameters
            ----------
            phase : str
                Current phase.
            done : int | None
                Units done.
            total : int | None
                Units in all.

            Returns
            ----------
            None
                Nothing.
        """
        self.job.progress = JobProgress(phase, done, total)
        self._changed(self.job)

    def notice(self, text: str) -> None:
        """
            Give a warning while running: the app shows it once as a toast (a long check, for example).

            Parameters
            ----------
            text : str
                The warning.

            Returns
            ----------
            None
                Nothing.
        """
        self.job.notice = text
        self._changed(self.job)


class Executor:
    """
        Runs job bodies (UIQ-15 seam): the production executor starts one daemon thread per job; tests replace it
        with a step executor that runs bodies when the test says so.
    """

    def start(self, job: Job, run: Callable[[], None]) -> None:
        """
            Run a job body in the background.

            Parameters
            ----------
            job : Job
                The job.
            run : Callable[[], None]
                What to run (the body wrapped by the manager).

            Returns
            ----------
            None
                Nothing.
        """
        thread: threading.Thread = threading.Thread(target=run, name=f"jccs-job-{job.id}", daemon=True)
        thread.start()


class _FileLock:
    """
        Shared (analysis) and exclusive (write) lock on the project files (plan 17 section 3.2, ui/02 section 4).
    """

    def __init__(self) -> None:
        """
            Create the lock.

            Returns
            ----------
            None
                Nothing.
        """
        self._condition: threading.Condition = threading.Condition()
        self._readers: int = 0
        self._writer: bool = False

    def acquire_shared(self) -> None:
        """
            Take the lock for reading, waiting for a writer.

            Returns
            ----------
            None
                Nothing.
        """
        with self._condition:
            while self._writer:
                self._condition.wait()
            self._readers += 1

    def release_shared(self) -> None:
        """
            Release a reading lock.

            Returns
            ----------
            None
                Nothing.
        """
        with self._condition:
            self._readers -= 1
            self._condition.notify_all()

    def acquire_exclusive(self) -> None:
        """
            Take the lock for writing, waiting for readers and writers.

            Returns
            ----------
            None
                Nothing.
        """
        with self._condition:
            while self._writer or self._readers:
                self._condition.wait()
            self._writer = True

    def release_exclusive(self) -> None:
        """
            Release the writing lock.

            Returns
            ----------
            None
                Nothing.
        """
        with self._condition:
            self._writer = False
            self._condition.notify_all()


class JobManager:
    """
        Submits, schedules, runs and cancels jobs with the rules of ui/02 section 4; never imports Textual. The app
        gives it `post`, which runs a callback in the UI thread.

        Attributes
        ----------
        jobs : list[Job]
            Every job of the session still kept, oldest first.
    """

    def __init__(self, services: Services, post: Callable[[Callable[[], None]], None], *,
                 executor: Executor | None = None, clock: Callable[[], float] = time.monotonic,
                 env: Mapping[str, str] | None = None) -> None:
        """
            Create the manager.

            Parameters
            ----------
            services : Services
                Seams of the UI process (environment, working directory).
            post : Callable[[Callable[[], None]], None]
                Runs a callback in the UI thread (thread-safe).
            executor : Executor | None
                Runs bodies (default: one thread per job).
            clock : Callable[[], float]
                Monotonic clock.
            env : Mapping[str, str] | None
                Environment given to jobs (default: the one of services).

            Returns
            ----------
            None
                Nothing.
        """
        self._services: Services = services
        self._post: Callable[[Callable[[], None]], None] = post
        self._executor: Executor = executor or Executor()
        self._clock: Callable[[], float] = clock
        self._env: Mapping[str, str] = env if env is not None else services.env
        self._ids: itertools.count[int] = itertools.count(1)
        self._lock: threading.RLock = threading.RLock()
        self._file_lock: _FileLock = _FileLock()
        self._listeners: list[Callable[[Job], None]] = []
        self._finish_listeners: list[Callable[[Job], None]] = []
        self._pending_refresh: set[int] = set()
        self.jobs: list[Job] = []

    def subscribe(self, listener: Callable[[Job], None], *, finished_only: bool = False) -> None:
        """
            Be told (in the UI thread) when a job changes or ends.

            Parameters
            ----------
            listener : Callable[[Job], None]
                Called with the job.
            finished_only : bool
                Only when a job ends.

            Returns
            ----------
            None
                Nothing.
        """
        (self._finish_listeners if finished_only else self._listeners).append(listener)

    def now(self) -> float:
        """
            Current time of the manager clock.

            Returns
            ----------
            float
                Seconds.
        """
        return self._clock()

    def running(self) -> list[Job]:
        """
            Jobs not finished yet.

            Returns
            ----------
            list[Job]
                Queued, running and cancelling jobs.
        """
        with self._lock:
            return [job for job in self.jobs if not job.finished]

    def get(self, job_id: int) -> Job | None:
        """
            Job of an id.

            Parameters
            ----------
            job_id : int
                The id.

            Returns
            ----------
            Job | None
                The job, or None when it is not kept anymore.
        """
        with self._lock:
            return next((job for job in self.jobs if job.id == job_id), None)

    def submit(self, spec: JobSpec) -> Job:
        """
            Add a job; it starts as soon as its lock group allows.

            Parameters
            ----------
            spec : JobSpec
                The job.

            Returns
            ----------
            Job
                The new job.

            Raises
            ----------
            JobRefused
                An update runs (install group).
        """
        group: LockGroup = spec.group or KIND_GROUPS[spec.kind]
        with self._lock:
            if any(job.group is LockGroup.INSTALL and not job.finished for job in self.jobs):
                raise JobRefused("Update in progress: wait for it to end.")
            job: Job = Job(next(self._ids), spec, group, stdin=JobInput(spec.interactive))
            if spec.key is not None:
                for previous in self.jobs:
                    if previous.spec.key == spec.key and not previous.finished:
                        previous.superseded = True
                        self._cancel_locked(previous)
            self.jobs.append(job)
            self._prune()
        self._notify(job)
        self._schedule()
        return job

    def rerun(self, job_id: int) -> Job | None:
        """
            Submit a job again with the same spec.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            Job | None
                The new job, or None when the job is not kept.
        """
        job: Job | None = self.get(job_id)
        return None if job is None else self.submit(job.spec)

    def cancel(self, job_id: int) -> bool:
        """
            Cancel a job (ui/02 section 9): a queued job is removed; a running job is told to stop, except a write,
            which cannot be cancelled once started.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            bool
                Whether the cancel was taken into account.
        """
        with self._lock:
            job: Job | None = self.get(job_id)
            if job is None or job.finished:
                return False
            if job.state is JobState.RUNNING and job.group is LockGroup.WRITE:
                return False
            taken: bool = self._cancel_locked(job)
        self._notify(job)
        if job.finished:
            self._finished(job)
        return taken

    def _cancel_locked(self, job: Job) -> bool:
        """
            Cancel with the manager lock held.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            bool
                Always True.
        """
        job.cancel_event.set()
        if job.state is JobState.QUEUED:
            job.state = JobState.CANCELLED
            job.ended = self._clock()
        elif job.state is JobState.RUNNING:
            job.state = JobState.CANCELLING
        return True

    def clear_finished(self) -> None:
        """
            Forget finished jobs (jobs panel `D`).

            Returns
            ----------
            None
                Nothing.
        """
        with self._lock:
            self.jobs = [job for job in self.jobs if not job.finished]

    def _prune(self) -> None:
        """
            Keep at most FINISHED_JOBS_KEPT finished jobs.

            Returns
            ----------
            None
                Nothing.
        """
        finished: list[Job] = [job for job in self.jobs if job.finished]
        for job in finished[:max(0, len(finished) - FINISHED_JOBS_KEPT)]:
            self.jobs.remove(job)

    def _can_start(self, job: Job, running: list[Job]) -> bool:
        """
            Whether a queued job may start now (ui/02 section 4).

            Parameters
            ----------
            job : Job
                The queued job.
            running : list[Job]
                Running and cancelling jobs.

            Returns
            ----------
            bool
                True when its group allows it.
        """
        if any(other.group is LockGroup.INSTALL for other in running):
            return False
        if job.group is LockGroup.INSTALL:
            return not running
        if job.group is LockGroup.WRITE:
            return not any(other.group is LockGroup.WRITE for other in running)
        if job.group is LockGroup.FREE:
            return sum(1 for other in running if other.group is LockGroup.FREE) < FREE_PARALLEL
        return True

    def _schedule(self) -> None:
        """
            Start every queued job its group allows, in submission order.

            Returns
            ----------
            None
                Nothing.
        """
        started: list[Job] = []
        with self._lock:
            for job in self.jobs:
                if job.state is not JobState.QUEUED:
                    continue
                running: list[Job] = [other for other in self.jobs if other.state in (JobState.RUNNING, JobState.CANCELLING)]
                if not self._can_start(job, running):
                    if job.group in (LockGroup.WRITE, LockGroup.INSTALL):
                        break
                    continue
                job.state = JobState.RUNNING
                job.started = self._clock()
                started.append(job)
        for job in started:
            self._notify(job)
            self._executor.start(job, lambda job=job: self._run(job))

    def _services_for(self, job: Job) -> Services:
        """
            Seams of a thread job (UIJ-03): job streams, input channel, copied environment, project directory, and the
            addon candidates injected in the UI services (tests).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            Services
                The seams.
        """
        env: dict[str, str] = dict(self._env)
        if "NO_COLOR" not in env and "JCCS_NO_COLOR" not in env:
            env["FORCE_COLOR"] = "1"
        refresh: Callable[[], None] = lambda: self._throttled(job)
        return Services(
            stdin=job.stdin,
            stdout=JobStream(job.output, "stdout", refresh),
            stderr=JobStream(job.output, "stderr", refresh),
            env=MappingProxyType(env),
            cwd=job.spec.cwd or self._services.cwd,
            addon_candidates=self._services.addon_candidates,
        )

    def _run(self, job: Job) -> None:
        """
            Run a job body in its worker, with its file lock, and record the outcome.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        context: JobContext = JobContext(job, self._services_for(job), self._throttled)
        shared: bool = job.group is LockGroup.ANALYSIS
        exclusive: bool = job.group in (LockGroup.WRITE, LockGroup.INSTALL)
        try:
            if shared:
                self._file_lock.acquire_shared()
            elif exclusive:
                self._file_lock.acquire_exclusive()
            try:
                if job.cancel_event.is_set() and job.group is not LockGroup.WRITE:
                    raise JobCancelled()
                outcome: JobResult = job.spec.body(context)
                job.exit_code = outcome.exit_code
                job.result = outcome.result
                if job.cancel_event.is_set() and job.group is not LockGroup.WRITE:
                    job.state = JobState.CANCELLED
                else:
                    job.state = JobState.DONE if outcome.exit_code in RESULT_EXIT_CODES else JobState.FAILED
            finally:
                if shared:
                    self._file_lock.release_shared()
                elif exclusive:
                    self._file_lock.release_exclusive()
        except JobCancelled:
            job.state = JobState.CANCELLED
            job.exit_code = ExitCode.INTERRUPTED
        except BaseException as error:
            job.error = error
            job.state = JobState.FAILED
            job.exit_code = getattr(error, "exit_code", ExitCode.INTERNAL)
        job.ended = self._clock()
        job.output.flush()
        self._post(lambda: self._finished(job))
        self._schedule()

    def _finished(self, job: Job) -> None:
        """
            Tell listeners and the spec that a job ended (UI thread).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        for listener in list(self._listeners):
            listener(job)
        if job.spec.on_done is not None and not job.superseded:
            job.spec.on_done(job)
        for listener in list(self._finish_listeners):
            listener(job)

    def _notify(self, job: Job) -> None:
        """
            Tell listeners that a job changed (posted to the UI thread).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        def deliver() -> None:
            for listener in list(self._listeners):
                listener(job)
        self._post(deliver)

    def _throttled(self, job: Job) -> None:
        """
            Tell listeners about new output or progress, at most once until the UI thread handled the last one.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        with self._lock:
            if job.id in self._pending_refresh:
                return
            self._pending_refresh.add(job.id)

        def deliver() -> None:
            with self._lock:
                self._pending_refresh.discard(job.id)
            for listener in list(self._listeners):
                listener(job)
        self._post(deliver)
