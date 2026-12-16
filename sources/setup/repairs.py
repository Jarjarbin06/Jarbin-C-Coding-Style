import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

from sources.cli.completion import NO_ADDONS, CompletionAddons, generate_completion
from sources.constants import DIRECTORY_PRIVATE_MODE, EXECUTABLE_MODE, ROOT_COMMAND, UTC_STAMP_FORMAT
from sources.enums import Shell


def move_aside(path: Path, now: datetime | None = None) -> Path:
    """
        Move a corrupt file next to itself as `<name>.corrupt-<UTC YYYYMMDDTHHMMSSZ>`, so it can still be inspected
        (plan 16, section 4.3). Never deletes.

        Parameters
        ----------
        path : Path
            The file.
        now : datetime | None
            Time of the move (default: now).

        Returns
        ----------
        Path
            The new path.

        Raises
        ----------
        OSError
            The file cannot be moved.
    """
    stamp: str = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(UTC_STAMP_FORMAT)
    target: Path = path.with_name(f"{path.name}.corrupt-{stamp}")
    index: int = 1
    while target.exists():
        index += 1
        target = path.with_name(f"{path.name}.corrupt-{stamp}-{index}")
    path.rename(target)
    return target


def regenerate_completion(path: Path, shell: Shell, addons: CompletionAddons = NO_ADDONS) -> None:
    """
        Rewrite a JCCS-generated completion file with the script of the running version and the installed addons.

        Parameters
        ----------
        path : Path
            The completion file.
        shell : Shell
            Its shell.
        addons : CompletionAddons
            Installed addons embedded in the script (plan 18, section 11.9).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The file cannot be written.
    """
    path.write_text(generate_completion(ROOT_COMMAND, shell, addons), encoding="utf-8")


def make_private(directory: Path) -> None:
    """
        Give a directory the mode of the global directory (owner only).

        Parameters
        ----------
        directory : Path
            The directory.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The mode cannot be changed.
    """
    os.chmod(directory, DIRECTORY_PRIVATE_MODE)


def back_up(path: Path, now: datetime | None = None) -> Path:
    """
        Copy a file next to itself as `<name>.bak-<UTC YYYYMMDDTHHMMSSZ>` before a repair replaces it (plan 29,
        section 3). Never deletes.

        Parameters
        ----------
        path : Path
            The file.
        now : datetime | None
            Time of the copy (default: now).

        Returns
        ----------
        Path
            The copy.

        Raises
        ----------
        OSError
            The file cannot be copied.
    """
    stamp: str = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(UTC_STAMP_FORMAT)
    target: Path = path.with_name(f"{path.name}.bak-{stamp}")
    index: int = 1
    while target.exists():
        index += 1
        target = path.with_name(f"{path.name}.bak-{stamp}-{index}")
    shutil.copy2(path, target)
    return target


def rewrite_hook(path: Path, script: str) -> None:
    """
        Replace a JCCS git hook with the script of the running version, after a backup (`back_up`), executable
        (plan 29, `project.hooks`).

        Parameters
        ----------
        path : Path
            The hook file.
        script : str
            The new script (`sources/setup/hooks.py:render_git_hook`).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The file cannot be copied or written.
    """
    back_up(path)
    path.write_text(script, encoding="utf-8")
    path.chmod(EXECUTABLE_MODE)


def make_writable(path: Path) -> None:
    """
        Give the owner the write permission of a file (`chmod u+w`, plan 29, `global.history`).

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The mode cannot be changed.
    """
    path.chmod(path.stat().st_mode | stat.S_IWUSR)


def set_config_schema(path: Path, version: int) -> None:
    """
        Set `[jccs] version` of a `jccs.ini` to a schema, after a backup (plan 29, `project.schema`): the other lines
        are kept as they are; the key is added under `[jccs]` when the file has none.

        Parameters
        ----------
        path : Path
            The configuration file.
        version : int
            The schema.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The file has no `[jccs]` section, or cannot be copied or written.
    """
    text: str = path.read_text(encoding="utf-8")
    section: re.Match[str] | None = re.search(r"^\[jccs\][ \t]*$", text, re.MULTILINE)
    if section is None:
        raise OSError(f"{path} has no [jccs] section")
    end: re.Match[str] | None = re.search(r"^\[", text[section.end():], re.MULTILINE)
    body_end: int = section.end() + (end.start() if end is not None else len(text) - section.end())
    body: str = text[section.end():body_end]
    if re.search(r"^version[ \t]*=", body, re.MULTILINE):
        body = re.sub(r"^version[ \t]*=.*$", f"version = {version}", body, count=1, flags=re.MULTILINE)
    else:
        body = f"\nversion = {version}" + body
    back_up(path)
    path.write_text(text[:section.end()] + body + text[body_end:], encoding="utf-8")


def set_precommit_rev(path: Path, rev: str) -> None:
    """
        Set the `rev:` of the repository entry that holds `id: jccs-check` in `.pre-commit-config.yaml`, after a
        backup (plan 29, `project.hooks`); the quoting and the comment of the line are kept.

        Parameters
        ----------
        path : Path
            `.pre-commit-config.yaml`.
        rev : str
            The new revision (`v3.6.0`).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            No `rev:` line comes before the entry, or the file cannot be copied or written.
    """
    from sources.setup.precommit import ENTRY_PATTERN, REV_PATTERN

    lines: list[str] = path.read_text(encoding="utf-8").splitlines(keepends=True)
    entry: int = next((index for index, line in enumerate(lines) if ENTRY_PATTERN.match(line)), -1)
    revs: list[int] = [index for index in range(max(entry, 0)) if REV_PATTERN.match(lines[index])]
    if entry < 0 or not revs:
        raise OSError(f"{path}: no rev: line before the jccs-check entry")
    line: str = lines[revs[-1]]
    match: re.Match[str] = REV_PATTERN.match(line)  # type: ignore[assignment]
    lines[revs[-1]] = line[:match.start(2)] + rev + line[match.end(2):]
    back_up(path)
    path.write_text("".join(lines), encoding="utf-8")
