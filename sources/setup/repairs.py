import os
from datetime import datetime, timezone
from pathlib import Path

from sources.cli.completion import NO_ADDONS, CompletionAddons, generate_completion
from sources.constants import DIRECTORY_PRIVATE_MODE, ROOT_COMMAND, UTC_STAMP_FORMAT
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
