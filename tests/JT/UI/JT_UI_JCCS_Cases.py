import io
import json
import os
import re
import stat
import tempfile
import threading
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.services import Services
from sources.ui.jobs import JobKind, JobResult, JobSpec, JobState
from sources.ui.options import UiOptions
from tests.JT.UI.fakes_check import run_cli
from tests.JT.UI.helpers import (
    CLEAN_SOURCE,
    DIRTY_SOURCE,
    StepExecutor,
    make_app,
    make_project,
    run_pilot,
    screen_text,
    show_tab,
    temporary_global,
    wait_for,
    wait_idle,
)
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Catalogue (ui/11 section 9, UIQ-10)
# ---------------------------------------------------------------------------

# The case catalogue.
CATALOGUE: Path = Path(__file__).resolve().parents[3] / "devs" / "plans" / "ui" / "10-common-cases.md"

# Test files that name the case IDs they cover (the UI area, and the command-line behaviour of `jccs ui`).
CASE_FILES: tuple[Path, ...] = (
    *sorted(path for path in Path(__file__).parent.glob("JT_UI_JCCS_*.py") if path.name != Path(__file__).name),
    Path(__file__).resolve().parents[1] / "APPLICATION" / "JT_APPLICATION_JCCS_Ui.py",
)

# A case row of the catalogue: `| E<n> |` at the start of a table line.
CASE_ROW: re.Pattern[str] = re.compile(r"^\|\s*(E\d+)\s*\|", re.MULTILINE)

# Colour escape sequences (stderr of a terminal is coloured).
ANSI: re.Pattern[str] = re.compile(r"\x1b\[[0-9;]*m")

# Cases covered by a test that does not name the ID: `<group>:<test function>` (the function must exist).
CASE_TESTS: dict[str, str] = {
    "E55": "JobsModel:JT_jobs_check_waits_for_write",
    "E83": "Insights:JT_insights_store_states",
    "E90": "System:JT_system_doctor_groups_offline_and_refusals",
    "E95": "System:JT_system_update_install_child_and_restart",
    "E96": "System:JT_system_selftest_run_progress_and_export",
    "E98": "System:JT_system_selftest_usage_error",
    "E105": "JobsModel:JT_jobs_writes_one_at_a_time",
    "E106": "JobsModel:JT_jobs_install_exclusive",
    "E108": "JobsModel:JT_jobs_free_limit",
    "E125": "Rules:JT_rules_quit_guard_and_revert",
    "E47": "Check:JT_run_panel_invalid_blocks_run",
}

# Cases that cannot be detected or reproduced in a test; checked by hand before a release (ui/11 section 9).
MANUAL_CASES: dict[str, str] = {
    "E113": "tmux without mouse support: needs a real tmux session; the help line is read by hand",
    "E114": "ssh session: OSC 52 copy cannot be confirmed by a terminal emulator under test (ui/10 LIMIT)",
    "E117": "slow or high-latency terminal: not detected by design (ui/10 LIMIT)",
    "E119": "terminal capturing Ctrl+Tab or F keys: not detected by design; the keymap gate checks the other keys",
    "E121": "Ctrl+C with a text selection: needs a mouse selection of the real terminal",
    "E129": "Ctrl+C while suspended in $EDITOR or by Ctrl+Z: needs a job-control shell",
    "E134": "process killed by SIGKILL or a power loss: nothing runs; atomic writes are tested by Writes",
}

# Cases not testable yet: not implemented, or no test yet (each is in the final report of the testing work). The
# addon cases E135, E136, E138 and E140 are covered by the Addons group, E137 here.
DEFERRED_CASES: dict[str, str] = {
    "E104": "not implemented: no advisory lock <global>/ui/locks/<project id>.lock nor second-instance banner",
    "E130": "not implemented: run_ui installs no SIGTERM/SIGINT handler (UIE-07); needs the pty harness of CasesPilot",
    "E131": "not implemented: no SIGHUP handler nor `terminal hung up` log line (UIE-07)",
    "E118": "not implemented: no AppBlur/AppFocus handling (unread count during a blur)",
    "E127": "quit waits for the update (Finishing the update...), but the status text of ui/10 is not the one shown; no test yet",
    "E28": "no test yet: needs a 5 000-file project (one information toast, UIE-18)",
    "E29": "no test yet: large report (10 000 rows); structure covered by Findings, timing by benchmarks/ui",
    "E30": "no test yet: non UTF-8 file in the File screen",
    "E31": "no test yet: binary or oversized file in the File screen",
    "E32": "no test yet: very long lines cut at 2 000 columns (UIE-14)",
    "E33": "no test yet: symbolic links in the project",
    "E36": "no test yet: permission denied on a source file",
    "E37": "no test yet: read-only project (.JCCS/ cannot be written)",
    "E39": "no test yet: .JCCS/ deleted while the UI runs",
    "E40": "no test yet: git operation during a check (banner)",
    "E41": "no test yet: project root removed while open",
    "E43": "no test yet: check_project raises",
    "E44": "no test yet: partial parse of a file",
    "E45": "no test yet: no active rule",
    "E46": "no test yet: unknown rule selector in the configuration",
    "E48": "no test yet: [limits] rejects the project (the limits word is checked by Accessibility)",
    "E49": "no test yet: filters hide every finding",
    "E52": "no test yet: since-last reference unreadable or newer",
    "E53": "no test yet: check longer than 10 s",
    "E69": "no test yet: build directory with generated sources in live mode",
    "E75": "no test yet: live hook running for a long time",
    "E84": "no test yet: store of an older schema",
    "E88": "no test yet: recording asked but failing",
    "E89": "no test yet: project moved or renamed",
    "E97": "no test yet: self-test watchdog (no output for 120 s)",
    "E99": "no test yet: child interpreter missing",
    "E100": "no test yet: child ending on a signal",
    "E128": "no test yet: quit while a self-test child runs (SIGINT, 5 s, SIGKILL)",
}


