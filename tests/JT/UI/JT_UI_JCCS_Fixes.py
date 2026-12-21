import shutil
import tempfile
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.constants import CHECK_FLAGS
from sources.enums import ExitCode, FixDecision, FixItemState
from sources.fixers.journal import JournalFile, create_journal, list_journals
from sources.fixers.session import LEFT_OUT_REASON, FixDecisions, FixSession, accept_all
from sources.ui.backend.fixes import FixContext, FixesBackend, JournalDetail
from sources.ui.jobs import JobKind, LockGroup
from sources.ui.keymap import all_keys, conflicts
from sources.ui.tabs.fixes import actions
from sources.ui.tabs.fixes.controls import CONTROLS
from sources.ui.tabs.fixes.diff_view import DiffScreen, file_starts, hunk_at
from sources.ui.tabs.fixes.keys import KEYS
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.UI.fakes_fixes import FAKE_REASON, FIX_SOURCE, FIXED_SOURCE, OTHER_SOURCE, UNSAFE_SOURCE, notice_texts, refusing, report_of
from tests.JT.UI.helpers import CLEAN_SOURCE, make_app, make_project, make_services, run_pilot, screen_text, show_tab, temporary_global, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def session_view(app: Any) -> Any:
    """
        The Session sub-tab of the Fixes tab.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        Any
            The SessionView.
    """
    return app.pane("fixes").session_view


async def open_session(app: Any, pilot: Any) -> Any:
    """
        Wait for the first report, show Fixes > Session and wait for the session.

        Parameters
        ----------
        app : Any
            The JccsApp.
        pilot : Any
            The pilot.

        Returns
        ----------
        Any
            The SessionView.
    """
    await wait_for(pilot, lambda: app.session.report is not None)
    await show_tab(app, pilot, "fixes", "session")
    view: Any = session_view(app)
    await wait_for(pilot, lambda: view.session is not None and view.building is None and not view.recomputing)
    await wait_idle(app, pilot)
    return view


async def settle(app: Any, pilot: Any) -> None:
    """
        Wait until no job runs and the session is not being verified.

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
    view: Any = session_view(app)
    await wait_for(pilot, lambda: not app.jobs.running() and not view.recomputing and view.building is None)
    await pilot.pause()


def states(view: Any) -> list[str]:
    """
        States of the items of the session, in order.

        Parameters
        ----------
        view : Any
            The SessionView.

        Returns
        ----------
        list[str]
            The states.
    """
    return [item.state.value for item in view.session.items()]


def fix_jobs(app: Any, title: str) -> list[Any]:
    """
        Jobs of a title.

        Parameters
        ----------
        app : Any
            The JccsApp.
        title : str
            Job title.

        Returns
        ----------
        list[Any]
            The jobs, oldest first.
    """
    return [job for job in app.jobs.jobs if job.title == title]


# ---------------------------------------------------------------------------
# Fix session model (sources/fixers/session.py)
# ---------------------------------------------------------------------------

def JT_fixes_session_build_pending() -> None:
    """
        A built session lists the pass-1 safe fixes of the file as pending, in offset order, each with its hunk
        (ui/04 section 7.1).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        session: FixSession = FixSession.build(report_of(root))
        items: list[Any] = session.items()
        Assertion.eq([item.code for item in items], ["C-L3", "C-L3", "C-G7"], "codes")
        Assertion(all(item.state is FixItemState.PENDING and item.pass_number == 1 for item in items), "pending pass 1")
        Assertion(all(item.hunk[0].startswith("@@") and any(line.startswith("+") for line in item.hunk) for item in items), "hunks")
        Assertion(not session.has_decisions and session.accepted_files() == [], "no decision, nothing changes")


def JT_fixes_session_unsafe_skipped() -> None:
    """
        With the unsafe fixes (Include unsafe fixes, plan 31 FIXQ-03), the unsafe items are listed, marked and skipped;
        `A` accepts the safe ones only and never gives `accept_everything`; `y` on an unsafe item accepts it and its
        fix is applied. Without them, only the safe items are listed.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": UNSAFE_SOURCE})
        report: Any = report_of(root)
        Assertion.eq([item.code for item in FixSession.build(report).items()], ["C-G7"], "safe session")
        session: FixSession = FixSession.build(report, unsafe=True)
        Assertion.eq([(item.code, item.state, item.unsafe) for item in session.items()],
                     [("C-A4", FixItemState.SKIPPED, True), ("C-A1", FixItemState.SKIPPED, True), ("C-G7", FixItemState.PENDING, False)], "unsafe items skipped")
        paths: list[str] = session.decide_all(FixDecision.ACCEPTED)
        session.update(session.compute(paths, session.decisions()), paths)
        Assertion.eq([item.state for item in session.items() if item.unsafe], [FixItemState.SKIPPED, FixItemState.SKIPPED], "A leaves the unsafe items")
        Assertion(not session.decisions().accept_everything and session.decisions().unsafe, "accept_everything never with unsafe fixes")
        static: Any = next(item for item in session.items() if item.code == "C-A4")
        paths = [session.decide(static.key, FixDecision.ACCEPTED)]
        session.update(session.compute(paths, session.decisions()), paths)
        Assertion("static int sum(int *data)" in session.files["src/main.c"].fixed.decode(), "accepted unsafe fix applied")
        Assertion.eq(actions.item_message(static) != "", True, "message")


def JT_fixes_session_accept_all_equals_fix() -> None:
    """
        Accepting every fix gives the content `jccs check --fix` writes (ui/04 section 7.1, plan 07 section 12.1).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        session: FixSession = FixSession.build(report_of(root))
        paths: list[str] = session.decide_all(FixDecision.ACCEPTED)
        session.update(session.compute(paths, session.decisions()), paths)
        Assertion.eq(session.files["src/main.c"].fixed.decode(), FIXED_SOURCE, "fixed content")
        Assertion(session.decisions().accept_everything, "accept everything")
        Assertion.eq(session.accepted_files(), ["src/main.c", "src/other.c"], "files changed")
        shutil.copytree(root, Path(directory) / "copy")
        code, _, _ = run_main(["check", "--no-log", "--no-history", "--fix"], Path(directory) / "copy")
        Assertion.eq(code, 0, "check --fix exit code")
        for path in ("src/main.c", "src/other.c"):
            Assertion.eq(session.files[path].fixed, (Path(directory) / "copy" / path).read_bytes(), f"parity of {path}")


