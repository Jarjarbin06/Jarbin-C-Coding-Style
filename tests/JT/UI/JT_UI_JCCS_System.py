import asyncio
import dataclasses
import io
import json
import signal
import sys
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.cli.completion import generate_completion
from sources.constants import HISTORY_FILE_NAME, LOG_LOAD_LIMIT, ROOT_COMMAND
from sources.enums import ExitCode, Shell
from sources.integrations.update.addons import AddonDistribution
from sources.services import Services
from sources.ui.backend.system import (
    PtyChildLauncher,
    child_error,
    load_test_report,
    parse_progress,
    report_results,
)
from sources.ui.children import child_command
from sources.ui.controls import missing_controls
from sources.ui.jobs import JobKind, JobState, LockGroup
from sources.ui.keymap import all_keys, conflicts
from tests.JT.UI.fakes_system import (
    FakeNetwork,
    ReportingLauncher,
    fake_build,
    fake_target,
    progress_lines,
    recorder,
    report_of,
)
from tests.JT.UI.helpers import (
    FakeChildLauncher,
    make_app,
    make_project,
    make_services,
    run_pilot,
    screen_text,
    show_tab,
    temporary_global,
    wait_for,
    wait_idle,
)
from tests.JT.helpers import suite_exit_code


# Commands whose flags the System tab covers (ui/00 sections 4.1 and 4.7).
SYSTEM_COMMANDS: tuple[str, ...] = ("doctor", "update", "test", "info", "prompt")

# Results of a fake self-test run: two passed, one failed, one error.
RUN_RESULTS: tuple[tuple[str, str], ...] = (
    ("selftest/environment/python", "passed"), ("selftest/environment/builtin_rules", "passed"),
    ("jartest/CLI/Parser/parse_flags", "failed"), ("jartest/CLI/Parser/parse_values", "error"),
)

# Labels of the progress lines of RUN_RESULTS.
RUN_LABELS: tuple[tuple[str, str], ...] = tuple((test_id, {"passed": "PASS", "failed": "FAIL", "error": "ERROR"}[status]) for test_id, status in RUN_RESULTS)


def _system(app: Any) -> Any:
    """
        The System pane of an app.

        Parameters
        ----------
        app : Any
            The app.

        Returns
        ----------
        Any
            The pane.
    """
    return app.pane("system")


