import io
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.constants import NOTICE_FILE_NAME
from sources.errors.environment import ProjectEnvironmentError
from sources.integrations.update.installers import InstallTarget
from sources.integrations.update.notice import LOCK_FILE_NAME, notice_text, record_check, start_check
from sources.integrations.update.state import UpdateState, load_state, save_state, state_directory
from sources.services import Services
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Update import _fetcher
from tests.JT.helpers import suite_exit_code


# Time of the tests (close to the clock: the lock is aged with the file time).
NOW: datetime = datetime.now(timezone.utc).replace(microsecond=0)


class Terminal(io.StringIO):
    """
        In-memory stream that claims to be a terminal.
        (io.StringIO -> Terminal)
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


def _environment(root: Path) -> dict[str, str]:
    """
        A scratch environment: home, state home, global folder and the real PATH.

        Parameters
        ----------
        root : Path
            Scratch folder.

        Returns
        ----------
        dict[str, str]
            The environment.
    """
    (root / "home").mkdir(exist_ok=True)
    return {"HOME": str(root / "home"), "XDG_STATE_HOME": str(root / "state"), "JCCS_GLOBAL_DIR": str(root / "global"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "SHELL": "/bin/bash"}


def _session(root: Path, answer: str = "", started: list[list[str]] | None = None, terminal: bool = True) -> tuple[Services, io.StringIO]:
    """
        Services of a user session in a scratch folder, with a recorder instead of the detached check.

        Parameters
        ----------
        root : Path
            Scratch folder (also the working directory).
        answer : str
            What the user types.
        started : list[list[str]] | None
            Receives the argv of each check started.
        terminal : bool
            Whether stdin and stderr are terminals.

        Returns
        ----------
        tuple[Services, io.StringIO]
            The services and their stderr.
    """
    stderr: io.StringIO = Terminal() if terminal else io.StringIO()
    stdin: io.StringIO = Terminal(answer) if terminal else io.StringIO(answer)
    record: list[list[str]] = started if started is not None else []
    services: Services = Services(stdin, io.StringIO(), stderr, _environment(root), root, addon_candidates=(), user_session=True,
                                  update_starter=lambda argv, env: record.append(list(argv)))
    return services, stderr


def JT_notice_start_check_rules() -> None:
    """
        A check starts when none ran or the last one is a day old, takes the lock, and never starts without a terminal,
        under CI, with `JCCS_NO_UPDATE_CHECK=1`, with `[update] check = false`, for a pinned version, while the lock is
        held, nor twice in a day.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        env: dict[str, str] = _environment(Path(directory))
        started: list[Any] = []

        def starter(argv: Any, environment: Any) -> None:
            started.append(argv)

        Assertion(start_check(env, interactive=True, enabled=True, now=NOW, starter=starter), "first check not started")
        Assertion((state_directory(env) / LOCK_FILE_NAME).exists() and len(started) == 1, "lock not taken")
        Assertion(not start_check(env, interactive=True, enabled=True, now=NOW, starter=starter), "second check while the lock is held")
        (state_directory(env) / LOCK_FILE_NAME).unlink()
        state: UpdateState = load_state(state_directory(env))
        state.last_check = (NOW - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        save_state(state_directory(env), state)
        Assertion(not start_check(env, interactive=True, enabled=True, now=NOW, starter=starter), "check twice in a day")
        Assertion(start_check(env, interactive=True, enabled=True, now=NOW + timedelta(days=1), starter=starter), "check after a day")
        (state_directory(env) / LOCK_FILE_NAME).unlink()
        later: datetime = NOW + timedelta(days=5)
        for label, environment, interactive, enabled in (("no terminal", env, False, True), ("CI", {**env, "CI": "true"}, True, True),
                                                          ("variable", {**env, "JCCS_NO_UPDATE_CHECK": "1"}, True, True), ("setting", env, True, False)):
            Assertion(not start_check(environment, interactive=interactive, enabled=enabled, now=later, starter=starter), f"started with {label}")
        state = load_state(state_directory(env))
        state.pinned = "3.7.0"
        save_state(state_directory(env), state)
        Assertion(not start_check(env, interactive=True, enabled=True, now=later, starter=starter), "started for a pinned version")


def JT_notice_record_check() -> None:
    """
        The background check records the latest stable release, the running version and the time, writes the notice
        file for a newer release, removes it when up to date, keeps the last result on a network failure and releases
        the lock.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        env: dict[str, str] = _environment(Path(directory))
        target: InstallTarget = InstallTarget("pypi", "pip", Path(directory))
        state_directory(env).mkdir(parents=True)
        (state_directory(env) / LOCK_FILE_NAME).write_text("", encoding="utf-8")
        Assertion.eq(record_check(env, fetch=_fetcher(), target=target, now=NOW, current="2.0.0"), "2.1.0", "latest stable")
        state: UpdateState = load_state(state_directory(env))
        Assertion.eq((state.last_check, state.latest, state.checked_version), (NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "2.1.0", "2.0.0"), "state keys")
        notice: Path = state_directory(env) / NOTICE_FILE_NAME
        Assertion.eq(notice.read_text(encoding="utf-8"), notice_text("2.0.0", "2.1.0") + "\n", "notice file")
        Assertion(not (state_directory(env) / LOCK_FILE_NAME).exists(), "lock kept")
        Assertion.eq(json.loads((state_directory(env) / "update.json").read_text(encoding="utf-8"))["schema_version"], 2, "state schema")

        def offline(url: str) -> bytes:
            raise ProjectEnvironmentError("Cannot download: offline.")

        Assertion(record_check(env, fetch=offline, target=target, now=NOW + timedelta(days=1), current="2.0.0") is None, "offline result")
        state = load_state(state_directory(env))
        Assertion(state.last_check == (NOW + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ") and state.latest == "2.1.0" and notice.exists(), "failure kept the last result")
        record_check(env, fetch=_fetcher(), target=target, now=NOW, current="2.1.0")
        Assertion(not notice.exists(), "notice kept once up to date")
        Assertion.eq(notice_text("3.8.0", "3.9.0"), "jccs 3.9.0 is available (you have 3.8.0): run jccs update", "notice text")


def JT_notice_first_question() -> None:
    """
        The first command run in a terminal asks once, after its output: yes writes the block of the login shell and
        stores `notice = shell`; no stores `notice = output`; nothing is asked without a terminal, nor by `prompt`,
        nor with `--ci` or a JSON output; every terminal command starts the check through the session starter.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        quiet, stderr = _session(root, terminal=False)
        main(["info", "--author"], quiet)
        Assertion("[Y/n]" not in stderr.getvalue() and not (root / "global" / "config.ini").exists(), "asked without a terminal")
        started: list[list[str]] = []
        for argv in (["prompt", "--status"], ["--ci", "info"]):
            services, stderr = _session(root, started=started)
            main(argv, services)
            Assertion("[Y/n]" not in stderr.getvalue() and not started, f"asked or checked for {argv}")
        services, stderr = _session(root, started=started)
        main(["info", "--json"], services)
        Assertion("[Y/n]" not in stderr.getvalue(), "asked for a JSON output")
        services, stderr = _session(root, "\n", started)
        main(["info", "--author"], services)
        Assertion("Show a line in new terminals when a JCCS update is available? [Y/n]" in stderr.getvalue(), f"question: {stderr.getvalue()!r}")
        config: str = (root / "global" / "config.ini").read_text(encoding="utf-8")
        Assertion("[update]" in config and "notice = shell" in config, f"answer stored: {config}")
        Assertion("# >>> jccs update notice >>>" in (root / "home" / ".bashrc").read_text(encoding="utf-8"), "bash block")
        Assertion(started and started[0][:2][1] == "-I", f"check started: {started}")
        services, stderr = _session(root, "n\n")
        main(["info", "--author"], services)
        Assertion("[Y/n]" not in stderr.getvalue(), "asked twice")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        services, stderr = _session(root, "n\n")
        main(["info", "--author"], services)
        Assertion("notice = output" in (root / "global" / "config.ini").read_text(encoding="utf-8"), "no answer stored")
        Assertion(not (root / "home" / ".bashrc").exists(), "block written after no")


def JT_notice_output_line() -> None:
    """
        With `notice = output` and a newer release known, the end of a terminal command prints one dim line, at most
        once a day; never with `notice = shell` or `off`, a pinned version, `-s`, a JSON output or `jccs watch`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        (root / "global").mkdir()
        (root / "global" / "config.ini").write_text("[update]\nnotice = output\n", encoding="utf-8")
        env: dict[str, str] = _environment(root)
        state: UpdateState = UpdateState(latest="99.0.0", last_check=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        save_state(state_directory(env), state)
        services, stderr = _session(root)
        main(["info", "--author"], services)
        Assertion("jccs: notice: jccs 99.0.0 is available" in stderr.getvalue(), f"line: {stderr.getvalue()!r}")
        services, stderr = _session(root)
        main(["info", "--author"], services)
        Assertion("notice" not in stderr.getvalue(), "line twice in a day")
        state = load_state(state_directory(env))
        state.last_notice = None
        save_state(state_directory(env), state)
        services, stderr = _session(root)
        main(["--no-color", "info", "--author"], services)
        Assertion("jccs: notice:" in stderr.getvalue() and "\x1b[" not in stderr.getvalue(), f"--no-color line: {stderr.getvalue()!r}")
        state = load_state(state_directory(env))
        state.last_notice = None
        save_state(state_directory(env), state)
        for argv in (["info", "--json"], ["-s", "info"], ["watch", "--help"]):
            services, stderr = _session(root)
            main(argv, services)
            Assertion("jccs: notice:" not in stderr.getvalue(), f"line with {argv}")
        for value in ("shell", "off"):
            (root / "global" / "config.ini").write_text(f"[update]\nnotice = {value}\n", encoding="utf-8")
            services, stderr = _session(root)
            main(["info", "--author"], services)
            Assertion("jccs: notice:" not in stderr.getvalue(), f"line with notice = {value}")
        (root / "global" / "config.ini").write_text("[update]\nnotice = output\n", encoding="utf-8")
        state = load_state(state_directory(env))
        state.pinned = "3.7.0"
        save_state(state_directory(env), state)
        services, stderr = _session(root)
        main(["info", "--author"], services)
        Assertion("jccs: notice:" not in stderr.getvalue(), "line for a pinned version")


def JT_notice_variable_turns_everything_off() -> None:
    """
        `JCCS_NO_UPDATE_CHECK=1` (also given to the child processes of `jccs ui`) turns off the check, the question and
        the notice line of the process.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        started: list[list[str]] = []
        services, stderr = _session(root, "\n", started)
        services = Services(services.stdin, services.stdout, stderr, {**services.env, "JCCS_NO_UPDATE_CHECK": "1"}, root, addon_candidates=(),
                            user_session=True, update_starter=services.update_starter)
        main(["info", "--author"], services)
        Assertion(not started and "[Y/n]" not in stderr.getvalue() and not (root / "global" / "config.ini").exists(), "variable ignored")


def JT_notice_tests_never_check() -> None:
    """
        Services that are not those of a user session (every test helper) never start a check nor ask anything.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        started: list[Any] = []
        services: Services = Services(Terminal(), io.StringIO(), Terminal(), _environment(root), root, addon_candidates=(),
                                      update_starter=lambda argv, env: started.append(argv))
        main(["info", "--author"], services)
        Assertion(not started and "[Y/n]" not in services.stderr.getvalue(), "a test run checked or asked")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the update notice (plan 35): background check, notice file, first-call question, notice line.
JTT_JCCS_APPLICATION_UpdateNotice: JarTest = JarTest()
JTT_JCCS_APPLICATION_UpdateNotice.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_UpdateNotice.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_UpdateNotice))
