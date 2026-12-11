import asyncio
import dataclasses
import hashlib
import io
import os
import tempfile
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.services import Services
from sources.ui.backend import Backend
from sources.ui.backend.core import GlobalInfo
from sources.ui.children import ChildLauncher, ChildProcess
from sources.ui.jobs import Executor, Job
from sources.ui.options import UiOptions


# Header every sample C file starts with (C-G1).
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** sample\n** File description:\n** Sample file.\n*/\n\n"

# A clean source file.
CLEAN_SOURCE: str = HEADER + "int main(void)\n{\n    return 0;\n}\n"

# A source file with one major finding (C-C3 goto) and one minor finding (C-G7 trailing space).
DIRTY_SOURCE: str = HEADER + "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"

# Default pilot size (plan 17 section 14).
PILOT_SIZE: tuple[int, int] = (120, 40)


class FakeClock:
    """
        Clock driven by the test (UIQ-15): `now()` only moves with `advance`.
    """

    def __init__(self, start: float = 1000.0) -> None:
        """
            Create the clock.

            Parameters
            ----------
            start : float
                First time.

            Returns
            ----------
            None
                Nothing.
        """
        self.value: float = start

    def now(self) -> float:
        """
            Current time.

            Returns
            ----------
            float
                Seconds.
        """
        return self.value

    def advance(self, seconds: float) -> None:
        """
            Move the time forward.

            Parameters
            ----------
            seconds : float
                Seconds.

            Returns
            ----------
            None
                Nothing.
        """
        self.value += seconds


class StepExecutor(Executor):
    """
        Holds each job body until the test releases it (UIQ-15): `release(job_id)` runs it in a thread and waits
        for it; `release_all()` runs every held body. Transitions are recorded in `order`.
    """

    def __init__(self) -> None:
        """
            Create the executor.

            Returns
            ----------
            None
                Nothing.
        """
        self.held: dict[int, Callable[[], None]] = {}
        self.order: list[int] = []

    def start(self, job: Job, run: Callable[[], None]) -> None:
        """
            Hold a job body.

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
        self.held[job.id] = run

    def release(self, job_id: int) -> None:
        """
            Run a held body in a thread and wait for its end.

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
        run: Callable[[], None] = self.held.pop(job_id)
        self.order.append(job_id)
        thread: threading.Thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(30)
        if thread.is_alive():
            raise TimeoutError(f"job {job_id} still runs after 30 s")

    def release_all(self) -> None:
        """
            Run every held body, oldest first (bodies released may start new ones; they are run too).

            Returns
            ----------
            None
                Nothing.
        """
        while self.held:
            self.release(min(self.held))


class FakeChild(ChildProcess):
    """
        Child with scripted output lines and a return code; records the signals sent.
    """

    def __init__(self, lines: Sequence[tuple[str, str]], code: int) -> None:
        """
            Create the child.

            Parameters
            ----------
            lines : Sequence[tuple[str, str]]
                (stream, line) pairs it prints.
            code : int
                Its exit code.

            Returns
            ----------
            None
                Nothing.
        """
        self._lines: list[tuple[str, str]] = list(lines)
        self._code: int = code
        self.signals: list[int] = []

    def lines(self) -> Iterator[tuple[str, str]]:
        """
            Scripted lines.

            Returns
            ----------
            Iterator[tuple[str, str]]
                The lines.
        """
        yield from self._lines

    def send_signal(self, number: int) -> None:
        """
            Record a signal.

            Parameters
            ----------
            number : int
                The signal.

            Returns
            ----------
            None
                Nothing.
        """
        self.signals.append(number)

    def wait(self, timeout: float | None = None) -> int | None:
        """
            Return the scripted code.

            Parameters
            ----------
            timeout : float | None
                Ignored.

            Returns
            ----------
            int | None
                The code.
        """
        return self._code


