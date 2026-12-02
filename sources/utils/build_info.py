import json
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.constants import PROGRAM_VERSION


# Root of the JCCS installation (the directory that holds `sources/`).
INSTALL_ROOT: Path = Path(__file__).resolve().parents[2]

# File written by the release pipeline for installs without git (PyPI, GitHub release).
BUILD_INFO_FILE: Path = INSTALL_ROOT / "sources" / "build_info.json"

# Release sources a build_info.json may declare.
RELEASE_SOURCES: frozenset[str] = frozenset({"pypi", "github-release"})

# Value used for what cannot be determined.
UNKNOWN: str = "unknown"

# Longest time given to git, in seconds.
GIT_TIMEOUT: float = 5.0


@dataclass(frozen=True, slots=True)
class BuildInfo:
    """
        Where the running JCCS comes from (`info --build`).
        (dataclass)

        Attributes
        ----------
        source : str
            "git", "pypi", "github-release" or "unknown".
        version : str
            Version of the release (the program version for a git checkout).
        date : str
            Commit date (git) or release date (ISO 8601), or "unknown".
        commit : str
            Commit hash, or "unknown".
        dirty : bool | None
            Whether the git checkout has uncommitted changes (None outside git).
        implementation : str
            Python implementation (CPython...).
        python : str
            Python version.
        platform : str
            Operating system and architecture.
    """

    source: str
    version: str
    date: str
    commit: str
    dirty: bool | None
    implementation: str
    python: str
    platform: str

    def as_dict(self) -> dict[str, Any]:
        """
            JSON form.

            Returns
            ----------
            dict[str, Any]
                The fields, in a fixed order.
        """
        return {
            "source": self.source,
            "version": self.version,
            "date": self.date,
            "commit": self.commit,
            "dirty": self.dirty,
            "runtime": {"implementation": self.implementation, "python": self.python, "platform": self.platform},
        }


def _git(root: Path, *arguments: str) -> str | None:
    """
        Run a read-only git command in the JCCS repository.

        Parameters
        ----------
        root : Path
            Repository root.
        *arguments : str
            git arguments.

        Returns
        ----------
        str | None
            Standard output, stripped, or None on failure.
    """
    try:
        completed: subprocess.CompletedProcess[bytes] = subprocess.run(
            ["git", "-C", str(root), *arguments], capture_output=True, timeout=GIT_TIMEOUT, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.decode("utf-8", "replace").strip() if completed.returncode == 0 else None


def _from_file(path: Path) -> dict[str, str] | None:
    """
        Release information written by the release pipeline.

        Parameters
        ----------
        path : Path
            The build_info.json file.

        Returns
        ----------
        dict[str, str] | None
            source, version, date and commit, or None when the file is missing or invalid.
    """
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("source") not in RELEASE_SOURCES:
        return None
    return {key: str(data.get(key) or UNKNOWN) for key in ("source", "version", "date", "commit")}


def collect_build_info(root: Path = INSTALL_ROOT, build_file: Path = BUILD_INFO_FILE) -> BuildInfo:
    """
        Build information: from git when JCCS runs from its repository, else from the build_info.json of a
        release (PyPI, GitHub release), else unknown. Never uses the network.

        Parameters
        ----------
        root : Path
            JCCS installation root.
        build_file : Path
            build_info.json location.

        Returns
        ----------
        BuildInfo
            The information.
    """
    runtime: tuple[str, str, str] = (platform.python_implementation(), platform.python_version(), f"{platform.system()} {platform.machine()}".strip())
    if (root / ".git").exists():
        commit: str | None = _git(root, "rev-parse", "HEAD")
        if commit:
            date: str = _git(root, "log", "-1", "--format=%cI") or UNKNOWN
            status: str | None = _git(root, "status", "--porcelain", "--untracked-files=no")
            return BuildInfo("git", PROGRAM_VERSION, date, commit, None if status is None else bool(status), *runtime)
    release: dict[str, str] | None = _from_file(build_file)
    if release is not None:
        return BuildInfo(release["source"], release["version"], release["date"], release["commit"], None, *runtime)
    return BuildInfo(UNKNOWN, PROGRAM_VERSION, UNKNOWN, UNKNOWN, None, *runtime)


def write_build_info(path: Path, *, source: str, version: str, date: str, commit: str) -> None:
    """
        Write the build_info.json of a release (called by the release pipeline, plan 12).

        Parameters
        ----------
        path : Path
            Destination.
        source : str
            "pypi" or "github-release".
        version : str
            Released version.
        date : str
            Release date (ISO 8601).
        commit : str
            Released commit.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ValueError
            Unknown source.
    """
    if source not in RELEASE_SOURCES:
        raise ValueError(f"source must be one of {', '.join(sorted(RELEASE_SOURCES))}")
    payload: dict[str, str] = {"source": source, "version": version, "date": date, "commit": commit}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