def _command(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
    """
        Run a jccs command line in process with an environment (parity references).

        Parameters
        ----------
        argv : list[str]
            Arguments.
        env : dict[str, str]
            Environment.
        cwd : Path
            Working directory.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), stdout, stderr, MappingProxyType(dict(env)), cwd))
    return code, stdout.getvalue(), stderr.getvalue()


def _corrupt_history(env: dict[str, str]) -> Path:
    """
        A corrupt history store in the global directory (doctor `global.history` error, repairable).

        Parameters
        ----------
        env : dict[str, str]
            Test environment.

        Returns
        ----------
        Path
            The store.
    """
    store: Path = Path(env["JCCS_GLOBAL_DIR"]) / HISTORY_FILE_NAME
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_bytes(b"this is not a database" * 64)
    return store


# ---------------------------------------------------------------------------
# Backend and building blocks
# ---------------------------------------------------------------------------


def JT_system_update_notice_banner() -> None:
    """
        A newer release known by the update state (plan 35, NOTICE-07) shows the update mark next to the version in the
        header and an information banner on the System tab; without one, neither shows.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.integrations.update.state import UpdateState, save_state, state_directory

    for latest, shown in (("99.0.0", True), (None, False)):
        with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
            save_state(state_directory(env), UpdateState(latest=latest))
            app: Any = make_app(env, make_project(Path(directory) / "demo"))

            async def scenario(app: Any, pilot: Any) -> tuple[list[str], str]:
                await show_tab(app, pilot, "system")
                await wait_idle(app, pilot)
                return screen_text(app), str(app.screen.query_one("#system-update-notice").content)
            screen, banner = run_pilot(app, scenario)
            Assertion.eq("⬆" in screen[0], shown, f"header mark: {screen[0]}")
            Assertion.eq("jccs 99.0.0 is available" in banner, shown, f"banner: {banner}")


def JT_system_child_command_compiled() -> None:
    """
        A child jccs of the UI is the interpreter with `-I -c` and the entry point; in a compiled binary, the binary
        itself with the jccs arguments (it takes no Python options).

        Returns
        ----------
        None
            Nothing.
    """
    python: list[str] = child_command(["test"], executable="/usr/bin/python3", compiled=False)
    Assertion.eq((python[:3], python[-1]), (["/usr/bin/python3", "-I", "-c"], "test"), "interpreter")
    Assertion.eq(child_command(["test", "-f", "json"], executable="/opt/jccs", compiled=True), ["/opt/jccs", "test", "-f", "json"], "compiled binary")


def JT_system_info_move_keeps_output() -> None:
    """
        The info data moved to sources/setup/info.py (UIJ-07) gives the output of the command: `p` and `o` texts equal
        `jccs info --plain` and `jccs info --json`.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.setup.info import info_summary, render_plain

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        services: Services = make_services(env, root)
        summary: dict[str, Any] = info_summary(services)
        _, plain, _ = _command(["info", "--plain"], env, root)
        _, as_json, _ = _command(["info", "--json"], env, root)
        Assertion.eq(render_plain(summary), plain, "info --plain")
        Assertion.eq(json.loads(as_json), json.loads(json.dumps(summary)), "info --json")


def JT_system_progress_and_errors_parsing() -> None:
    """
        Per-test lines of `jccs test` (ANSI or not) become progress; other lines are ignored; the error and hint of a
        child are read from its stderr (UIS-09).

        Returns
        ----------
        None
            Nothing.
    """
    parsed = parse_progress("\x1b[2m[ 12/499]\x1b[0m \x1b[31mFAIL \x1b[0m jartest/CLI/Parser/parse  (1.2 ms)")
    Assertion(parsed is not None and (parsed.index, parsed.total, parsed.status, parsed.id, parsed.duration_ms) == (12, 499, "failed", "jartest/CLI/Parser/parse", 1.2), f"parsed {parsed}")
    Assertion(parse_progress("[1/2] ERROR selftest/x  (0.0 ms)") is not None, "error line")
    Assertion(parse_progress("jccs: notice: JarTest suite skipped: no tests/") is None, "notice parsed")
    Assertion(parse_progress("Tests: 1 passed") is None, "summary parsed")
    message, hint = child_error(["noise", "jccs: error: No test matches 'zz'.", "hint: List the tests with: jccs test --list"])
    Assertion.eq((message, hint), ("No test matches 'zz'.", "List the tests with: jccs test --list"), "child error")
    message, hint = child_error(["Traceback", "ValueError: boom"])
    Assertion(message.endswith("ValueError: boom") and hint is None, f"stderr tail {message!r}")


def JT_system_test_report_loader() -> None:
    """
        The JSON report loaded back renders as the command renders it: json round trip, JUnit and text (UIS-11).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.subcommands.test.render import render_json, render_junit
    from sources.ui.backend.system import SystemBackend

    report: dict[str, Any] = report_of(RUN_RESULTS, seed=7)
    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        loaded: dict[str, Any] | None = load_test_report(path)
        Assertion(loaded is not None, "report not loaded")
        Assertion(load_test_report(Path(directory) / "missing.json") is None, "missing report loaded")
        results: list[Any] = report_results(report)
        Assertion.eq(json.loads(render_json(results, 7))["tests"], report["tests"], "json round trip")
        backend: SystemBackend = SystemBackend(make_services({}, Path(directory)), None)  # type: ignore[arg-type]
        Assertion.eq(backend.test_export(report, "junit"), render_junit(results), "junit export")
        text: str = backend.test_export(report, "text")
        Assertion("FAIL jartest/CLI/Parser/parse_flags" in text and "seed 7" in text and "\x1b" not in text, f"text export {text}")
        Assertion(backend.test_matches("jartest/CLI/Parser/parse_flags", "jartest/CLI"), "group prefix")
        Assertion(backend.test_matches("jartest/CLI/Parser/parse_flags", "jartest/*/Parser/*"), "glob")
        Assertion(not backend.test_matches("jartest/CLI/Parser/parse_flags", "jartest/CL"), "partial segment matched")


def JT_system_pty_self_test_progress() -> None:
    """
        A real self-test child with `-f json -o <file>` and its stderr on a pseudo-terminal streams the per-test lines
        there and writes the report (UIS-09, UIJ-02: never in the UI process).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        report: Path = Path(directory) / "run.json"
        child = PtyChildLauncher().launch(child_command(["test", "--filter", "selftest/environment/python", "-f", "json", "-o", str(report)]),
                                          {**env, "NO_COLOR": "1"}, Path(directory))
        lines: list[tuple[str, str]] = list(child.lines())
        code: int | None = child.wait(60)
        Assertion.eq(code, 0, f"exit code, lines {lines}")
        progress = [parse_progress(line) for stream, line in lines if stream == "stderr"]
        Assertion(any(item is not None and item.id == "selftest/environment/python" for item in progress), f"no progress line: {lines}")
        loaded: dict[str, Any] | None = load_test_report(report)
        Assertion(loaded is not None and loaded["tests"][0]["id"] == "selftest/environment/python", "report")


def JT_system_completion_install_backend() -> None:
    """
        The completion step of `init` for a chosen shell (UIS-14): identical bytes kept, a foreign file refused, then
        replaced with a backup on force; rc files are never written (SETUP-35).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.jobs import Job, JobContext, JobSpec

    with temporary_global() as env:
        home: Path = Path(env["HOME"])
        rc: Path = home / ".zshrc"
        rc.write_text("autoload -U compinit && compinit\n", encoding="utf-8")
        env = {**env, "SHELL": "/bin/bash"}
        services: Services = dataclasses.replace(make_services(env, home), addon_candidates=())
        from sources.ui.backend import Backend

        backend = Backend.engine(services, FakeChildLauncher()).system

        def run(force: bool) -> Any:
            job: Job = Job(1, JobSpec(JobKind.CONFIG_WRITE, "t", (), backend.completion_install_body(Shell.ZSH, force)), LockGroup.WRITE)
            return backend.completion_install_body(Shell.ZSH, force)(JobContext(job, services, lambda job: None))
        result = run(False)
        target: Path = home / ".zfunc" / "_jccs"
        Assertion(result.exit_code == ExitCode.OK and target.read_text(encoding="utf-8") == generate_completion(ROOT_COMMAND, Shell.ZSH), f"install {result}")
        Assertion(any("_jccs" in line for line in result.result), f"lines {result.result}")
        Assertion(run(False).result[0].startswith("kept"), "identical file not kept")
        target.write_text("# my own completion\n", encoding="utf-8")
        refused = run(False)
        Assertion(refused.exit_code == ExitCode.ENVIRONMENT and target.read_text(encoding="utf-8") == "# my own completion\n", "foreign file replaced")
        forced = run(True)
        Assertion(forced.exit_code == ExitCode.OK and target.read_text(encoding="utf-8") == generate_completion(ROOT_COMMAND, Shell.ZSH), "force")
        Assertion(any(path.name.startswith("_jccs") and path != target for path in target.parent.iterdir()), "no backup")
        Assertion.eq(rc.read_text(encoding="utf-8"), "autoload -U compinit && compinit\n", "rc file written")


def JT_system_logs_backend() -> None:
    """
        Log list (project, then global; kinds; newest first) and reads cut to the last 5 MiB (ui/09 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    import os

    from sources.ui.backend import Backend

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        logs: Path = root / ".JCCS" / "logs"
        logs.mkdir(parents=True)
        (logs / "jccs_2026-12-08.json").write_text("{}\n", encoding="utf-8")
        (logs / "jccs_2026-12-09.json").write_text("{}\n", encoding="utf-8")
        os.utime(logs / "jccs_2026-12-08.json", (1000, 1000))
        global_logs: Path = Path(env["JCCS_GLOBAL_DIR"]) / "logs"
        global_logs.mkdir(parents=True)
        (global_logs / "doctor-20261209T101207Z.log").write_text("done  x  y\n", encoding="utf-8")
        (global_logs / "ui-20261208T221503Z.log").write_text("Traceback\n", encoding="utf-8")
        big: Path = global_logs / "big.log"
        big.write_bytes(b"line\n" * (LOG_LOAD_LIMIT // 5 + 1000))
        backend = Backend.engine(make_services(env, root), FakeChildLauncher()).system
        entries = backend.log_entries(root, Path(env["JCCS_GLOBAL_DIR"]))
        Assertion.eq([entry.path.name for entry in entries if entry.source == "project"], ["jccs_2026-12-09.json", "jccs_2026-12-08.json"], "project order")
        kinds: dict[str, str] = {entry.path.name: entry.kind for entry in entries}
        Assertion(kinds["doctor-20261209T101207Z.log"] == "doctor" and kinds["ui-20261208T221503Z.log"] == "crash" and kinds["jccs_2026-12-09.json"] == "json", f"kinds {kinds}")
        text, size, cut = backend.read_log(big)
        Assertion(cut and size > LOG_LOAD_LIMIT and len(text.encode()) <= LOG_LOAD_LIMIT and text.startswith("line"), "large file not cut")
        Assertion(backend.newest_crash_log(Path(env["JCCS_GLOBAL_DIR"])).path.name == "ui-20261208T221503Z.log", "crash log")


def JT_system_keys_and_controls() -> None:
    """
        System keys never conflict (UIN-02), each has its action on the view of its sub-tab, and every flag of doctor,
        update, test, info, prompt and the global `--version` and `--completion` has a control (UIC-05).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.system.controls import CONTROLS
    from sources.ui.tabs.system.doctor import DoctorView
    from sources.ui.tabs.system.info import InfoView
    from sources.ui.tabs.system.keys import KEYS
    from sources.ui.tabs.system.logs import LogsView
    from sources.ui.tabs.system.selftest import SelfTestView
    from sources.ui.tabs.system.shell import ShellView
    from sources.ui.tabs.system.update import UpdateView

    Assertion.eq([problem for problem in conflicts(all_keys()) if "system" in problem], [], "key conflicts")
    views: dict[str, type] = {"system.doctor": DoctorView, "system.update": UpdateView, "system.selftest": SelfTestView,
                              "system.info": InfoView, "system.shell": ShellView, "system.logs": LogsView}
    for binding in KEYS:
        Assertion(hasattr(views[binding.scope], "action_" + binding.action.rsplit(".", 1)[-1]), f"no action for {binding.action}")
    missing: list[str] = [item for item in missing_controls(ROOT_COMMAND, CONTROLS) if item.split(" ")[0] in SYSTEM_COMMANDS]
    Assertion.eq(missing, [], "system commands without control")
    covered: set[tuple[str, str | None]] = {(control.command, control.flag) for control in CONTROLS}
    Assertion(("", "version") in covered and ("", "completion") in covered, "global flags")


# ---------------------------------------------------------------------------
# Doctor
# ---------------------------------------------------------------------------


def JT_system_startup_doctor_offline() -> None:
    """
        Without a project, the start-up doctor runs `doctor --offline` in the free group after 2 s; no network is used
        at start-up (UIS-02, UIS-03); no toast without an error.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        network: FakeNetwork = FakeNetwork()
        app: Any = make_app(env, None, startup_doctor=True)
        app.backend.system.fetch = network
        app.backend.system.build = fake_build()

        async def scenario(app: Any, pilot: Any) -> Any:
            started: float = asyncio.get_running_loop().time()
            ran: bool = await wait_for(pilot, lambda: _system(app).is_mounted and _system(app).view("doctor").last is not None, 20)
            waited: float = asyncio.get_running_loop().time() - started
            jobs = [job for job in app.jobs.jobs if job.kind is JobKind.DOCTOR]
            return ran, waited, jobs, [(notice.severity, notice.text) for notice in app.notifications.notices]
        ran, waited, jobs, notices = run_pilot(app, scenario)
        Assertion(ran, "start-up doctor never ran")
        Assertion(waited >= 1.5, f"start-up doctor ran after {waited:.2f} s, not after its 2 s delay")
        Assertion.eq([text for severity, text in notices if severity in ("warning", "error")], [], "toasts without a doctor error")
        Assertion.eq(len(jobs), 1, "start-up doctor jobs")
        Assertion.eq(jobs[0].argv, ("doctor", "--offline"), "argv")
        Assertion(jobs[0].group is LockGroup.FREE, "group")
        Assertion.eq(network.calls, [], "network used at start-up")
        Assertion.eq(app.backend.system.fetch_calls, 0, "update read at start-up")


def JT_system_doctor_groups_offline_and_refusals() -> None:
    """
        Group checkboxes are `--only`, none checked is refused, `o` turns the offline switch off with its note, the
        project root is `-r`, a second run while one runs is refused (ui/09 sections 3.1, 3.2).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root, start_tab="system")

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "system", "doctor")
            await pilot.pause()
            view: Any = _system(app).view("doctor")
            for group in ("install", "environment", "global", "integrations", "addons"):
                view.query_one(f"#doctor-group-{group}").value = False
            view.query_one("#doctor-tree").focus()
            await pilot.press("o")
            await pilot.pause()
            note: str = str(view.query_one("#doctor-note").render())
            await pilot.press("c")
            await wait_idle(app, pilot)
            first = view.start(fix=False)
            second = view.start(fix=False)
            await wait_idle(app, pilot)
            del first
            run_argv = [job.argv for job in app.jobs.jobs if job.kind is JobKind.DOCTOR][-2]
            for group in ("shell", "project"):
                view.query_one(f"#doctor-group-{group}").value = False
            before: int = len(app.jobs.jobs)
            await pilot.press("c")
            await pilot.pause()
            return note, run_argv, second, len(app.jobs.jobs) - before, view.last
        note, run_argv, second, added, last = run_pilot(app, scenario)
        Assertion("one request" in note, f"online note {note!r}")
        Assertion.eq(run_argv, ("doctor", "-r", str(root), "--only", "shell", "--only", "project"), "argv")
        Assertion(second is None, "second run accepted while running")
        Assertion.eq(added, 0, "run without groups accepted")
        Assertion({result.group.value for result in last.results} == {"shell", "project"}, "groups run")