def JT_fixes_session_decisions_revisable() -> None:
    """
        Decisions change at any time; a skipped fix is not written; after a write only skipped keys stay (ui/04
        sections 7.1 and 7.4).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        session: FixSession = FixSession.build(report_of(root))
        first, second, third = session.items()
        session.decide(first.key, FixDecision.ACCEPTED)
        session.decide(second.key, FixDecision.SKIPPED)
        session.update(session.compute(["src/main.c"], session.decisions()), ["src/main.c"])
        Assertion.eq([item.state for item in session.items()], [FixItemState.ACCEPTED, FixItemState.SKIPPED, FixItemState.PENDING], "states")
        diff: str = session.diff()
        Assertion("+int add(int a, int b)" in diff and "a + b" not in diff, f"diff of the accepted fix only: {diff}")
        session.decide(first.key, FixDecision.PENDING)
        session.update(session.compute(["src/main.c"], session.decisions()), ["src/main.c"])
        Assertion.eq(session.counts()[FixItemState.ACCEPTED], 0, "back to pending")
        session.decide_file("src/main.c", FixDecision.ACCEPTED)
        Assertion.eq(session.decisions().decision(second.key), FixDecision.SKIPPED, "a keeps skipped items skipped")
        Assertion.eq(session.decisions().decision(third.key), FixDecision.ACCEPTED, "a accepts pending items")
        session.keep_skipped()
        Assertion.eq(dict(session.decisions().explicit), {second.key: FixDecision.SKIPPED}, "only skipped keys kept")


def JT_fixes_session_rejected_items() -> None:
    """
        A fix the verification refuses alone is `rejected` with its reason and never asked (ui/04 UIK-20, E57).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        with refusing(lambda fix: fix.diagnostic.code == "C-G7"):
            session: FixSession = FixSession.build(report_of(root))
        rejected: list[Any] = [item for item in session.items() if item.state is FixItemState.REJECTED]
        Assertion.eq(len(rejected), 1, f"rejected: {session.items()}")
        Assertion.eq((rejected[0].code, rejected[0].reason, rejected[0].hunk), ("C-G7", FAKE_REASON, ()), "rejected item")
        Assertion.eq(session.counts()[FixItemState.PENDING], 2, "other fixes pending")


