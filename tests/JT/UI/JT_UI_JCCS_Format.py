import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.fixers.journal import list_journals
from sources.ui.backend.core import CoreBackend
from sources.ui.backend.project import ProjectBackend
from sources.ui.modals.tools import DiffPreviewModal
from sources.ui.tabs.project.keys import MAINTENANCE_KEYS
from tests.JT.UI.helpers import CLEAN_SOURCE, HEADER, make_app, make_project, make_services, run_pilot, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# Sample with layout findings only (C-L3 spacing, C-L4 brace).
UNFORMATTED: str = HEADER + "int main(void)\n{\n    int value = 1+2;\n\n    return value;}\n"

# The same sample once formatted.
FORMATTED: str = HEADER + "int main(void)\n{\n    int value = 1 + 2;\n\n    return value;\n}\n"


def JT_format_backend() -> None:
    """
        Plan 34, EDIT-05: `ProjectBackend.format_preview` computes the format in memory (nothing written), and
        `format_write` writes the changed files with a fix journal and says how to undo it.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": UNFORMATTED, "src/clean.c": CLEAN_SOURCE})
        services = make_services(env, root)
        backend: ProjectBackend = ProjectBackend(services, CoreBackend(services))
        run: Any = backend.format_preview(root)
        Assertion.eq([file.path for file in run.changed], ["src/main.c"], "changed files")
        Assertion.eq((root / "src/main.c").read_text(encoding="utf-8"), UNFORMATTED, "preview writes nothing")
        message: str = backend.format_write(run)
        Assertion(message.startswith("formatted 1 file(s) (undo with check --rollback "), message)
        Assertion.eq((root / "src/main.c").read_text(encoding="utf-8"), FORMATTED, "written")
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "journal")
        Assertion.eq(backend.format_preview(root).changed, (), "nothing left")


def JT_format_maintenance_action() -> None:
    """
        Plan 34, EDIT-05: `f` in Project > Maintenance shows the diff of the format (`format --diff`) in a preview;
        Cancel writes nothing, Format writes the files with the `format` job; a formatted project only gets a toast.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(any(binding.action == "project.maintenance.format" and binding.keys == ("f",) for binding in MAINTENANCE_KEYS), "key f")
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": UNFORMATTED})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str, list[tuple[str, ...]], int]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "maintenance")
            view: Any = app.pane("project").maintenance_view
            await wait_for(pilot, lambda: view.state is not None)
            view.query_one("#maintenance-backups").focus()
            await pilot.press("f")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            first: str = type(app.screen).__name__
            hunks: int = len(app.screen.hunks)
            app.screen.dismiss(None)
            await wait_idle(app, pilot)
            cancelled: str = (root / "src/main.c").read_text(encoding="utf-8")
            await pilot.press("f")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            app.screen.dismiss(set(range(len(app.screen.hunks))))
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: (root / "src/main.c").read_text(encoding="utf-8") == FORMATTED)
            written: str = (root / "src/main.c").read_text(encoding="utf-8")
            argvs: list[tuple[str, ...]] = [job.argv for job in app.jobs.jobs if job.argv[:1] == ("format",)]
            return first, cancelled, written, argvs, hunks
        modal, cancelled, written, argvs, hunks = run_pilot(app, scenario)
        Assertion.eq(modal, DiffPreviewModal.__name__, "preview")
        Assertion(hunks == 1, f"one hunk per file: {hunks}")
        Assertion.eq(cancelled, UNFORMATTED, "cancel writes nothing")
        Assertion.eq(written, FORMATTED, "format writes")
        Assertion.eq(argvs, [("format", "--diff"), ("format", "--diff"), ("format",)], "jobs")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the format action of `jccs ui` (plan 34, EDIT-05).
JTT_JCCS_UI_Format: JarTest = JarTest()
JTT_JCCS_UI_Format.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Format.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Format))
