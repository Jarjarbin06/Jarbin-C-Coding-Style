import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.engine.api import CheckOptions, check_project
from sources.ui.backend.check import CheckBackend, CheckRun, ReportModel
from sources.ui.options import UiOptions
from sources.ui.run_settings import RunSettings, check_argv
from sources.ui.session import ProjectSession
from sources.ui.tabs.findings.model import ViewFilters, candidate_rows, current_model
from sources.ui.tabs.findings.pane import directive_text, since_banner
from tests.JT.UI.fakes_check import run_cli, set_settings
from tests.JT.UI.helpers import HEADER, make_app, make_project, make_services, run_pilot, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# Sample whose C-L3 finding (`1+2`) is not suppressed.
PLAIN: str = HEADER + "int main(void)\n{\n    int value = 1+2;\n    return value;\n}\n"

# Same sample with a line directive that suppresses the C-L3 finding.
SUPPRESSED: str = HEADER + "int main(void)\n{\n    int value = 1+2; // jccs: ignore[C-L3] -- aligned\n    return value;\n}\n"


async def _report(app: Any, pilot: Any) -> bool:
    """
        Wait for the first report and for every job to end.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.

        Returns
        ----------
        bool
            Whether a report arrived.
    """
    arrived: bool = await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
    await wait_idle(app, pilot)
    return arrived and app.session.report is not None


def JT_suppressed_model_rows() -> None:
    """
        The report model keeps suppressed diagnostics out of its rows and lists them in `suppressed`, with indexes
        after the rows, never counted, and their directive; the Suppressed toggle adds them to the candidate rows.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": SUPPRESSED})
        report = check_project(root, CheckOptions())
        model: ReportModel | None = CheckBackend(make_services(env, root)).model(CheckRun(report, report), "info")
        assert model is not None
        Assertion(all(row.rule_code != "C-L3" for row in model.rows), "suppressed diagnostic among the rows")
        Assertion.eq([(row.rule_code, row.counted, row.index >= len(model.rows)) for row in model.suppressed], [("C-L3", False, True)], "suppressed rows")
        suppression: Any = model.suppressed[0].suppression
        Assertion.eq((suppression.form, suppression.scope, suppression.line, suppression.reason), ("jccs", "line", 10, "aligned"), "directive")
        Assertion.eq(directive_text(suppression), "directive: jccs line, line 10: aligned", "detail line")
        Assertion(all(row.suppression is None for row in model.rows), "unsuppressed row with a directive")
        Assertion.eq(candidate_rows(model, ViewFilters()), model.shown, "toggle off")
        Assertion.eq(candidate_rows(model, ViewFilters(suppressed=True)), model.shown + model.suppressed, "toggle on")


def JT_suppressed_since_last() -> None:
    """
        The since-last comparison of the UI counts a reference finding now suppressed in `suppressed`, never in
        `fixed`, and the banner says so.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": PLAIN})
        run_cli(["check", "--no-log", "-r", str(root)], env, root)
        (root / "src" / "main.c").write_text(SUPPRESSED, encoding="utf-8")
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[Any, str]:
            await _report(app, pilot)
            set_settings(app, RunSettings(since_last=True))
            await pilot.pause()
            model: Any = current_model(app)
            return model.since, str(app.query_one("#findings-since").render())
        since, banner = run_pilot(app, scenario)
        Assertion.eq((since.available, since.fixed, since.suppressed), (True, 0, 1), "since counts")
        Assertion(", 0 fixed, 1 suppressed" in banner, f"banner: {banner}")


def JT_suppressed_toggle_and_detail() -> None:
    """
        The Findings tab shows the Suppressed toggle only when the run has suppressed findings; `u` lists them, the
        detail line names the directive, and a suppressed row cannot be marked.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": SUPPRESSED})
        app: Any = make_app(env, root, start_tab="findings")

        async def scenario(app: Any, pilot: Any) -> tuple[bool, str, int, int, str, int]:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            pane: Any = app.pane("findings")
            tile: Any = app.query_one("#toggle-suppressed")
            before: int = len(pane.listed)
            app.query_one("#findings-table").focus()
            await pilot.press("u")
            await pilot.pause()
            label: str = str(tile.render())
            after: int = len(pane.listed)
            table: Any = app.query_one("#findings-table")
            position: int = next(index for index, (kind, row) in enumerate(pane.entries) if kind == "row" and row.suppression is not None)
            table.move_cursor(row=position)
            await pilot.pause()
            detail: str = str(app.query_one("#findings-detail").render())
            await pilot.press("m")
            await pilot.pause()
            return bool(tile.display), label, before, after, detail, len(pane.marked)
        shown, label, before, after, detail, marked = run_pilot(app, scenario)
        Assertion(shown and "suppressed 1" in label, f"toggle: {label}")
        Assertion.eq(after, before + 1, "u did not list the suppressed finding")
        Assertion("suppressed: never counted" in detail and "directive: jccs line, line 10: aligned" in detail, f"detail: {detail}")
        Assertion.eq(marked, 0, "a suppressed row was marked")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root = make_project(Path(directory) / "demo", {"src/main.c": PLAIN})
        app = make_app(env, root, start_tab="findings")

        async def hidden(app: Any, pilot: Any) -> bool:
            await _report(app, pilot)
            await show_tab(app, pilot, "findings")
            await pilot.pause()
            return bool(app.query_one("#toggle-suppressed").display)
        Assertion(not run_pilot(app, hidden), "toggle shown without suppressed findings")


def JT_ui_no_suppressions() -> None:
    """
        `jccs ui --no-suppressions` adds `--no-suppressions` to every check of the session: the directive is not
        honoured, the finding is a counted row and nothing is suppressed.

        Returns
        ----------
        None
            Nothing.
    """
    session: ProjectSession = ProjectSession(root=Path("/p"), no_suppressions=True)
    Assertion("--no-suppressions" in check_argv(session), "argv without --no-suppressions")
    Assertion("--no-suppressions" not in check_argv(ProjectSession(root=Path("/p"))), "argv with --no-suppressions by default")
    Assertion("--no-suppressions" in RunSettings().command_line("/p", no_suppressions=True), "command line")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": SUPPRESSED})
        app: Any = make_app(env, root, start_tab="findings", options=UiOptions(root=root, no_suppressions=True))

        async def scenario(app: Any, pilot: Any) -> tuple[list[tuple[str, bool]], int]:
            await _report(app, pilot)
            model: Any = current_model(app)
            return [(row.rule_code, row.counted) for row in model.rows if row.rule_code == "C-L3"], len(model.suppressed)
        rows, suppressed = run_pilot(app, scenario)
        Assertion.eq((rows, suppressed), ([("C-L3", True)], 0), "directive honoured under --no-suppressions")


def JT_since_banner_without_suppressed() -> None:
    """
        The since-last banner leaves out the suppressed count when it is 0.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.backend.check import SinceLastInfo

    model: Any = type("Model", (), {"since": SinceLastInfo(True, None, 3, "2026-12-07T10:00:00Z", "3.5.0", new=1, fixed=2)})()
    Assertion.eq(since_banner(model), "New since run #3 (2026-12-07 10:00, jccs 3.5.0): 1 new, 2 fixed", "banner")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the suppressed findings in `jccs ui` (plan 25, section 11): model, Findings toggle, since-last, start flag.
JTT_JCCS_UI_Suppressed: JarTest = JarTest()
JTT_JCCS_UI_Suppressed.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Suppressed.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Suppressed))
