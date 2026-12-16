import dataclasses
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.jobs import JobKind
from sources.ui.options import UiOptions
from tests.JT.UI.helpers import CLEAN_SOURCE, make_app, make_project, run_pilot, screen_text, show_tab, temporary_global, wait_for, wait_idle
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

        async def scenario(app: Any, pilot: Any) -> tuple[list[tuple[str, str]], list[str]]:
            await wait_idle(app, pilot)
            seen: list[tuple[str, str]] = []
            lost: list[str] = []
            for key in ("J", "colon", "N", "question_mark"):
                focused: Any = app.focused
                await pilot.press(key)
                await pilot.pause()
                opened: str = type(app.screen).__name__
                await pilot.press("escape")
                await pilot.pause()
                seen.append((opened, type(app.screen).__name__))
                if focused is None or app.focused is not focused:
                    lost.append(f"{key}: {focused!r} -> {app.focused!r}")
            return seen, lost
        seen, lost = run_pilot(app, scenario)
        Assertion.eq(seen, [("JobsPanel", "Screen"), ("ConsoleDrawer", "Screen"),
                            ("NotificationsDrawer", "Screen"), ("HelpScreen", "Screen")], "overlays")
        Assertion(not lost, "focus not restored: " + "; ".join(lost))


def JT_shell_jobs_stop_button() -> None:
    """
        Every row of the jobs panel has a stop button in its first column: bold for a job it can stop, dim for a
        finished one; a click on it cancels a running job at once (first click), and on a finished job only says
        that it has ended (ui/02 section 11).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.jobs import JobResult, JobSpec, JobState

    with temporary_global() as env:
        app: Any = make_app(env, None)
        notices: list[str] = []
        app.toast = lambda text, severity="information", action=None: notices.append(text)

        def quick(context: Any) -> JobResult:
            return JobResult(0, None)

        def endless(context: Any) -> JobResult:
            while not context.cancelled:
                time.sleep(0.01)
            context.check_cancelled()
            return JobResult(0, None)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_idle(app, pilot)
            done: Any = app.submit(JobSpec(JobKind.READ, "Quick", ("info",), quick))
            await wait_for(pilot, lambda: done.finished)
            running: Any = app.submit(JobSpec(JobKind.READ, "Endless", ("info",), endless))
            await wait_for(pilot, lambda: running.state is JobState.RUNNING)
            await pilot.press("J")
            await pilot.pause()
            table: Any = app.screen.query_one("#jobs-table")
            facts: dict[str, Any] = {"header": str(table.ordered_columns[0].label), "rows": [str(row.key.value) for row in table.ordered_rows],
                                     "styles": [str(table.get_cell_at((index, 0)).style) for index in range(2)],
                                     "glyphs": [table.get_cell_at((index, 0)).plain for index in range(2)]}
            await pilot.click("#jobs-table", offset=(1, 1))
            await wait_for(pilot, lambda: running.finished)
            facts["stopped"] = running.state
            await pilot.click("#jobs-table", offset=(1, 2))
            await pilot.pause()
            facts["notices"] = list(notices)
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq((facts["header"], facts["glyphs"]), ("", [app.symbols["close"]] * 2), "stop column")
        Assertion.eq(facts["styles"], ["bold", "dim"], f"rows {facts['rows']}: running then finished")
        Assertion.eq(facts["stopped"], JobState.CANCELLED, "the click stopped the running job")
        Assertion(any("has already ended" in text for text in facts["notices"]), f"finished job: {facts['notices']}")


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


def JT_shell_console_line_after_end() -> None:
    """
        A line or a `Ctrl+C` typed after a console command ended, before the drawer followed its end (it follows every
        0.1 s), goes to a new command: the ended one gets its exit badge first, nothing is fed to it, and `Ctrl+C`
        cancels nothing (the CI failure of `case_console_invalid_line_and_ctrl_c`).

        Returns
        ----------
        None
            Nothing.
    """
    from textual.widgets import Input

    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await pilot.press("colon")
            await pilot.pause()
            await pilot.press(*"info --version", "enter")
            await wait_for(pilot, lambda: any(stream == "badge" for stream, _ in app.console_state.transcript))
            await wait_idle(app, pilot)
            ended: Any = next(job for job in app.jobs.jobs if job.kind is JobKind.CONSOLE)
            drawer: Any = app.screen
            field: Any = drawer.query_one("#console-input")
            state: Any = app.console_state

            # No await between these lines: the 0.1 s follow cannot run, so the drawer still follows the ended job.
            def unfollowed() -> int:
                state.job_id, state.copied = ended.id, len(ended.output.complete_lines())
                return len(state.transcript)
            start: int = unfollowed()
            drawer._submitted(Input.Submitted(field, "info --version"))
            submitted: list[tuple[str, str]] = state.transcript[start:]
            consoles: int = sum(job.kind is JobKind.CONSOLE for job in app.jobs.jobs)
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: state.job_id is None)
            start = unfollowed()
            field.value = "typed"
            drawer.action_interrupt()
            interrupted: list[tuple[str, str]] = state.transcript[start:]
            return {"submitted": submitted, "consoles": consoles, "interrupted": interrupted, "field": field.value}
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["submitted"][:2], [("badge", " exit 0 "), ("prompt", "jccs info --version")], "badge, then the new line")
        Assertion.eq(facts["consoles"], 2, "the line runs as a new console job")
        Assertion.eq(facts["interrupted"], [("badge", " exit 0 ")], "Ctrl+C after the end: badge only, no cancel message")
        Assertion.eq(facts["field"], "", "Ctrl+C with no running command clears the field")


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
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": "[nope]\n"})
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
# Lazy tabs, footer, modals
# ---------------------------------------------------------------------------

LAZY_TABS: tuple[str, ...] = ("findings", "rules", "insights", "fixes", "project", "system")


def JT_shell_lazy_tabs_mount_on_show() -> None:
    """
        Only the eager tabs are mounted at start; `show_tab` mounts a lazy tab, shows it, then runs `then`; a lazy tab
        asked for and superseded by another tab before its mount is mounted but not shown.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            at_start: dict[str, bool] = {tab: app.pane(tab).is_mounted for tab in ("projects", "overview", "live", *LAZY_TABS)}
            order: list[str] = []
            shown: bool = app.show_tab("rules", "custom", then=lambda: order.append(f"{app.active_tab}/{app.pane('rules').sub_tab}"))
            pending: bool = app.mounts_pending()
            await wait_idle(app, pilot)
            app.show_tab("system")
            app.show_tab("overview")
            await wait_idle(app, pilot)
            return at_start, shown, pending, order, app.active_tab, app.pane("system").is_mounted, app.mounts_pending()
        at_start, shown, pending, order, active, system_mounted, still = run_pilot(app, scenario)
        Assertion.eq(at_start, {"projects": True, "overview": True, "live": True, **{tab: False for tab in LAZY_TABS}}, "mounted at start")
        Assertion(shown and pending, "show_tab of a lazy tab returns True and mounts it")
        Assertion.eq(order, ["rules/custom"], "then runs once the tab is shown")
        Assertion.eq((active, system_mounted, still), ("overview", True, False), "superseded show")