def JT_system_doctor_repair_and_export() -> None:
    """
        A corrupt history store is a doctor error: System is marked, `f` asks a confirmation listing the repair, the
        repair runs `doctor --fix -y --no-install` in the write group, moves the file aside, logs it and clears the mark; `X`
        writes the `doctor --json` object (ui/09 sections 3.3, 3.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        store: Path = _corrupt_history(env)
        app: Any = make_app(env, None, startup_doctor=True)
        copied, copy = recorder()
        app.copy = copy

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_for(pilot, lambda: _system(app).is_mounted and _system(app).view("doctor").last is not None, 20)
            await wait_idle(app, pilot)
            pane: Any = _system(app)
            marked: tuple[bool, bool, str] = (pane.badge, pane.marks["doctor"], dict(pane.SUB_TABS)["doctor"])
            await show_tab(app, pilot, "system", "doctor")
            await pilot.pause()
            view: Any = pane.view("doctor")
            await pilot.press("f")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            body: str = app.screen._body
            await pilot.press("enter")
            await wait_for(pilot, lambda: view.last is not None and view.last.fix, 20)
            await wait_idle(app, pilot)
            fix_job = [job for job in app.jobs.jobs if job.kind is JobKind.DOCTOR][-1]
            repairs: str = str(view.query_one("#doctor-repairs").render())
            export: Path = Path(env["HOME"]) / "doctor.json"
            await pilot.press("X")
            await pilot.pause()
            field: Any = app.screen.query_one("Input")
            field.value = str(export)
            await pilot.press("enter")
            await wait_for(pilot, export.exists, 10)
            await wait_idle(app, pilot)
            view.query_one("#doctor-copy-support").press()
            await pilot.pause()
            return marked, modal, body, fix_job, repairs, (pane.badge, pane.marks["doctor"]), export
        marked, modal, body, fix_job, repairs, after, export = run_pilot(app, scenario)
        Assertion(marked[0] and marked[1] and marked[2].endswith("•"), f"mark {marked}")
        Assertion.eq(modal, "ConfirmModal", "confirmation")
        Assertion("move" in body and "never deleted" in body and "in a terminal" in body, f"confirmation body {body}")
        Assertion(fix_job.group is LockGroup.WRITE and fix_job.argv[-3:] == ("--fix", "-y", "--no-install"), f"repair job {fix_job.argv}")
        Assertion(not store.exists() or store.read_bytes()[:16] == b"SQLite format 3\x00", "store not moved aside")
        Assertion("done" in repairs and "doctor-" in repairs, f"repairs box {repairs}")
        Assertion.eq(after, (False, False), "mark kept after the repair")
        document: dict[str, Any] = json.loads(export.read_text(encoding="utf-8"))
        Assertion(document["schema_version"] >= 1 and document["repairs"] and document["summary"]["error"] == 0, "export")
        Assertion(copied and json.loads(copied[-1])["offline"] is True, "support report")


def JT_system_doctor_detail_levels() -> None:
    """
        The detail of a result names its repair by level: `f` for an `auto` repair, `jccs doctor --fix` in a terminal
        for a `confirm` one, nothing for a hint (plan 29, section 5).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import DOCTOR_LEVEL_CONFIRM
    from sources.enums import DoctorGroup, DoctorStatus
    from sources.setup.doctor import CheckResult, Repair
    from sources.ui.tabs.system.doctor import detail_lines

    def lines(level: str | None) -> list[str]:
        repair: Repair | None = None if level is None else Repair("run uv sync", lambda: None, level=level)
        return detail_lines(CheckResult("install.dependencies", DoctorGroup.INSTALL, DoctorStatus.ERROR, "textual missing", "uv sync", repair=repair))

    Assertion("Repairable (f): run uv sync" in lines("auto"), f"auto: {lines('auto')}")
    Assertion("Repairable in a terminal (jccs doctor --fix asks first): run uv sync" in lines(DOCTOR_LEVEL_CONFIRM), f"confirm: {lines(DOCTOR_LEVEL_CONFIRM)}")
    Assertion(not any(line.startswith("Repairable") for line in lines(None)), f"hint: {lines(None)}")