def JT_fixes_session_conflict_left_out() -> None:
    """
        An accepted fix left out by a conflict is `rejected` with the reason of ui/10 E59.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        session: FixSession = FixSession.build(report_of(root))
        session.decide_file("src/main.c", FixDecision.ACCEPTED)
        with refusing(lambda fix: fix.diagnostic.code == "C-G7", conflict=True):
            session.update(session.compute(["src/main.c"], session.decisions()), ["src/main.c"])
        item: Any = next(item for item in session.items() if item.code == "C-G7")
        Assertion.eq((item.state, item.reason), (FixItemState.REJECTED, LEFT_OUT_REASON), "left out")


def JT_fixes_decisions_precedence() -> None:
    """
        Explicit decisions win over the file decision (`a`, `z`), which wins over the global one (`A`, `Z`); the
        accepted set answers the questions of `check -i` (plan 17 UI-09).

        Returns
        ----------
        None
            Nothing.
    """
    key: tuple[str, str, str, str, str] = ("a.c", "rule", "check", "message", "text")
    other: tuple[str, str, str, str, str] = ("b.c", "rule", "check", "message", "text")
    decisions: FixDecisions = FixDecisions(MappingProxyType({key: FixDecision.SKIPPED}), MappingProxyType({"a.c": FixDecision.ACCEPTED}), FixDecision.PENDING)
    Assertion.eq(decisions.decision(key), FixDecision.SKIPPED, "explicit")
    Assertion.eq(decisions.decision(("a.c", "r", "c", "m", "t")), FixDecision.ACCEPTED, "file")
    Assertion.eq(decisions.decision(other), FixDecision.PENDING, "default")
    Assertion(accept_all().accept_everything and not decisions.accept_everything, "accept everything")
    backend: FixesBackend = FixesBackend(make_services({}, Path.cwd()), None)  # type: ignore[arg-type]
    chosen: Any = backend.accept_keys([key], "a.c")
    Assertion.eq((chosen.decision(key), chosen.decision(other), chosen.decision(("a.c", "x", "", "", ""))),
                 (FixDecision.ACCEPTED, FixDecision.SKIPPED, FixDecision.ACCEPTED), "accepted keys")


# ---------------------------------------------------------------------------
# Texts, argv, keys and controls
# ---------------------------------------------------------------------------

def JT_fixes_confirmation_texts() -> None:
    """
        Questions of ui/04 sections 4, 6.3 and 7.4; dirty files (E64) and the pruned journal (E63).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(actions.write_question(14, ["a"] * 5, True, safe=True), "Write 14 safe fixes to 5 files? A journal is kept (jccs check --rollback).", "fix all")
    Assertion.eq(actions.write_question(6, ["a", "b", "c"], True), "Write 6 fixes to 3 files? A journal is kept (jccs check --rollback).", "kept")
    Assertion.eq(actions.write_question(6, ["a", "b", "c"], False), "Write 6 fixes to 3 files without a journal? JCCS cannot roll them back.", "off")
    Assertion.eq(actions.write_question(3, ["src/parse.c"], True, name_file=True), "Write 3 fixes to src/parse.c? A journal is kept (jccs check --rollback).", "file")
    context: FixContext = FixContext((), ("src/main.c", "src/parse.c"), tuple(f"2026120{index}T000000Z-00000{index}" for index in range(5)))
    lines: list[str] = actions.context_lines(context, True)
    Assertion("2 files have uncommitted changes: the journal can restore them." in lines, f"E64: {lines}")
    Assertion("The oldest journal (20261200T000000Z-000000) is removed to keep 5." in lines, f"E63: {lines}")
    Assertion(not any("journal" in line for line in actions.context_lines(context, False)), "no journal line when off")
    Assertion.eq(actions.context_lines(context, True, ["src/other.c"])[-1], "The oldest journal (20261200T000000Z-000000) is removed to keep 5.", "dirty filtered")


def JT_fixes_argv() -> None:
    """
        Every fix job carries its equivalent command line (ui/04 section 9).

        Returns
        ----------
        None
            Nothing.
    """
    app: Any = SimpleNamespace(check_argv=lambda: ("check", "-r", "/p", "--no-history"))
    Assertion.eq(actions.fix_argv(app), ("check", "--fix", "-r", "/p", "--no-history"), "fix all")
    Assertion.eq(actions.fix_argv(app, partial=True), ("check", "--fix", "-i", "-r", "/p", "--no-history"), "partial")
    Assertion.eq(actions.fix_argv(app, backup=False), ("check", "--fix", "--no-backup", "-r", "/p", "--no-history"), "no backup")
    Assertion.eq(actions.fix_argv(app, diff=True), ("check", "--fix", "--diff", "-r", "/p", "--no-history"), "diff")
    Assertion.eq(actions.fix_argv(app, partial=True, unsafe=True), ("check", "--fix", "--unsafe-fixes", "-i", "-r", "/p", "--no-history"), "unsafe")


def JT_fixes_controls_and_keys() -> None:
    """
        The tab covers `--fix`, `--unsafe-fixes` (Include unsafe fixes, plan 31), `--diff`, `--no-backup`, `-i` and
        `--rollback`; its keys never reuse a global key (UIN-02).

        Returns
        ----------
        None
            Nothing.
    """
    names: set[str] = {flag.name for flag in CHECK_FLAGS}
    covered: set[str] = {control.flag or "" for control in CONTROLS if control.command == "check"}
    Assertion.eq(covered, {"fix", "diff", "no_backup", "interactive", "rollback", "unsafe_fixes"}, "rows")
    Assertion(covered <= names, "flags exist")
    Assertion(not conflicts(all_keys()), f"conflicts: {conflicts(all_keys())}")
    actions_of: dict[str, set[str]] = {}
    for binding in KEYS:
        actions_of.setdefault(binding.scope, set()).update(binding.keys)
    Assertion({"y", "n", "a", "A", "z", "Z", "u", "ctrl+s", "d", "D", "b", "o"} <= actions_of["fixes.session"], "session keys")
    Assertion({"u", "c", "y"} <= actions_of["fixes.journals"], "journal keys")


def JT_fixes_diff_helpers() -> None:
    """
        `{`, `}` and `y` of the diff view find files and hunks.

        Returns
        ----------
        None
            Nothing.
    """
    lines: list[str] = ["--- a/x.c", "+++ b/x.c", "@@ -1 +1 @@", "-a", "+b", "--- a/y.c", "+++ b/y.c", "@@ -2 +2 @@", " c", "-d"]
    Assertion.eq(file_starts(lines), [0, 5], "files")
    Assertion.eq(hunk_at(lines, 4), "@@ -1 +1 @@\n-a\n+b\n", "hunk")
    Assertion.eq(hunk_at(lines, 0), "@@ -1 +1 @@\n-a\n+b\n", "hunk after a header")


# ---------------------------------------------------------------------------
# Journals (backend)
# ---------------------------------------------------------------------------

