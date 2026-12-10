import os
import tempfile
import time
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.ui.children import ChildLauncher
from sources.ui.jobs import JobKind
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import CLEAN_SOURCE, DIRTY_SOURCE, HEADER
from tests.JT.UI.fakes_check import run_cli
from tests.JT.UI.fakes_fixes import FIX_SOURCE, OTHER_SOURCE
from tests.JT.UI.helpers import make_app, make_project, run_pilot, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Verdict word of the header for each exit code of `jccs check` (plan 17 verdict INVARIANT).
VERDICTS: dict[int, str] = {0: "PASSED", 84: "FAILED", 1: "ERROR"}

# A source with a fatal-free, major finding only (C-C3), used for the mixed project.
MAJOR_SOURCE: str = HEADER + "int main(void)\n{\n    goto end;\nend:\n    return 0;\n}\n"


def first_check(app: Any) -> Any:
    """
        The first check job of the session.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        Any
            The job, None when no check ran.
    """
    return next((job for job in app.jobs.jobs if job.kind is JobKind.CHECK), None)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def JT_e2e_verdict_equals_check() -> None:
    """
        With the real engine, the header verdict and its count equal the exit code and the counted findings of
        `jccs check` on the same project, for a passing, a failing and a mixed project (plan 17 INVARIANT, UI-02).

        Returns
        ----------
        None
            Nothing.
    """
    import json

    cases: tuple[dict[str, str], ...] = ({"src/main.c": CLEAN_SOURCE}, {"src/main.c": DIRTY_SOURCE},
                                         {"src/a.c": MAJOR_SOURCE, "src/b.c": CLEAN_SOURCE, "include/x.h": HEADER})
    for files in cases:
        with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
            root: Path = make_project(Path(directory) / "demo", files)
            app: Any = make_app(env, root)

            async def scenario(app: Any, pilot: Any) -> tuple[str, int | None, tuple[str, ...]]:
                await wait_for(pilot, lambda: app.session.report is not None or app.session.check_error is not None)
                await wait_idle(app, pilot)
                return app.verdict_text(), app.session.last_exit_code, first_check(app).argv
            verdict, ui_code, argv = run_pilot(app, scenario)
            code, out, _ = run_cli(["check", "-r", str(root), "--no-history", "--no-log", "-f", "json"], env, root)
            counted: int = json.loads(out)["summary"]["counted"] if "summary" in json.loads(out) else -1
            Assertion.eq(ui_code, code, f"exit code of {argv}")
            Assertion(VERDICTS[code] in verdict, f"verdict {verdict!r} for exit {code}")
            Assertion(counted < 0 or verdict.split()[-1] == str(counted), f"count of {verdict!r}, check counted {counted}")


def JT_e2e_fix_journal_and_rollback() -> None:
    """
        Fix all through the UI writes a fix journal like `check --fix`; `jccs check --rollback latest` then restores
        every file byte for byte (plan 17 section 9.1, UI-06).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.fixes import actions

    files: dict[str, str] = {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE}
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", files)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> bool:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            await pilot.press("enter")
            done: bool = await wait_for(pilot, lambda: any(job.title == "Fix all safe" and job.finished for job in app.jobs.jobs))
            await wait_idle(app, pilot)
            return done
        Assertion(run_pilot(app, scenario), "Fix all did not end")
        journals: list[Path] = sorted((root / ".JCCS" / "fix-journal").iterdir())
        Assertion.eq(len(journals), 1, "one journal kept")
        Assertion((journals[0] / "manifest.json").is_file(), "journal without manifest")
        Assertion((root / "src/main.c").read_text(encoding="utf-8") != FIX_SOURCE, "nothing fixed")
        code, _, err = run_cli(["check", "-r", str(root), "--rollback", "latest", "--no-log"], env, root)
        Assertion(code in (0, 84), f"rollback exit {code}: {err}")
        for path, content in files.items():
            Assertion.eq((root / path).read_text(encoding="utf-8"), content, f"{path} not restored")


def JT_e2e_live_change_runs() -> None:
    """
        Live mode with the real poller of `jccs watch`: after the first run, a file changed on disk triggers one more
        live run, whose verdict follows the new content (ui/05, plan 17 section 7.1).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        (root / ".JCCS" / ".jccs.ini").write_text("[watch]\ninterval = 0.2\ndebounce = 0.1\n", encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[int, int, str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            live: Any = app.pane("live").controller
            await pilot.press("w")
            await wait_for(pilot, lambda: len([row for row in live.rows if not row.separator]) >= 1 and live.current is None)
            before: int = len([row for row in live.rows if not row.separator])
            source: Path = root / "src" / "main.c"
            source.write_text(DIRTY_SOURCE, encoding="utf-8")
            stamp: float = time.time() + 2
            os.utime(source, (stamp, stamp))
            await wait_for(pilot, lambda: len([row for row in live.rows if not row.separator]) > before and live.current is None, 15)
            await wait_idle(app, pilot)
            after: int = len([row for row in live.rows if not row.separator])
            verdict: str = app.verdict_text()
            await pilot.press("w")
            await wait_idle(app, pilot)
            return before, after, verdict
        before, after, verdict = run_pilot(app, scenario)
        Assertion.eq(before, 1, "first live run")
        Assertion(after > before, "the change did not trigger a run")
        Assertion("FAILED" in verdict, f"verdict after the change: {verdict}")


def JT_e2e_console_test_list_child() -> None:
    """
        `:test --list --filter 'selftest/env*'` runs in a child interpreter (real launcher, UIJ-02): exit 0 and the
        same list as the command line.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root, launcher=ChildLauncher())

        async def scenario(app: Any, pilot: Any) -> tuple[int | None, str, str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            app.run_console_line("test --list --filter selftest/env*")
            await wait_for(pilot, lambda: any(job.kind is JobKind.CONSOLE for job in app.jobs.jobs))
            job: Any = next(job for job in app.jobs.jobs if job.kind is JobKind.CONSOLE)
            await wait_for(pilot, lambda: job.finished, 120)
            return (int(job.exit_code) if job.exit_code is not None else None), job.output.text("stdout"), job.output.text("stderr")
        code, out, err = run_pilot(app, scenario)
        Assertion.eq(code, 0, f"child exit: {err}")
        cli_code, cli_out, _ = run_cli(["test", "--list", "--filter", "selftest/env*"], env, root)
        Assertion.eq(cli_code, 0, "command line exit")
        Assertion("selftest/environment/python" in out, f"child output: {out!r}")
        Assertion.eq(sorted(out.split()), sorted(cli_out.split()), "child list differs from the command line")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of jccs ui with the real engine (ui/11 section 10, UIQ-12).
JTT_JCCS_UI_EndToEnd: JarTest = JarTest()
JTT_JCCS_UI_EndToEnd.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_EndToEnd.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_EndToEnd))
