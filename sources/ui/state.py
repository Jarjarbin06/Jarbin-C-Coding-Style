import json
import os
import tempfile
from pathlib import Path
from typing import Any


# Schema of `<global>/ui/state.json` (ui/01 UIN-08).
STATE_SCHEMA: int = 1

# Name of the UI directory inside the global directory.
UI_DIRECTORY_NAME: str = "ui"

# State file name.
STATE_FILE_NAME: str = "state.json"

# Console history file name.
CONSOLE_HISTORY_FILE_NAME: str = "console-history"


class UiState:
    """
        What the UI keeps across sessions (ui/01 section 12): last project, tab of each project, run settings per
        project, theme override, column widths. Best effort: an invalid file is ignored (ui/10 E23), a newer one is
        left untouched and nothing is saved (E24).

        Attributes
        ----------
        data : dict[str, Any]
            The values.
        writable : bool
            Whether `save` writes the file.
        problem : str | None
            Why the file was ignored, for the session log.
    """

    def __init__(self, path: Path | None) -> None:
        """
            Read the state file.

            Parameters
            ----------
            path : Path | None
                The file, None without a global directory.

            Returns
            ----------
            None
                Nothing.
        """
        self.path: Path | None = path
        self.data: dict[str, Any] = {}
        self.writable: bool = path is not None
        self.problem: str | None = None
        if path is None or not path.exists():
            return
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            self.problem = f"ui state ignored: {error}"
            return
        if not isinstance(raw, dict) or not isinstance(raw.get("schema_version", 0), int):
            self.problem = "ui state ignored: not a JSON object with a schema_version"
            return
        if raw.get("schema_version", 0) > STATE_SCHEMA:
            self.problem = f"ui state of schema {raw['schema_version']} left untouched"
            self.writable = False
            return
        self.data = {key: value for key, value in raw.items() if key != "schema_version"}

    def get(self, key: str, default: Any = None) -> Any:
        """
            A value.

            Parameters
            ----------
            key : str
                Key.
            default : Any
                Value when missing.

            Returns
            ----------
            Any
                The value.
        """
        return self.data.get(key, default)

    def project(self, root: Path) -> dict[str, Any]:
        """
            Values of one project (created when missing).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            dict[str, Any]
                The values, changed in place.
        """
        projects: Any = self.data.setdefault("projects", {})
        if not isinstance(projects, dict):
            projects = self.data["projects"] = {}
        entry: Any = projects.setdefault(str(root), {})
        if not isinstance(entry, dict):
            entry = projects[str(root)] = {}
        return entry

    def save(self) -> bool:
        """
            Write the file atomically.

            Returns
            ----------
            bool
                Whether it was written.
        """
        if not self.writable or self.path is None:
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload: str = json.dumps({"schema_version": STATE_SCHEMA, **self.data}, indent=2, sort_keys=True, default=str)
            handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".state-", suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload + "\n")
            os.replace(temporary, self.path)
        except OSError as error:
            self.problem = f"ui state not saved: {error}"
            return False
        return True
