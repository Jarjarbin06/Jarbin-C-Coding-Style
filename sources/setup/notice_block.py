import os
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from sources.constants import NOTICE_FILE_NAME
from sources.enums import Shell
from sources.setup.repairs import back_up
from sources.setup.shells import login_shell, rc_file


# Markers around the update notice block of a start-up file (plan 35, NOTICE-03).
BLOCK_START: str = "# >>> jccs update notice >>>"
BLOCK_END: str = "# <<< jccs update notice <<<"

# Version of the block, written on the line after BLOCK_START; another version is rewritten in place.
BLOCK_VERSION: int = 1

# Line that names the version of a block.
BLOCK_VERSION_LINE: str = f"# jccs update notice {BLOCK_VERSION}"

# Version line of any block, to read the version of a block written by another JCCS.
VERSION_PATTERN: re.Pattern[str] = re.compile(r"^# jccs update notice (\d+)$", re.MULTILINE)

# Notice file relative to the state home, as the shells spell it.
NOTICE_RELATIVE: str = f"jccs/{NOTICE_FILE_NAME}"

# Body of the block of bash and zsh: builtins only, interactive shells only.
POSIX_BODY: str = (
    'case $- in *i*)\n'
    f'    _jccs_notice="${{XDG_STATE_HOME:-$HOME/.local/state}}/{NOTICE_RELATIVE}"\n'
    '    if [ -r "$_jccs_notice" ]; then while IFS= read -r _jccs_line || [ -n "$_jccs_line" ]; do printf \'%s\\n\' "$_jccs_line"; done < "$_jccs_notice"; fi\n'
    '    unset _jccs_notice _jccs_line ;;\n'
    'esac\n'
)

# Body of the block of fish: builtins only, interactive shells only.
FISH_BODY: str = (
    'if status is-interactive\n'
    '    set -l _jccs_state $HOME/.local/state\n'
    '    set -q XDG_STATE_HOME; and set _jccs_state $XDG_STATE_HOME\n'
    f'    test -r $_jccs_state/{NOTICE_RELATIVE}; and while read -l _jccs_line; echo $_jccs_line; end < $_jccs_state/{NOTICE_RELATIVE}\n'
    'end\n'
)


class BlockState(Enum):
    """
        State of the update notice block in one start-up file.
        (Enum)

        Attributes
        ----------
        ABSENT : str
            No block (or no file).
        CURRENT : str
            A block of this version.
        OUTDATED : str
            A block of another version.
        BROKEN : str
            A start marker without its end marker: never changed automatically.
    """

    # No block.
    ABSENT = "absent"
    # A block of this version.
    CURRENT = "current"
    # A block of another version.
    OUTDATED = "outdated"
    # A start marker without its end marker.
    BROKEN = "broken"


@dataclass(frozen=True, slots=True)
class BlockChange:
    """
        What a write or a removal did to one start-up file.
        (dataclass)

        Attributes
        ----------
        shell : Shell
            The shell.
        path : Path
            The start-up file.
        action : str
            `written`, `rewritten`, `kept` (already current), `removed`, `absent`, `skipped` (broken block) or
            `planned` (`dry_run`).
        backup : Path | None
            Copy made before the change, or None.
    """

    shell: Shell
    path: Path
    action: str
    backup: Path | None = None


def render_block(shell: Shell) -> str:
    """
        The block of a shell, markers included, ending with a newline.

        Parameters
        ----------
        shell : Shell
            The shell.

        Returns
        ----------
        str
            The block.
    """
    body: str = FISH_BODY if shell is Shell.FISH else POSIX_BODY
    return f"{BLOCK_START}\n{BLOCK_VERSION_LINE}\n{body}{BLOCK_END}\n"


def _span(text: str) -> tuple[int, int] | None | bool:
    """
        Character span of the block of a text, end marker line included.

        Parameters
        ----------
        text : str
            The start-up file.

        Returns
        ----------
        tuple[int, int] | None | bool
            The span; None without a start marker; False with a start marker and no end marker after it.
    """
    start: int = text.find(BLOCK_START)
    if start < 0:
        return None
    end: int = text.find(BLOCK_END, start)
    if end < 0:
        return False
    stop: int = end + len(BLOCK_END)
    if stop < len(text) and text[stop] == "\n":
        stop += 1
    return start, stop


def block_state(text: str) -> BlockState:
    """
        State of the block of a start-up file.

        Parameters
        ----------
        text : str
            The start-up file.

        Returns
        ----------
        BlockState
            The state.
    """
    span: tuple[int, int] | None | bool = _span(text)
    if span is None:
        return BlockState.ABSENT
    if span is False:
        return BlockState.BROKEN
    found: re.Match[str] | None = VERSION_PATTERN.search(text, span[0], span[1])  # type: ignore[index]
    return BlockState.CURRENT if found is not None and int(found.group(1)) == BLOCK_VERSION else BlockState.OUTDATED


