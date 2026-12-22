import io
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.cli.parser import ArgumentParser
from sources.configs.project import WatchConfig
from sources.constants import HISTORY_FILE_NAME, ROOT_COMMAND
from sources.enums import ExitCode, NotifyOn, WatchKey
from sources.integrations.notify.notifier import (
    BACKEND_GDBUS,
    BACKEND_NOTIFY_SEND,
    Notifier,
    notification_command,
    select_backend,
    should_notify,
)
from sources.services import Services
from sources.subcommands.watch.handler import build_session, watch_settings
from sources.watch.loop import key_of, watch_loop
from sources.watch.poller import Poller, changed_paths
from tests.JT.helpers import suite_exit_code


# A C file with one finding (missing Epitech header) and a clean body.
CLEAN_MAIN: str = "int main(void)\n{\n    return 0;\n}\n"


class TerminalStream(io.StringIO):
    """
        In-memory stream that claims to be a terminal.
        (io.StringIO -> TerminalStream)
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


def _git_env(home: Path) -> dict[str, str]:
    """
        Environment of the git commands of a test: the process environment without any GIT_* variable, a temporary
        HOME and no global or system configuration, so that no setting, template or hook of the machine applies.

        Parameters
        ----------
        home : Path
            Temporary HOME.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    env: dict[str, str] = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    return env


def _project(directory: Path) -> tuple[Path, dict[str, str]]:
    """
        A git project with one C file and an environment whose global directory is temporary.

        Parameters
        ----------
        directory : Path
            Temporary directory.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The root and the environment.
    """
    root: Path = directory / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True, env=_git_env(directory))
    (root / "main.c").write_text(CLEAN_MAIN, encoding="utf-8")
    env: dict[str, str] = {"HOME": str(directory / "home"), "JCCS_GLOBAL_DIR": str(directory / "global"), "PATH": os.environ.get("PATH", "")}
    return root.resolve(), env


def _run(argv: list[str], cwd: Path, env: dict[str, str], stdin: str | None = "q\n") -> tuple[int, str, str]:
    """
        Run the entry point; `stdin` is typed on a terminal (`q` quits after the first run).

        Parameters
        ----------
        argv : list[str]
            Command line.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment.
        stdin : str | None
            Lines typed on a terminal, or None for no terminal.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(TerminalStream(stdin) if stdin is not None else io.StringIO(), out, err, env, cwd))
    return code, out.getvalue(), err.getvalue()


def _session(argv: list[str], cwd: Path, env: dict[str, str]):
    """
        A watch session built like `jccs watch` builds it, without the loop.

        Parameters
        ----------
        argv : list[str]
            Flags after `watch`.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment.

        Returns
        ----------
        tuple
            The session, the poller, the settings, and the stdout and stderr streams.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    services: Services = Services(io.StringIO(), out, err, env, cwd)
    session, poller, settings = build_session(ArgumentParser(ROOT_COMMAND).parse(["watch", *argv]), services)
    return session, poller, settings, out, err


class FakePoller:
    """
        Poller returning scripted snapshots (the last one repeats).
    """

    def __init__(self, snapshots: list[dict]) -> None:
        """
            Keep the snapshots.

            Parameters
            ----------
            snapshots : list[dict]
                Snapshots, in order.

            Returns
            ----------
            None
                Nothing.
        """
        self.snapshots: list[dict] = snapshots

    def snapshot(self) -> dict:
        """
            Next snapshot.

            Returns
            ----------
            dict
                The snapshot.
        """
        return self.snapshots.pop(0) if len(self.snapshots) > 1 else self.snapshots[0]


class FakeKeyboard:
    """
        Keyboard that asks to quit after a number of waits, and to run again at chosen waits.
    """

    def __init__(self, quit_after: int, rerun_at: tuple[int, ...] = ()) -> None:
        """
            Set the number of waits before quitting.

            Parameters
            ----------
            quit_after : int
                Waits before quitting.
            rerun_at : tuple[int, ...]
                Waits (1-based) that return RERUN.

            Returns
            ----------
            None
                Nothing.
        """
        self.waits: int = 0
        self.quit_after: int = quit_after
        self.rerun_at: tuple[int, ...] = rerun_at

    def wait(self, timeout: float) -> WatchKey:
        """
            Count a wait.

            Parameters
            ----------
            timeout : float
                Ignored.

            Returns
            ----------
            WatchKey
                QUIT once the waits are used up, RERUN at the chosen waits, else NONE.
        """
        self.waits += 1
        if self.waits > self.quit_after:
            return WatchKey.QUIT
        return WatchKey.RERUN if self.waits in self.rerun_at else WatchKey.NONE


