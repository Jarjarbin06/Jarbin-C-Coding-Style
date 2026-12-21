import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.enums import ExitCode, FixDecision
from sources.fixers.journal import list_journals
from sources.fixers.session import FixSession, accept_all
from sources.ui.backend.fixes import ApplyResult, FixesBackend
from sources.ui.jobs import JobState, LockGroup
from sources.ui.tabs.fixes import actions
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.UI.fakes_fixes import FAKE_REASON, FIX_SOURCE, FIXED_SOURCE, OTHER_SOURCE, UNSAFE_SOURCE, notice_texts, refusing, report_of
from tests.JT.UI.helpers import make_app, make_project, make_services, run_pilot, show_tab, temporary_global, tree_snapshot, wait_for, wait_idle
from tests.JT.helpers import program_command, require, suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def job_context(services: Any) -> Any:
    """
        A JobContext stand-in for calling a body directly.

        Parameters
        ----------
        services : Any
            Job services.

        Returns
        ----------
        Any
            The context.
    """
    return SimpleNamespace(services=services, progress=lambda *args: None, check_cancelled=lambda: None, cancelled=False)


def fake_job(result: Any, stderr: str = "") -> Any:
    """
        A finished job stand-in for `report_apply`.

        Parameters
        ----------
        result : Any
            Its result.
        stderr : str
            Its error output.

        Returns
        ----------
        Any
            The job.
    """
    return SimpleNamespace(result=result, error=None, output=SimpleNamespace(text=lambda stream=None: stderr))


def apply_with(root: Path, decisions: Any, *, backup: bool = True) -> Any:
    """
        Run the write body of the UI on a project.

        Parameters
        ----------
        root : Path
            Project root.
        decisions : Any
            FixDecisions.
        backup : bool
            Whether a journal is kept.

        Returns
        ----------
        Any
            The JobResult.
    """
    services: Any = make_services({}, root)
    backend: FixesBackend = FixesBackend(services, None)  # type: ignore[arg-type]
    return backend.apply_body(report_of(root), decisions, backup=backup)(job_context(services))


def git(root: Path, *args: str) -> None:
    """
        Run git in a project (tests only).

        Parameters
        ----------
        root : Path
            Project root.
        *args : str
            Arguments.

        Returns
        ----------
        None
            Nothing.
    """
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args], cwd=root,
                   check=True, capture_output=True)


# ---------------------------------------------------------------------------
# Plan 17 section 9: fixes
# ---------------------------------------------------------------------------

def JT_writes_journal_for_ui_fix() -> None:
    """
        A UI fix of part of the fixes writes a journal that holds exactly the accepted edits: `check --rollback
        latest` restores the file byte for byte (plan 17 section 9.1, UI-09).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        session: FixSession = FixSession.build(report_of(root))
        session.decide(session.items("src/main.c")[0].key, FixDecision.ACCEPTED)
        result: Any = apply_with(root, session.decisions())
        Assertion.eq(result.result.written, ("src/main.c",), "only the accepted file")
        Assertion.eq(result.result.fixes, 1, "one fix")
        journal: Path = root / ".JCCS" / "fix-journal" / result.result.journal_id
        manifest: Any = json.loads((journal / "manifest.json").read_text(encoding="utf-8"))
        Assertion.eq([entry["path"] for entry in manifest["files"]], ["src/main.c"], "journal files")
        Assertion("int add(int a, int b)" in (root / "src/main.c").read_text() and "a+b" in (root / "src/main.c").read_text(), "accepted edit only")
        Assertion.eq((root / "src/other.c").read_text(), OTHER_SOURCE, "other file untouched")
        code, _, _ = run_main(["check", "--no-log", "--rollback", "latest"], root)
        Assertion.eq(code, 0, "rollback exit code")
        Assertion.eq((root / "src/main.c").read_text(), FIX_SOURCE, "restored byte for byte")


def JT_writes_fix_all_is_check_fix() -> None:
    """
        Fix all safe writes the files `jccs check --fix` writes, and its journal (plan 17 section 9.1).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        shutil.copytree(root, Path(directory) / "copy")
        result: Any = apply_with(root, accept_all())
        run_main(["check", "--no-log", "--no-history", "--fix"], Path(directory) / "copy")
        Assertion.eq(result.exit_code, ExitCode.OK, "exit code of check --fix")
        for path in ("src/main.c", "src/other.c"):
            Assertion.eq((root / path).read_bytes(), (Path(directory) / "copy" / path).read_bytes(), f"parity of {path}")
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "journal")
        Assertion.eq(len(list_journals(Path(directory) / "copy" / ".JCCS")), 1, "journal of the command line")