def present_shells(env: Mapping[str, str]) -> list[Shell]:
    """
        Shells that get the block: every shell found on the `PATH`, and the login shell.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        list[Shell]
            The shells, in enum order.
    """
    login: Shell | None = login_shell(env)
    path: str | None = env.get("PATH")
    return [shell for shell in Shell if shell is login or shutil.which(shell.value, path=path) is not None]


def _write(path: Path, text: str) -> None:
    """
        Replace a start-up file atomically, keeping its mode (0o644 for a new file).

        Parameters
        ----------
        path : Path
            The file.
        text : str
            Its new content.

        Returns
        ----------
        None
            Nothing.
    """
    mode: int = path.stat().st_mode & 0o7777 if path.exists() else 0o644
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path = path.with_name(f".{path.name}.jccs-tmp")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def install_block(env: Mapping[str, str], *, dry_run: bool = False) -> list[BlockChange]:
    """
        Write the block at the end of the start-up file of each present shell (`present_shells`), or rewrite a block
        of another version in place; a file that does not exist is created only for the login shell; a broken block is
        left as it is (plan 35, NOTICE-03).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        dry_run : bool
            Whether nothing is written.

        Returns
        ----------
        list[BlockChange]
            One change per shell with a start-up file.

        Raises
        ----------
        OSError
            A start-up file cannot be read or written.
    """
    changes: list[BlockChange] = []
    login: Shell | None = login_shell(env)
    for shell in present_shells(env):
        path: Path | None = rc_file(shell, env)
        if path is None or (not path.exists() and shell is not login):
            continue
        text: str = path.read_text(encoding="utf-8", errors="surrogateescape") if path.exists() else ""
        state: BlockState = block_state(text)
        if state is BlockState.CURRENT or state is BlockState.BROKEN:
            changes.append(BlockChange(shell, path, "kept" if state is BlockState.CURRENT else "skipped"))
            continue
        if state is BlockState.OUTDATED:
            span: tuple[int, int] = _span(text)  # type: ignore[assignment]
            updated: str = text[:span[0]] + render_block(shell) + text[span[1]:]
            action: str = "rewritten"
        else:
            separator: str = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
            updated = text + separator + render_block(shell)
            action = "written"
        if dry_run:
            changes.append(BlockChange(shell, path, "planned"))
            continue
        backup: Path | None = back_up(path) if path.exists() else None
        _write(path, updated)
        changes.append(BlockChange(shell, path, action, backup))
    return changes


def remove_block(env: Mapping[str, str], *, dry_run: bool = False) -> list[BlockChange]:
    """
        Remove the block from the start-up file of every shell (present or not): exactly the lines from the start
        marker to the end marker; a broken block is left as it is.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        dry_run : bool
            Whether nothing is written.

        Returns
        ----------
        list[BlockChange]
            One change per start-up file that exists.

        Raises
        ----------
        OSError
            A start-up file cannot be read or written.
    """
    changes: list[BlockChange] = []
    for shell in Shell:
        path: Path | None = rc_file(shell, env)
        if path is None or not path.exists():
            continue
        text: str = path.read_text(encoding="utf-8", errors="surrogateescape")
        span: tuple[int, int] | None | bool = _span(text)
        if span is None:
            changes.append(BlockChange(shell, path, "absent"))
            continue
        if span is False:
            changes.append(BlockChange(shell, path, "skipped"))
            continue
        if dry_run:
            changes.append(BlockChange(shell, path, "planned"))
            continue
        start, stop = span  # type: ignore[misc]
        if start > 0 and text[start - 1] == "\n" and start > 1 and text[start - 2] == "\n" and (stop >= len(text)):
            start -= 1
        backup: Path = back_up(path)
        _write(path, text[:start] + text[stop:])
        changes.append(BlockChange(shell, path, "removed", backup))
    return changes


def block_states(env: Mapping[str, str]) -> dict[Shell, tuple[Path, BlockState]]:
    """
        State of the block in the start-up file of every shell whose file exists (`jccs doctor`).

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        dict[Shell, tuple[Path, BlockState]]
            The file and the state of each shell.
    """
    states: dict[Shell, tuple[Path, BlockState]] = {}
    for shell in Shell:
        path: Path | None = rc_file(shell, env)
        if path is None or not path.exists():
            continue
        try:
            states[shell] = (path, block_state(path.read_text(encoding="utf-8", errors="surrogateescape")))
        except OSError:
            continue
    return states
