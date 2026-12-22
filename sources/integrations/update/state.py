import json
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


# Variable of the XDG base directory for state files.
STATE_HOME_VARIABLE: str = "XDG_STATE_HOME"

# Default state home, under the user's home directory.
DEFAULT_STATE_HOME: str = ".local/state"

# Directory of JCCS inside the state home.
STATE_DIRECTORY_NAME: str = "jccs"

# State file of `jccs update`.
STATE_FILE_NAME: str = "update.json"


# Version of the state file format (2: `last_check`, `latest`, `checked_version`, `last_notice`, plan 35).
STATE_VERSION: int = 2


@dataclass(slots=True)
class PreviousInstall:
    """
        What `--rollback` restores.
        (dataclass)

        Attributes
        ----------
        version : str
            Version that was installed before the last update.
        method : str
            Install method at that time ("git", "pypi", "github-release").
        reference : str
            Git commit (git), or path of the kept binary (github-release), or "" (pypi).
    """

    version: str
    method: str
    reference: str = ""


@dataclass(slots=True)
class UpdateState:
    """
        Persistent settings and history of `jccs update` (per user).
        (dataclass)

        Attributes
        ----------
        channel : str
            Remembered channel ("stable" or "beta").
        pinned : str | None
            Pinned version, or None.
        previous : PreviousInstall | None
            Installation before the last update, for `--rollback`.
        last_check : str | None
            UTC time of the last background check for a new release (plan 35, NOTICE-01), ISO format, or None.
        latest : str | None
            Latest release of the channel found by that check, or None (none found, or the check failed).
        checked_version : str | None
            Version of JCCS that ran that check.
        last_notice : str | None
            UTC time the notice line was last printed at the end of an output (NOTICE-05), or None.
    """

    channel: str = "stable"
    pinned: str | None = None
    previous: PreviousInstall | None = field(default=None)
    last_check: str | None = None
    latest: str | None = None
    checked_version: str | None = None
    last_notice: str | None = None


def state_directory(environment: Mapping[str, str]) -> Path:
    """
        Directory of the update state: $XDG_STATE_HOME/jccs, else ~/.local/state/jccs.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.

        Returns
        ----------
        Path
            The directory (not created).
    """
    base: str | None = environment.get(STATE_HOME_VARIABLE)
    home: Path = Path(base) if base and Path(base).is_absolute() else Path(environment.get("HOME") or Path.home()) / DEFAULT_STATE_HOME
    return home / STATE_DIRECTORY_NAME


def load_state(directory: Path) -> UpdateState:
    """
        Read the update state (defaults when missing or unreadable).

        Parameters
        ----------
        directory : Path
            State directory.

        Returns
        ----------
        UpdateState
            The state.
    """
    try:
        data: Any = json.loads((directory / STATE_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return UpdateState()
    if not isinstance(data, dict):
        return UpdateState()
    previous: Any = data.get("previous")
    restored: PreviousInstall | None = None
    if isinstance(previous, dict) and previous.get("version") and previous.get("method"):
        restored = PreviousInstall(str(previous["version"]), str(previous["method"]), str(previous.get("reference") or ""))
    channel: str = data.get("channel") if data.get("channel") in ("stable", "beta") else "stable"
    pinned: Any = data.get("pinned")
    texts: dict[str, str | None] = {key: str(data[key]) if isinstance(data.get(key), str) and data[key] else None
                                    for key in ("last_check", "latest", "checked_version", "last_notice")}
    return UpdateState(channel, str(pinned) if pinned else None, restored, **texts)


def save_state(directory: Path, state: UpdateState) -> None:
    """
        Write the update state atomically.

        Parameters
        ----------
        directory : Path
            State directory (created when missing).
        state : UpdateState
            The state.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        OSError
            The directory cannot be written.
    """
    directory.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"schema_version": STATE_VERSION, **asdict(state)}
    temporary: Path = directory / f".{STATE_FILE_NAME}.tmp"
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, directory / STATE_FILE_NAME)