def JT_system_run_doctor_from_error() -> None:
    """
        The `Run doctor` button of an ErrorModal opens System > Doctor (sub-tab id `doctor`).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str | None]:
            await pilot.pause()
            app.show_error("Something failed", "Because.", doctor=True)
            await pilot.pause()
            app.screen.query_one("#doctor").press()
            await wait_for(pilot, lambda: app.active_tab == "system" and _system(app).sub_tab == "doctor")
            return app.active_tab, _system(app).sub_tab
        Assertion.eq(run_pilot(app, scenario), ("system", "doctor"), "Run doctor")


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


def _update_app(env: dict[str, str], launcher: FakeChildLauncher | None = None, *, problem: str | None = None, method: str = "pypi",
                version: str = "2.0.0") -> tuple[Any, FakeNetwork]:
    """
        An app whose update seams are fakes (no network, no installer).

        Parameters
        ----------
        env : dict[str, str]
            Environment (XDG_STATE_HOME set to the home).
        launcher : FakeChildLauncher | None
            Child launcher.
        problem : str | None
            Problem of the install target.
        method : str
            Install method.
        version : str
            Installed version.

        Returns
        ----------
        tuple[Any, FakeNetwork]
            The app and its network.
    """
    network: FakeNetwork = FakeNetwork()
    app: Any = make_app({**env, "XDG_STATE_HOME": env["HOME"] + "/state"}, None, launcher=launcher or FakeChildLauncher())
    app.backend.system.fetch = network
    app.backend.system.build = fake_build(version)
    app.backend.system.target = fake_target(Path(env["HOME"]) / "venv", problem, method)
    return app, network


async def _open_update(app: Any, pilot: Any) -> Any:
    """
        Show System > Update and wait for its state.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.

        Returns
        ----------
        Any
            The view.
    """
    await show_tab(app, pilot, "system", "update")
    view: Any = _system(app).view("update")
    await wait_for(pilot, lambda: view.info is not None, 10)
    view.query_one("#update-check").focus()
    return view


def JT_system_update_check_and_notes() -> None:
    """
        `c` runs `update --check --json` in process in the free group (UIS-17): exit 10 is done, the mark and one
        toast; `n` shows the notes; no child is started (ui/09 section 4.2, E92).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: FakeChildLauncher = FakeChildLauncher()
        app, network = _update_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_update(app, pilot)
            await pilot.press("c")
            await wait_idle(app, pilot)
            check = [job for job in app.jobs.jobs if job.title == "Update check"][-1]
            result: str = view.result_text
            marks: bool = _system(app).marks["update"]
            await pilot.press("n")
            await wait_idle(app, pilot)
            return check, result, marks, view.notes, view.query_one("#update-install").label
        check, result, marks, notes, label = run_pilot(app, scenario)
        Assertion(check.argv == ("update", "--check", "--json") and check.group is LockGroup.FREE and check.state is JobState.DONE, f"check job {check.argv} {check.state}")
        Assertion.eq(int(check.exit_code), 10, "exit 10")
        Assertion("update available: 2.1.0" in result, f"result {result}")
        Assertion(marks, "update mark")
        Assertion("New rules" in notes, f"notes {notes}")
        Assertion("2.1.0" in str(label), f"update button {label}")
        Assertion.eq(launcher.launched, [], "a child was started for a read")
        Assertion(network.calls, "network not used after the user action")