class FakeSession:
    """
        Session recording the changed paths of each run.
    """

    def __init__(self) -> None:
        """
            No run yet.

            Returns
            ----------
            None
                Nothing.
        """
        self.runs: list[tuple[str, ...]] = []

    def run(self, changed: tuple[str, ...] = ()) -> None:
        """
            Record a run.

            Parameters
            ----------
            changed : tuple[str, ...]
                Changed paths.

            Returns
            ----------
            None
                Nothing.
        """
        self.runs.append(changed)


def JT_watch_first_run_and_quit() -> None:
    """
        `jccs watch` runs a check at once, shows the header, the report and `New: 0  Fixed: 0  (first run)`, and stops
        with exit 0 on `q` + Enter; on a non-terminal stdout there is no ANSI sequence and no footer; `-f json` prints
        one run line and a stop line; `r` + Enter runs again without a change; watch never records the history.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, err = _run(["watch", "--interval", "0.1"], root, env)
        Assertion.eq(code, 0, f"exit: {err}")
        Assertion(out.startswith("jccs watch  " + str(root) + "  run #1  "), out)
        Assertion("Result: FAILED" in out and "New: 0  Fixed: 0  (first run)" in out, out)
        Assertion("\x1b[" not in out and "q + Enter" not in out, "no ANSI and no footer off a terminal")
        Assertion((root / ".JCCS" / "status").is_file(), "status file written")
        Assertion(not (Path(directory) / "global" / HISTORY_FILE_NAME).exists(), "no history")
        code, out, _ = _run(["watch", "-f", "json"], root, env)
        lines: list[dict] = [json.loads(line) for line in out.splitlines()]
        Assertion.eq([line["kind"] for line in lines], ["run", "stop"], "JSON lines")
        Assertion(lines[0]["exit_code"] == 84 and lines[0]["changed"] == [] and "summary" in lines[0]["report"], f"run line: {lines[0]}")
        Assertion.eq(lines[1]["runs"], 1, "stop line")
        code, out, _ = _run(["watch", "-f", "json", "--interval", "0.1"], root, env, stdin="r\nq\n")
        lines = [json.loads(line) for line in out.splitlines()]
        Assertion.eq(([line["kind"] for line in lines], lines[1]["changed"], lines[-1]["runs"]), (["run", "run", "stop"], [], 2), "r + Enter runs again (WATCH-16)")
        code, out, _ = _run(["watch", "--group-by", "severity"], root, env)
        Assertion(code == 0 and "\nminor (1)\n  main.c:1:1 [C-G1:c_header]" in out, f"--group-by applies to every run: {out}")
        code, out, _ = _run(["watch", "-s", "--summary-only"], root, env)
        Assertion(code == 0 and "Result: FAILED" in out and "  main.c" not in out, f"check display flags apply: {out}")


def JT_watch_refusals() -> None:
    """
        Usage errors exit 2 (W1, W2, W3, W4, W5, W18, reserved flags, report formats other than text and json), an
        invalid config at start exits 3 (W14), a missing root exits 4 (W16).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        usage: list[list[str]] = [
            ["watch", "--interval", "20"], ["watch", "--interval", "abc"], ["watch", "--debounce", "6"],
            ["watch", "--fix"], ["watch", "--ci"], ["watch", "-o", "out.txt"], ["watch", "--exit-zero"],
            ["watch", "-f", "sarif"], ["watch", "-f", "junit"], ["watch", "--notify-on", "new"], ["watch", "--on-change", " "],
            ["watch", "--strict", "--fail-on", "major"], ["watch", "--group-by", "rule", "-f", "json"], ["watch", "--top", "0"], ["watch", "--top", "2", "--summary-only"],
            ["watch", "--cache", "c", "--no-cache"], ["watch", "--explain", "--summary-only"],
        ]
        for argv in usage:
            Assertion.eq(_run(argv, root, env)[0], int(ExitCode.USAGE), f"{argv}")
        Assertion.eq(_run(["watch", "-r", "missing"], root, env)[0], int(ExitCode.ENVIRONMENT), "missing root")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = never\n", encoding="utf-8")
        Assertion.eq(_run(["watch"], root, env)[0], int(ExitCode.CONFIG), "invalid config at start")