def JT_writes_unsafe_accepted_only() -> None:
    """
        A session with the unsafe fixes (plan 31, FIXQ-03) writes the safe fixes accepted with `A` and only the unsafe
        fix accepted on its own: the written file equals the fixed content of the review.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": UNSAFE_SOURCE})
        session: FixSession = FixSession.build(report_of(root), unsafe=True)
        paths: list[str] = session.decide_all(FixDecision.ACCEPTED)
        session.decide(next(item.key for item in session.items() if item.code == "C-A4"), FixDecision.ACCEPTED)
        session.update(session.compute(paths, session.decisions()), paths)
        result: Any = apply_with(root, session.decisions())
        Assertion.eq((root / "src/main.c").read_bytes(), session.files["src/main.c"].fixed, "written as reviewed")
        text: str = (root / "src/main.c").read_text(encoding="utf-8")
        Assertion("static int sum(int *data)" in text and "int const" not in text and "]; \n" not in text, f"written: {text!r} ({result.exit_code})")


def JT_writes_no_write_without_confirmation() -> None:
    """
        Accepting fixes, opening Fix all and the File preview, then cancelling, writes nothing (plan 17 INVARIANT).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        before: dict[str, str] = tree_snapshot(root / "src")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            seen: dict[str, Any] = {}
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "fixes", "session")
            view: Any = app.pane("fixes").session_view
            seen["session"] = await wait_for(pilot, lambda: view.session is not None and view.building is None)
            await pilot.press("A")
            await wait_idle(app, pilot)
            seen["accepted"] = [item.state.value for item in view.session.items()]
            base: Any = app.screen
            await pilot.press("ctrl+s")
            seen["save question"] = await wait_for(pilot, lambda: app.screen is not base)
            await pilot.press("escape")
            await pilot.pause()
            actions.fix_all(app)
            seen["fix all"] = await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            await pilot.press("escape")
            await pilot.pause()
            actions.preview_file(app, "src/main.c")
            seen["preview"] = await wait_for(pilot, lambda: type(app.screen).__name__ == "DiffPreviewModal")
            preview: Any = app.screen
            await pilot.click("#confirm")
            seen["preview question"] = await wait_for(pilot, lambda: app.screen is not preview and app.screen is not base)
            await pilot.click("#cancel")
            await wait_idle(app, pilot)
            seen["back"] = app.screen is base
            seen["writes"] = [job.title for job in app.jobs.jobs if job.group is LockGroup.WRITE]
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion(seen["session"], "the fix session was not built")
        Assertion(seen["accepted"] and all(state == "accepted" for state in seen["accepted"]), f"A did not accept every fix: {seen['accepted']}")
        Assertion(seen["save question"], "Ctrl+S did not ask before writing")
        Assertion(seen["fix all"], "Fix all did not open its confirmation")
        Assertion(seen["preview"], "the File preview did not open")
        Assertion(seen["preview question"], "Write in the File preview did not ask before writing")
        Assertion(seen["back"], "a dialog is still open after cancelling")
        Assertion.eq(seen["writes"], [], "no write job")
        Assertion.eq(tree_snapshot(root / "src"), before, "no file changed")
        Assertion.eq(list_journals(root / ".JCCS"), [], "no journal")


def JT_writes_hash_guard() -> None:
    """
        A file changed after the report is never overwritten; it is reported as changed on disk (plan 07 section 8,
        ui/10 E60).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        services: Any = make_services({}, root)
        backend: FixesBackend = FixesBackend(services, None)  # type: ignore[arg-type]
        body: Any = backend.apply_body(report_of(root), accept_all(), backup=True)
        (root / "src/main.c").write_text("changed by the user\n", encoding="utf-8")
        result: Any = body(job_context(services))
        Assertion.eq(result.result.modified, ("src/main.c",), "modified file reported")
        Assertion.eq(result.result.written, ("src/other.c",), "other file written")
        Assertion.eq((root / "src/main.c").read_text(), "changed by the user\n", "not overwritten")
        Assertion.eq(result.exit_code, ExitCode.ENVIRONMENT, "exit 4 as the command line")


def JT_writes_journal_failure() -> None:
    """
        A journal that cannot be written stops the write before any file (plan 07 section 9, ui/10 E62).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        (root / ".JCCS" / "fix-journal").write_text("not a directory\n", encoding="utf-8")
        result: Any = apply_with(root, accept_all())
        Assertion(result.result.error is not None and "fix journal" in result.result.error, f"error: {result.result.error}")
        Assertion.eq(result.exit_code, ExitCode.ENVIRONMENT, "exit 4")
        Assertion.eq((root / "src/main.c").read_text(), FIX_SOURCE, "nothing written")
        without: Any = apply_with(root, accept_all(), backup=False)
        Assertion.eq(without.result.written, ("src/main.c",), "--no-backup writes without a journal")