def JT_fixes_journal_states() -> None:
    """
        Files of a journal are restorable, original, edited since or missing; a damaged manifest is reported
        (ui/04 section 7.7, E66).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"a.c": "fixed a\n", "b.c": "original b\n", "c.c": "edited c\n"})
        journal_id: str = create_journal(root / ".JCCS", [
            JournalFile("a.c", b"original a\n", b"fixed a\n", ("rule/a",)),
            JournalFile("b.c", b"original b\n", b"fixed b\n", ("rule/b",)),
            JournalFile("c.c", b"original c\n", b"fixed c\n", ("rule/c",)),
            JournalFile("d.c", b"original d\n", b"fixed d\n", ("rule/d",)),
        ])
        backend: FixesBackend = FixesBackend(make_services({}, root), None)  # type: ignore[arg-type]
        detail: JournalDetail = backend.journal_detail(root, journal_id, {"rule/a": "C-A1"})
        Assertion.eq([(file.path, file.state) for file in detail.files],
                     [("a.c", "restorable"), ("b.c", "original"), ("c.c", "edited since"), ("d.c", "missing")], "states")
        Assertion.eq(detail.files[0].rules, ("C-A1",), "rules by code")
        infos: list[Any] = backend.journals(root)
        Assertion.eq([(info.journal_id, info.files, info.damaged) for info in infos], [(journal_id, 4, None)], "list")
        (root / ".JCCS" / "fix-journal" / journal_id / "manifest.json").write_text("{", encoding="utf-8")
        Assertion("damaged" in (backend.journals(root)[0].damaged or ""), "damaged manifest")
        Assertion(backend.journal_detail(root, journal_id).error is not None, "damaged detail")


def JT_fixes_rollback_body() -> None:
    """
        The rollback job prints what `check --rollback` prints and exits 4 when a file is kept (ui/10 E65).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"a.c": "fixed a\n", "c.c": "edited c\n"})
        journal_id: str = create_journal(root / ".JCCS", [JournalFile("a.c", b"original a\n", b"fixed a\n", ("r",)),
                                                          JournalFile("c.c", b"original c\n", b"fixed c\n", ("r",))])
        services: Any = make_services({}, root)
        backend: FixesBackend = FixesBackend(services, None)  # type: ignore[arg-type]
        context: Any = SimpleNamespace(services=services, progress=lambda *args: None)
        result: Any = backend.rollback_body(root, journal_id)(context)
        Assertion.eq(result.exit_code, ExitCode.ENVIRONMENT, "exit 4 with a kept file")
        Assertion.eq((result.result.restored, [path for path, _ in result.result.kept]), (("a.c",), ["c.c"]), "restored and kept")
        Assertion.eq((root / "a.c").read_text(), "original a\n", "restored")
        Assertion("kept c.c (modified since the fix)" in services.stdout.getvalue(), f"output: {services.stdout.getvalue()}")
        missing: Any = backend.rollback_body(root, "20000101T000000Z-000000")(context)
        Assertion(missing.result.error is not None and missing.exit_code is not ExitCode.OK, "unknown journal")


# ---------------------------------------------------------------------------
# Fixes > Session (pilot)
# ---------------------------------------------------------------------------

def JT_fixes_empty_state() -> None:
    """
        A project without safe fix shows `No safe fix to apply.` (ui/04 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, bool]:
            view: Any = await open_session(app, pilot)
            return "\n".join(screen_text(app)), view.query_one("#fixes-apply").disabled
        text, disabled = run_pilot(app, scenario)
        Assertion("No safe fix to apply." in text, "empty state")
        Assertion(disabled, "Apply disabled")


def JT_fixes_session_keys() -> None:
    """
        `y`, `n`, `u`, `a`, `Z`, `{`, `}`, `Left` and `Right` of ui/04 section 7.6.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            view: Any = await open_session(app, pilot)
            seen: dict[str, Any] = {"start": states(view), "text": "\n".join(screen_text(app))}
            await pilot.press("y")
            await settle(app, pilot)
            await pilot.press("n")
            await settle(app, pilot)
            seen["y n"] = states(view)
            await pilot.press("k", "k", "u")
            await settle(app, pilot)
            seen["u"] = states(view)
            await pilot.press("a")
            await settle(app, pilot)
            seen["a"] = states(view)
            await pilot.press("Z")
            await settle(app, pilot)
            seen["Z"] = states(view)
            await pilot.press("right_curly_bracket")
            seen["}"] = view.current_row()
            await pilot.press("left")
            seen["folded"] = set(view.folded)
            await pilot.press("right")
            seen["unfolded"] = set(view.folded)
            await pilot.press("left_curly_bracket")
            seen["{"] = view.current_row()
            seen["unsaved"] = app.pane("fixes").unsaved_changes()
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["start"], ["pending"] * 4, "start")
        Assertion("4 safe fixes in 2 files" in seen["text"] and "[ ]" in seen["text"], "toolbar and marks")
        Assertion.eq(seen["y n"], ["accepted", "skipped", "pending", "pending"], "y then n")
        Assertion.eq(seen["u"], ["pending", "skipped", "pending", "pending"], "u")
        Assertion.eq(seen["a"], ["accepted", "skipped", "accepted", "pending"], "a")
        Assertion.eq(seen["Z"], ["accepted", "skipped", "accepted", "skipped"], "Z")
        Assertion.eq(seen["}"], ("file", "src/other.c"), "next file")
        Assertion.eq((seen["folded"], seen["unfolded"]), ({"src/other.c"}, set()), "fold and unfold")
        Assertion.eq(seen["{"], ("file", "src/main.c"), "previous file")
        Assertion.eq(seen["unsaved"], 2, "accepted fixes are unsaved changes (E67)")


