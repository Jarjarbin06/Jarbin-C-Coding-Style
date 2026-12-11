import io
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import DISABLE_ADDONS_VARIABLE
from sources.services import Services
from sources.ui.backend import Backend
from sources.ui.options import UiOptions
from tests.JT.UI.fakes_check import run_cli
from tests.JT.UI.fakes_fixes import FIX_SOURCE
from tests.JT.UI.helpers import CLEAN_SOURCE, DIRTY_SOURCE, FakeChildLauncher, make_project, make_services, run_pilot, screen_text, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Text fields: while one has focus, digits and `[`/`]` type into it (ui/01 section 3.1); the tour leaves it with Tab.
TEXT_FIELDS: tuple[str, ...] = ("Input", "TextArea")

# Clickable parts of the shell and the keymap action that does the same (plan 01 INVARIANT: every mouse action has
# a key). Header parts: `sources/ui/app.py:header_clicked`.
SHELL_CLICKS: dict[str, str] = {
    "verdict": "tab_1", "limits": "tab_1", "run": "tab_1", "live": "toggle_live", "jobs": "jobs",
    "notifications": "notifications", "help": "help", "project": "tab_0", "restart": "tab_8", "addons": "tab_7",
    "tab button": "tab_<n>", "sub-tab button": "next_subtab", "notification line": "notifications",
}

# Header parts that are information only (no click action).
PASSIVE_PARTS: frozenset[str] = frozenset({"product", "time", "duration"})

# Focus stops whose focus has no marker by design: scroll containers (their focus scrolls with the keys) and lists
# with no row (nothing to put a cursor on). Reported in the limits of the gate.
UNMARKED_FOCUS: tuple[str, ...] = ("VerticalScroll", "ScrollableContainer", "VerticalGroup")

# JCCS symbols of the Unicode set that the ASCII set replaces (ui/03 section 3.10, UIE-17); `▼` is left out: Textual's
# Select draws it whatever the symbol set.
UNICODE_ONLY: tuple[str, ...] = ("✔", "✘", "▶", "●", "▲", "↑", "↓", "→", "▸", "▾", "…")


class _AsciiStream(io.StringIO):
    """
        Output stream whose encoding is ASCII (`LANG=C`, ui/10 E116).
        (StringIO -> _AsciiStream)
    """

    @property
    def encoding(self) -> str:  # type: ignore[override]
        """
            The encoding.

            Returns
            ----------
            str
                `ascii`.
        """
        return "ascii"


def mono_app(env: dict[str, str], root: Path | None, *, mouse: bool = True, stdout: io.StringIO | None = None) -> Any:
    """
        A monochrome JccsApp (`NO_COLOR`, ui/10 E115) with the real engine and a fake child launcher; the start-up
        doctor is off (it reads the machine and costs seconds).

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        root : Path | None
            Project root.
        mouse : bool
            Mouse option (`--no-mouse` gives False, ui/10 E112).
        stdout : io.StringIO | None
            Output stream (default: UTF-8).

        Returns
        ----------
        Any
            The JccsApp.
    """
    from sources.ui.app import JccsApp

    cwd: Path = root or Path(env["HOME"])
    services: Services = make_services(env, cwd) if stdout is None else Services(io.StringIO(), stdout, io.StringIO(), MappingProxyType(dict(env)), cwd)
    return JccsApp(UiOptions(root=root, monochrome=True, mouse=mouse, prefetch_tabs=False, startup_doctor=False), services, backend=Backend.engine(services, FakeChildLauncher()))


def mono_cells(app: Any, region: Any) -> list[tuple[str, str]]:
    """
        Characters and monochrome styles (attributes and grey levels, as Textual draws under `NO_COLOR`) of a screen
        region.

        Parameters
        ----------
        app : Any
            The JccsApp.
        region : Any
            Screen region.

        Returns
        ----------
        list[tuple[str, str]]
            (text, style) segments.
    """
    from textual.filter import monochrome_style

    strips: list[Any] = app.screen._compositor.render_strips()
    cells: list[tuple[str, str]] = []
    for y in range(region.y, min(region.y + region.height, len(strips))):
        for segment in strips[y].crop(region.x, region.x + region.width):
            cells.append((segment.text, str(monochrome_style(segment.style)) if segment.style else ""))
    return cells