def JT_shell_lazy_tabs_before_mount() -> None:
    """
        Before their mount, lazy panes take every session event, count no unsaved change, give palette entries,
        keep the System install mark, and find the app outside the app context (a job thread).

        Returns
        ----------
        None
            Nothing.
    """
    import threading

    from sources.constants import EVENT_CHECK_FAILED, EVENT_CONFIG, EVENT_HISTORY, EVENT_INSTALL, EVENT_PROJECT, EVENT_REPORT

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            for event in (EVENT_PROJECT, EVENT_CONFIG, EVENT_REPORT, EVENT_HISTORY, EVENT_CHECK_FAILED, EVENT_INSTALL):
                app.broadcast(event)
            await wait_idle(app, pilot)
            unsaved: dict[str, int] = {tab: app.pane(tab).unsaved_changes() for tab in LAZY_TABS}
            entries: int = len(app.palette_entries())
            found: list[Any] = []
            thread: threading.Thread = threading.Thread(target=lambda: found.append(app.pane("rules").app))
            thread.start()
            thread.join()
            mounted: list[str] = [tab for tab in LAZY_TABS if app.pane(tab).is_mounted]
            return unsaved, entries, app.pane("system").badge, found, mounted
        unsaved, entries, badge, found, mounted = run_pilot(app, scenario)
        Assertion.eq(unsaved, {tab: 0 for tab in LAZY_TABS}, "unsaved changes of unmounted panes")
        Assertion(entries > 20, f"palette entries: {entries}")
        Assertion(badge, "System install mark lost before the mount")
        Assertion(found and found[0] is app, "pane app outside the app context")
        Assertion.eq(mounted, [], "an event mounted a lazy tab")


