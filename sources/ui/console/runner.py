import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sources.cli.completion import CommandCompletion, collect_commands
from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import PROGRAM_NAME, RELOAD_HISTORY, RELOAD_INSTALL, RELOAD_PROJECT, RELOAD_REPORT, ROOT_COMMAND
from sources.enums import ExitCode
from sources.errors.base import JccsError
from sources.errors.ui import ConsoleRefused
from sources.ui.jobs import JobContext, JobKind, JobResult, JobSpec, LockGroup


# Console history kept across sessions (ui/01 section 8).
CONSOLE_HISTORY_KEPT: int = 200

# Commands that run in a child interpreter (ui/02 UIJ-02).
CHILD_COMMANDS: frozenset[str] = frozenset({"test", "update"})

# `rule` flags that write a file (ui/02 section 3).
RULE_WRITE_FLAGS: tuple[str, ...] = ("set", "enable", "disable", "create", "delete", "reset", "duplicate", "import_rule")



@dataclass(frozen=True, slots=True)
class ConsoleCommand:
    """
        A console line after parsing (ui/01 section 8).
        (dataclass)

        Attributes
        ----------
        line : str
            The line as typed.
        argv : tuple[str, ...]
            Arguments without the program name.
        kind : JobKind
            Kind of the command.
        group : LockGroup
            Lock group of the command.
        child : bool
            Whether it runs in a child interpreter.
        reloads : frozenset[str]
            What the app reloads after it.
        title : str
            Title of the job.
    """

    line: str
    argv: tuple[str, ...]
    kind: JobKind
    group: LockGroup
    child: bool
    reloads: frozenset[str]
    title: str


def split_line(line: str) -> tuple[str, ...]:
    """
        Words of a console line, without a leading `jccs`.

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        tuple[str, ...]
            The words.

        Raises
        ----------
        ConsoleRefused
            Unbalanced quotes.
    """
    try:
        words: list[str] = shlex.split(line)
    except ValueError as error:
        raise ConsoleRefused(f"Cannot read the line: {error}.") from error
    if words and words[0] == PROGRAM_NAME:
        words = words[1:]
    return tuple(words)


def _called(arguments: ParsedArguments, name: str) -> bool:
    """
        Whether a flag of the selected command is called (False when the command has no such flag).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed line.
        name : str
            Flag name.

        Returns
        ----------
        bool
            True when called.
    """
    return name in arguments.command and arguments.command[name].is_called


def classify(argv: Sequence[str]) -> tuple[JobKind, LockGroup, frozenset[str]]:
    """
        Kind, lock group and reloads of a jccs command line (ui/02 sections 3, 4 and 7). A line that does not parse
        is a read: it only prints its usage error.

        Parameters
        ----------
        argv : Sequence[str]
            Arguments without the program name.

        Returns
        ----------
        tuple[JobKind, LockGroup, frozenset[str]]
            The kind, the group and the reload tags.
    """
    try:
        arguments: ParsedArguments = ArgumentParser(ROOT_COMMAND).parse(list(argv))
    except JccsError:
        return JobKind.READ, LockGroup.FREE, frozenset()
    if arguments.value("help") or arguments.value("usage"):
        return JobKind.READ, LockGroup.FREE, frozenset()
    root = arguments.root
    if any(root[name].is_called for name in ("clean", "clean_all", "restore", "clean_backups")):
        return JobKind.MAINTENANCE, LockGroup.WRITE, frozenset({RELOAD_PROJECT, RELOAD_REPORT})
    command: str = arguments.path[0] if arguments.path else ""
    if command == "check":
        if _called(arguments, "rollback"):
            return JobKind.ROLLBACK, LockGroup.WRITE, frozenset({RELOAD_REPORT})
        if _called(arguments, "fix"):
            if _called(arguments, "diff"):
                return JobKind.FIX, LockGroup.FREE, frozenset()
            return JobKind.FIX, LockGroup.WRITE, frozenset({RELOAD_REPORT})
        return JobKind.CHECK, LockGroup.ANALYSIS, frozenset({RELOAD_REPORT, RELOAD_HISTORY})
    if command == "format":
        if _called(arguments, "check") or _called(arguments, "diff") or _called(arguments, "stdin"):
            return JobKind.FIX, LockGroup.FREE, frozenset()
        return JobKind.FIX, LockGroup.WRITE, frozenset({RELOAD_REPORT})
    if command == "watch":
        return JobKind.LIVE, LockGroup.FREE, frozenset()
    if command == "rule":
        if any(_called(arguments, name) for name in RULE_WRITE_FLAGS):
            return JobKind.CONFIG_WRITE, LockGroup.WRITE, frozenset({RELOAD_PROJECT, RELOAD_REPORT})
        return JobKind.READ, LockGroup.FREE, frozenset()
    if command == "init":
        if _called(arguments, "list_presets") or _called(arguments, "dry_run"):
            return JobKind.READ, LockGroup.FREE, frozenset()
        return JobKind.CONFIG_WRITE, LockGroup.WRITE, frozenset({RELOAD_PROJECT, RELOAD_REPORT})
    if command == "history" and _called(arguments, "forget"):
        return JobKind.MAINTENANCE, LockGroup.WRITE, frozenset({RELOAD_HISTORY})
    if command == "doctor":
        if _called(arguments, "fix"):
            return JobKind.DOCTOR, LockGroup.WRITE, frozenset({RELOAD_PROJECT})
        return JobKind.DOCTOR, LockGroup.FREE, frozenset()
    if command == "test":
        return JobKind.SELFTEST, LockGroup.FREE, frozenset()
    if command == "update":
        if _called(arguments, "check") or _called(arguments, "notes"):
            return JobKind.READ, LockGroup.FREE, frozenset()
        return JobKind.UPDATE, LockGroup.INSTALL, frozenset({RELOAD_INSTALL})
    return JobKind.READ, LockGroup.FREE, frozenset()


