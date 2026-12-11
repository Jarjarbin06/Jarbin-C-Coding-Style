import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sources.services import Services
from sources.ui.backend.live import HookResult, HookRunner, LiveBackend, NotifyChannel, PollerSpec
from sources.ui.jobs import Executor, Job, JobKind
from tests.JT.UI.helpers import FakeClock


class FakePoller:
    """
        Poller whose snapshot the test sets (UIQ-15): `touch(path)` changes a stamp; each snapshot can move a FakeClock
        forward to simulate a slow poll.
    """

    def __init__(self, root: Path, files: tuple[str, ...] = ("src/main.c",), clock: FakeClock | None = None, cost: float = 0.0,
                 inputs: tuple[Path, ...] = ()) -> None:
        """
            Create the poller.

            Parameters
            ----------
            root : Path
                Project root.
            files : tuple[str, ...]
                Relative paths polled.
            clock : FakeClock | None
                Clock moved by `cost` at each snapshot.
            cost : float
                Seconds a snapshot takes.
            inputs : tuple[Path, ...]
                Configuration inputs (trigger `config`).

            Returns
            ----------
            None
                Nothing.
        """
        self.root: Path = root
        self.stamps: dict[str, tuple[int, int]] = {str(root / name): (1, 1) for name in files}
        self.clock: FakeClock | None = clock
        self.cost: float = cost
        self.calls: int = 0
        self.inputs: tuple[Path, ...] = inputs
        self.input_directories: tuple[Path, ...] = ()
        self._lock: threading.Lock = threading.Lock()

    def touch(self, *names: str) -> None:
        """
            Change the stamp of some paths (added when absent).

            Parameters
            ----------
            *names : str
                Relative paths.

            Returns
            ----------
            None
                Nothing.
        """
        with self._lock:
            for name in names:
                key: str = str(self.root / name)
                mtime, size = self.stamps.get(key, (0, 0))
                self.stamps[key] = (mtime + 1, size)

    def snapshot(self) -> dict[str, tuple[int, int]]:
        """
            Current stamps.

            Returns
            ----------
            dict[str, tuple[int, int]]
                A copy.
        """
        self.calls += 1
        if self.clock is not None and self.cost:
            self.clock.advance(self.cost)
        with self._lock:
            return dict(self.stamps)


class RecordingNotifier:
    """
        Notifier double (ui/11 Live): records each notification; `fail` makes the next sends fail. Same rate limit and
        failure counter as sources/integrations/notify/notifier.py:Notifier.
    """

    def __init__(self, clock: Callable[[], float], gap: float = 2.0, limit: int = 3) -> None:
        """
            Create the notifier.

            Parameters
            ----------
            clock : Callable[[], float]
                Clock of the rate limit.
            gap : float
                Rate limit in seconds.
            limit : int
                Failures in a row before it turns off.

            Returns
            ----------
            None
                Nothing.
        """
        self.clock: Callable[[], float] = clock
        self.gap: float = gap
        self.limit: int = limit
        self.sent: list[tuple[str, str, bool]] = []
        self.enabled: bool = True
        self.last: float | None = None
        self.failures: int = 0
        self.fail: str | None = None

    def send(self, title: str, body: str, critical: bool) -> list[str]:
        """
            Record a notification, or fail.

            Parameters
            ----------
            title : str
                Title.
            body : str
                Body.
            critical : bool
                Urgency.

            Returns
            ----------
            list[str]
                Warnings, as Notifier.send.
        """
        if not self.enabled:
            return []
        now: float = self.clock()
        if self.last is not None and now - self.last < self.gap:
            return []
        self.last = now
        if self.fail is not None:
            self.failures += 1
            warnings: list[str] = [f"notification failed: {self.fail}"]
            if self.failures >= self.limit:
                self.enabled = False
                warnings.append("disabled")
            return warnings
        self.failures = 0
        self.sent.append((title, body, critical))
        return []