def JT_writes_rejected_reported() -> None:
    """
        Fixes refused by the verification are reported with their reason, the others are written (ui/10 E57).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        with refusing(lambda fix: fix.diagnostic.code == "C-G7"):
            result: Any = apply_with(root, accept_all())
        Assertion.eq([(path, code, reason) for path, _, code, reason in result.result.rejected], [("src/main.c", "C-G7", FAKE_REASON)], "rejected fix, once")
        Assertion.eq(result.result.written, ("src/main.c",), "other fixes written")
        Assertion("return a + b; \n" in (root / "src/main.c").read_text(), "rejected fix not applied")


def JT_writes_results_told() -> None:
    """
        The result of a write is told as ui/04 section 7.4 and ui/10 E57, E60 to E62 say.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            seen: dict[str, Any] = {}
            actions.report_apply(app, fake_job(ApplyResult(journal_id="20261209T091204Z-a1b2c3", written=("a.c", "b.c", "c.c"), fixes=6)))
            actions.report_apply(app, fake_job(ApplyResult(written=("a.c",), fixes=2, rejected=(("a.c", 3, "C-L4", "function count changed"),) * 2)))
            actions.report_apply(app, fake_job(ApplyResult(modified=("src/main.c",))))
            seen["toasts"] = notice_texts(app)
            actions.report_apply(app, fake_job(ApplyResult(written=("a.c",), fixes=1, failed=(("b.c", "Permission denied"),))))
            await pilot.pause()
            seen["failure"] = (getattr(app.screen, "_title", ""), getattr(app.screen, "_message", ""))
            await pilot.press("escape")
            await pilot.pause()
            actions.report_apply(app, fake_job(ApplyResult(error="Cannot write the fix journal '/x': No space left on device.", hint="h")))
            await pilot.pause()
            seen["journal"] = (getattr(app.screen, "_title", ""), getattr(app.screen, "_message", ""), getattr(app.screen, "_hint", ""))
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        toasts: list[str] = seen["toasts"]
        Assertion("6 fixes written to 3 files (journal 20261209T091204Z-a1b2c3)" in toasts, f"written: {toasts}")
        Assertion("2 fixes rejected by verification and not applied: see Fixes > Session (jccs/fix-rejected)." in toasts, f"E57: {toasts}")
        Assertion("1 file changed on disk and was not written: src/main.c" in toasts, f"E60: {toasts}")
        Assertion.eq(seen["failure"], ("Cannot rewrite a file", "Cannot rewrite b.c: Permission denied. 1 of 2 files were fixed and journaled; "
                                       "the others are unchanged. Roll back in Fixes > Journals if needed."), "E61")
        Assertion.eq(seen["journal"], ("Cannot write the fix journal", "Cannot write the fix journal '/x': No space left on device. No file was changed. "
                                       "Free some space, or untick Keep a journal to fix without one.", "Turn off Keep a journal to write without one"), "E62")


def JT_writes_confirmation_names_dirty_files() -> None:
    """
        Files with uncommitted git changes are named in the confirmation and in the session (ui/10 E64); the write
        is not refused. Needs git: skipped where it is missing (`require`).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        (root / "src/main.c").write_text(FIX_SOURCE + "\n", encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            body: str = app.screen._body
            await pilot.press("escape")
            await pilot.pause()
            await show_tab(app, pilot, "fixes", "session")
            view: Any = app.pane("fixes").session_view
            await wait_for(pilot, lambda: view.session is not None and view.building is None)
            await pilot.pause()
            return body, str(view.query_one("#fixes-dirty").render())
        body, line = run_pilot(app, scenario)
        Assertion("1 file has uncommitted changes: the journal can restore them." in body and "src/main.c" in body, f"E64: {body}")
        Assertion("1 file has uncommitted git changes: src/main.c (the journal keeps their originals)" in line, f"session line: {line}")


def JT_writes_fix_jobs_lock_groups() -> None:
    """
        Writes run in the write group; session builds and diffs share the lock with checks (ui/04 UIK-24).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await show_tab(app, pilot, "fixes", "session")
            view: Any = app.pane("fixes").session_view
            await wait_for(pilot, lambda: view.session is not None and view.building is None)
            await pilot.press("y")
            await wait_idle(app, pilot)
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.press("enter")
            await wait_for(pilot, lambda: any(job.title == "Apply fixes" and job.state is JobState.DONE for job in app.jobs.jobs))
            await wait_idle(app, pilot)
            return {job.title: job.group for job in app.jobs.jobs}
        groups: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(groups["Apply fixes"], LockGroup.WRITE, "apply")
        Assertion.eq(groups["Fix session"], LockGroup.ANALYSIS, "build")
        Assertion.eq(groups["Fix session: verify"], LockGroup.ANALYSIS, "recompute")
        Assertion.eq((root / "src/main.c").read_text().count("int add(int a, int b)"), 1, "written")
        Assertion((root / "src/main.c").read_text() != FIXED_SOURCE, "only the accepted fix")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the write invariants of plan 17 section 9 (ui/11 section 5).
JTT_JCCS_UI_Writes: JarTest = JarTest()
JTT_JCCS_UI_Writes.fetch()
require(JTT_JCCS_UI_Writes, "JT_writes_confirmation_names_dirty_files", program_command("git"))


if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Writes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Writes))