def JT_watch_parallel() -> None:
    """
        `jccs watch` accepts the `--parallel` flag of `check`: each run gets the worker count (None for auto, the
        default), the run log records it, and `--parallel 0` exits 2.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        for argv, expected in (([], None), (["--parallel", "auto"], None), (["-p", "3"], 3)):
            session, _, _, _, _ = _session(argv, root, env)
            Assertion.eq(session.options().parallel, expected, f"{argv} worker count")
        (root / ".JCCS").mkdir(exist_ok=True)
        code, out, err = _run(["watch", "--parallel", "2"], root, env)
        Assertion(code == 0 and "Result: FAILED" in out, f"--parallel 2: {code} {err}")
        logs: list[Path] = list((root / ".JCCS" / "logs").glob("*.jar-log"))
        Assertion(any("(workers: 2)" in log.read_text(encoding="utf-8") for log in logs), "worker count missing from the run log")
        code, _, err = _run(["watch", "--parallel", "0"], root, env)
        Assertion(code == int(ExitCode.USAGE) and "expected a number >= 1 or auto" in err, f"--parallel 0: {err}")


def JT_watch_settings_precedence() -> None:
    """
        Watch settings come from the flag, else the project `[watch]`, else the global `[watch]`, else the default.

        Returns
        ----------
        None
            Nothing.
    """
    def flags(*argv: str):
        return ArgumentParser(ROOT_COMMAND).parse(["watch", *argv]).command

    project: WatchConfig = WatchConfig(interval=2.0, clear=False, notify=True)
    global_config: WatchConfig = WatchConfig(interval=3.0, debounce=1.0, notify_on="always")
    merged = watch_settings(flags(), project, global_config)
    Assertion.eq((merged.interval, merged.debounce, merged.clear, merged.notify, merged.notify_on), (2.0, 1.0, False, True, NotifyOn.ALWAYS), "project then global")
    merged = watch_settings(flags("--interval", "0.3", "--notify-on", "new"), project, global_config)
    Assertion.eq((merged.interval, merged.notify_on), (0.3, NotifyOn.NEW), "flags win")
    merged = watch_settings(flags(), WatchConfig(), WatchConfig())
    Assertion.eq((merged.interval, merged.debounce, merged.clear, merged.notify, merged.notify_on), (0.5, 0.2, True, False, NotifyOn.CHANGE), "defaults")


def JT_watch_session_runs() -> None:
    """
        Across runs a session counts new and fixed shown findings against the previous successful run, shows an error
        run (invalid config after start) without stopping and recovers from it, rewrites the `--report` files, and runs
        `--on-change` with JCCS_EXIT, JCCS_COUNTED, JCCS_NEW and JCCS_FIXED (not after an error run).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        hook: str = "echo \"$JCCS_EXIT $JCCS_COUNTED $JCCS_NEW $JCCS_FIXED\" >> hook.log"
        session, _, _, out, err = _session(["--report", "json:report.json", "--on-change", hook], root, env)
        first = session.run()
        Assertion(first.report is not None and first.new == 0 and first.number == 1, "first run")
        (root / "main.c").write_text(CLEAN_MAIN + "void helper(){}\n", encoding="utf-8")
        second = session.run(("main.c",))
        Assertion(second.new > 0 and second.fixed == 0, f"new findings: {second.new}")
        Assertion("New: " + str(second.new) + "  Fixed: 0\n" in out.getvalue(), "New/Fixed line")
        written: dict = json.loads((root / "report.json").read_text(encoding="utf-8"))
        Assertion.eq(written["summary"]["counted"], second.report.outcome.counted, "report rewritten after the run")
        config: Path = root / ".JCCS" / "jccs.ini"
        saved: str = config.read_text(encoding="utf-8")
        config.write_text("[jccs]\nfail_on = never\n", encoding="utf-8")
        broken = session.run((".JCCS/jccs.ini",))
        Assertion(broken.report is None and broken.exit_code is ExitCode.CONFIG, "error run")
        Assertion("error: " in out.getvalue() and "waiting for a change..." in out.getvalue(), "error frame")
        config.write_text(saved, encoding="utf-8")
        (root / "main.c").write_text(CLEAN_MAIN, encoding="utf-8")
        fixed = session.run(("main.c",))
        Assertion(fixed.fixed == second.new and fixed.new == 0, f"fixed against the last successful run: {fixed.fixed}")
        lines: list[str] = (root / "hook.log").read_text(encoding="utf-8").splitlines()
        Assertion.eq(len(lines), 3, f"hook not run after the error run: {lines}")
        Assertion(lines[1].startswith("84 ") and lines[1].endswith(f" {second.new} 0"), f"hook variables: {lines[1]}")
        session.stop()
        Assertion(err.getvalue() == "", f"no warning: {err.getvalue()}")