def JT_system_update_network_down() -> None:
    """
        Without network the check fails with exit 4 and the result line says so, with `Retry` (ui/10 E91).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        app, network = _update_app(env)
        network.down = True

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_update(app, pilot)
            await pilot.press("c")
            await wait_idle(app, pilot)
            job = [job for job in app.jobs.jobs if job.title == "Update check"][-1]
            return job, view.result_text, view.query_one("#update-retry").display
        job, text, retry = run_pilot(app, scenario)
        Assertion(job.state is JobState.FAILED and int(job.exit_code) == 4, f"job {job.state} {job.exit_code}")
        Assertion("Cannot reach the release server" in text and "HTTPS_PROXY" in text, f"text {text}")
        Assertion(retry, "no Retry")


def JT_system_update_install_child_and_restart() -> None:
    """
        `u` confirms, then runs `update -y --json` in a child (UIJ-02) in the install group with NO_COLOR, and asks
        to restart after `updated`; an `up_to_date` result asks nothing (ui/09 sections 4.3, 4.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: FakeChildLauncher = FakeChildLauncher()
        launcher.script("update", [("stderr", "installing"), ("stdout", json.dumps({"action": "update", "result": "updated", "to": "2.1.0"}))])
        app, _ = _update_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            await _open_update(app, pilot)
            await pilot.press("u")
            await pilot.pause()
            confirm_text: str = "\n".join(screen_text(app))
            await pilot.press("enter")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal" and "Restart" in "\n".join(screen_text(app)), 10)
            restart: str = "\n".join(screen_text(app))
            job = [job for job in app.jobs.jobs if job.kind is JobKind.UPDATE][-1]
            await pilot.press("escape")
            await pilot.pause()
            launcher.script("update", [("stdout", json.dumps({"action": "update", "result": "up_to_date", "to": "2.0.0"}))])
            # The restart was declined: a new session would start without the pending restart.
            app.restart_pending = False
            await pilot.pause()
            _system(app).view("update").query_one("#update-check").focus()
            await pilot.press("u")
            await pilot.pause()
            await pilot.press("enter")
            await wait_for(pilot, lambda: len([job for job in app.jobs.jobs if job.kind is JobKind.UPDATE]) == 2, 10)
            await wait_idle(app, pilot)
            await pilot.pause(0.3)
            return confirm_text, restart, job, type(app.screen).__name__, len(launcher.launched)
        confirm_text, restart, job, last_screen, launched = run_pilot(app, scenario)
        Assertion.eq(launched, 2, "the up-to-date update did not run")
        Assertion("Update jccs 2.0.0" in confirm_text and "projects, history and settings are kept" in confirm_text, f"confirmation {confirm_text}")
        Assertion("Restart" in restart, "no restart question")
        Assertion(job.group is LockGroup.INSTALL and job.argv == ("update", "-y", "--json"), f"job {job.argv}")
        command, child_env, _ = launcher.launched[0]
        Assertion(command[:3] == [sys.executable, "-I", "-c"] and command[4:] == ["update", "-y", "--json"], f"child argv {command}")
        Assertion(child_env.get("NO_COLOR") == "1" and "FORCE_COLOR" not in child_env, "child environment")
        Assertion(last_screen != "ConfirmModal", "restart asked after an up-to-date result")


def JT_system_update_failure_and_refusals() -> None:
    """
        A failed update shows the message of the command and keeps the version (E93, E94); an install that cannot
        update itself disables Update, Pin and Roll back with the problem (ui/09 section 4.6).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: FakeChildLauncher = FakeChildLauncher()
        launcher.script("update", [("stderr", "jccs: error: pip failed: permission denied"), ("stderr", "hint: Run it by hand: pip install x")], 4)
        app, _ = _update_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            await _open_update(app, pilot)
            await pilot.press("u")
            await pilot.pause()
            await pilot.press("enter")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ErrorModal", 10)
            return "\n".join(screen_text(app))
        error: str = run_pilot(app, scenario)
        Assertion("pip failed: permission denied" in error and "2.0.0 is still installed" in error, f"error {error}")
        app, _ = _update_app(env, problem="JCCS is installed in the system Python; jccs does not modify it (no sudo)")

        async def blocked(app: Any, pilot: Any) -> Any:
            view: Any = await _open_update(app, pilot)
            return [view.query_one(button).disabled for button in ("#update-install", "#update-pin", "#update-rollback")], view.result_text
        disabled, text = run_pilot(app, blocked)
        Assertion.eq(disabled, [True, True, True], "buttons enabled")
        Assertion("system Python" in text and "pipx install" in text, f"problem text {text}")


def JT_system_update_pin_and_rollback() -> None:
    """
        `p` lists the releases of the channel (stable hides pre-releases), shows the notes of the pick, confirms and
        runs `update --pin <v> -y --json`; `b` names the previous version and runs `update --rollback -y --json`
        (ui/09 sections 4.2, 4.5).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        state: Path = Path(env["HOME"]) / "state" / "jccs"
        state.mkdir(parents=True)
        (state / "update.json").write_text(json.dumps({"channel": "stable", "pinned": None, "previous": {"version": "1.9.0", "method": "pypi"}}), encoding="utf-8")
        launcher: FakeChildLauncher = FakeChildLauncher()
        launcher.script("update", [("stdout", json.dumps({"action": "pin", "result": "updated", "to": "2.1.0"}))])
        app, _ = _update_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            await _open_update(app, pilot)
            await pilot.press("p")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ChoiceModal", 10)
            choices: str = "\n".join(screen_text(app))
            await pilot.press("down")
            await pilot.press("enter")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal", 10)
            confirm: str = "\n".join(screen_text(app))
            await pilot.press("enter")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal" and "Restart" in "\n".join(screen_text(app)), 10)
            await pilot.press("escape")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "Screen", 10)
            pending = app.restart_pending
            launched_before = len(launcher.launched)
            await pilot.press("b")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            refused = len(launcher.launched) == launched_before
            app.restart_pending = False  # what a restart of jccs ui does (UIE-19)
            await wait_for(pilot, lambda: type(app.screen).__name__ == "Screen", 10)
            Assertion(pending and refused, "a job ran after an installing update without a restart (UIE-19, E95)")
            _system(app).view("update").query_one("#update-check").focus()
            await pilot.press("b")
            await pilot.pause()
            rollback: str = "\n".join(screen_text(app))
            await pilot.press("enter")
            await wait_for(pilot, lambda: len(launcher.launched) == 2, 10)
            await wait_idle(app, pilot)
            return choices, confirm, rollback
        choices, confirm, rollback = run_pilot(app, scenario)
        Assertion("2.1.0" in choices and "2.0.0" in choices and "2.2.0b1" not in choices and "latest" in choices, f"choices {choices}")
        Assertion("Pin jccs to 2.1.0" in confirm and "New rules" in confirm, f"pin confirmation {confirm}")
        Assertion.eq(launcher.launched[0][0][4:], ["update", "--pin", "2.1.0", "-y", "--json"], "pin argv")
        Assertion("1.9.0" in rollback, f"rollback confirmation {rollback}")
        Assertion.eq(launcher.launched[1][0][4:], ["update", "--rollback", "-y", "--json"], "rollback argv")


