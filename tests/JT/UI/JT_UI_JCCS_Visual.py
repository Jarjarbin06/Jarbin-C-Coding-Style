import dataclasses
import difflib
import os
import re
import tempfile
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import PROGRAM_VERSION
from sources.enums import ExitCode
from sources.ui.backend import Backend
from sources.ui.jobs import JobContext, JobKind, JobResult, JobSpec
from sources.ui.options import UiOptions
from tests.JT.UI.fakes_fixes import FIX_SOURCE
from tests.JT.UI.helpers import DIRTY_SOURCE, FakeChildLauncher, FakeClock, make_project, make_services, run_pilot, screen_text, show_tab, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Directory of the committed text snapshots (ui/11 section 6).
SNAPSHOTS: Path = Path(__file__).parent / "snapshots"

# Environment variable that rewrites the snapshots instead of comparing them.
UPDATE_VARIABLE: str = "JCCS_UPDATE_SNAPSHOTS"

# The two layouts of plan 17 section 6.1: stacked and side by side.
SIZES: tuple[tuple[int, int], ...] = ((80, 24), (160, 50))

# Length of the temporary HOME path: every absolute path under it has the same length on every machine, so layouts do
# not depend on the temporary directory, and the variable part of the path is never visible in a field's tail.
HOME_LENGTH: int = 200

# Name of the link to the built-in rules directory in the temporary HOME (`visual_env`): the absolute path of the
# installation differs between machines and would change the Paths snapshots and their column widths.
BUILTIN_RULES_LINK: str = ".jccs-builtin-rules"

# Character that pads the temporary HOME path (and replaces it in the snapshots).
HOME_PAD: str = "x"

# Fixed wall-clock time of the snapshots (header time, history dates).
WALL_CLOCK: float = 1_800_000_000.0

# Clock strings, replaced by zeros of the same width (never a `file:line:column` location).
CLOCK_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"(?<![:\w])\d{2}:\d{2}:\d{2}(?![:\w])"),
    re.compile(r"(?<![:\w])\d{2}:\d{2}(?![:\w])"),
    re.compile(r"\b\d+ (h \d+ min|min \d+ s|h|min|s) ago\b"),
)

# Sub-tabs whose content depends on the machine (installation path and method, login shell, completion files, doctor
# results, commit and Python version): rendered by their area group, not snapshot.
MACHINE_DEPENDENT: frozenset[tuple[str, str]] = frozenset({
    ("project", "presets"), ("system", "doctor"), ("system", "update"), ("system", "info"), ("system", "shell"),
})

# Characters that may sit between the two parts of a wrapped path: spaces, borders and scrollbars at the end of a line
# and at the start of the next one.
WRAP_SEPARATOR: str = r"[ \u2502\u2503\u2551\u258a\u258e\u258f\u2581-\u2588|]*\n[ \u2502\u2503\u2551\u258a\u258e\u258f|]*"

# Placeholder text of a tab whose module is missing (`sources/ui/shell/tab.py:PlaceholderPane`) and of a crash.
FORBIDDEN_TEXT: tuple[str, ...] = ("nothing here yet", "Traceback", "is not available")


@contextmanager
def visual_env() -> Iterator[dict[str, str]]:
    """
        A temporary HOME of fixed length holding the global directory, in monochrome (QA-12, ui/11 section 6). The
        built-in rules directory is seen through a link in that HOME (`BUILTIN_RULES_LINK`), so that Project > Paths
        shows the same path, and the same column widths, on every machine.

        Returns
        ----------
        Iterator[dict[str, str]]
            The environment.
    """
    import sources.configs.project as project_configs

    with tempfile.TemporaryDirectory() as directory:
        base: Path = Path(directory).resolve()
        pad: int = HOME_LENGTH - len(str(base)) - 1
        if pad < 60:
            raise RuntimeError(f"temporary directory too long for the snapshots: {base}")
        home: Path = base / (HOME_PAD * pad)
        home.mkdir()
        original: Path = project_configs.BUILTIN_RULESETS_DIRECTORY
        link: Path = home / BUILTIN_RULES_LINK
        link.symlink_to(original, target_is_directory=True)
        project_configs.BUILTIN_RULESETS_DIRECTORY = link
        try:
            yield {
                "HOME": str(home),
                "JCCS_GLOBAL_DIR": str(home / ".JCCS-global"),
                "TERM": "xterm-256color",
                "PATH": os.environ.get("PATH", ""),
                "JARBIN_CONSOLE_NO_BANNER": "1",
                "NO_COLOR": "1",
            }
        finally:
            project_configs.BUILTIN_RULESETS_DIRECTORY = original


