import os
import subprocess
from collections.abc import Mapping
from pathlib import Path


# Default longest time given to one git call, in seconds.
DEFAULT_GIT_TIMEOUT: float = 30.0

# Variables forced for every git call: stable messages, no optional locks, never prompt.
GIT_ENVIRONMENT: dict[str, str] = {"LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


def git_environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """
        Environment of a git call: the given (or process) environment without any GIT_* variable (GIT_DIR,
        GIT_WORK_TREE... could redirect git to another repository), plus GIT_ENVIRONMENT (plan 10, section 3).

        Parameters
        ----------
        base : Mapping[str, str] | None
            Environment to start from (default: os.environ).

        Returns
        ----------
        dict[str, str]
            The sanitised environment.
    """
    source: Mapping[str, str] = base if base is not None else os.environ
    clean: dict[str, str] = {key: value for key, value in source.items() if not key.startswith("GIT_")}
    clean.update(GIT_ENVIRONMENT)
    return clean


def git_run(
        directory: Path,
        *arguments: str,
        environment: Mapping[str, str] | None = None,
        timeout: float = DEFAULT_GIT_TIMEOUT,
) -> subprocess.CompletedProcess[bytes]:
    """
        Run git in a directory: argument list (never a shell), output captured, timeout, sanitised environment.
        Every git call of JCCS goes through this function.

        Parameters
        ----------
        directory : Path
            Directory git runs in (`git -C`).
        *arguments : str
            git arguments.
        environment : Mapping[str, str] | None
            Environment to start from (default: os.environ).
        timeout : float
            Longest time given to git, in seconds.

        Returns
        ----------
        subprocess.CompletedProcess[bytes]
            The completed process (any exit code).

        Raises
        ----------
        FileNotFoundError
            git is not installed.
        subprocess.TimeoutExpired
            git did not finish in time.
        OSError
            git could not be started.
    """
    return subprocess.run(
        ["git", "-C", str(directory), *arguments],
        capture_output=True, timeout=timeout, check=False, env=git_environment(environment),
    )