def catalogue_ids() -> list[str]:
    """
        IDs of the case tables of `10-common-cases.md`, in order.

        Returns
        ----------
        list[str]
            The IDs.
    """
    return list(dict.fromkeys(CASE_ROW.findall(CATALOGUE.read_text(encoding="utf-8"))))


def named_ids() -> set[str]:
    """
        IDs named in the case test files and in the docstrings of this file's tests.

        Returns
        ----------
        set[str]
            The IDs.
    """
    names: set[str] = set()
    for path in CASE_FILES:
        if path.is_file():
            names |= set(re.findall(r"\bE\d+\b", path.read_text(encoding="utf-8")))
    for name, value in globals().items():
        if name.startswith("JT_") and callable(value) and value.__doc__:
            names |= set(re.findall(r"\bE\d+\b", value.__doc__))
    return names


def JT_case_catalogue_is_covered() -> None:
    """
        Every case ID of `10-common-cases.md` is named by a UI test, mapped in CASE_TESTS to a test that exists, or
        listed in MANUAL_CASES or DEFERRED_CASES with a reason; no list names an unknown ID (UIQ-10).

        Returns
        ----------
        None
            Nothing.
    """
    ids: list[str] = catalogue_ids()
    Assertion(len(ids) >= 138, f"catalogue not read: {len(ids)} IDs")
    named: set[str] = named_ids()
    missing: list[str] = [case for case in ids if case not in named and case not in CASE_TESTS and case not in MANUAL_CASES and case not in DEFERRED_CASES]
    Assertion(not missing, f"cases without a test, a manual or a deferred entry: {', '.join(missing)}")
    for mapping in (CASE_TESTS, MANUAL_CASES, DEFERRED_CASES):
        unknown: list[str] = [case for case in mapping if case not in ids]
        Assertion(not unknown, f"unknown case IDs: {unknown}")
    for case, reason in {**MANUAL_CASES, **DEFERRED_CASES}.items():
        Assertion(len(reason) > 10, f"{case}: no reason")
    for case, target in CASE_TESTS.items():
        group, function = target.split(":")
        path: Path = Path(__file__).parent / f"JT_UI_JCCS_{group}.py"
        Assertion(path.is_file() and f"def {function}(" in path.read_text(encoding="utf-8"), f"{case}: {target} does not exist")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def toasts(app: Any) -> list[str]:
    """
        Texts of the toasts of the session.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[str]
            The texts, oldest first.
    """
    return [notice.text for notice in app.notifications.notices]


def global_file(env: dict[str, str], *parts: str) -> Path:
    """
        A file of the temporary global directory (its folders created).

        Parameters
        ----------
        env : dict[str, str]
            Environment from `temporary_global`.
        *parts : str
            Path parts under the global directory.

        Returns
        ----------
        Path
            The file.
    """
    path: Path = Path(env["JCCS_GLOBAL_DIR"]).joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def start_facts(env: dict[str, str], root: Path | None, options: UiOptions | None = None) -> dict[str, Any]:
    """
        Start an app, wait for its first check (when a project opens) and return what the start-up showed.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        root : Path | None
            Project given on the command line.
        options : UiOptions | None
            Options (default: the root only).

        Returns
        ----------
        dict[str, Any]
            `root`, `tab`, `toasts`, `problem` (global directory), `config_error`, `report`, `projects` (screen of
            the Projects tab).
    """
    app: Any = make_app(env, root, options=options)

    async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
        await wait_idle(app, pilot)
        await wait_for(pilot, lambda: not app.session.running, 20)
        await wait_idle(app, pilot)
        facts: dict[str, Any] = {"root": app.session.root, "tab": app.active_tab, "toasts": toasts(app),
                                 "problem": app.global_info.problem, "config_error": app.session.config_error,
                                 "report": app.session.report is not None, "state": app.state}
        await show_tab(app, pilot, "projects")
        await wait_idle(app, pilot)
        await pilot.pause()
        facts["projects"] = "\n".join(screen_text(app))
        return facts
    return run_pilot(app, scenario)


# ---------------------------------------------------------------------------
# Start-up (ui/10 section 3)
# ---------------------------------------------------------------------------