def visual_app(env: dict[str, str], root: Path | None, *, start_tab: str | None = None) -> Any:
    """
        A monochrome JccsApp with the real engine, a fake child launcher, a fake monotonic clock, a fixed wall clock,
        no addon (the addons installed on the machine never reach a snapshot) and no start-up doctor (its results
        depend on the machine).

        Parameters
        ----------
        env : dict[str, str]
            Environment from `visual_env`.
        root : Path | None
            Project root.
        start_tab : str | None
            Tab shown first.

        Returns
        ----------
        Any
            The JccsApp.
    """
    from sources.ui.app import JccsApp

    services = dataclasses.replace(make_services(env, root or Path(env["HOME"])), addon_candidates=())
    return JccsApp(UiOptions(root=root, monochrome=True, prefetch_tabs=False, startup_doctor=False), services, backend=Backend.engine(services, FakeChildLauncher()),
                   clock=FakeClock().now, wall_clock=lambda: WALL_CLOCK, start_tab=start_tab)


def normalise(lines: list[str], env: dict[str, str]) -> str:
    """
        Screen text with the temporary directory part of HOME masked by the pad character (also when a line break
        cuts it; HOME has a fixed length, so every path under it then reads `xxx...x/demo`), the version digits and
        the clock strings replaced by text of the same width.

        Parameters
        ----------
        lines : list[str]
            Screen lines.
        env : dict[str, str]
            Environment of the app.

        Returns
        ----------
        str
            The text, one line per screen line.
    """
    base: str = str(Path(env["HOME"]).parent) + "/"
    version: str = re.sub(r"\d", "0", PROGRAM_VERSION)
    text: str = "\n".join(lines)
    wrapped: re.Pattern[str] = re.compile(f"(?:{WRAP_SEPARATOR})?".join(re.escape(character) for character in base))
    text = wrapped.sub(lambda match: "".join(character if character in " \n\u2502\u2503\u2551\u258a\u258e\u258f|" or "\u2581" <= character <= "\u2588" else HOME_PAD
                                             for character in match.group(0)), text)
    result: list[str] = []
    for line in text.split("\n"):
        line = line.replace(PROGRAM_VERSION, version)
        for pattern in CLOCK_PATTERNS:
            line = pattern.sub(lambda match: re.sub(r"\d", "0", match.group(0)), line)
        result.append(line)
    return "\n".join(result) + "\n"


def snapshot_problems(name: str, text: str, env: dict[str, str]) -> list[str]:
    """
        Compare a screen with its snapshot file, or write it under `JCCS_UPDATE_SNAPSHOTS=1`.

        Parameters
        ----------
        name : str
            File name without `.txt` (`<target>-<cols>x<rows>`).
        text : str
            Normalised screen text.
        env : dict[str, str]
            Environment of the app (its temporary directory must not be visible).

        Returns
        ----------
        list[str]
            The problems (a unified diff when the screen changed).
    """
    problems: list[str] = []
    random_part: str = Path(env["HOME"]).parent.name
    if random_part in text or str(Path(env["HOME"]).parent.parent) in text:
        problems.append(f"{name}: the temporary directory is visible, the snapshot would depend on the machine")
    problems.extend(f"{name}: forbidden text {word!r} on screen" for word in FORBIDDEN_TEXT if word in text)
    path: Path = SNAPSHOTS / f"{name}.txt"
    if os.environ.get(UPDATE_VARIABLE) == "1":
        SNAPSHOTS.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return problems
    if not path.is_file():
        return problems + [f"{name}: no snapshot (run with {UPDATE_VARIABLE}=1)"]
    expected: str = path.read_text(encoding="utf-8")
    if expected != text:
        diff: str = "".join(difflib.unified_diff(expected.splitlines(keepends=True), text.splitlines(keepends=True), f"{name}.txt", "screen"))
        problems.append(f"{name}: screen differs from the snapshot\n{diff}")
    return problems