def JT_system_update_confirm_lists_invalid_addons() -> None:
    """
        The confirmation of `u` and `b` lists the installed addons the target version would make invalid, with the
        warnings of `jccs update` (ui/09 section 4.3): a `Requires-Dist` that refuses the target, a target without
        the addon API; no addon, no list.

        Returns
        ----------
        None
            Nothing.
    """
    addons: tuple[AddonDistribution, ...] = (AddonDistribution("old", "jccs-old", "1.0.0", "<3.1"), AddonDistribution("new", "jccs-new", "2.0.0", ">=3.0"))
    with temporary_global() as env:
        state: Path = Path(env["HOME"]) / "state" / "jccs"
        state.mkdir(parents=True)
        (state / "update.json").write_text(json.dumps({"channel": "stable", "pinned": None, "previous": {"version": "2.4.0", "method": "pypi"}}), encoding="utf-8")
        app, _ = _update_app(env, FakeChildLauncher(), version="3.0.0")
        app.backend.system.addons = addons
        backend: Any = app.backend.system
        upgrade: list[str] = backend.update_addon_warnings("3.2.0")
        down: list[str] = backend.update_addon_warnings("2.4.0")
        same: list[str] = backend.update_addon_warnings("3.0.1")

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str]:
            view: Any = await _open_update(app, pilot)
            view.latest = "3.2.0"
            await pilot.press("u")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal", 10)
            update: str = " ".join(screen_text(app))
            await pilot.press("escape")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "Screen", 10)
            await pilot.press("b")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal", 10)
            rollback: str = " ".join(screen_text(app))
            await pilot.press("escape")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "Screen", 10)
            app.backend.system.addons = ()
            await pilot.press("u")
            await wait_for(pilot, lambda: type(app.screen).__name__ == "ConfirmModal", 10)
            none: str = " ".join(screen_text(app))
            await pilot.press("escape")
            await wait_idle(app, pilot)
            return update, rollback, none
        update, rollback, none = run_pilot(app, scenario)
        Assertion.eq(len(upgrade), 1, f"3.2.0 warnings {upgrade}")
        Assertion("jccs-old 1.0.0 requires" in upgrade[0] and "<3.1" in upgrade[0], f"Requires-Dist warning {upgrade}")
        Assertion.eq(len(down), 2, f"2.4.0 warnings {down}")
        Assertion("has no addon support" in down[0] and "does not satisfy it" in down[1], f"API and Requires-Dist warnings {down}")
        Assertion.eq(same, [], "same API, no warning")
        Assertion("Addons that would become invalid with 3.2.0" in update and "jccs-old" in update and "jccs-new" not in update, f"update confirmation {update}")
        Assertion("Addons that would become invalid with 2.4.0" in rollback and "jccs-new" in rollback, f"rollback confirmation {rollback}")
        Assertion("Addons that would become invalid" not in none, f"no addon: {none}")


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------


def _selftest_app(env: dict[str, str], launcher: ReportingLauncher) -> Any:
    """
        An app whose self-test children are scripted: the list, then a run with RUN_RESULTS.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        launcher : ReportingLauncher
            Launcher.

        Returns
        ----------
        Any
            The app.
    """
    listing: dict[str, Any] = {"schema_version": 1, "tests": [test_id for test_id, _ in RUN_RESULTS], "unavailable": {}}
    launcher.script("test", [("stdout", json.dumps(listing))])
    return make_app(env, None, launcher=launcher)


async def _open_selftest(app: Any, pilot: Any) -> Any:
    """
        Show System > Self-test and wait for the list.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.

        Returns
        ----------
        Any
            The view.
    """
    await show_tab(app, pilot, "system", "selftest")
    view: Any = _system(app).view("selftest")
    await wait_for(pilot, lambda: bool(view.test_ids), 10)
    await wait_idle(app, pilot)
    return view