def JT_shell_prefetch_tabs() -> None:
    """
        With `prefetch_tabs`, the lazy tabs are mounted in the background once no input came for a while: a recent
        input delays the mounts, which never change the shown tab.

        Returns
        ----------
        None
            Nothing.
    """
    import sources.ui.app as ui_app

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)
        app.options = dataclasses.replace(app.options, prefetch_tabs=True)
        saved: tuple[float, float, float] = (ui_app.PREFETCH_DELAY, ui_app.PREFETCH_STEP, ui_app.PREFETCH_QUIET)
        ui_app.PREFETCH_DELAY, ui_app.PREFETCH_STEP, ui_app.PREFETCH_QUIET = 0.05, 0.01, 0.3

        def mounted() -> int:
            return len([tab for tab in LAZY_TABS if app.pane(tab).is_mounted])

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            # Several quiet periods pass while the input is still recent: nothing is mounted.
            await pilot.pause(4 * ui_app.PREFETCH_QUIET)
            quiet: int = mounted()
            # The input is now old: the background mounts go on.
            app._last_input = 0.0
            done: bool = await wait_for(pilot, lambda: mounted() == len(LAZY_TABS), 15)
            return quiet, done, app.active_tab
        # An input that stays recent until the scenario moves it back, whatever the time the start takes.
        app._last_input = time.monotonic() + 3600.0
        try:
            quiet, done, active = run_pilot(app, scenario)
        finally:
            ui_app.PREFETCH_DELAY, ui_app.PREFETCH_STEP, ui_app.PREFETCH_QUIET = saved
        Assertion.eq(quiet, 0, "mounted right after an input")
        Assertion(done, "lazy tabs not prefetched")
        Assertion.eq(active, "overview", "a prefetch changed the shown tab")


def JT_shell_footer_updates_in_place() -> None:
    """
        Switching tabs keeps the key widgets of the footer and changes their text: the footer shows the bindings of
        the focused tab, like Textual's footer.

        Returns
        ----------
        None
            Nothing.
    """
    from textual.widgets._footer import FooterKey

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            before: list[int] = [id(key) for key in app.query(FooterKey)]
            await show_tab(app, pilot, "findings")
            await wait_idle(app, pilot)
            footer: Any = app.query_one("JccsFooter")
            keys: list[Any] = [key for key in footer.query_children(FooterKey) if not key.has_class("-command-palette")]
            shown: list[str] = [key.description for key in keys]
            expected: list[str] = [entry[2] for entry in footer.key_entries()]
            return before, [id(key) for key in app.query(FooterKey)], shown, expected
        before, after, shown, expected = run_pilot(app, scenario)
        kept: int = len(set(before) & set(after))
        Assertion(kept >= min(len(before), len(after)) - 1, f"footer rebuilt: {kept} of {len(before)} keys kept")
        Assertion.eq(shown, expected, "footer keys")
        Assertion("Explain the selected code" in shown, f"Findings keys: {shown}")