async def settle(app: Any, pilot: Any, *, idle: bool = True) -> None:
    """
        Wait until the jobs ended, the screen handled its messages and no animation is scheduled.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.
        idle : bool
            Whether to wait for the end of the jobs.

        Returns
        ----------
        None
            Nothing.
    """
    if idle:
        await wait_idle(app, pilot)
    for _ in range(3):
        await pilot.pause()
    await pilot.wait_for_scheduled_animations()
    if idle:
        await wait_idle(app, pilot)
    await pilot.pause(0.1)


def tab_targets(app: Any) -> list[tuple[str, str]]:
    """
        Every tab and sub-tab of the app, the machine-dependent ones left out.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[tuple[str, str]]
            (tab, sub-tab) pairs; the sub-tab is "" for a tab without sub-tabs.
    """
    from sources.ui.app import TAB_INFO

    targets: list[tuple[str, str]] = []
    for tab_id, *_ in TAB_INFO:
        for sub_tab, _ in app.pane(tab_id).SUB_TABS or (("", ""),):
            if (tab_id, sub_tab) not in MACHINE_DEPENDENT:
                targets.append((tab_id, sub_tab))
    return targets


async def capture_tabs(app: Any, pilot: Any, state: str, size: tuple[int, int], env: dict[str, str],
                       targets: list[tuple[str, str]] | None = None) -> list[str]:
    """
        Show every target tab and compare its screen.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.
        state : str
            `report` or `empty`.
        size : tuple[int, int]
            Terminal size.
        env : dict[str, str]
            Environment.
        targets : list[tuple[str, str]] | None
            Tabs to show (default: every tab of `tab_targets`).

        Returns
        ----------
        list[str]
            The problems.
    """
    problems: list[str] = []
    for tab_id, sub_tab in targets if targets is not None else tab_targets(app):
        await show_tab(app, pilot, tab_id, sub_tab or None)
        await settle(app, pilot)
        name: str = "-".join(part for part in (tab_id, sub_tab, state) if part) + f"-{size[0]}x{size[1]}"
        problems.extend(snapshot_problems(name, normalise(screen_text(app), env), env))
    return problems


async def capture(app: Any, pilot: Any, name: str, size: tuple[int, int], env: dict[str, str],
                  opener: Callable[[], Awaitable[Any]], *, idle: bool = True) -> list[str]:
    """
        Open an overlay or a modal, compare the screen, close it.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.
        name : str
            Target name.
        size : tuple[int, int]
            Terminal size.
        env : dict[str, str]
            Environment.
        opener : Callable[[], Awaitable[Any]]
            Opens the overlay.
        idle : bool
            Whether to wait for the end of the jobs, before the snapshot and after closing (False when a job of the
            scenario stays blocked until the capture ends).

        Returns
        ----------
        list[str]
            The problems.
    """
    depth: int = len(app.screen_stack)
    await opener()
    await settle(app, pilot, idle=idle)
    problems: list[str] = []
    if len(app.screen_stack) <= depth:
        problems.append(f"{name}: nothing opened")
    problems.extend(snapshot_problems(f"{name}-{size[0]}x{size[1]}", normalise(screen_text(app), env), env))
    while len(app.screen_stack) > depth:
        app.pop_screen()
        await pilot.pause()
    await settle(app, pilot, idle=idle)
    return problems


def report_project(home: Path) -> Path:
    """
        The project of the snapshots with a report: safe fixes, a major finding, review items.

        Parameters
        ----------
        home : Path
            Temporary HOME.

        Returns
        ----------
        Path
            The root.
    """
    return make_project(home / "demo", {"src/main.c": FIX_SOURCE, "src/bad.c": DIRTY_SOURCE})