def JT_system_selftest_list_and_filter() -> None:
    """
        The tree comes from `test --list -f json` in a child; a group node sets `<group>/*`; the count follows the
        rule of `jccs test`; `0 match` disables Run (ui/09 sections 5.1, 5.2).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: ReportingLauncher = ReportingLauncher()
        app: Any = _selftest_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_selftest(app, pilot)
            tree: Any = view.query_one("#selftest-tree")
            group = next(node for node in tree.root.children if node.data == ("group", "jartest"))
            tree.select_node(group)
            await pilot.pause()
            pattern: str = view.query_one("#selftest-filter").value
            count: str = str(view.query_one("#selftest-matches").render())
            view.query_one("#selftest-filter").value = "nothing/*"
            await pilot.pause()
            disabled: bool = view.query_one("#selftest-run").disabled
            return pattern, count, disabled
        pattern, count, disabled = run_pilot(app, scenario)
        Assertion.eq(pattern, "jartest/*", "filter of a group")
        Assertion("2 of 4" in count, f"count {count}")
        Assertion(disabled, "Run enabled without match")
        Assertion.eq(launcher.launched[0][0][4:], ["test", "--list", "-f", "json"], "list argv")


def JT_system_selftest_run_progress_and_export() -> None:
    """
        `t` runs `test -f json -o <file>` in a child with NO_COLOR; progress lines become rows; the report replaces
        them; failures mark System; `T` reruns each failed id; `X` exports JUnit (ui/09 sections 5.3 to 5.5).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: ReportingLauncher = ReportingLauncher()
        app: Any = _selftest_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_selftest(app, pilot)
            launcher.script("test", progress_lines(RUN_LABELS), 84)
            launcher.report = report_of(RUN_RESULTS)
            view.query_one("#selftest-seed").value = "42"
            view.query_one("#selftest-tree").focus()
            await pilot.press("t")
            await wait_for(pilot, lambda: view.report is not None, 10)
            await wait_idle(app, pilot)
            job = [job for job in app.jobs.jobs if job.title == "Self-test"][-1]
            rows = dict((row.id, row.status) for row in view.rows.values())
            counters: str = str(view.query_one("#selftest-counters").render())
            mark: bool = _system(app).marks["selftest"]
            before: int = len(launcher.launched)
            await pilot.press("T")
            await wait_for(pilot, lambda: len(launcher.launched) == before + 2, 10)
            await wait_idle(app, pilot)
            rerun_argv = [command[4:] for command, _, _ in launcher.launched[before:]]
            export: Path = Path(env["HOME"]) / "jccs-test.xml"
            await pilot.press("X")
            await pilot.pause()
            app.screen.dismiss("junit")
            await pilot.pause()
            app.screen.query_one("Input").value = str(export)
            await pilot.press("enter")
            await wait_for(pilot, export.exists, 10)
            await wait_idle(app, pilot)
            return job, rows, counters, mark, rerun_argv, export.read_text(encoding="utf-8"), view.rows
        job, rows, counters, mark, rerun_argv, junit, final_rows = run_pilot(app, scenario)
        Assertion(job.state is JobState.DONE and int(job.exit_code) == 84, f"84 is done: {job.state}")
        Assertion.eq(job.argv, ("test", "--seed", "42", "-f", "json"), "job argv without -o")
        command, child_env, _ = launcher.launched[1]
        Assertion(command[4:7] == ["test", "--seed", "42"] and "-o" in command, f"child argv {command}")
        Assertion(child_env.get("NO_COLOR") == "1", "NO_COLOR")
        Assertion.eq(rows, dict(RUN_RESULTS), "rows")
        Assertion("2 passed" in counters and "1 failed" in counters and "1 error" in counters, f"counters {counters}")
        Assertion(mark, "self-test mark")
        Assertion.eq([argv[:3] for argv in rerun_argv], [["test", "--filter", "jartest/CLI/Parser/parse_flags"], ["test", "--filter", "jartest/CLI/Parser/parse_values"]], "rerun argv")
        Assertion(final_rows["jartest/CLI/Parser/parse_flags"].rerun, "rerun not marked")
        Assertion("<testsuites" in junit and "parse_flags" in junit, f"junit {junit[:200]}")


def JT_system_selftest_cancel_keeps_rows() -> None:
    """
        `c` cancels with SIGINT; the parsed rows stay under `Interrupted after ...`; export is disabled (UIS-10).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: ReportingLauncher = ReportingLauncher()
        app: Any = _selftest_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_selftest(app, pilot)
            lines = progress_lines(RUN_LABELS)[:2]
            launcher.script("test", [(stream, line.replace("/4]", "/4]")) for stream, line in lines])
            launcher.blocking = True
            view.query_one("#selftest-tree").focus()
            await pilot.press("t")
            await wait_for(pilot, lambda: len(view.rows) == 2, 10)
            await pilot.press("c")
            await wait_idle(app, pilot)
            await pilot.pause(0.3)
            job = [job for job in app.jobs.jobs if job.title == "Self-test"][-1]
            return job, str(view.query_one("#selftest-banner").render()), view.query_one("#selftest-export").disabled, launcher.children[-1].signals, len(view.rows)
        job, banner, export_disabled, signals, rows = run_pilot(app, scenario)
        Assertion(job.state is JobState.CANCELLED, f"state {job.state}")
        Assertion.eq(signals[:1], [signal.SIGINT], "SIGINT first")
        Assertion("Interrupted after 2 of 4 tests" in banner, f"banner {banner}")
        Assertion(export_disabled, "export of an interrupted run")
        Assertion.eq(rows, 2, "parsed rows dropped")


def JT_system_selftest_usage_error() -> None:
    """
        Exit 2 of the child (no match) fails the job and shows the message of the command; the table is unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        launcher: ReportingLauncher = ReportingLauncher()
        app: Any = _selftest_app(env, launcher)

        async def scenario(app: Any, pilot: Any) -> Any:
            view: Any = await _open_selftest(app, pilot)
            launcher.script("test", [("stderr", "jccs: error: No test matches 'zz'."), ("stderr", "hint: List the tests with: jccs test --list")], 2)
            view.start("zz", None, None)
            await wait_idle(app, pilot)
            await pilot.pause()
            return str(view.query_one("#selftest-banner").render()), dict(view.rows)
        banner, rows = run_pilot(app, scenario)
        Assertion("exit 2: No test matches 'zz'." in banner, f"banner {banner}")
        Assertion.eq(rows, {}, "rows changed")


# ---------------------------------------------------------------------------
# Info, shell, logs
# ---------------------------------------------------------------------------