async def leave_text_field(app: Any, pilot: Any) -> None:
    """
        Move the focus out of a text field with `Tab` (ui/01 section 3.1: in a field only Escape, Ctrl combinations
        and F keys are global).

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.

        Returns
        ----------
        None
            Nothing.
    """
    for _ in range(10):
        if app.focused is None or type(app.focused).__name__ not in TEXT_FIELDS:
            return
        await pilot.press("tab")
        await pilot.pause()


async def focus_marker(app: Any, pilot: Any) -> bool:
    """
        Whether the focused widget looks different from the same widget without focus, in monochrome (ui/11
        `focus_marker`).

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.

        Returns
        ----------
        bool
            True when the focus is visible.
    """
    widget: Any = app.focused
    focused: list[tuple[str, str]] = mono_cells(app, widget.region)
    app.set_focus(None)
    await pilot.pause()
    unfocused: list[tuple[str, str]] = mono_cells(app, widget.region)
    app.set_focus(widget)
    await pilot.pause()
    return focused != unfocused


def has_marker(widget: Any, screen: Any) -> bool:
    """
        Whether a focus stop must show a marker (not a scroll container, not an empty list, inside the screen).

        Parameters
        ----------
        widget : Any
            The focused widget.
        screen : Any
            Size of the screen.

        Returns
        ----------
        bool
            True when its focus must be visible.
    """
    if type(widget).__name__ in UNMARKED_FOCUS:
        return False
    if getattr(widget, "row_count", 1) == 0 or getattr(widget, "option_count", 1) == 0:
        return False
    region: Any = widget.region
    return region.width > 0 and region.height > 0 and region.right <= screen.width and region.bottom <= screen.height


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def JT_access_no_colour_only_signal() -> None:
    """
        In monochrome (ui/10 E115), every state is present as text: severity words, `PASSED`/`FAILED`, `safe` fixes,
        `review` items, the limits verdict `rejected`, the mark of a selected row and the pending fix decisions
        (plan 17 UI-12, ui/11 section 7.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/bad.c": DIRTY_SOURCE})
        run_cli(["init", "-r", str(root), "--preset", "epitech", "--hooks", "none", "-y", "--force"], env, root)
        app: Any = mono_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            screens: dict[str, str] = {"header": app.query_one("#header").render().plain}
            for tab in ("overview", "findings", "fixes"):
                await show_tab(app, pilot, tab)
                await wait_idle(app, pilot)
                await pilot.pause()
                screens[tab] = "\n".join(screen_text(app))
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            table: Any = app.query_one("#findings-table")
            table.focus()
            await pilot.press("m")
            await pilot.pause()
            screens["marked"] = "\n".join(screen_text(app))
            return screens
        screens: dict[str, str] = run_pilot(app, scenario)
        Assertion("FAILED" in screens["header"], f"verdict word missing: {screens['header']}")
        Assertion("rejected" in screens["header"] or "rejected" in screens["overview"], "limits verdict not written as a word")
        for word in ("MAJOR", "MINOR", "REVIEW", "FATAL"):
            Assertion(word in screens["overview"], f"{word} missing from Overview")
        for word in ("MAJOR", "MINOR", "REVIEW", "safe"):
            Assertion(word in screens["findings"], f"{word} missing from Findings")
        Assertion("safe fix" in screens["fixes"] and "pending" in screens["fixes"], "fix states not written")
        before: list[str] = [line[:6] for line in screens["findings"].splitlines()]
        after: list[str] = [line[:6] for line in screens["marked"].splitlines()]
        Assertion(before != after, "a marked row is not shown by a character")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root = make_project(Path(directory) / "clean", {"src/main.c": CLEAN_SOURCE})
        app = mono_app(env, root)

        async def passing(app: Any, pilot: Any) -> str:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            return app.query_one("#header").render().plain
        Assertion("PASSED" in run_pilot(app, passing), "PASSED not written")


def JT_access_focus_is_visible() -> None:
    """
        On every tab and sub-tab, `Tab` through the focus chain: each focused control looks different from itself
        without focus in monochrome (ui/11 section 7.4, plan 17 section 8.3).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.app import TAB_INFO

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/bad.c": DIRTY_SOURCE})
        app: Any = mono_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], int]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            invisible: list[str] = []
            checked: int = 0
            for tab_id, *_ in TAB_INFO:
                for sub_tab, _ in app.pane(tab_id).SUB_TABS or (("", ""),):
                    await show_tab(app, pilot, tab_id, sub_tab or None)
                    await wait_idle(app, pilot)
                    await pilot.pause()
                    seen: set[int] = set()
                    for _ in range(16):
                        widget: Any = app.focused
                        if widget is None or id(widget) in seen:
                            break
                        seen.add(id(widget))
                        if has_marker(widget, app.size):
                            checked += 1
                            if not await focus_marker(app, pilot):
                                invisible.append(f"{tab_id}/{sub_tab}: {type(widget).__name__}#{widget.id}")
                        await pilot.press("tab")
                        await pilot.pause()
            return invisible, checked
        invisible, checked = run_pilot(app, scenario)
        Assertion(checked > 50, f"only {checked} focus stops checked")
        Assertion(not invisible, "focus not visible in monochrome:\n" + "\n".join(invisible))