class FakeChildLauncher(ChildLauncher):
    """
        Launcher of FakeChild objects (UIQ-15): `script(argv0, lines, code)` sets what the next child of a command
        prints; every launch is recorded with its command and environment.
    """

    def __init__(self) -> None:
        """
            Create the launcher.

            Returns
            ----------
            None
                Nothing.
        """
        self.scripts: dict[str, tuple[list[tuple[str, str]], int]] = {}
        self.launched: list[tuple[list[str], dict[str, str], Path]] = []
        self.children: list[FakeChild] = []

    def script(self, command: str, lines: Sequence[tuple[str, str]], code: int = 0) -> None:
        """
            Set the output of the children of a jccs command.

            Parameters
            ----------
            command : str
                First jccs argument (`test`, `update`).
            lines : Sequence[tuple[str, str]]
                (stream, line) pairs.
            code : int
                Exit code.

            Returns
            ----------
            None
                Nothing.
        """
        self.scripts[command] = (list(lines), code)

    def launch(self, command: Sequence[str], env: Mapping[str, str], cwd: Path) -> ChildProcess:
        """
            Record a launch and return its fake child.

            Parameters
            ----------
            command : Sequence[str]
                Full command.
            env : Mapping[str, str]
                Environment.
            cwd : Path
                Working directory.

            Returns
            ----------
            ChildProcess
                The child.
        """
        self.launched.append((list(command), dict(env), cwd))
        argv: list[str] = list(command)[4:]
        lines, code = self.scripts.get(argv[0] if argv else "", ([], 0))
        child: FakeChild = FakeChild(lines, code)
        self.children.append(child)
        return child


# Texts copied by the apps of the tests (fake native clipboard: tests never touch the user's clipboard).
COPIED: list[str] = []


@contextmanager
def temporary_global() -> Iterator[dict[str, str]]:
    """
        A temporary global directory and home (QA-12): never the real `~/.JCCS-global`.

        Returns
        ----------
        Iterator[dict[str, str]]
            The environment to give to Services.
    """
    with tempfile.TemporaryDirectory() as directory:
        base: Path = Path(directory).resolve()
        (base / "home").mkdir()
        env: dict[str, str] = {
            "HOME": str(base / "home"),
            "JCCS_GLOBAL_DIR": str(base / "global"),
            "TERM": "xterm-256color",
            "PATH": os.environ.get("PATH", ""),
            "JARBIN_CONSOLE_NO_BANNER": "1",
        }
        yield env


def make_project(directory: Path, files: Mapping[str, str] | None = None, *, jccs: bool = True) -> Path:
    """
        Create a C project in a directory.

        Parameters
        ----------
        directory : Path
            Directory (created).
        files : Mapping[str, str] | None
            Content by relative path (default: one dirty `src/main.c`).
        jccs : bool
            Whether `.JCCS/` is created (else `.git` marks the project).

        Returns
        ----------
        Path
            The project root (resolved).
    """
    root: Path = directory.resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / (".JCCS" if jccs else ".git")).mkdir(exist_ok=True)
    for name, content in (files if files is not None else {"src/main.c": DIRTY_SOURCE}).items():
        path: Path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def make_services(env: Mapping[str, str], cwd: Path) -> Services:
    """
        Services of a UI test: in-memory streams, the test environment.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment.
        cwd : Path
            Working directory.

        Returns
        ----------
        Services
            The services.
    """
    return Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType(dict(env)), cwd)


def make_app(env: Mapping[str, str], root: Path | None, *, cwd: Path | None = None, executor: Executor | None = None,
             launcher: ChildLauncher | None = None, backend: Backend | None = None, options: UiOptions | None = None,
             start_tab: str | None = None, clock: FakeClock | None = None, global_info: GlobalInfo | None = None,
             addon_candidates: tuple[Any, ...] | None = None, startup_doctor: bool = False) -> Any:
    """
        A JccsApp for a pilot test, with the fakes given (UIQ-15).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment (from `temporary_global`).
        root : Path | None
            Project root, None for no project.
        cwd : Path | None
            Working directory (default: the root, else HOME).
        executor : Executor | None
            Job executor (default: threads).
        launcher : ChildLauncher | None
            Child launcher (default: FakeChildLauncher).
        backend : Backend | None
            Backend (default: the engine over the services).
        options : UiOptions | None
            Options (default: the root only).
        start_tab : str | None
            Tab shown first.
        clock : FakeClock | None
            Clock (default: the real monotonic clock).
        global_info : GlobalInfo | None
            Global directory information (default: from the environment).
        addon_candidates : tuple[Any, ...] | None
            Addons JCCS can see (default: discovered from the environment).
        startup_doctor : bool
            Whether the start-up doctor runs (off by default: it costs seconds to every test that waits for idle).

        Returns
        ----------
        Any
            The JccsApp.
    """
    from sources.ui.app import JccsApp

    services: Services = make_services(env, cwd or root or Path(env["HOME"]))
    if addon_candidates is not None:
        services = dataclasses.replace(services, addon_candidates=addon_candidates)
    kwargs: dict[str, Any] = {}
    if clock is not None:
        kwargs["clock"] = clock.now
    return JccsApp(dataclasses.replace(options or UiOptions(root=root), startup_doctor=startup_doctor, prefetch_tabs=False), services, backend=backend or Backend.engine(services, launcher or FakeChildLauncher()),
                   executor=executor, launcher=launcher, start_tab=start_tab, global_info=global_info,
                   clipboard=lambda text: COPIED.append(text) or "fake", **kwargs)