def JT_case_startup_pin_warning_and_last_project() -> None:
    """
        A Textual version other than the pin gives a warning toast at first paint (E4); without a project, the last
        project of `state.json` is opened (E8), and a last project that no longer exists gives the information toast
        and the Projects tab.

        Returns
        ----------
        None
            Nothing.
    """
    warning: str = "Textual 0.1.0 is installed: jccs ui is tested with 8.2.8. Display problems can come from it; run uv sync."
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        facts: dict[str, Any] = start_facts(env, root, UiOptions(root=root, pin_warning=warning))
        Assertion(warning in facts["toasts"], f"E4 toast: {facts['toasts']}")
        global_file(env, "ui", "state.json").write_text(json.dumps({"schema_version": 1, "last_project": str(root)}), encoding="utf-8")
        facts = start_facts(env, None)
        Assertion.eq(facts["root"], root, "E8: last project not opened")
        gone: Path = Path(directory) / "gone"
        global_file(env, "ui", "state.json").write_text(json.dumps({"schema_version": 1, "last_project": str(gone)}), encoding="utf-8")
        facts = start_facts(env, None)
        Assertion.eq((facts["root"], facts["tab"]), (None, "projects"), "E8: missing last project")
        Assertion(f"Last project {gone} no longer exists: pick another one or add one with a." in facts["toasts"], f"E8 toast: {facts['toasts']}")


def JT_case_startup_nested_project_and_git() -> None:
    """
        Opening a project inside another one opens the nearest and says so (E10); without git on PATH the changed-files
        scope is disabled with `git is not installed.` (E12).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.findings.actions import git_state
    from sources.ui.tabs.projects.opening import open_directory

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        outer: Path = make_project(Path(directory) / "outer", {"main.c": CLEAN_SOURCE})
        inner: Path = make_project(outer / "libs" / "inner", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[Path | None, list[str]]:
            await wait_idle(app, pilot)
            open_directory(app, inner)
            await wait_for(pilot, lambda: app.session.root is not None)
            await wait_idle(app, pilot)
            return app.session.root, toasts(app)
        root, texts = run_pilot(app, scenario)
        Assertion.eq(root, inner, "E10: nearest root not opened")
        Assertion(any("which is inside another jccs project" in text and "Switch with 0." in text for text in texts), f"E10 toast: {texts}")
        saved: str = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = str(Path(directory) / "empty-bin")
            reason: str | None = git_state(inner)
        finally:
            os.environ["PATH"] = saved
        Assertion.eq(reason, "git is not installed.", "E12 reason")


def JT_case_startup_degraded_global_directory() -> None:
    """
        Degraded mode (UIE-03): no HOME and no JCCS_GLOBAL_DIR (E16), a relative JCCS_GLOBAL_DIR (E17) and a
        read-only global directory (E18) give the banner of the Projects tab, and the check still runs.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE})
        bare: dict[str, str] = {key: value for key, value in env.items() if key not in ("HOME", "JCCS_GLOBAL_DIR")}
        facts: dict[str, Any] = start_facts(bare, root)
        Assertion(facts["report"], "E16: no check in degraded mode")
        Assertion(facts["problem"].startswith("No global directory: HOME is not set."), f"E16: {facts['problem']}")
        Assertion("No global directory" in facts["projects"], "E16: no banner on Projects")
        relative: dict[str, str] = {**env, "JCCS_GLOBAL_DIR": "relative/global"}
        facts = start_facts(relative, root)
        Assertion(facts["report"], "E17: no check in degraded mode")
        Assertion("must be an absolute path" in facts["problem"] and "restart jccs ui" in facts["problem"], f"E17: {facts['problem']}")
        Assertion("must be an absolute" in facts["projects"], "E17: no banner on Projects")
        global_directory: Path = Path(env["JCCS_GLOBAL_DIR"])
        global_directory.mkdir(parents=True, exist_ok=True)
        global_directory.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            facts = start_facts(env, root)
        finally:
            global_directory.chmod(stat.S_IRWXU)
        Assertion(facts["report"], "E18: no check in degraded mode")
        Assertion(facts["problem"].startswith(f"Cannot write {global_directory}"), f"E18: {facts['problem']}")
        Assertion("Cannot write" in facts["projects"], "E18: no banner on Projects")