def JT_fixes_mark_click_cycles() -> None:
    """
        A click on a mark cycles pending, accepted, skipped; a click on a file folds it (ui/04 section 7.6).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[Any]:
            view: Any = await open_session(app, pilot)
            seen: list[Any] = []
            for column in (5, 6, 5):
                await pilot.click("#fixes-list", offset=(column, 2))
                await settle(app, pilot)
                seen.append(states(view)[0])
            await pilot.click("#fixes-list", offset=(5, 1))
            await pilot.pause()
            seen.append(set(view.folded))
            return seen
        seen: list[Any] = run_pilot(app, scenario)
        Assertion(seen == ["accepted", "skipped", "pending", {"src/main.c"}], f"cycle: {seen}")


def JT_fixes_apply_partial() -> None:
    """
        `Ctrl+S` asks `Write 1 fix to 1 file? ...`, writes the accepted fix only through `check --fix -i`, keeps a
        journal and runs a check (ui/04 section 7.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            view: Any = await open_session(app, pilot)
            await pilot.press("y")
            await settle(app, pilot)
            await pilot.press("ctrl+s")
            await pilot.pause()
            seen: dict[str, Any] = {"question": getattr(app.screen, "_title", "")}
            await pilot.press("enter")
            await wait_for(pilot, lambda: fix_jobs(app, "Apply fixes") and fix_jobs(app, "Apply fixes")[0].finished)
            await wait_for(pilot, lambda: len(fix_jobs(app, "Check (write)")) == 1 and fix_jobs(app, "Check (write)")[0].finished)
            await settle(app, pilot)
            job: Any = fix_jobs(app, "Apply fixes")[0]
            seen.update(argv=job.argv, group=job.group, toasts=notice_texts(app), states=states(view))
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["question"], "Write 1 fix to 1 file? A journal is kept (jccs check --rollback).", "question")
        Assertion(seen["argv"][:3] == ("check", "--fix", "-i") and "--no-backup" not in seen["argv"], f"argv: {seen['argv']}")
        Assertion.eq(seen["group"], LockGroup.WRITE, "write group")
        Assertion("int add(int a, int b)" in (root / "src/main.c").read_text() and "a+b" in (root / "src/main.c").read_text(), "only the accepted fix")
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "journal")
        Assertion(any(text.startswith("1 fix written to 1 file (journal ") for text in seen["toasts"]), f"toasts: {seen['toasts']}")
        Assertion.eq(seen["states"], ["pending", "pending"], "session rebuilt after the write")


def JT_fixes_apply_all_parity() -> None:
    """
        `A` then Apply runs `check --fix` (no `-i`) and writes what the command line writes (ui/04 section 7.1).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        shutil.copytree(root, Path(directory) / "copy")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, ...]:
            await open_session(app, pilot)
            await pilot.press("A")
            await settle(app, pilot)
            await pilot.click("#fixes-apply")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Apply fixes")) and fix_jobs(app, "Apply fixes")[0].finished)
            await settle(app, pilot)
            return fix_jobs(app, "Apply fixes")[0].argv
        argv: tuple[str, ...] = run_pilot(app, scenario)
        Assertion(argv[:2] == ("check", "--fix") and "-i" not in argv, f"argv: {argv}")
        Assertion.eq((root / "src/main.c").read_text(), FIXED_SOURCE, "Apply did not write the fixes")
        code, _, _ = run_main(["check", "--no-log", "--no-history", "--fix"], Path(directory) / "copy")
        Assertion.eq(code, 0, "check --fix exit code")
        for path in ("src/main.c", "src/other.c"):
            Assertion.eq((root / path).read_bytes(), (Path(directory) / "copy" / path).read_bytes(), f"parity of {path}")


def JT_fixes_journal_off() -> None:
    """
        Turning `Keep a journal` off asks first; the question then says so, `Enter` cancels, and the write runs with
        `--no-backup` and no journal (ui/04 UIK-22).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            view: Any = await open_session(app, pilot)
            seen: dict[str, Any] = {}
            await pilot.click("#fixes-journal")
            await pilot.pause()
            seen["ask"] = getattr(app.screen, "_title", "")
            await pilot.press("enter")
            await pilot.pause()
            seen["after cancel"] = (app.pane("fixes").keep_journal, view.query_one("#fixes-journal").value)
            await pilot.click("#fixes-journal")
            await pilot.pause()
            await pilot.click("#confirm")
            await pilot.pause()
            seen["off"] = app.pane("fixes").keep_journal
            await pilot.press("A")
            await settle(app, pilot)
            await pilot.press("ctrl+s")
            await pilot.pause()
            seen["question"] = getattr(app.screen, "_title", "")
            await pilot.press("enter")
            await pilot.pause()
            seen["cancelled"] = not fix_jobs(app, "Apply fixes")
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Apply fixes")) and fix_jobs(app, "Apply fixes")[0].finished)
            await settle(app, pilot)
            seen["argv"] = fix_jobs(app, "Apply fixes")[0].argv
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["ask"], "Write fixes without a journal for this session?", "turn-off question")
        Assertion.eq(seen["after cancel"], (True, True), "Enter keeps the journal")
        Assertion(seen["off"] is False, "journal off")
        Assertion.eq(seen["question"], "Write 3 fixes to 1 file without a journal? JCCS cannot roll them back.", "question")
        Assertion(seen["cancelled"], "Enter cancels a write without journal")
        Assertion("--no-backup" in seen["argv"], f"argv: {seen['argv']}")
        Assertion.eq((root / "src/main.c").read_text(), FIXED_SOURCE, "written")
        Assertion.eq(list_journals(root / ".JCCS"), [], "no journal")