def JT_system_info_rows_and_copies() -> None:
    """
        One row per `info` query flag in order, then `ui` and `terminal`; `p` copies `info --plain`, `o` the
        `info --json` object, `y` the value of the row (UIS-12).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        app: Any = make_app(env, root)
        copied, copy = recorder()
        app.copy = copy

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "system", "info")
            view: Any = _system(app).view("info")
            await wait_for(pilot, lambda: view.data is not None, 10)
            table: Any = view.query_one("#info-table")
            table.focus()
            keys: list[str] = [str(key.value) for key in table.rows]
            await pilot.press("p")
            await pilot.press("o")
            await pilot.press("y")
            table.move_cursor(row=6)
            await pilot.press("enter")
            await pilot.pause()
            return keys, str(view.query_one("#info-detail").render())
        keys, detail = run_pilot(app, scenario)
        Assertion.eq(keys, ["version", "author", "contact", "build", "rules_count", "config_path", "check_env", "schema", "license", "ui", "terminal"], "rows")
        _, plain, _ = _command(["info", "--plain"], env, root)
        _, as_json, _ = _command(["info", "--json"], env, root)
        Assertion.eq(copied[0], plain, "copy plain")
        Assertion.eq(json.loads(copied[1]), json.loads(as_json), "copy JSON")
        Assertion(copied[2].startswith("2.") or copied[2][0].isdigit(), f"value {copied[2]}")
        Assertion("python" in detail and "builtin_rules" in detail, f"check env detail {detail}")


def JT_system_shell_completion_install() -> None:
    """
        `i` confirms, then installs the selected shell's script with the completion step of `init` in a write job;
        the result shows the fpath line and the zcompdump step; rc files are untouched (UIS-14, SETUP-35).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env:
        env = {**env, "SHELL": "/bin/zsh"}
        home: Path = Path(env["HOME"])
        (home / ".zshrc").write_text("# mine\n", encoding="utf-8")
        app: Any = make_app(env, None, addon_candidates=())

        async def scenario(app: Any, pilot: Any) -> Any:
            await show_tab(app, pilot, "system", "shell")
            view: Any = _system(app).view("shell")
            await wait_idle(app, pilot)
            view.query_one("#shell-completion").focus()
            await pilot.press("i")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            await pilot.press("enter")
            await wait_for(pilot, lambda: (home / ".zfunc" / "_jccs").exists(), 10)
            await wait_idle(app, pilot)
            await pilot.pause()
            job = [job for job in app.jobs.jobs if job.kind is JobKind.CONFIG_WRITE][-1]
            return modal, job, str(view.query_one("#shell-completion-result").render())
        modal, job, result = run_pilot(app, scenario)
        Assertion.eq(modal, "ConfirmModal", "no confirmation before writing")
        Assertion(job.group is LockGroup.WRITE, "group")
        Assertion.eq((home / ".zfunc" / "_jccs").read_text(encoding="utf-8"), generate_completion(ROOT_COMMAND, Shell.ZSH), "script")
        Assertion("fpath=(~/.zfunc $fpath)" in result and "rm -f ~/.zcompdump*" in result, f"result {result}")
        Assertion.eq((home / ".zshrc").read_text(encoding="utf-8"), "# mine\n", "rc file written")


def JT_system_shell_prompt_snippet() -> None:
    """
        The snippet equals `jccs prompt --shell <s> --symbols <y>`; `p` saves it to the path `init --install-prompt` names
        after the path dialog; the current segment is `prompt --status` (ui/09 section 7.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        env = {**env, "SHELL": "/bin/zsh"}
        root: Path = make_project(Path(directory) / "demo")
        (root / ".JCCS" / "status").write_text("fail 12 3 4 1000 x\n", encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "system", "shell")
            view: Any = _system(app).view("shell")
            await wait_idle(app, pilot)
            view.query_one("#prompt-symbols-ascii").value = True
            await pilot.pause()
            await wait_idle(app, pilot)
            snippet: str = view.query_one("#prompt-snippet").text
            current: str = str(view.query_one("#prompt-current").render())
            view.query_one("#shell-completion").focus()
            await pilot.press("p")
            await pilot.pause()
            default: str = app.screen.query_one("Input").value
            await pilot.press("enter")
            target: Path = Path(env["HOME"]) / ".jccs-prompt.zsh"
            await wait_for(pilot, target.exists, 10)
            return snippet, current, default, target.read_text(encoding="utf-8")
        snippet, current, default, saved = run_pilot(app, scenario)
        _, expected, _ = _command(["prompt", "--shell", "zsh", "--symbols", "ascii"], env, root)
        _, status, _ = _command(["prompt", "--status", "--symbols", "ascii"], env, root)
        Assertion.eq(snippet, expected, "snippet")
        Assertion(status.strip() in current, f"current {current} vs {status}")
        Assertion.eq(default, "~/.jccs-prompt.zsh", "default path")
        Assertion.eq(saved, expected, "saved snippet")
        Assertion(not (Path(env["HOME"]) / ".zshrc").exists(), "rc file created")


def JT_system_logs_viewer_and_crash() -> None:
    """
        A crash log newer than the previous session start gives a toast and the Logs mark; opening it clears the mark;
        JSON lines show as a table and raw; search counts and moves; follow appends new lines (ui/09 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        logs: Path = root / ".JCCS" / "logs"
        logs.mkdir(parents=True)
        run_log: Path = logs / "jccs_2026-12-09.json"
        run_log.write_text("".join(json.dumps({"time": "10:00", "level": "INFO", "scope": "check", "message": message}) + "\n"
                                   for message in ("run started", "C-F4 found", "run finished")), encoding="utf-8")
        global_logs: Path = Path(env["JCCS_GLOBAL_DIR"]) / "logs"
        global_logs.mkdir(parents=True)
        crash: Path = global_logs / "ui-20261209T101207Z.log"
        crash.write_text("Traceback: boom\n", encoding="utf-8")
        state: Path = Path(env["JCCS_GLOBAL_DIR"]) / "ui" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"schema_version": 1, "session_start": crash.stat().st_mtime - 100}), encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> Any:
            await wait_idle(app, pilot)
            pane: Any = _system(app)
            await wait_for(pilot, lambda: pane.marks["logs"], 10)
            marked: bool = pane.marks["logs"]
            pane.open_log(crash)
            view: Any = pane.view("logs")
            await wait_for(pilot, lambda: view.text.startswith("Traceback"), 10)
            cleared: bool = not pane.marks["logs"]
            pane.open_log(run_log)
            await wait_for(pilot, lambda: "run finished" in view.text, 10)
            table_rows: int = view.query_one("#logs-table").row_count
            view.query_one("#logs-search").value = "run "
            await pilot.pause()
            count: str = str(view.query_one("#logs-matches").render())
            view.query_one("#logs-list").focus()
            await pilot.press("n")
            await pilot.press("n")
            await pilot.pause()
            moved: str = str(view.query_one("#logs-matches").render())
            await pilot.press("t")
            await pilot.pause()
            raw: bool = view.query_one("#logs-text").display
            view.query_one("#logs-follow").value = True
            with run_log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"message": "appended"}) + "\n")
            await wait_for(pilot, lambda: "appended" in view.text, 5)
            return marked, cleared, table_rows, count, moved, raw, view.query_one("#logs-text").text
        marked, cleared, table_rows, count, moved, raw, text = run_pilot(app, scenario)
        Assertion(marked, "crash mark")
        Assertion(cleared, "mark kept after opening the crash log")
        Assertion.eq(table_rows, 3, "table rows")
        Assertion.eq(count, "0 of 2", "match count")
        Assertion.eq(moved, "2 of 2", "next match")
        Assertion(raw, "raw view")
        Assertion("appended" in text, "follow")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of System (ui/09, ui/11 System).
JTT_JCCS_UI_System: JarTest = JarTest()
JTT_JCCS_UI_System.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_System.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_System))
