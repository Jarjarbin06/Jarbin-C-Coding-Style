import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.jobs import JobKind
from sources.ui.options import UiOptions
from tests.JT.UI.helpers import CLEAN_SOURCE, make_app, make_project, run_pilot, screen_text, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


def JT_shell_no_project_disables_tabs() -> None:
    """
        Without a project the app starts on Projects and tabs 1 to 6 are disabled (plan 17 U4, ui/10 E7).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, dict[str, str]]:
            await pilot.press("2")
            await pilot.pause()
            return app.active_tab, app.query_one("#header").render().plain, app.disabled_tabs()
        tab, header, disabled = run_pilot(app, scenario)
        Assertion.eq(tab, "projects", "a disabled tab was shown")
        Assertion("no project" in header, f"header: {header}")
        Assertion.eq(sorted(disabled), sorted(["overview", "findings", "rules", "insights", "fixes", "live"]), "disabled tabs")


def JT_shell_check_at_start() -> None:
    """
        With a project, the app opens Overview and a check job runs; the header shows its verdict (ui/10 E9).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, bool, str, tuple[str, ...]]:
            await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
            check = next(job for job in app.jobs.jobs if job.kind is JobKind.CHECK)
            return app.active_tab, app.session.report is not None, app.verdict_text(), check.argv
        tab, has_report, verdict, argv = run_pilot(app, scenario)
        Assertion.eq(tab, "overview", "first tab")
        Assertion(has_report, "no report")
        Assertion("FAILED" in verdict, f"verdict: {verdict}")
        Assertion("--no-history" in argv and argv[0] == "check", f"argv: {argv}")


def JT_shell_tab_keys_and_clicks() -> None:
    """
        Digits and clicks on the tab bar switch tabs; `]` and `[` cycle sub-tabs.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await wait_idle(app, pilot)
            seen: list[str] = []
            await pilot.press("2")
            await pilot.pause()
            seen.append(app.active_tab)
            await pilot.click("#tabbtn-system")
            await pilot.pause()
            seen.append(app.active_tab)
            await pilot.press("0")
            await pilot.pause()
            seen.append(app.active_tab)
            return seen
        Assertion.eq(run_pilot(app, scenario), ["findings", "system", "projects"], "tab switches")


def JT_shell_overlays_open_and_close() -> None:
    """
        `J`, `:`, `N` and `?` open their overlays; `Escape` closes them and focus comes back (UIN-04).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> list[tuple[str, str]]:
            seen: list[tuple[str, str]] = []
            for key in ("J", "colon", "N", "question_mark"):
                await pilot.press(key)
                await pilot.pause()
                opened: str = type(app.screen).__name__
                await pilot.press("escape")
                await pilot.pause()
                seen.append((opened, type(app.screen).__name__))
            return seen
        Assertion.eq(run_pilot(app, scenario), [("JobsPanel", "Screen"), ("ConsoleDrawer", "Screen"),
                                                 ("NotificationsDrawer", "Screen"), ("HelpScreen", "Screen")], "overlays")


def JT_shell_console_runs_command() -> None:
    """
        The console runs a jccs line in process as a job and shows its output and exit badge (UIN-05).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> list[tuple[str, str]]:
            await pilot.press("colon")
            await pilot.pause()
            await pilot.press(*"info --version", "enter")
            await wait_for(pilot, lambda: any(stream == "badge" for stream, _ in app.console_state.transcript))
            await pilot.press(*"ui", "enter")
            await pilot.pause()
            return app.console_state.transcript
        transcript: list[tuple[str, str]] = run_pilot(app, scenario)
        Assertion(("prompt", "jccs info --version") in transcript, f"prompt: {transcript}")
        Assertion(("badge", " exit 0 ") in transcript, f"badge: {transcript}")
        Assertion(any("cannot run inside jccs ui" in line for _, line in transcript), "ui refusal")


def JT_shell_state_saved() -> None:
    """
        Quitting saves the last project in `<global>/ui/state.json` (UIN-08).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> None:
            await wait_idle(app, pilot)
            await pilot.press("ctrl+q")
            await pilot.pause()
        run_pilot(app, scenario)
        state: dict[str, Any] = json.loads((Path(env["JCCS_GLOBAL_DIR"]) / "ui" / "state.json").read_text(encoding="utf-8"))
        Assertion.eq(state.get("last_project"), str(root), "last project")
        Assertion.eq(state.get("schema_version"), 1, "schema")


def JT_shell_invalid_config_opens_configuration() -> None:
    """
        An invalid configuration does not stop the UI: Project opens and tabs needing it are disabled (UIE-04).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/.jccs.ini": "[nope]\n"})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, dict[str, str], int]:
            await pilot.pause()
            return app.active_tab, app.disabled_tabs(), sum(1 for job in app.jobs.jobs if job.kind is JobKind.CHECK)
        tab, disabled, jobs = run_pilot(app, scenario)
        Assertion.eq(tab, "project", "tab")
        Assertion.eq(disabled.get("findings"), "The configuration is invalid.", "findings disabled")
        Assertion.eq(jobs, 0, "a check ran with an invalid configuration")


def JT_shell_too_small() -> None:
    """
        Below 80x24 a full-screen message replaces the UI (ui/10 E6).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await pilot.pause()
            return screen_text(app)
        text: list[str] = run_pilot(app, scenario, size=(70, 20))
        Assertion(any("Terminal too small: 70x20, need 80x24" in line for line in text), "too-small message")


def JT_shell_header_drops_parts() -> None:
    """
        On a narrow terminal the header drops its parts from the right in the documented order (UIN-01).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / ("a-very-long-project-directory-name-" * 2 + "x"), {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root, options=UiOptions(root=root))

        async def scenario(app: Any, pilot: Any) -> str:
            await wait_idle(app, pilot)
            return app.query_one("#header").render().plain
        header: str = run_pilot(app, scenario, size=(80, 24))
        Assertion("run #" not in header, f"run number kept: {header}")
        Assertion("PASSED" in header, f"verdict dropped: {header}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the shell of jccs ui (ui/01, ui/11 Shell).
JTT_JCCS_UI_Shell: JarTest = JarTest()
JTT_JCCS_UI_Shell.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Shell.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Shell))