def JT_access_shell_clicks_have_keys() -> None:
    """
        Every mouse action of the shell has a key in the keymap (plan 01 INVARIANT): header parts, tab and sub-tab
        buttons, the notification line; a click on a tab button and its digit show the same tab.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.app import TAB_INFO
    from sources.ui.keymap import all_keys

    actions: set[str] = {binding.action for binding in all_keys() if binding.keys}
    for target, action in SHELL_CLICKS.items():
        names: list[str] = [action.replace("<n>", str(index)) for index in range(len(TAB_INFO))] if "<n>" in action else [action]
        for name in names:
            Assertion(name in actions, f"{target}: no key for {name}")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = mono_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[set[str], list[tuple[str, str, str]]]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            parts: set[str] = {name for name, _, _ in app.query_one("#header").parts()}
            # Parts shown only in some states: live mode, a pending restart, unread notifications.
            app.session.live = True
            app.restart_pending = True
            app.toast("A notification.", "information")
            parts |= {name for name, _, _ in app.query_one("#header").parts()}
            app.session.live = False
            app.restart_pending = False
            results: list[tuple[str, str, str]] = []
            for index, (tab_id, *_) in enumerate(TAB_INFO):
                await pilot.click(f"#tabbtn-{tab_id}")
                await pilot.pause()
                clicked: str = app.active_tab
                await show_tab(app, pilot, "overview")
                await pilot.pause()
                await pilot.press(str(index))
                await pilot.pause()
                results.append((tab_id, clicked, app.active_tab))
            return parts, results
        parts, results = run_pilot(app, scenario)
        # The `addons` part is shown only when the addons are disabled (`JCCS_DISABLE_ADDONS`).
        disabled: Any = mono_app({**env, DISABLE_ADDONS_VARIABLE: "1"}, root)

        async def addons_off(app: Any, pilot: Any) -> set[str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            return {name for name, _, _ in app.query_one("#header").parts()}
        parts |= run_pilot(disabled, addons_off)
        Assertion(parts >= {"verdict", "run", "live", "restart", "notifications", "addons", "project"}, f"state parts not collected: {parts}")
        Assertion(not (parts - PASSIVE_PARTS - set(SHELL_CLICKS)), f"header parts without a key: {parts - PASSIVE_PARTS - set(SHELL_CLICKS)}")
        for tab_id, clicked, pressed in results:
            Assertion.eq((clicked, pressed), (tab_id, tab_id), f"click and digit of {tab_id}")


def JT_access_keyboard_only_tour() -> None:
    """
        With the mouse off (ui/10 E112), keys alone reach every tab, every sub-tab (`]`; `Tab` first leaves a text
        field), every overlay (and `Escape` closes it), and run the main actions: `r` starts a check, `R` opens the Run panel, `m` marks a finding,
        `A` accepts every fix of the session.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.app import TAB_INFO
    from sources.ui.jobs import JobKind

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = mono_app(env, root, mouse=False)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            facts: dict[str, Any] = {"tabs": [], "subs": {}, "overlays": []}
            for index, (tab_id, *_) in enumerate(TAB_INFO):
                await leave_text_field(app, pilot)
                await pilot.press(str(index))
                await wait_idle(app, pilot)
                facts["tabs"].append(app.active_tab)
                pane: Any = app.pane(tab_id)
                seen: list[str] = [pane.sub_tab] if pane.SUB_TABS else []
                for _ in range(len(pane.SUB_TABS) - 1):
                    await leave_text_field(app, pilot)
                    await pilot.press("right_square_bracket")
                    await pilot.pause()
                    seen.append(pane.sub_tab)
                facts["subs"][tab_id] = seen
            await leave_text_field(app, pilot)
            await pilot.press("1")
            await pilot.pause()
            for key in ("R", "J", "colon", "N", "E", "ctrl+p", "question_mark"):
                await pilot.press(key)
                await pilot.pause()
                opened: str = type(app.screen).__name__
                await pilot.press("escape")
                await pilot.pause()
                facts["overlays"].append((key, opened, type(app.screen).__name__))
            checks: int = sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK)
            await pilot.press("r")
            await wait_idle(app, pilot)
            facts["check"] = sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK) > checks
            await pilot.press("2")
            await pilot.pause()
            app.query_one("#findings-table").focus()
            await pilot.press("m")
            await pilot.pause()
            facts["marked"] = len(app.pane("findings").marked)
            await pilot.press("5")
            await wait_idle(app, pilot)
            view: Any = app.pane("fixes").session_view
            await wait_for(pilot, lambda: view.session is not None and view.building is None)
            view.query_one("#fixes-list").focus()
            await pilot.press("A")
            await wait_for(pilot, lambda: not view.recomputing)
            facts["accepted"] = [item.state.value for item in view.session.items()]
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["tabs"], [tab_id for tab_id, *_ in TAB_INFO], "digits reach every tab")
        for tab_id, seen in facts["subs"].items():
            expected: list[str] = [sub for sub, _ in app.pane(tab_id).SUB_TABS]
            Assertion.eq(sorted(seen), sorted(expected), f"] reaches every sub-tab of {tab_id}")
        for key, opened, after in facts["overlays"]:
            Assertion(opened != "Screen", f"{key} opened nothing")
            Assertion.eq(after, "Screen", f"Escape did not close the overlay of {key}")
        Assertion(facts["check"], "r started no check")
        Assertion(facts["marked"] >= 1, "m marked nothing")
        Assertion(facts["accepted"] and all(state == "accepted" for state in facts["accepted"]), f"A: {facts['accepted']}")