def JT_case_startup_configurations() -> None:
    """
        A project needing a newer JCCS starts like an invalid configuration, on Project > Configuration with the
        loader text (E20); an invalid global configuration is ignored with a warning toast (E21); an unknown `[ui]
        theme` keeps the default with its toast (E22).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nmin_jccs_version = 99.0\n", encoding="utf-8")
        facts: dict[str, Any] = start_facts(env, root)
        Assertion.eq(facts["tab"], "project", "E20: Project > Configuration not shown")
        Assertion(facts["config_error"] is not None and "This project needs JCCS 99.0 or newer" in facts["config_error"], f"E20: {facts['config_error']}")
        Assertion(not facts["report"], "E20: a check ran on a refused configuration")
        clean: Path = make_project(Path(directory) / "clean", {"src/main.c": CLEAN_SOURCE})
        global_file(env, "config.ini").write_text("this is not an ini file\n", encoding="utf-8")
        facts = start_facts(env, clean)
        Assertion(any(text.startswith("Global configuration ignored:") and "Defaults are used" in text for text in facts["toasts"]), f"E21: {facts['toasts']}")
        Assertion(facts["report"], "E21: no check")
        global_file(env, "config.ini").write_text("[ui]\ntheme = no-such-theme\n", encoding="utf-8")
        facts = start_facts(env, clean)
        Assertion(any("theme" in text and "ignored" in text for text in facts["toasts"]), f"E22: {facts['toasts']}")


def JT_case_startup_state_file() -> None:
    """
        An invalid `state.json` is ignored (log reason) and rewritten at quit (E23); a `state.json` of a newer schema
        is ignored and left untouched (E24).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        state: Path = global_file(env, "ui", "state.json")
        state.write_text("{not json", encoding="utf-8")
        facts: dict[str, Any] = start_facts(env, None)
        Assertion(facts["state"].problem is not None and facts["state"].problem.startswith("ui state ignored:"), f"E23: {facts['state'].problem}")
        Assertion(not facts["toasts"] or all("state" not in text for text in facts["toasts"]), "E23: a toast was shown")
        facts["state"].save()
        Assertion(isinstance(json.loads(state.read_text(encoding="utf-8")), dict), "E23: not rewritten")
        newer: str = json.dumps({"schema_version": 99, "future": True})
        state.write_text(newer, encoding="utf-8")
        facts = start_facts(env, None)
        Assertion.eq(facts["state"].problem, "ui state of schema 99 left untouched", "E24 log")
        facts["state"].save()
        Assertion.eq(state.read_text(encoding="utf-8"), newer, "E24: file changed")


def JT_case_startup_makefiles_only() -> None:
    """
        A project with Makefiles only passes and says that C rules had nothing to check (E27).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"Makefile": "##\n## EPITECH PROJECT, 2026\n## sample\n## File description:\n## Makefile\n##\n\nall:\n\ttrue\n"})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> str:
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "overview")
            await pilot.pause()
            return "\n".join(screen_text(app))
        Assertion("Only Makefiles were found: C rules had nothing to check." in run_pilot(app, scenario), "E27 note")


def JT_case_startup_broken_textual_and_early_ctrl_c() -> None:
    """
        Textual present but failing to import exits 4 with `cannot load textual` (E5); Ctrl+C before the first paint
        exits 130 and writes nothing (E120, UIE-06). Both through the entry point with terminal streams.

        Returns
        ----------
        None
            Nothing.
    """
    import sys

    from sources.application import main

    class Terminal(io.StringIO):
        """
            In-memory stream that says it is a terminal.
            (StringIO -> Terminal)
        """

        def isatty(self) -> bool:
            """
                Always a terminal.

                Returns
                ----------
                bool
                    True.
            """
            return True

    def run(cwd: Path, env: dict[str, str]) -> tuple[int, str]:
        stderr: Terminal = Terminal()
        code: int = main(["ui"], Services(Terminal(), Terminal(), stderr, MappingProxyType(env), cwd))
        return code, ANSI.sub("", stderr.getvalue())

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        saved: dict[str, Any] = {name: module for name, module in sys.modules.items() if name == "sources.ui.app" or name == "textual.app"}
        try:
            sys.modules.pop("sources.ui.app", None)
            sys.modules["textual.app"] = None  # type: ignore[assignment]
            code, err = run(root, env)
        finally:
            for name in ("sources.ui.app", "textual.app"):
                sys.modules.pop(name, None)
            sys.modules.update(saved)
        Assertion.eq(code, 4, f"E5 exit: {err}")
        Assertion("jccs: error: cannot load textual:" in err and "hint: reinstall it:" in err, f"E5 message: {err}")
        import sources.ui.app as application

        original: Any = application.run_app

        def interrupted(options: Any, services: Any) -> Any:
            raise KeyboardInterrupt()
        before: dict[str, str] = {str(path): path.read_text(encoding="utf-8") for path in root.rglob("*") if path.is_file()}
        try:
            application.run_app = interrupted  # type: ignore[assignment]
            code, err = run(root, env)
        finally:
            application.run_app = original  # type: ignore[assignment]
            from sources.engine.pool import set_pool_start
            from sources.enums import PoolStart

            set_pool_start(PoolStart.FORK)
        Assertion.eq(code, 130, f"E120 exit: {err}")
        Assertion.eq({str(path): path.read_text(encoding="utf-8") for path in root.rglob("*") if path.is_file()}, before, "E120 wrote files")


# ---------------------------------------------------------------------------
# Concurrency (ui/10 section 10)
# ---------------------------------------------------------------------------

def JT_case_concurrent_checks_and_cancel() -> None:
    """
        A check started while another runs supersedes it: the first ends `cancelled` and only the second report is
        kept (E54); cancelling a running check ends it `cancelled` and keeps no report (E110).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE})
        executor: StepExecutor = StepExecutor()
        app: Any = make_app(env, root, executor=executor)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await wait_for(pilot, lambda: any(job.kind is JobKind.CHECK for job in app.jobs.jobs))
            first: Any = next(job for job in app.jobs.jobs if job.kind is JobKind.CHECK)
            second: Any = app.run_check()
            await pilot.pause()
            executor.release_all()
            await wait_for(pilot, lambda: second.finished and app.session.report is not None)
            facts: dict[str, Any] = {"first": first.state, "second": second.state, "runs": app.session.run_number}
            third: Any = app.run_check()
            await wait_for(pilot, lambda: third.state is JobState.RUNNING)
            facts["cancel"] = app.jobs.cancel(third.id)
            executor.release_all()
            await wait_for(pilot, lambda: third.finished)
            await wait_idle(app, pilot)
            facts.update(third=third.state, running=app.session.running, runs_after=app.session.run_number)
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq((facts["first"], facts["second"], facts["runs"]), (JobState.CANCELLED, JobState.DONE, 1), "E54")
        Assertion(facts["cancel"], "E110: cancel refused")
        Assertion.eq((facts["third"], facts["running"], facts["runs_after"]), (JobState.CANCELLED, False, 1), "E110")