def parse_console_line(line: str) -> ConsoleCommand:
    """
        Turn a console line into a command (ui/01 section 8, UIN-05).

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        ConsoleCommand
            The command.

        Raises
        ----------
        ConsoleRefused
            Empty line, bad quoting, or `jccs ui` (ui/10 E101).
    """
    argv: tuple[str, ...] = split_line(line)
    if not argv:
        raise ConsoleRefused("Type a jccs command line, for example: check --summary-only.")
    if argv[0] == "ui":
        raise ConsoleRefused("jccs ui cannot run inside jccs ui.")
    kind, group, reloads = classify(argv)
    child: bool = argv[0] in CHILD_COMMANDS and not (argv[0] == "update" and kind is JobKind.READ)
    return ConsoleCommand(line.strip(), argv, kind, group, child, reloads, f"{PROGRAM_NAME} {shlex.join(argv)}")


def in_process_body(argv: Sequence[str]) -> Callable[[JobContext], JobResult]:
    """
        Job body that runs a command line in the UI process with the job streams (UIC-06): the same entry point as
        the command line, errors printed the same way.

        Parameters
        ----------
        argv : Sequence[str]
            Arguments without the program name.

        Returns
        ----------
        Callable[[JobContext], JobResult]
            The body.
    """
    def body(context: JobContext) -> JobResult:
        from sources.application import main

        code: int = main(list(argv), context.services)
        try:
            return JobResult(ExitCode(code))
        except ValueError:
            return JobResult(ExitCode.INTERNAL)
    return body


def console_spec(command: ConsoleCommand, cwd: Path, body: Callable[[JobContext], JobResult],
                 on_done: Callable[..., None] | None = None) -> JobSpec:
    """
        Job of a console command.

        Parameters
        ----------
        command : ConsoleCommand
            The command.
        cwd : Path
            Working directory (the project root, or the directory `jccs ui` started in).
        body : Callable[[JobContext], JobResult]
            The work (in process or in a child).
        on_done : Callable[..., None] | None
            Called when the job ends.

        Returns
        ----------
        JobSpec
            The job.
    """
    return JobSpec(JobKind.CONSOLE, command.title, command.argv, body, group=command.group, cwd=cwd,
                   interactive=True, on_done=on_done, reloads=command.reloads)


class ConsoleCompleter:
    """
        Completion of console lines from the command specifications, the same data as the shell completion
        (ui/01 section 8).
    """

    def __init__(self) -> None:
        """
            Collect the completion data of every command.

            Returns
            ----------
            None
                Nothing.
        """
        self._commands: dict[str, CommandCompletion] = {command.name: command for command in collect_commands(ROOT_COMMAND)}

    def candidates(self, line: str) -> list[tuple[str, str]]:
        """
            Completions of the last word of a line.

            Parameters
            ----------
            line : str
                The line typed so far.

            Returns
            ----------
            list[tuple[str, str]]
                (word, description) pairs, sorted.
        """
        try:
            words: list[str] = shlex.split(line)
        except ValueError:
            return []
        if line and not line[-1].isspace() and words:
            current: str = words.pop()
        else:
            current = ""
        if words and words[0] == PROGRAM_NAME:
            words = words[1:]
        command: CommandCompletion = self._commands[PROGRAM_NAME]
        for word in words:
            if word in command.subcommands and word in self._commands:
                command = self._commands[word]
        pairs: list[tuple[str, str]] = []
        if not current.startswith("-") and command.name == PROGRAM_NAME:
            pairs.extend((name, description) for name, description in zip(command.subcommands, command.subcommand_descriptions) if name != "ui")
        for flag in command.flags:
            for token in flag.tokens:
                pairs.append((token, flag.description))
        return sorted({(word, text) for word, text in pairs if word.startswith(current)})

    def complete(self, line: str) -> str:
        """
            Line completed with the longest common prefix of the candidates.

            Parameters
            ----------
            line : str
                The line typed so far.

            Returns
            ----------
            str
                The completed line (unchanged when nothing matches).
        """
        candidates: list[tuple[str, str]] = self.candidates(line)
        if not candidates:
            return line
        words: list[str] = [word for word, _ in candidates]
        prefix: str = words[0]
        for word in words[1:]:
            while not word.startswith(prefix):
                prefix = prefix[:-1]
        head: str = line if (not line or line[-1].isspace()) else line[:len(line) - len(line.split()[-1])]
        completed: str = head + prefix
        if len(words) == 1:
            completed += " "
        return completed if len(completed) >= len(line) else line


class ConsoleHistory:
    """
        Lines typed in the console, oldest first, at most CONSOLE_HISTORY_KEPT (ui/01 section 8). Saved in
        `<global>/ui/console-history` when a global directory is writable.
    """

    def __init__(self, path: Path | None) -> None:
        """
            Load the history.

            Parameters
            ----------
            path : Path | None
                History file, None to keep it for the session only.

            Returns
            ----------
            None
                Nothing.
        """
        self._path: Path | None = path
        self.lines: list[str] = []
        if path is not None:
            try:
                self.lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()][-CONSOLE_HISTORY_KEPT:]
            except (OSError, UnicodeDecodeError):
                self.lines = []

    def add(self, line: str) -> None:
        """
            Remember a line (a repeat of the last one is not added) and save the file.

            Parameters
            ----------
            line : str
                The line.

            Returns
            ----------
            None
                Nothing.
        """
        line = line.strip()
        if not line or (self.lines and self.lines[-1] == line):
            return
        self.lines.append(line)
        del self.lines[:-CONSOLE_HISTORY_KEPT]
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        except OSError:
            self._path = None
