from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sources.constants import (
    GLOBAL_CONFIG_FILE_NAME,
    NO_UPDATE_CHECK_VARIABLE,
    UPDATE_NOTICE_OFF,
    UPDATE_NOTICE_OUTPUT,
    UPDATE_NOTICE_SHELL,
)
from sources.errors.base import JccsError
from sources.services import Services


# Question asked once, at the first command run in a terminal (plan 35, NOTICE-04).
NOTICE_QUESTION: str = "Show a line in new terminals when a JCCS update is available?"

# Commands that never start a check, ask nor print the notice: `update` checks itself, the others print what a shell
# reads.
QUIET_COMMANDS: frozenset[str] = frozenset({"update", "prompt"})

# Commands that start the check but never ask nor print: they own the terminal (`ui`) or redraw it (`watch`).
SCREEN_COMMANDS: frozenset[str] = frozenset({"ui", "watch"})

# Flags after which nothing is asked nor printed: the output is read by a program, or the run is quiet.
QUIET_FLAGS: frozenset[str] = frozenset({
    "--completion", "--help", "-h", "--version", "--ci", "-s", "--silent", "--super-silent", "--extreme-silent", "--stdin", "--json",
    "--plain", "-y", "--yes",
})

# Flags that choose an output format; only `text` lets the notice line print.
FORMAT_FLAGS: frozenset[str] = frozenset({"-f", "--format"})


def command_of(tokens: Sequence[str]) -> str | None:
    """
        Subcommand of a command line: its first word that is not a flag.

        Parameters
        ----------
        tokens : Sequence[str]
            Arguments after the program name.

        Returns
        ----------
        str | None
            The subcommand, or None.
    """
    return next((token for token in tokens if not token.startswith("-")), None)


def quiet_line(tokens: Sequence[str]) -> bool:
    """
        Whether a command line excludes the question and the notice line (QUIET_FLAGS, a non-text format).

        Parameters
        ----------
        tokens : Sequence[str]
            Arguments after the program name.

        Returns
        ----------
        bool
            True when nothing may be asked nor printed.
    """
    for index, token in enumerate(tokens):
        name: str = token.partition("=")[0]
        if name in QUIET_FLAGS:
            return True
        if name in FORMAT_FLAGS:
            value: str = token.partition("=")[2] if "=" in token else (tokens[index + 1] if index + 1 < len(tokens) else "")
            if value != "text":
                return True
    return False


def global_config_path(services: Services) -> Path | None:
    """
        The global config file (`~/.JCCS-global/config.ini`), or None when there is no global directory.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        Path | None
            The path.
    """
    from sources.insights.store import global_directory

    try:
        directory: Path | None = global_directory(services.env)
    except JccsError:
        return None
    return directory / GLOBAL_CONFIG_FILE_NAME if directory is not None else None


def read_global(services: Services) -> Any:
    """
        The global config, or the defaults when it is missing or invalid (its own commands report it).

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        GlobalConfig
            The config.
    """
    from sources.configs.project import GlobalConfig, load_global_config

    try:
        return load_global_config(global_config_path(services))
    except JccsError:
        return GlobalConfig()


def save_notice_choice(services: Services, value: str) -> Path | None:
    """
        Write `[update] notice = <value>` in the global config, creating the folder and the file when missing; the file
        is left unchanged when the result would not load.

        Parameters
        ----------
        services : Services
            Process seams.
        value : str
            `shell`, `output` or `off`.

        Returns
        ----------
        Path | None
            The file written, or None when there is no global directory or it cannot be written.
    """
    from sources.configs.editor import IniEditor
    from sources.configs.project import load_global_config
    from sources.outputs.report import write_atomically

    path: Path | None = global_config_path(services)
    if path is None:
        return None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        original: str = path.read_text(encoding="utf-8") if path.exists() else ""
        editor: IniEditor = IniEditor(original)
        editor.set("update", "notice", value)
        write_atomically(path, editor.text())
        try:
            load_global_config(path)
        except JccsError:
            write_atomically(path, original)
            return None
    except OSError:
        return None
    return path