class FakeHookRunner(HookRunner):
    """
        Hook runner double: records each call (command, cwd, environment) and returns scripted results.
    """

    def __init__(self) -> None:
        """
            Create the runner (exit 0 by default).

            Returns
            ----------
            None
                Nothing.
        """
        self.calls: list[tuple[str, Path, dict[str, str]]] = []
        self.results: list[HookResult] = []
        self.kill_seen: bool = False
        self.on_run: Callable[[threading.Event], None] | None = None

    def run(self, command: str, cwd: Path, env: Mapping[str, str], kill: threading.Event,
            clock: Callable[[], float] = lambda: 0.0) -> HookResult:
        """
            Record a run.

            Parameters
            ----------
            command : str
                Command.
            cwd : Path
                Directory.
            env : Mapping[str, str]
                Environment.
            kill : threading.Event
                Kill event.
            clock : Callable[[], float]
                Clock.

            Returns
            ----------
            HookResult
                The next scripted result, else exit 0.
        """
        self.calls.append((command, cwd, dict(env)))
        if self.on_run is not None:
            self.on_run(kill)
        self.kill_seen = kill.is_set()
        if self.results:
            return self.results.pop(0)
        return HookResult(0, output=(("stdout", "ok"),), duration=0.5)


class HoldingExecutor(Executor):
    """
        Runs jobs in threads at once, except the kinds it holds until `release` (the live job, and the checks when
        the test wants a run in flight).
    """

    def __init__(self, kinds: frozenset[JobKind] = frozenset({JobKind.LIVE})) -> None:
        """
            Create the executor.

            Parameters
            ----------
            kinds : frozenset[JobKind]
                Kinds held.

            Returns
            ----------
            None
                Nothing.
        """
        self.kinds: frozenset[JobKind] = kinds
        self.held: dict[int, tuple[Job, Callable[[], None]]] = {}

    def start(self, job: Job, run: Callable[[], None]) -> None:
        """
            Hold or start a job body.

            Parameters
            ----------
            job : Job
                The job.
            run : Callable[[], None]
                The wrapped body.

            Returns
            ----------
            None
                Nothing.
        """
        if job.kind in self.kinds:
            self.held[job.id] = (job, run)
            return
        threading.Thread(target=run, daemon=True).start()

    def held_of(self, kind: JobKind) -> list[Job]:
        """
            Held jobs of a kind, oldest first.

            Parameters
            ----------
            kind : JobKind
                The kind.

            Returns
            ----------
            list[Job]
                The jobs.
        """
        return [job for job, _ in sorted(self.held.values(), key=lambda pair: pair[0].id) if job.kind is kind]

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

            Raises
            ----------
            TimeoutError
                The body still runs after 30 s.
        """
        _, run = self.held.pop(job_id)
        thread: threading.Thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(30)
        if thread.is_alive():
            raise TimeoutError(f"job {job_id} still runs after 30 s")

    def release_kind(self, kind: JobKind) -> int:
        """
            Release every held job of a kind.

            Parameters
            ----------
            kind : JobKind
                The kind.

            Returns
            ----------
            int
                Jobs released.
        """
        jobs: list[Job] = self.held_of(kind)
        for job in jobs:
            self.release(job.id)
        return len(jobs)


def live_backend(services: Services, core: Any, poller: FakePoller | None, clock: FakeClock,
                 backend: str | None = "notify-send") -> tuple[LiveBackend, RecordingNotifier, FakeHookRunner]:
    """
        A live backend with a fake poller, a recording notifier and a fake hook runner.

        Parameters
        ----------
        services : Services
            Seams of the app.
        core : Any
            CoreBackend.
        poller : FakePoller | None
            Poller (None: the real one).
        clock : FakeClock
            Clock of the notifier.
        backend : str | None
            Backend name the selection finds, None for none.

        Returns
        ----------
        tuple[LiveBackend, RecordingNotifier, FakeHookRunner]
            The backend and its fakes.
    """
    notifier: RecordingNotifier = RecordingNotifier(clock.now)
    hook: FakeHookRunner = FakeHookRunner()
    channel: NotifyChannel = NotifyChannel(services.env, selector=lambda env: (backend, "" if backend else "neither notify-send nor gdbus found"),
                                           factory=lambda name: notifier)
    factory: Callable[[PollerSpec, Services], Any] | None = (lambda spec, seams: poller) if poller is not None else None
    return LiveBackend(services, core, hook_runner=hook, notify=channel, poller_factory=factory), notifier, hook