def JT_case_cancel_writes() -> None:
    """
        A running write cannot be cancelled and ends normally; a queued write is removed before it starts
        (E109, E105).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        executor: StepExecutor = StepExecutor()
        app: Any = make_app(env, None, executor=executor)
        written: list[str] = []

        def body(name: str) -> Any:
            def run(context: Any) -> JobResult:
                written.append(name)
                return JobResult(0, None)
            return run

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await pilot.pause()
            executor.release_all()
            await wait_idle(app, pilot)
            first: Any = app.submit(JobSpec(JobKind.CONFIG_WRITE, "Write one", ("rule", "--list"), body("one")))
            second: Any = app.submit(JobSpec(JobKind.CONFIG_WRITE, "Write two", ("rule", "--list"), body("two")))
            await pilot.pause()
            facts: dict[str, Any] = {"states": (first.state, second.state), "cancel_running": app.jobs.cancel(first.id),
                                     "cancel_queued": app.jobs.cancel(second.id)}
            executor.release_all()
            await wait_idle(app, pilot)
            facts["final"] = (first.state, second.state)
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["states"], (JobState.RUNNING, JobState.QUEUED), "E105: the second write waits")
        Assertion(not facts["cancel_running"], "E109: a running write was cancelled")
        Assertion(facts["cancel_queued"], "E109: a queued write was not removed")
        Assertion.eq(facts["final"], (JobState.DONE, JobState.CANCELLED), "E109 final states")
        Assertion.eq(written, ["one"], "E109: the removed write ran")


def JT_case_cli_check_at_the_same_time() -> None:
    """
        A `jccs check` of the command line on the same project while the UI checks it: both end with the same exit
        code, nothing is shown (E103).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.jobs import Executor, Job

    class SameTimeExecutor(Executor):
        """
            Runs jobs in threads; the body of the first check starts together with a `jccs check` of the command
            line (both wait on one barrier), so that the two checks overlap.
            (Executor -> SameTimeExecutor)
        """

        def __init__(self, cli: Any) -> None:
            """
                Create the executor.

                Parameters
                ----------
                cli : Any
                    Body of the command-line check.

                Returns
                ----------
                None
                    Nothing.
            """
            self.cli: Any = cli
            self.worker: threading.Thread | None = None

        def start(self, job: Job, run: Any) -> None:
            """
                Start a job body; the first check also starts the command-line check.

                Parameters
                ----------
                job : Job
                    The job.
                run : Any
                    The wrapped body.

                Returns
                ----------
                None
                    Nothing.
            """
            if job.kind is JobKind.CHECK and self.worker is None:
                barrier: threading.Barrier = threading.Barrier(2, timeout=30)

                def cli() -> None:
                    barrier.wait()
                    self.cli()

                def body() -> None:
                    barrier.wait()
                    run()
                self.worker = threading.Thread(target=cli, daemon=True)
                self.worker.start()
                threading.Thread(target=body, daemon=True).start()
                return
            threading.Thread(target=run, daemon=True).start()

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        # Enough files for both checks to last a while.
        files: dict[str, str] = {f"src/file_{index}.c": DIRTY_SOURCE for index in range(40)}
        root: Path = make_project(Path(directory) / "demo", {**files, "src/ok.c": CLEAN_SOURCE})
        codes: list[int] = []
        executor: SameTimeExecutor = SameTimeExecutor(lambda: codes.append(run_cli(["check", "-r", str(root), "--no-log"], env, root)[0]))
        app: Any = make_app(env, root, executor=executor)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, int | None, list[str]]:
            started: bool = await wait_for(pilot, lambda: executor.worker is not None)
            await wait_for(pilot, lambda: app.session.report is not None and executor.worker is not None and not executor.worker.is_alive(), 60)
            await wait_idle(app, pilot)
            if executor.worker is not None:
                executor.worker.join(30)
            return started, app.session.last_exit_code, toasts(app)
        started, code, texts = run_pilot(app, scenario)
        Assertion(started, "the UI check did not start")
        Assertion.eq(codes, [84], "command-line check")
        Assertion.eq(code, 84, "UI check")
        Assertion(not any("busy" in text.lower() for text in texts), f"E103 shows nothing: {texts}")


