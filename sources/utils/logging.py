import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jarbin_toolkit_error import JException
from jarbin_toolkit_log import Log, LogLevel, LogType

from sources.errors.environment import ProjectEnvironmentError


# Base name of JCCS log files.
LOG_NAME: str = "jccs"

# Log levels accepted by RunLog.log, by name.
LOG_LEVELS: dict[str, LogLevel] = {level.value: level for level in LogLevel}


class RunLog:
    """
        Adapter over jarbin-toolkit-log (plan 01, ARCH-04): one execution trace per run, written in
        `<directory>/` as JAR-LOG (toolkit) or as JSON lines (`--json-log`). A disabled log accepts every call
        and writes nothing.

        Attributes
        ----------
        path : Path | None
            File of the log, or None when disabled.
        json_format : bool
            Whether entries are written as JSON lines.
    """

    def __init__(self, directory: Path | None, *, json_format: bool = False, run_id: str | None = None) -> None:
        """
            Open the log.

            Parameters
            ----------
            directory : Path | None
                Directory of the log files; None disables the log.
            json_format : bool
                Write JSON lines instead of JAR-LOG.
            run_id : str | None
                Identifier of the run (random when None).

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ProjectEnvironmentError
                The log directory or file cannot be created.
        """
        self.json_format: bool = json_format
        self.path: Path | None = None
        self._toolkit_log: Log | None = None
        self._json_entries: list[dict[str, Any]] = []
        if directory is None:
            return
        try:
            directory.mkdir(parents=True, exist_ok=True)
            if json_format:
                stamp: str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
                self.path = directory / f"{LOG_NAME}_{stamp}.json"
            else:
                self._toolkit_log = Log(directory, LOG_NAME, type=LogType.JAR_LOG, run_id=run_id)
                self.path = self._toolkit_log.path
        except (OSError, JException) as error:
            raise ProjectEnvironmentError(f"Cannot create the log in '{directory}': {error}") from None

    @property
    def enabled(self) -> bool:
        """
            Whether the log writes anything.

            Returns
            ----------
            bool
                True when a log file is used.
        """
        return self.path is not None

    def log(self, level: str, message: str, *, scope: str = "") -> None:
        """
            Add an entry.

            Parameters
            ----------
            level : str
                DEBUG, INFO, NOTICE, WARNING, ERROR or CRITICAL.
            message : str
                The message.
            scope : str
                Part of JCCS that writes the entry (e.g. "check", "engine").

            Returns
            ----------
            None
                Nothing.
        """
        if self._toolkit_log is not None:
            self._toolkit_log.log(LOG_LEVELS.get(level, LogLevel.INFO), message, scope=scope)
        elif self.json_format and self.path is not None:
            self._json_entries.append({
                "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "level": level,
                "scope": scope,
                "message": message,
            })

    def close(self, result: str = "SUCCESS") -> None:
        """
            Write every pending entry and close the log.

            Parameters
            ----------
            result : str
                Outcome written in the footer of JAR-LOG files.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ProjectEnvironmentError
                The log file cannot be written.
        """
        try:
            if self._toolkit_log is not None:
                self._toolkit_log.close(result=result)
            elif self.json_format and self.path is not None:
                self.path.write_text("".join(json.dumps(entry) + "\n" for entry in self._json_entries), encoding="utf-8")
        except (OSError, JException) as error:
            raise ProjectEnvironmentError(f"Cannot write the log '{self.path}': {error}") from None

    def read(self) -> str:
        """
            Content of the log file (after close), for `--show-log`.

            Returns
            ----------
            str
                The content, or "" when disabled or unreadable.
        """
        if self.path is None:
            return ""
        try:
            return self.path.read_text(encoding="utf-8")
        except OSError:
            return ""