def run_pilot(app: Any, scenario: Callable[[Any, Any], Awaitable[Any]], size: tuple[int, int] = PILOT_SIZE) -> Any:
    """
        Run a pilot scenario (UI-15): `asyncio.run` around `app.run_test`, animations off.

        Parameters
        ----------
        app : Any
            The JccsApp.
        scenario : Callable[[Any, Any], Awaitable[Any]]
            `async def scenario(app, pilot)`.
        size : tuple[int, int]
            Terminal size.

        Returns
        ----------
        Any
            What the scenario returns.
    """
    # Textual reads TEXTUAL_ANIMATIONS once at import: set the level of the app itself (no environment change).
    app.animation_level = "none"

    async def run() -> Any:
        async with app.run_test(size=size) as pilot:
            return await scenario(app, pilot)
    return asyncio.run(run())


async def wait_for(pilot: Any, condition: Callable[[], bool], timeout: float = 20.0) -> bool:
    """
        Let the app run until a condition holds (jobs run in threads with the default executor).

        Parameters
        ----------
        pilot : Any
            The pilot.
        condition : Callable[[], bool]
            What to wait for.
        timeout : float
            Seconds.

        Returns
        ----------
        bool
            Whether the condition held in time.
    """
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    deadline: float = loop.time() + timeout
    await asyncio.sleep(0)
    while True:
        if condition():
            await pilot.pause()
            return True
        if loop.time() >= deadline:
            return False
        # A plain sleep lets every message pump run; `pilot.pause` would also walk every widget (tens of ms).
        await asyncio.sleep(0.02)


async def show_tab(app: Any, pilot: Any, tab_id: str, sub_tab: str | None = None) -> bool:
    """
        Show a tab and, for a lazy tab not mounted yet, wait for its mount, so that the test can use its widgets.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.
        tab_id : str
            Tab id.
        sub_tab : str | None
            Sub-tab id.

        Returns
        ----------
        bool
            What `JccsApp.show_tab` returned.

        Raises
        ----------
        TimeoutError
            The lazy tab is not mounted after 20 s.
    """
    shown: bool = app.show_tab(tab_id, sub_tab)
    if app.mounts_pending() and not await wait_for(pilot, lambda: not app.mounts_pending()):
        raise TimeoutError(f"tab {tab_id} not mounted after 20 s")
    return shown


async def wait_idle(app: Any, pilot: Any, timeout: float = 30.0) -> bool:
    """
        Wait until no job runs, no lazy tab is being mounted and the UI handled every message.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.
        timeout : float
            Seconds.

        Returns
        ----------
        bool
            Whether the app became idle in time.
    """
    return await wait_for(pilot, lambda: not app.jobs.running() and not app.mounts_pending(), timeout)


def screen_text(app: Any) -> list[str]:
    """
        Characters of the current screen, one string per line, trailing spaces removed (ui/11 section 6). The only
        helper that knows the Textual rendering API.

        Parameters
        ----------
        app : Any
            The app.

        Returns
        ----------
        list[str]
            The lines.
    """
    strips: list[Any] = app.screen._compositor.render_strips()
    return [strip.text.rstrip() for strip in strips]


def tree_snapshot(*roots: Path) -> dict[str, str]:
    """
        Paths and SHA-256 of every file under some roots, and every directory (`<directory>`), so that a created
        empty directory also counts as a write (QA-17), for no-write and parity checks.

        Parameters
        ----------
        *roots : Path
            Directories.

        Returns
        ----------
        dict[str, str]
            Digest by path.
    """
    result: dict[str, str] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                result[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
            elif path.is_dir():
                result[str(path)] = "<directory>"
    return result
