import io
import json
from pathlib import Path
from typing import Any

from sources.application import main
from sources.services import Services
from sources.ui.run_settings import RunSettings


def run_cli(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
    """
        Run `jccs <argv>` in process with the test environment (the temporary global directory), like the console.

        Parameters
        ----------
        argv : list[str]
            Arguments.
        env : dict[str, str]
            Environment (from `temporary_global`).
        cwd : Path
            Working directory.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    stdout: io.StringIO = io.StringIO()
    stderr: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), stdout, stderr, dict(env), cwd))
    return code, stdout.getvalue(), stderr.getvalue()


def without_time(value: Any) -> Any:
    """
        A JSON document without its time and cache fields (`timing`, dates, durations, cache hits), for parity
        comparisons.

        Parameters
        ----------
        value : Any
            Parsed JSON.

        Returns
        ----------
        Any
            The value without time fields.
    """
    if isinstance(value, dict):
        return {key: without_time(item) for key, item in value.items()
                if not any(word in key.lower() for word in ("time", "timing", "date", "duration", "started", "generated", "elapsed", "cache"))}
    if isinstance(value, list):
        return [without_time(item) for item in value]
    return value


def read_json(path: Path) -> Any:
    """
        Parsed JSON file without its time fields.

        Parameters
        ----------
        path : Path
            The file.

        Returns
        ----------
        Any
            The document.
    """
    return without_time(json.loads(path.read_text(encoding="utf-8")))


def set_settings(app: Any, settings: RunSettings) -> None:
    """
        Store run settings in the session as the run panel does.

        Parameters
        ----------
        app : Any
            The JccsApp.
        settings : RunSettings
            The settings.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.findings.model import save_settings

    save_settings(app, settings)