def JT_shell_modal_closed_twice() -> None:
    """
        A popup closed twice in a row (a fast double click outside it) closes once and does not crash.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ConfirmModal

    with temporary_global() as env:
        app: Any = make_app(env, None)
        answers: list[Any] = []

        async def scenario(app: Any, pilot: Any) -> Any:
            depth: int = len(app.screen_stack)
            modal: Any = ConfirmModal("Delete?", "", "Delete")
            app.push_screen(modal, answers.append)
            await pilot.pause()
            modal.dismiss(False)
            modal.dismiss(True)
            await pilot.pause()
            return len(app.screen_stack) - depth
        extra: int = run_pilot(app, scenario)
        Assertion.eq((extra, answers), (0, [False]), "second close")


def JT_shell_check_workers() -> None:
    """
        `start_check_workers` (plan 26, section 5.3): when the forkserver cannot start, it returns the warning, every
        check runs serial, and the UI shows the warning as a toast and still checks; when it starts, a check run from
        a thread (as a job) uses the forkserver workers, never `os.fork`, and gives the serial report.

        Returns
        ----------
        None
            Nothing.
    """
    import io
    import os
    import threading
    from multiprocessing import forkserver
    from types import MappingProxyType

    from sources.engine.api import CheckOptions, CheckReport, check_project
    from sources.engine.pool import pool_start, resolve_workers, set_pool_start
    from sources.enums import PoolStart
    from sources.services import Services
    from sources.subcommands.ui.handler import start_check_workers

    def refused() -> None:
        raise OSError("no socket")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {f"src/file_{index:02d}.c": CLEAN_SOURCE + "int  x ;\n" for index in range(12)})
        services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType(dict(env)), root)
        original: Any = forkserver.ensure_running
        try:
            forkserver.ensure_running = refused  # type: ignore[assignment]
            warning: str | None = start_check_workers(services)
            forkserver.ensure_running = original  # type: ignore[assignment]
            Assertion.eq(warning, "Checks run on one core: the check workers could not start (OSError: no socket).", "warning")
            Assertion.eq((pool_start(), resolve_workers(4, 30.0, 500)), (PoolStart.SERIAL, 1), "serial")
            app: Any = make_app(env, root, options=UiOptions(root=root, pool_warning=warning))

            async def scenario(app: Any, pilot: Any) -> tuple[list[str], bool]:
                await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
                return [notice.text for notice in app.notifications.notices], app.session.report is not None
            texts, checked = run_pilot(app, scenario)
            Assertion(warning in texts, f"toast: {texts}")
            Assertion(checked, "no report")
            Assertion.eq(start_check_workers(services), None, "started")
            Assertion.eq(pool_start(), PoolStart.FORKSERVER, "forkserver")
            options: CheckOptions = CheckOptions(use_cache=False, create_project_directory=False, services=services, parallel=2)
            reports: list[CheckReport] = []
            forks: list[int] = []
            real_fork: Any = os.fork

            def counted() -> int:
                forks.append(1)
                return real_fork()
            os.fork = counted  # type: ignore[assignment]
            try:
                thread: threading.Thread = threading.Thread(target=lambda: reports.append(check_project(root, options)))
                thread.start()
                thread.join(60)
            finally:
                os.fork = real_fork  # type: ignore[assignment]
            set_pool_start(PoolStart.FORK)
            serial: CheckReport = check_project(root, dataclasses.replace(options, parallel=1))
            Assertion.eq(len(reports), 1, "threaded check")
            Assertion.eq(forks, [], "os.fork called")
            Assertion.eq(reports[0].workers, 2, "workers")
            Assertion.eq(list(reports[0].result.diagnostics), list(serial.result.diagnostics), "same report")
        finally:
            forkserver.ensure_running = original  # type: ignore[assignment]
            set_pool_start(PoolStart.FORK)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the shell of jccs ui (ui/01, ui/11 Shell).
JTT_JCCS_UI_Shell: JarTest = JarTest()
JTT_JCCS_UI_Shell.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Shell.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Shell))