def run_size(size: tuple[int, int], scenario: Callable[[Any, Any, dict[str, str]], Awaitable[list[str]]], *,
             empty: bool = False, project: bool = True, start_tab: str | None = None) -> list[str]:
    """
        Run a snapshot scenario at one size on a fresh project.

        Parameters
        ----------
        size : tuple[int, int]
            Terminal size.
        scenario : Callable[[Any, Any, dict[str, str]], Awaitable[list[str]]]
            `async def scenario(app, pilot, env)` returning problems.
        empty : bool
            Whether the project has no file.
        project : bool
            Whether a project is open.
        start_tab : str | None
            Tab shown first.

        Returns
        ----------
        list[str]
            The problems.
    """
    with visual_env() as env:
        home: Path = Path(env["HOME"])
        root: Path | None = None
        if project:
            root = make_project(home / "demo", {}) if empty else report_project(home)
        app: Any = visual_app(env, root, start_tab=start_tab)

        async def wrapper(app: Any, pilot: Any) -> list[str]:
            if root is not None:
                await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
            await settle(app, pilot)
            return await scenario(app, pilot, env)
        return run_pilot(app, wrapper, size=size)


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------

def JT_visual_tabs_with_report() -> None:
    """
        Every tab and sub-tab with a report (safe fixes, a major finding, review items), at 80x24 and 160x50, in
        monochrome, equals its snapshot (ui/11 section 6, plan 17 UI-13).

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = []
    for size in SIZES:
        async def scenario(app: Any, pilot: Any, env: dict[str, str], size: tuple[int, int] = size) -> list[str]:
            return await capture_tabs(app, pilot, "report", size, env)
        problems.extend(run_size(size, scenario))
    Assertion(not problems, "\n".join(problems))


def JT_visual_tabs_empty() -> None:
    """
        Every tab and sub-tab in its empty state (a project without any file, no history, no journal; Projects
        without a project) equals its snapshot (ui/11 section 6, ui/10 E7, E26).

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = []
    for size in SIZES:
        async def scenario(app: Any, pilot: Any, env: dict[str, str], size: tuple[int, int] = size) -> list[str]:
            return await capture_tabs(app, pilot, "empty", size, env)
        problems.extend(run_size(size, scenario, empty=True))

        async def no_project(app: Any, pilot: Any, env: dict[str, str], size: tuple[int, int] = size) -> list[str]:
            return await capture_tabs(app, pilot, "no-project", size, env, [("projects", "")])
        problems.extend(run_size(size, no_project, project=False))
    Assertion(not problems, "\n".join(problems))