def apply_choice(services: Services, shell: bool, *, dry_run: bool = False) -> list[Any]:
    """
        Apply an answer: write the shell blocks and store `notice = shell`, or remove them and store
        `notice = output`.

        Parameters
        ----------
        services : Services
            Process seams.
        shell : bool
            Whether the notice shows in new terminals.
        dry_run : bool
            Whether nothing is written.

        Returns
        ----------
        list[BlockChange]
            What was done to each start-up file.

        Raises
        ----------
        OSError
            A start-up file cannot be read or written.
    """
    from sources.setup.notice_block import install_block, remove_block

    changes: list[Any] = install_block(services.env, dry_run=dry_run) if shell else remove_block(services.env, dry_run=dry_run)
    if not dry_run:
        save_notice_choice(services, UPDATE_NOTICE_SHELL if shell else UPDATE_NOTICE_OUTPUT)
    return changes


def describe_changes(changes: Sequence[Any]) -> list[str]:
    """
        One line per start-up file changed or planned (`init`, the first-call question).

        Parameters
        ----------
        changes : Sequence[BlockChange]
            The changes.

        Returns
        ----------
        list[str]
            The lines.
    """
    words: dict[str, str] = {
        "written": "update notice added to", "rewritten": "update notice updated in", "removed": "update notice removed from",
        "planned": "would change", "skipped": "update notice left as is (no end marker) in",
    }
    lines: list[str] = []
    for change in changes:
        if change.action in words:
            backup: str = f" (backup {change.backup.name})" if change.backup is not None else ""
            lines.append(f"{words[change.action]} {change.path}{backup}")
    return lines


def after_command(services: Services, tokens: Sequence[str]) -> None:
    """
        End of every command of the real process (plan 35): start the background update check when it is due
        (NOTICE-01), ask once where the notice shows (NOTICE-04), or print the notice line at most once a day
        (NOTICE-05). `JCCS_NO_UPDATE_CHECK=1` turns all three off (the child processes of `jccs ui` get it). Never
        raises, never waits for the network.

        Parameters
        ----------
        services : Services
            Process seams (`user_session` set).
        tokens : Sequence[str]
            Arguments after the program name.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.integrations.update.notice import CI_VARIABLE, output_notice, start_check

    command: str | None = command_of(tokens)
    if command in QUIET_COMMANDS or "--completion" in tokens or services.env.get(NO_UPDATE_CHECK_VARIABLE) == "1":
        return
    terminal: bool = services.is_tty(services.stdin) or services.is_tty(services.stderr)
    interactive: bool = terminal and "--ci" not in tokens and not services.env.get(CI_VARIABLE)
    config: Any = read_global(services)
    try:
        start_check(services.env, interactive=interactive, enabled=config.update_check, starter=services.update_starter)
    except OSError:
        pass
    if not interactive or command in SCREEN_COMMANDS or quiet_line(tokens) or not services.is_tty(services.stderr):
        return
    if config.update_notice is None and services.is_tty(services.stdin) and config.update_check and global_config_path(services) is not None:
        _ask(services)
        return
    if config.update_notice in (UPDATE_NOTICE_SHELL, UPDATE_NOTICE_OFF) or not config.update_check:
        return
    text: str | None = output_notice(services.env)
    if text is not None:
        from sources.outputs.terminal.style import Style

        style: Style = Style(services.color_enabled(services.stderr, disabled="--no-color" in tokens))
        services.stderr.write(style.dim(f"jccs: notice: {text}") + "\n")


def _ask(services: Services) -> None:
    """
        The first-call question (NOTICE-04), answered once: yes writes the shell blocks, no keeps the notice line.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.setup.wizard import ask_yes_no

    try:
        answer: bool = ask_yes_no(services, NOTICE_QUESTION, default=True)
    except (JccsError, KeyboardInterrupt, EOFError):
        services.stderr.write("\n")
        return
    try:
        changes: list[Any] = apply_choice(services, answer)
    except OSError as error:
        services.stderr.write(f"jccs: warning: update notice not installed: {error.strerror or error}\n")
        save_notice_choice(services, UPDATE_NOTICE_OUTPUT)
        return
    for line in describe_changes(changes):
        services.stderr.write(f"jccs: {line}\n")