def JT_watch_poller_addon_kinds() -> None:
    """
        With the file kinds of the project's addons, the poller sees the files of an addon language too (a `.smp` file
        of a fake addon), still ignores other files, and follows a `[files]` entry; without them only vanilla kinds.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import GLOB_STRENGTH
    from sources.languages.kinds import VANILLA_KINDS, Claim, KindRegistry, KindSpec

    with tempfile.TemporaryDirectory() as directory:
        root, _ = _project(Path(directory))
        (root / "tool.smp").write_text("x\n", encoding="utf-8")
        (root / "notes.txt").write_text("x\n", encoding="utf-8")
        (root / "data.inc").write_text("x\n", encoding="utf-8")
        kinds: KindRegistry = KindRegistry((*VANILLA_KINDS, KindSpec("sample:source", "sample", "Sample source", (Claim("*.smp", GLOB_STRENGTH),), "sample")))
        polled = Poller(root=root, kinds=kinds, file_kinds=(("*.inc", "sample"),)).snapshot()
        Assertion(str(root / "tool.smp") in polled and str(root / "main.c") in polled, f"addon file not polled: {sorted(polled)}")
        Assertion(str(root / "data.inc") in polled and str(root / "notes.txt") not in polled, f"[files] entry or other file: {sorted(polled)}")
        vanilla = Poller(root=root).snapshot()
        Assertion(str(root / "tool.smp") not in vanilla and str(root / "main.c") in vanilla, f"vanilla poller: {sorted(vanilla)}")


def JT_watch_poller_shebang_files() -> None:
    """
        A file without extension whose first line is the shebang a language claims is polled (plan 36, POLISH-05); a
        file without extension and without that shebang, and a file with an extension, are not read for it.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import GLOB_STRENGTH, SHEBANG_STRENGTH
    from sources.languages.kinds import VANILLA_KINDS, Claim, KindRegistry, KindSpec

    with tempfile.TemporaryDirectory() as directory:
        root, _ = _project(Path(directory))
        (root / "bin").mkdir()
        (root / "bin" / "tool").write_text("#!/usr/bin/env sample\nx\n", encoding="utf-8")
        (root / "bin" / "other").write_text("#!/bin/sh\nx\n", encoding="utf-8")
        (root / "bin" / "run.sh").write_text("#!/usr/bin/env sample\nx\n", encoding="utf-8")
        claims: tuple[Claim, ...] = (Claim("*.smp", GLOB_STRENGTH), Claim("sample", SHEBANG_STRENGTH))
        kinds: KindRegistry = KindRegistry((*VANILLA_KINDS, KindSpec("sample:source", "sample", "Sample source", claims, "sample")))
        polled = Poller(root=root, kinds=kinds).snapshot()
        Assertion(str(root / "bin" / "tool") in polled, f"shebang file not polled: {sorted(polled)}")
        Assertion(str(root / "bin" / "other") not in polled and str(root / "bin" / "run.sh") not in polled, f"other files polled: {sorted(polled)}")