# ---------------------------------------------------------------------------
# Console, terminal and interruption (ui/10 sections 9, 11, 12)
# ---------------------------------------------------------------------------

def JT_case_console_invalid_line_and_ctrl_c() -> None:
    """
        An invalid command line in the console fails with the usage error of the command, exit 2 (E102); Ctrl+C in
        the console cancels its running command and does not quit (E126, UIE-08).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        executor: StepExecutor = StepExecutor()
        app: Any = make_app(env, None, executor=executor)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            await pilot.pause()
            executor.release_all()
            await wait_idle(app, pilot)
            app.run_console_line("check --no-such-flag")
            await wait_for(pilot, lambda: bool(executor.held))
            executor.release_all()
            await wait_idle(app, pilot)
            invalid: Any = next(job for job in app.jobs.jobs if job.kind is JobKind.CONSOLE)
            facts: dict[str, Any] = {"code": invalid.exit_code, "stderr": ANSI.sub("", invalid.output.text("stderr"))}
            app.screen.query_one("#console-input").value = "rule --list"
            await pilot.press("enter")
            # Wait for the job of this line itself: another job (start-up, projects) may be held first, and the last
            # console job may still be the invalid line above.

            def listing() -> Any:
                return next((job for job in app.jobs.jobs if job.kind is JobKind.CONSOLE and "rule --list" in job.title), None)
            await wait_for(pilot, lambda: listing() is not None and listing().id in executor.held, 10)
            running: Any = listing()
            await wait_for(pilot, lambda: app.console_state.job_id == running.id, 10)
            await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "console-input", 10)
            await pilot.pause()
            # Under load the first key can arrive before the drawer handles keys: press again until the cancel is
            # seen (a press on a job already cancelling changes nothing), at most three times.
            for _ in range(3):
                await pilot.press("ctrl+c")
                if await wait_for(pilot, lambda: running.cancel_event.is_set(), 5):
                    break
            facts.update(cancel=running.cancel_event.is_set(), screen=type(app.screen).__name__, exit=app.return_code)
            executor.release_all()
            await wait_idle(app, pilot)
            facts["state"] = running.state
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(int(facts["code"]), 2, f"E102 exit: {facts['stderr']}")
        Assertion("jccs: error:" in facts["stderr"], f"E102 message: {facts['stderr']}")
        Assertion(facts["cancel"], "E126: Ctrl+C did not cancel the console command")
        Assertion.eq((facts["screen"], facts["exit"]), ("ConsoleDrawer", None), "E126: Ctrl+C quit")
        Assertion.eq(facts["state"], JobState.CANCELLED, "E126 state")


def JT_case_resize_with_modal() -> None:
    """
        A modal survives a resize below 80x24 and back: the too-small screen covers it (E6), then the same modal comes
        back with its content (E111).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ConfirmModal

    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, Any, Any]:
            await wait_idle(app, pilot)
            modal: ConfirmModal = ConfirmModal("Delete 2 backups?", "Two backups.", "Delete", destructive=True)
            app.push_screen(modal)
            await pilot.pause()
            await pilot.resize_terminal(70, 20)
            await pilot.pause(0.3)
            await pilot.pause()
            small: str = type(app.screen).__name__
            await pilot.resize_terminal(120, 40)
            await pilot.pause(0.3)
            await pilot.pause()
            return small, type(app.screen).__name__, app.screen is modal, app.screen._title
        small, back, same, title = run_pilot(app, scenario)
        Assertion.eq(small, "TooSmallScreen", "E6 below 80x24")
        Assertion(same and back == "ConfirmModal", f"E111: {back}")
        Assertion.eq(title, "Delete 2 backups?", "E111 content")