def JT_fixes_include_unsafe() -> None:
    """
        `Include unsafe fixes` (plan 31, FIXQ-03) rebuilds the session with the unsafe fixes marked `unsafe` and skipped,
        names them in the totals and the build argv (`--unsafe-fixes`), and turning it off lists the safe fixes only.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": UNSAFE_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            view: Any = await open_session(app, pilot)
            seen: dict[str, Any] = {"before": [item.code for item in view.session.items()]}
            await pilot.click("#fixes-unsafe")
            await settle(app, pilot)
            seen["on"] = (app.pane("fixes").include_unsafe, [(item.code, item.state, item.unsafe) for item in view.session.items()])
            seen["text"] = "\n".join(screen_text(app))
            seen["argv"] = fix_jobs(app, "Fix session")[-1].argv
            await pilot.click("#fixes-unsafe")
            await settle(app, pilot)
            seen["off"] = (app.pane("fixes").include_unsafe, [item.code for item in view.session.items()])
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["before"], ["C-G7"], "safe fixes at start")
        Assertion.eq(seen["on"], (True, [("C-A4", FixItemState.SKIPPED, True), ("C-A1", FixItemState.SKIPPED, True), ("C-G7", FixItemState.PENDING, False)]), "unsafe listed")
        Assertion("unsafe" in seen["text"] and "3 fixes in 1 file" in seen["text"], f"marks and totals: {seen['text']}")
        Assertion("--unsafe-fixes" in seen["argv"], f"argv: {seen['argv']}")
        Assertion.eq(seen["off"], (False, ["C-G7"]), "safe fixes again")


def JT_fixes_stale_session() -> None:
    """
        A new report with decisions shows the stale banner; `b` rebuilds and keeps the decisions (ui/04 section
        7.5); without decisions the session is rebuilt at once.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            view: Any = await open_session(app, pilot)
            seen: dict[str, Any] = {}
            first: Any = view.session
            (root / "src/new.c").write_text(OTHER_SOURCE.replace("sub", "mul"), encoding="utf-8")
            app.run_check()
            await wait_for(pilot, lambda: view.session is not first and view.building is None)
            await settle(app, pilot)
            seen["silent"] = len(view.session.items())
            await pilot.press("y")
            await settle(app, pilot)
            (root / "src/other.c").write_text(OTHER_SOURCE.replace("sub", "div"), encoding="utf-8")
            app.run_check()
            await wait_for(pilot, lambda: view.stale)
            await settle(app, pilot)
            seen["banner"] = str(view.query_one("#fixes-banner").render())
            await pilot.press("b")
            await settle(app, pilot)
            seen["after b"] = (view.stale, states(view)[0])
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["silent"], 5, "rebuilt without decisions")
        Assertion("The project changed since this session was built (1 file). b rebuilds it and keeps your decisions." in seen["banner"], f"banner: {seen['banner']}")
        Assertion.eq(seen["after b"], (False, "accepted"), "decision kept")