def JT_watch_poller_and_loop() -> None:
    """
        The poller sees modified, added and removed source files and config inputs, ignores hidden directories,
        excluded directories and files of other kinds; the loop debounces a burst of changes into one run with every
        changed path, and returns on quit.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, _ = _project(Path(directory))
        (root / "vendor").mkdir()
        (root / "vendor" / "lib.c").write_text("int x;\n", encoding="utf-8")
        (root / "notes.txt").write_text("x\n", encoding="utf-8")
        config: Path = root / ".JCCS" / "jccs.ini"
        poller: Poller = Poller(root=root, exclude=("vendor",), inputs=(config,))
        before = poller.snapshot()
        Assertion(str(root / "main.c") in before and str(root / "vendor" / "lib.c") not in before and str(root / "notes.txt") not in before, f"{sorted(before)}")
        Assertion.eq(before[str(config)], (-1, -1), "absent config input")
        time.sleep(0.01)
        (root / "main.c").write_text(CLEAN_MAIN + "\n", encoding="utf-8")
        (root / "new.h").write_text("#pragma once\n", encoding="utf-8")
        (root / ".git" / "x.c").write_text("x\n", encoding="utf-8")
        config.parent.mkdir(exist_ok=True)
        config.write_text("[jccs]\n", encoding="utf-8")
        Assertion.eq(changed_paths(before, poller.snapshot(), root), [".JCCS/jccs.ini", "main.c", "new.h"], "changes")

    root = Path("/p")
    a, b, c = {"/p/a.c": (1, 1)}, {"/p/a.c": (2, 1)}, {"/p/a.c": (2, 1), "/p/b.c": (1, 1)}
    session = FakeSession()
    watch_loop(FakePoller([a, b, c, c, c, c]), session, FakeKeyboard(5), root, 0.1, 0.1)
    Assertion.eq(session.runs, [("a.c", "b.c")], "burst debounced into one run")
    session = FakeSession()
    watch_loop(FakePoller([a]), session, FakeKeyboard(3), root, 0.1, 0.1)
    Assertion.eq(session.runs, [], "no change, no run")
    session = FakeSession()
    watch_loop(FakePoller([a]), session, FakeKeyboard(3, rerun_at=(2,)), root, 0.1, 0.1)
    Assertion.eq(session.runs, [()], "r + Enter runs without a change (WATCH-16)")
    session = FakeSession()
    watch_loop(FakePoller([a, b, b, b]), session, FakeKeyboard(3, rerun_at=(2,)), root, 0.1, 0.1)
    Assertion.eq(session.runs, [("a.c",)], "r + Enter during a debounce runs with the paths changed so far, once")
    Assertion.eq([key_of(line) for line in ("r\n", " RUN ", "q\n", "quit", "x", "")],
                 [WatchKey.RERUN, WatchKey.RERUN, WatchKey.QUIT, WatchKey.QUIT, WatchKey.NONE, WatchKey.NONE], "typed lines")


def JT_watch_notifications() -> None:
    """
        Notification backend selection, command lines, the `--notify-on` table, the rate limit and the shutdown after
        three failures.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(select_backend({}, lambda name: "/usr/bin/" + name), (None, "no D-Bus session bus"), "no bus")
    bus: dict[str, str] = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/x"}
    Assertion.eq(select_backend(bus, lambda name: "/usr/bin/" + name)[0], BACKEND_NOTIFY_SEND, "notify-send first")
    Assertion.eq(select_backend(bus, lambda name: "/usr/bin/gdbus" if name == "gdbus" else None)[0], BACKEND_GDBUS, "gdbus second")
    Assertion.eq(select_backend(bus, lambda name: None), (None, "neither notify-send nor gdbus found"), "none")
    command: list[str] = notification_command(BACKEND_NOTIFY_SEND, "JCCS: p", "1 new - 3 findings (FAILED)", True)
    Assertion.eq(command[:3], ["notify-send", "--app-name=jccs", "--urgency=critical"], "notify-send command")
    Assertion("'it\\'s'" in notification_command(BACKEND_GDBUS, "it's", "b", False), "gdbus quoting")
    p, more, fewer = frozenset({"a"}), frozenset({"a", "b"}), frozenset()
    cases: list[tuple[NotifyOn, bool, frozenset | None, frozenset | None, bool, bool, bool]] = [
        (NotifyOn.CHANGE, True, None, p, False, False, False),
        (NotifyOn.ALWAYS, True, None, p, False, False, True),
        (NotifyOn.CHANGE, False, p, p, False, False, False),
        (NotifyOn.CHANGE, False, p, more, False, False, True),
        (NotifyOn.NEW, False, p, more, False, False, True),
        (NotifyOn.CHANGE, False, p, fewer, False, False, True),
        (NotifyOn.NEW, False, p, fewer, False, False, False),
        (NotifyOn.CHANGE, False, p, None, False, True, True),
        (NotifyOn.NEW, False, p, None, False, True, False),
        (NotifyOn.CHANGE, False, p, p, True, False, True),
        (NotifyOn.NEW, False, p, more, True, False, True),
    ]
    for mode, first, before, after, was_error, is_error, expected in cases:
        Assertion.eq(should_notify(mode, first, before, after, was_error, is_error), expected, f"{mode} {before} -> {after} error {was_error}->{is_error}")
    now: list[float] = [0.0]
    calls: list[list[str]] = []

    def runner(command: list[str], **_: object) -> subprocess.CompletedProcess:
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, b"", b"no daemon\n")

    notifier: Notifier = Notifier(BACKEND_NOTIFY_SEND, runner=runner, clock=lambda: now[0])
    Assertion.eq(notifier.send("t", "b", False), ["notification failed: no daemon"], "failure warned")
    Assertion.eq(notifier.send("t", "b", False), [], "dropped inside the 2 s window")
    for moment in (3.0, 6.0):
        now[0] = moment
        warnings: list[str] = notifier.send("t", "b", False)
    Assertion(not notifier.enabled and len(warnings) == 2 and len(calls) == 3, f"off after three failures: {warnings}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs watch` (sources/watch/, sources/integrations/notify/, sources/subcommands/watch/).
JTT_JCCS_APPLICATION_Watch: JarTest = JarTest()
JTT_JCCS_APPLICATION_Watch.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Watch.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Watch))