def JT_visual_overlays() -> None:
    """
        The overlays (run panel, jobs panel, console, notifications, explain viewer, palette, help), opened from
        Findings with a report, equal their snapshots (ui/11 section 6).

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = []
    for size in SIZES:
        async def scenario(app: Any, pilot: Any, env: dict[str, str], size: tuple[int, int] = size) -> list[str]:
            await show_tab(app, pilot, "findings")
            await settle(app, pilot)
            app.query_one("#findings-table").focus()
            await settle(app, pilot)
            found: list[str] = []
            for name, key in (("run-panel", "R"), ("jobs-panel", "J"), ("console", "colon"), ("notifications", "N"),
                              ("explain", "E"), ("palette", "ctrl+p"), ("help", "question_mark")):
                async def opener(key: str = key) -> None:
                    await pilot.press(key)
                found.extend(await capture(app, pilot, name, size, env, opener))
            return found
        problems.extend(run_size(size, scenario))
    Assertion(not problems, "\n".join(problems))


def JT_visual_modals() -> None:
    """
        One modal of each type of plan 01 section 11 (confirm, typed confirm, error, input, choice, progress, diff
        preview, file picker, context menu), over Findings, equals its snapshot (ui/11 section 6).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ChoiceModal, ConfirmModal, ErrorModal, InputModal, ProgressModal, TypedConfirmModal
    from sources.ui.modals.tools import ContextMenu, DiffPreviewModal, FilePickerModal, Hunk
    from sources.ui.shell.tab import MenuEntry

    problems: list[str] = []
    for size in SIZES:
        async def scenario(app: Any, pilot: Any, env: dict[str, str], size: tuple[int, int] = size) -> list[str]:
            root: Path = app.session.root
            await show_tab(app, pilot, "findings")
            await settle(app, pilot)
            modals: list[tuple[str, Callable[[], Any]]] = [
                ("modal-confirm", lambda: ConfirmModal("Delete 2 backups?", "Backups: 20261209T100000Z, 20261209T110000Z", "Delete", destructive=True)),
                ("modal-typed-confirm", lambda: TypedConfirmModal("Forget every project?", "The history of 3 projects is removed.", "Forget", "all")),
                ("modal-error", lambda: ErrorModal("Cannot write src/main.c", "Permission denied.", "Check the permissions of the file, then run again.", log=True, doctor=True)),
                ("modal-input", lambda: InputModal("Save the run settings", "Preset name", "nightly", placeholder="name")),
                ("modal-choice", lambda: ChoiceModal("Group by", [("flat", "No grouping"), ("file", "By file"), ("rule", "By rule")], "file")),
                ("modal-diff-preview", lambda: DiffPreviewModal("Apply 2 fixes to src/main.c?", [
                    Hunk("C-L3 comma, line 8", ("@@ -8 +8 @@", "-int add(int a , int b)", "+int add(int a, int b)")),
                    Hunk("C-G7 trailing space, line 10", ("@@ -10 +10 @@", "-    return a+b; ", "+    return a+b;")),
                ])),
                ("modal-file-picker", lambda: FilePickerModal("Choose a file", root, value="src/main.c")),
                ("modal-context-menu", lambda: ContextMenu("C-C3 at src/bad.c:10", [
                    MenuEntry("Open the file", lambda: None, key="Enter"), MenuEntry("Explain C-C3", lambda: None, key="e"),
                    MenuEntry("Fix this", None, "no safe fix for C-C3"),
                ], at=(10, 5))),
            ]
            found: list[str] = []
            for name, build in modals:
                async def opener(build: Callable[[], Any] = build) -> None:
                    app.push_screen(build())
                found.extend(await capture(app, pilot, name, size, env, opener))
            release: threading.Event = threading.Event()

            def body(context: JobContext) -> JobResult:
                context.progress("render", 1, 3)
                context.services.stdout.write("json report rendered\n")
                release.wait(30)
                return JobResult(ExitCode.OK, None)
            job: Any = app.submit(JobSpec(JobKind.EXPORT, "Export the report", ("check", "-f", "json", "-o", "report.json"), body))
            await wait_for(pilot, lambda: job.progress is not None)

            async def progress() -> None:
                app.push_screen(ProgressModal("Export the report", job.id))
            found.extend(await capture(app, pilot, "modal-progress", size, env, progress, idle=False))
            release.set()
            await settle(app, pilot)
            return found
        problems.extend(run_size(size, scenario))
    Assertion(not problems, "\n".join(problems))


def JT_visual_too_small_and_invalid_configuration() -> None:
    """
        The too-small screen at 60x20 (ui/10 E6), and the start on an invalid configuration with its banner at both
        sizes (ui/10 E19), equal their snapshots.

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = []

    async def too_small(app: Any, pilot: Any, env: dict[str, str]) -> list[str]:
        return snapshot_problems("too-small-60x20", normalise(screen_text(app), env), env)
    problems.extend(run_size((60, 20), too_small))
    for size in SIZES:
        with visual_env() as env:
            root: Path = make_project(Path(env["HOME"]) / "demo", {"src/main.c": DIRTY_SOURCE})
            (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = sometimes\n", encoding="utf-8")
            app: Any = visual_app(env, root)

            async def invalid(app: Any, pilot: Any, env: dict[str, str] = env, size: tuple[int, int] = size) -> list[str]:
                # No check runs on an invalid configuration: wait for the Project tab and its configuration view.
                await wait_for(pilot, lambda: app.active_tab == "project" and not app.mounts_pending(), 10.0)
                await settle(app, pilot)
                found: list[str] = [] if app.active_tab == "project" else [f"invalid configuration opened {app.active_tab}"]
                return found + snapshot_problems(f"invalid-config-{size[0]}x{size[1]}", normalise(screen_text(app), env), env)
            problems.extend(run_pilot(app, invalid, size=size))
    Assertion(not problems, "\n".join(problems))


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the text snapshots of jccs ui (ui/11 section 6).
JTT_JCCS_UI_Visual: JarTest = JarTest()
JTT_JCCS_UI_Visual.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Visual.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Visual))
