import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.cli.completion import collect_commands
from sources.constants import ROOT_COMMAND
from sources.errors.ui import ConsoleRefused
from sources.ui.console.runner import (
    CONSOLE_HISTORY_KEPT,
    ConsoleCompleter,
    ConsoleHistory,
    classify,
    parse_console_line,
)
from sources.ui.jobs import JobKind, LockGroup
from tests.JT.helpers import suite_exit_code


def JT_console_refuses_ui() -> None:
    """
        `ui` cannot run inside the UI (ui/10 E101); an empty line and bad quotes are refused too.

        Returns
        ----------
        None
            Nothing.
    """
    for line in ("ui", "jccs ui --watch", "", "check 'unclosed"):
        try:
            parse_console_line(line)
            refused: bool = False
        except ConsoleRefused:
            refused = True
        Assertion(refused, f"'{line}' was accepted")


def JT_console_leading_program_name() -> None:
    """
        A leading `jccs` is optional.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(parse_console_line("jccs info --version").argv, ("info", "--version"), "leading jccs kept")


def JT_console_groups() -> None:
    """
        Each command gets the kind and lock group of ui/02 sections 3 and 4.

        Returns
        ----------
        None
            Nothing.
    """
    expected: dict[str, tuple[JobKind, LockGroup]] = {
        "check": (JobKind.CHECK, LockGroup.ANALYSIS),
        "check --fix": (JobKind.FIX, LockGroup.WRITE),
        "check --fix --diff": (JobKind.FIX, LockGroup.FREE),
        "check --rollback latest": (JobKind.ROLLBACK, LockGroup.WRITE),
        "rule --enable C-F4": (JobKind.CONFIG_WRITE, LockGroup.WRITE),
        "rule --list": (JobKind.READ, LockGroup.FREE),
        "init --dry-run": (JobKind.READ, LockGroup.FREE),
        "init --preset epitech": (JobKind.CONFIG_WRITE, LockGroup.WRITE),
        "--clean": (JobKind.MAINTENANCE, LockGroup.WRITE),
        "history --forget -y": (JobKind.MAINTENANCE, LockGroup.WRITE),
        "doctor": (JobKind.DOCTOR, LockGroup.FREE),
        "doctor --fix -y": (JobKind.DOCTOR, LockGroup.WRITE),
        "test": (JobKind.SELFTEST, LockGroup.FREE),
        "update --check": (JobKind.READ, LockGroup.FREE),
        "update": (JobKind.UPDATE, LockGroup.INSTALL),
        "watch": (JobKind.LIVE, LockGroup.FREE),
        "check --no-such-flag": (JobKind.READ, LockGroup.FREE),
    }
    for line, (kind, group) in expected.items():
        Assertion.eq(classify(line.split())[:2], (kind, group), line)


def JT_console_children() -> None:
    """
        `test` and `update` run in a child interpreter; `update --check` does not (UIJ-02, UIS-17).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(parse_console_line("test").child, "test not in a child")
    Assertion(parse_console_line("update --pin 2.1.0").child, "update not in a child")
    Assertion(not parse_console_line("update --check").child, "update --check in a child")
    Assertion(not parse_console_line("doctor").child, "doctor in a child")


def JT_console_completion_data() -> None:
    """
        Completion offers the subcommands (without ui) and the flags of the shell completion data.

        Returns
        ----------
        None
            Nothing.
    """
    completer: ConsoleCompleter = ConsoleCompleter()
    words: list[str] = [word for word, _ in completer.candidates("")]
    commands = {command.name: command for command in collect_commands(ROOT_COMMAND)}
    Assertion("check" in words and "ui" not in words, "subcommands")
    check_flags: set[str] = {token for flag in commands["check"].flags for token in flag.tokens}
    Assertion.eq({word for word, _ in completer.candidates("check -")}, {token for token in check_flags if token.startswith("-")}, "check flags")
    Assertion.eq(completer.complete("chec"), "check ", "unique completion")
    Assertion.eq(completer.complete("check --max-e"), "check --max-errors ", "flag completion")


def JT_console_history() -> None:
    """
        The history keeps the last lines, skips repeats and survives a new session.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / "ui" / "console-history"
        history: ConsoleHistory = ConsoleHistory(path)
        for index in range(CONSOLE_HISTORY_KEPT + 5):
            history.add(f"info --version {index}")
        history.add(f"info --version {CONSOLE_HISTORY_KEPT + 4}")
        reloaded: ConsoleHistory = ConsoleHistory(path)
        Assertion.eq(len(reloaded.lines), CONSOLE_HISTORY_KEPT, "kept lines")
        Assertion.eq(reloaded.lines[-1], f"info --version {CONSOLE_HISTORY_KEPT + 4}", "last line")
        Assertion.eq(reloaded.lines[-2], f"info --version {CONSOLE_HISTORY_KEPT + 3}", "repeat of the last line added")
        Assertion.eq(ConsoleHistory(None).lines, [], "session-only history")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/ui/console/runner.py (ui/11 Console, no Textual part).
JTT_JCCS_UI_ConsoleRunner: JarTest = JarTest()
JTT_JCCS_UI_ConsoleRunner.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_ConsoleRunner.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_ConsoleRunner))