def JT_case_ctrl_c_quits() -> None:
    """
        Ctrl+C with no job quits with exit 0 (E122), but inside a confirmation it is `Cancel` (E125); with a check
        running it quits at once and cancels it (E123); with a write running it waits for the write, then quits
        (E124).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        app: Any = make_app(env, None)

        async def idle(app: Any, pilot: Any) -> tuple[str, Any]:
            from sources.ui.modals.dialogs import ConfirmModal

            await wait_idle(app, pilot)
            app.push_screen(ConfirmModal("Discard 1 unsaved change and quit?", "The changes of the editors are lost.", "Discard and quit", destructive=True))
            await pilot.pause()
            await pilot.press("ctrl+c")
            await pilot.pause()
            inside: tuple[str, Any] = (type(app.screen).__name__, app.return_code)
            await pilot.press("ctrl+c")
            await pilot.pause()
            return inside
        Assertion.eq(run_pilot(app, idle), ("Screen", None), "E125: Ctrl+C in a confirmation is not Cancel")
        Assertion.eq(app.return_code, 0, "E122 exit code")
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY_SOURCE})
        executor: StepExecutor = StepExecutor()
        app = make_app(env, root, executor=executor)
        jobs: list[Any] = []

        async def checking(app: Any, pilot: Any) -> bool:
            running: bool = await wait_for(pilot, lambda: any(job.kind is JobKind.CHECK and job.state is JobState.RUNNING for job in app.jobs.jobs))
            jobs.extend(job for job in app.jobs.jobs if job.kind is JobKind.CHECK)
            await pilot.press("ctrl+c")
            await pilot.pause()
            return running
        Assertion(run_pilot(app, checking) and len(jobs) > 0, "E123: no check running")
        Assertion.eq(app.return_code, 0, "E123 exit code")
        Assertion(all(job.cancel_event.is_set() or job.state is JobState.CANCELLED for job in jobs), "E123: check not cancelled")
        executor = StepExecutor()
        app = make_app(env, None, executor=executor)
        written: list[bool] = []

        async def writing(app: Any, pilot: Any) -> tuple[Any, Any]:
            await pilot.pause()
            executor.release_all()
            await wait_idle(app, pilot)
            job: Any = app.submit(JobSpec(JobKind.CONFIG_WRITE, "Write", ("rule", "--list"),
                                          lambda context: (written.append(True), JobResult(0, None))[1]))
            await wait_for(pilot, lambda: job.state is JobState.RUNNING)
            await pilot.press("ctrl+c")
            await pilot.pause(0.5)
            during: Any = app.return_code
            executor.release_all()
            await wait_for(pilot, lambda: app.return_code is not None, 10)
            return during, job.state
        during, state = run_pilot(app, writing)
        Assertion.eq(during, None, "E124: quit before the write ended")
        Assertion.eq((app.return_code, state, written), (0, JobState.DONE, [True]), "E124: the write was not finished")


def JT_case_crash_in_event_loop_and_log() -> None:
    """
        An uncaught exception in the event loop ends the app with its traceback kept for the crash log (E132); without
        a global directory the crash log goes to the temporary directory (E133, UIE-09).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.subcommands.ui.handler import _crash_log

    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> None:
            await wait_idle(app, pilot)
            app.call_later(lambda: 1 / 0)
            await pilot.pause()
            await pilot.pause()
        raised: str = ""
        try:
            run_pilot(app, scenario)
        except ZeroDivisionError as error:
            raised = type(error).__name__
        Assertion.eq(raised, "ZeroDivisionError", "E132: the exception did not end the app")
        Assertion(app.crash is not None and "ZeroDivisionError" in app.crash, "E132: traceback not kept")
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType({}), Path(tempfile.gettempdir()))
    log: Path | None = _crash_log(services, "Traceback: test of ui/10 E133\n")
    try:
        Assertion(log is not None and log.parent == Path(tempfile.gettempdir()), f"E133: {log}")
        Assertion(log is not None and log.name.startswith("ui-") and log.read_text(encoding="utf-8").startswith("Traceback"), "E133 content")
    finally:
        if log is not None and log.parent == Path(tempfile.gettempdir()):
            log.unlink()


def JT_case_configuration_from_jccs_2() -> None:
    """
        A configuration of JCCS 2.x (schema 2, or a bare 2.x rule ID) opens Project > Configuration in raw mode with
        the migration banner and `Open the migration guide`; the file is never rewritten (ui/10 E139, SET-11).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import MIGRATION_BANNER, MIGRATION_GUIDE

    for text in ("[jccs]\nversion = 2\nfail_on = major\n", "[jccs]\nversion = 3\n\n[rules]\ndisable = functions/number_of_lines\n"):
        with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
            root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": text})
            app: Any = make_app(env, root)
            opened: list[str] = []
            app.open_url = lambda url, **_: opened.append(url)

            async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
                await wait_idle(app, pilot)
                tab: tuple[str, str | None] = (app.active_tab, app.pane("project").sub_tab)
                await show_tab(app, pilot, "project", "configuration")
                view: Any = app.pane("project").configuration
                await wait_for(pilot, lambda: view.draft is not None and view.draft.validated is not None)
                await wait_idle(app, pilot)
                facts: dict[str, Any] = {
                    "tab": tab, "raw": view.draft.raw_mode,
                    "banner": str(view.query_one("#config-banner").render()), "button": view.query_one("#config-migration").display,
                    "toasts": toasts(app),
                }
                await pilot.click("#config-migration")
                await pilot.pause()
                return facts
            facts: dict[str, Any] = run_pilot(app, scenario)
            Assertion.eq(facts["tab"], ("project", "configuration"), f"E139 start tab ({text.splitlines()[1]})")
            Assertion(facts["raw"], "E139: raw editor not shown")
            Assertion(MIGRATION_BANNER in facts["banner"], f"E139 banner: {facts['banner']}")
            Assertion(facts["button"], "E139: no Open the migration guide button")
            Assertion(MIGRATION_BANNER in facts["toasts"], f"E139 toast: {facts['toasts']}")
            Assertion.eq(opened, [MIGRATION_GUIDE], "E139: the guide was not opened")
            Assertion.eq((root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8"), text, "E139: the file was rewritten")


def JT_case_invalid_configuration_has_no_migration_button() -> None:
    """
        A 3.0.0 configuration with a wrong value keeps the plain E19 banner, without the migration action (ui/10 E19,
        E139).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": "[jccs]\nversion = 3\nfail_on = bogus\n"})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, bool]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "configuration")
            view: Any = app.pane("project").configuration
            await wait_for(pilot, lambda: view.draft is not None and view.draft.validated is not None)
            await wait_idle(app, pilot)
            return str(view.query_one("#config-banner").render()), view.query_one("#config-migration").display
        banner, button = run_pilot(app, scenario)
        Assertion("Configuration invalid" in banner, f"E19 banner: {banner}")
        Assertion(not button, "migration action on a 3.0.0 file")