def JT_fixes_diff_views() -> None:
    """
        `d` shows the accepted fixes; `D` runs `check --fix --diff` and shows its output with the command line
        (ui/04 section 7.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await open_session(app, pilot)
            seen: dict[str, Any] = {}
            await pilot.press("y")
            await settle(app, pilot)
            await pilot.press("d")
            await pilot.pause()
            seen["d"] = (type(app.screen).__name__, app.screen.text if isinstance(app.screen, DiffScreen) else "")
            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("D")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffScreen))
            seen["D"] = app.screen.text
            seen["argv"] = fix_jobs(app, "Fix diff")[0].argv
            await pilot.press("q")
            await pilot.pause()
            seen["closed"] = type(app.screen).__name__
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["d"][0], "DiffScreen", "d opens the diff")
        Assertion("+int add(int a, int b)" in seen["d"][1] and "a + b" not in seen["d"][1], f"accepted diff: {seen['d'][1]}")
        Assertion(seen["argv"][:3] == ("check", "--fix", "--diff"), f"argv: {seen['argv']}")
        Assertion("--- a/src/main.c" in seen["D"] and "+    return a + b;" in seen["D"], f"full diff: {seen['D']}")
        Assertion.eq(seen["closed"], "Screen", "q closes the diff view")
        Assertion.eq((root / "src/main.c").read_text(), FIX_SOURCE, "diffs write nothing")


def JT_fixes_diff_search_and_save() -> None:
    """
        The diff view searches with `/` and `n`, and `Ctrl+S` saves the diff to `jccs-fixes.diff` in an `export` job
        (ui/04 section 7.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await open_session(app, pilot)
            await pilot.press("A")
            await settle(app, pilot)
            await pilot.press("d")
            await pilot.pause()
            screen: Any = app.screen
            seen: dict[str, Any] = {}
            await pilot.press("slash")
            await pilot.pause()
            await pilot.press(*"a - b", "enter")
            await pilot.pause()
            seen["match"] = screen.lines[screen.line]
            await pilot.press("left_curly_bracket", "left_curly_bracket")
            seen["first file"] = screen.line
            await pilot.press("right_curly_bracket")
            seen["second file"] = screen.lines[screen.line]
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.press("enter")
            await wait_idle(app, pilot)
            seen["job"] = [(job.kind, job.argv) for job in app.jobs.jobs if job.title == "Save diff"]
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion("a - b" in seen["match"], f"match: {seen['match']}")
        Assertion.eq(seen["first file"], 0, f"{{ goes to the start of the file, then to the previous one: {seen}")
        Assertion.eq(seen["second file"], "--- a/src/other.c", "} goes to the next file")
        Assertion.eq(seen["job"], [(JobKind.EXPORT, ())], "export job without command line (accepted fixes)")
        saved: str = (root / "jccs-fixes.diff").read_text()
        Assertion(saved.startswith("--- a/src/main.c") and "+++ b/src/other.c" in saved, f"saved: {saved}")


# ---------------------------------------------------------------------------
# Fix all safe and the File preview (actions.py)
# ---------------------------------------------------------------------------

def JT_fixes_fix_all() -> None:
    """
        Overview `f`: the confirmation names fixes and files; `Cancel` writes nothing, `Write` runs `check --fix`,
        `Review first` opens Fixes > Session (ui/04 section 4, UIK-18).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            seen: dict[str, Any] = {}
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            seen["question"] = app.screen._title
            await pilot.click("#cancel")
            await pilot.pause()
            seen["unchanged"] = (root / "src/main.c").read_text() == FIX_SOURCE
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            await pilot.click("#review")
            await wait_for(pilot, lambda: not app.mounts_pending() and app.active_tab == "fixes")
            seen["review"] = (app.active_tab, app.pane("fixes").sub_tab)
            await wait_idle(app, pilot)
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            await pilot.press("enter")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Fix all safe")) and fix_jobs(app, "Fix all safe")[0].finished)
            await wait_idle(app, pilot)
            job: Any = fix_jobs(app, "Fix all safe")[0]
            seen.update(argv=job.argv, kind=job.kind, toasts=notice_texts(app))
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["question"], "Write 4 safe fixes to 2 files? A journal is kept (jccs check --rollback).", "question")
        Assertion(seen["unchanged"], "Cancel writes nothing")
        Assertion.eq(seen["review"], ("fixes", "session"), "Review first")
        Assertion(seen["argv"][:2] == ("check", "--fix") and "-i" not in seen["argv"], f"argv: {seen['argv']}")
        Assertion.eq(seen["kind"], JobKind.FIX, "kind")
        Assertion.eq((root / "src/main.c").read_text(), FIXED_SOURCE, "written")
        Assertion(any(text.startswith("4 fixes written to 2 files (journal ") for text in seen["toasts"]), f"toasts: {seen['toasts']}")


def JT_fixes_fix_all_nothing() -> None:
    """
        ui/10 E56: `f` without safe fix gives an information toast (every diagnostic with a fix is left out: the C-G7
        finding and the C-L2 `level` review item of the label, whose check declares `reindent_line`).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            report: Any = app.session.analysed
            app.session.analysed = SimpleNamespace(result=SimpleNamespace(diagnostics=[item for item in report.result.diagnostics if not item.fix_kind]))
            actions.fix_all(app)
            await pilot.pause()
            return notice_texts(app)
        toasts: list[str] = run_pilot(app, scenario)
        Assertion(any(text.startswith("No safe fix: none of the ") and text.endswith(" has an automatic fix.") for text in toasts), f"toasts: {toasts}")


def JT_fixes_preview_file() -> None:
    """
        File `f`: one hunk per fix, `n` skips one, `Write` asks `Write 2 fixes to src/main.c? ...` and writes the
        accepted set only (ui/04 section 6.3, plan 17 UI-09).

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
            actions.preview_file(app, "src/main.c")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "DiffPreviewModal")
            seen["hunks"] = len(app.screen.hunks)
            await pilot.press("n")
            await pilot.click("#confirm")
            await pilot.pause()
            seen["question"] = getattr(app.screen, "_title", "")
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Fix src/main.c")) and fix_jobs(app, "Fix src/main.c")[0].finished)
            await wait_idle(app, pilot)
            seen["argv"] = fix_jobs(app, "Fix src/main.c")[0].argv
            seen["build"] = fix_jobs(app, "Fix preview of src/main.c")[0].group
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(seen["hunks"], 3, "one hunk per fix")
        Assertion.eq(seen["question"], "Write 2 fixes to src/main.c? A journal is kept (jccs check --rollback).", "question")
        Assertion(seen["argv"][:3] == ("check", "--fix", "-i"), f"argv: {seen['argv']}")
        Assertion.eq(seen["build"], LockGroup.ANALYSIS, "preview build shares the lock")
        text: str = (root / "src/main.c").read_text()
        Assertion("int add(int a , int b)" in text and "a + b;" in text and "b;\n" in text, f"first fix skipped: {text}")
        Assertion.eq(len(list_journals(root / ".JCCS")), 1, "journal kept")


def JT_fixes_preview_stale_report() -> None:
    """
        ui/10 E58: a file changed since the report is checked again first, then the preview opens on the new report.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], int, int]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            before: int = app.session.run_number
            (root / "src/main.c").write_text(FIX_SOURCE.replace("a+b; ", "a+b;"), encoding="utf-8")
            actions.preview_file(app, "src/main.c")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "DiffPreviewModal")
            return notice_texts(app), app.session.run_number - before, len(app.screen.hunks)
        toasts, runs, hunks = run_pilot(app, scenario)
        Assertion("Checking again before fixing: 1 file changed." in toasts, f"toasts: {toasts}")
        Assertion.eq((runs, hunks), (1, 2), "a check ran, the preview uses its result")