def JT_access_ascii_symbols() -> None:
    """
        With an ASCII output encoding (ui/10 E116, UIE-17) the session uses the ASCII symbol set: no JCCS Unicode
        symbol is drawn on the tabs with a report; the text stays the same (`FAILED`).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.symbols import ASCII

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/bad.c": DIRTY_SOURCE})
        app: Any = mono_app(env, root, stdout=_AsciiStream())

        async def scenario(app: Any, pilot: Any) -> tuple[Any, str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            texts: list[str] = []
            for tab in ("overview", "findings", "rules", "fixes"):
                await show_tab(app, pilot, tab)
                await wait_idle(app, pilot)
                await pilot.pause()
                texts.append("\n".join(screen_text(app)))
            return app.symbols, "\n".join(texts)
        symbols, text = run_pilot(app, scenario)
        Assertion(symbols is ASCII, "ASCII symbol set not chosen")
        Assertion("FAILED" in text, "verdict text changed")
        found: list[str] = [symbol for symbol in UNICODE_ONLY if symbol in text]
        Assertion(not found, f"Unicode symbols drawn with an ASCII output: {found}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the accessibility gate of jccs ui (ui/11 section 7.4, plan 17 section 8.3).
JTT_JCCS_UI_Accessibility: JarTest = JarTest()
JTT_JCCS_UI_Accessibility.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Accessibility.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Accessibility))