# ---------------------------------------------------------------------------
# Addons (ui/10 section 13)
# ---------------------------------------------------------------------------

def _crash_row(path: str, message: str, data: dict[str, str]) -> Any:
    """
        A `jccs/internal-error` row of a report model, as `crash_lines` reads it.

        Parameters
        ----------
        path : str
            File of the crash.
        message : str
            Diagnostic message.
        data : dict[str, str]
            Diagnostic data (`addon` for a check of an addon).

        Returns
        ----------
        Any
            An object with `rule_id`, `path`, `message` and `diagnostic.data`.
    """
    from types import SimpleNamespace

    return SimpleNamespace(rule_id="jccs/internal-error", path=path, message=message, diagnostic=SimpleNamespace(data=data))


def JT_case_addon_check_crash_banner() -> None:
    """
        A check of an addon crashes (ui/10 E137): the Overview banner names the addon (distribution and version, from
        `data.addon` of the `jccs/internal-error` diagnostic) and the issues URL of its manifest; a crash of a JCCS
        check keeps the E42 line (`crash_lines`, one line per addon).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.backend.addons import crash_lines
    from sources.ui.text import plural
    from tests.JT.ADDONS.sandbox import addon_sandbox

    crash: str = "        \"\"\"\n        view: Any = project_view(run)\n        for source in run.files:\n            unit: Any = view.unit(source.path)\n            if not isinstance(unit, SampleUnit):\n                continue\n            for token in unit.tokens:"
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        source: Path = sandbox.sample_copy({"primitives.py": [(crash, crash.replace("        view: Any", "        raise RuntimeError(\"boom\")\n        view: Any", 1))]})
        root: Path = make_project(Path(directory) / "demo", {"main.c": CLEAN_SOURCE, "main.smp": "let total = 1\n"})
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nversion = 3\n\n[addons]\nenable = sample\n", encoding="utf-8")
        app: Any = make_app(env, root, addon_candidates=sandbox.candidates(source))

        async def scenario(app: Any, pilot: Any) -> tuple[str, list[Any]]:
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: app.session.analysed is not None and not app.session.running, 30)
            await show_tab(app, pilot, "overview")
            await wait_idle(app, pilot)
            from sources.ui.tabs.findings.model import current_model

            return str(app.pane("overview").query_one("#overview-notes").render()), list(current_model(app).rows)
        banner, rows = run_pilot(app, scenario)
    crashed: list[Any] = [row for row in rows if row.rule_id == "jccs/internal-error"]
    Assertion(crashed and all(row.diagnostic.data.get("addon") == "jccs-sample 0.1.0" for row in crashed), f"rows: {[row.message for row in crashed]}")
    Assertion("1 internal error in addon jccs-sample 0.1.0: a check crashed on main.smp. Report them to the addon author at "
              "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues." in banner.replace("\n", " "), f"E137 banner: {banner}")
    lines: list[str] = crash_lines([_crash_row("a.c", "check 'x' crashed: boom", {}),
                                    _crash_row("b.py", "crashed: boom; report it at https://e.test/issues", {"addon": "jccs-py 1.0.0"}),
                                    _crash_row("c.py", "crashed: boom; report it at https://e.test/issues", {"addon": "jccs-py 1.0.0"})], plural)
    Assertion.eq(lines, ["1 internal error: a check crashed on a.c. Its results are missing for that file; report the bug with the log (System > Logs).",
                         "2 internal errors in addon jccs-py 1.0.0: a check crashed on b.py, c.py. Report them to the addon author at https://e.test/issues."],
                 "E42 and E137 lines")
    Assertion.eq(crash_lines([_crash_row("d.py", "crashed: boom", {"addon": "jccs-x 2.0"})], plural),
                 ["1 internal error in addon jccs-x 2.0: a check crashed on d.py. Report them to the addon author."], "addon without issues URL")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the common cases of jccs ui (ui/11 section 9, UIQ-10).
JTT_JCCS_UI_Cases: JarTest = JarTest()
JTT_JCCS_UI_Cases.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Cases.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Cases))