def JT_fixes_preview_fix_this() -> None:
    """
        `Fix this` previews the fix of one diagnostic only (ui/04 section 6.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            actions.preview_fix(app, "src/main.c", 10, "C-G7")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "DiffPreviewModal")
            return [hunk.title for hunk in app.screen.hunks]
        titles: list[str] = run_pilot(app, scenario)
        Assertion(len(titles) == 1 and "C-G7" in titles[0], f"titles: {titles}")


# ---------------------------------------------------------------------------
# Fixes > Journals (pilot)
# ---------------------------------------------------------------------------

def JT_fixes_journals_rollback() -> None:
    """
        Journals list the UI write; `u` asks (Enter cancels), then rolls back with `check --rollback <id>`; a file
        edited since is kept and named (ui/04 section 7.7, ui/10 E65).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE, "src/other.c": OTHER_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            seen: dict[str, Any] = {}
            await show_tab(app, pilot, "fixes", "journals")
            await wait_idle(app, pilot)
            seen["empty"] = "No fix journal." in "\n".join(screen_text(app))
            actions.fix_all(app)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "FixAllModal")
            await pilot.press("enter")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Fix all safe")) and fix_jobs(app, "Fix all safe")[0].finished)
            await wait_idle(app, pilot)
            journals: Any = app.pane("fixes").journals
            await wait_for(pilot, lambda: journals.detail is not None)
            seen["rows"] = [(info.files, info.damaged) for info in journals.journals]
            (root / "src/other.c").write_text("edited\n", encoding="utf-8")
            journals._load_detail(journals.selected_id())
            await wait_for(pilot, lambda: journals.detail is not None)
            seen["states"] = [(file.path, file.state) for file in journals.detail.files]
            journals.query_one("#journals-table").focus()
            await pilot.press("u")
            await pilot.pause()
            seen["question"] = getattr(app.screen, "_title", "")
            await pilot.press("enter")
            await pilot.pause()
            seen["cancelled"] = not fix_jobs(app, "Roll back fixes")
            await pilot.press("u")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: bool(fix_jobs(app, "Roll back fixes")) and fix_jobs(app, "Roll back fixes")[0].finished)
            await wait_idle(app, pilot)
            job: Any = fix_jobs(app, "Roll back fixes")[0]
            seen.update(argv=job.argv, group=job.group, toasts=notice_texts(app), journal=journals.journals[0].journal_id)
            return seen
        seen: dict[str, Any] = run_pilot(app, scenario)
        Assertion(seen["empty"], "empty state")
        Assertion.eq(seen["rows"], [(2, None)], "journal row")
        Assertion.eq(seen["states"], [("src/main.c", "restorable"), ("src/other.c", "edited since")], "file states")
        Assertion.eq(seen["question"], f"Roll back 1 file from {seen['journal']}? 1 file edited since the fix is kept: src/other.c.", "question")
        Assertion(seen["cancelled"], "Enter cancels a rollback")
        Assertion.eq(seen["argv"][:3], ("check", "--rollback", seen["journal"]), "argv")
        Assertion.eq(seen["group"], LockGroup.WRITE, "write group")
        Assertion.eq((root / "src/main.c").read_text(), FIX_SOURCE, "restored")
        Assertion.eq((root / "src/other.c").read_text(), "edited\n", "edited file kept")
        Assertion("Rolled back 1 file; 1 kept (edited since the fix)" in seen["toasts"], f"toasts: {seen['toasts']}")


def JT_fixes_journal_copy_keys() -> None:
    """
        `c` copies `jccs check --rollback <id>`, `y` copies the id (ui/04 section 7.7).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": FIX_SOURCE})
        journal_id: str = create_journal(root / ".JCCS", [JournalFile("src/main.c", b"x", FIX_SOURCE.encode(), ("r",))])
        app: Any = make_app(env, root)
        copied: list[str] = []
        app.copy_to_clipboard = copied.append

        async def scenario(app: Any, pilot: Any) -> list[str]:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "fixes", "journals")
            journals: Any = app.pane("fixes").journals
            await wait_for(pilot, lambda: journals.detail is not None)
            journals.query_one("#journals-table").focus()
            await pilot.press("c", "y")
            await pilot.pause()
            return copied
        Assertion.eq(run_pilot(app, scenario), [f"jccs check --rollback {journal_id}", journal_id], "copies")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Fixes tab (ui/04 section 7, ui/11 section 5).
JTT_JCCS_UI_Fixes: JarTest = JarTest()
JTT_JCCS_UI_Fixes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Fixes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Fixes))
