import os
import subprocess
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from sources.constants import GIT_TIMEOUT, IGNORED_DIRECTORIES, PROGRESS_LOADING
from sources.errors.config import ProjectConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.utils.git import git_run
from sources.utils.globs import match_any_glob


# Files read between two progress updates of PROGRESS_LOADING.
LOAD_BATCH: int = 50


# Largest project file a frontend may read (`Language.project_files`), in bytes: they are small text files.
PROJECT_FILE_MAX_SIZE: int = 256 * 1024

# Hint of the errors about a project file a frontend reads.
PROJECT_FILE_HINT: str = "The frontend of an enabled addon reads this file (project_files of its language): make it a small UTF-8 text file."


@dataclass(frozen=True, slots=True)
class LoadedFiles:
    """
        Content of the project files read from disk.
        (dataclass)

        Attributes
        ----------
        contents : dict[str, bytes]
            Content of every loaded file, by relative POSIX path.
        skipped : dict[str, str]
            Files listed without content, with the reason.
    """

    contents: dict[str, bytes]
    skipped: dict[str, str]


def _root_ignored(root: Path) -> bool:
    """
        Whether the project root is ignored by the git repository that contains it (e.g. a project copied into a
        git-ignored folder of another repository). Its .gitignore rules must not hide the whole project.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        bool
            True when git ignores the root directory.
    """
    try:
        completed: subprocess.CompletedProcess[bytes] = git_run(root, "check-ignore", "-q", "--", ".", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _git_files(root: Path) -> list[str] | None:
    """
        Files of a git work tree that git does not ignore (tracked and untracked).

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[str] | None
            Relative POSIX paths, or None when git is unavailable, the root is not in a work tree, or the root
            itself is ignored by the enclosing repository (its files are then listed from the filesystem).
    """
    if _root_ignored(root):
        return None
    try:
        completed = git_run(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return sorted({path for path in completed.stdout.decode("utf-8", "surrogateescape").split("\0") if path})


def _walk_files(root: Path) -> list[str]:
    """
        Every regular file under the root (symbolic links are not followed, SRC-08).

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[str]
            Relative POSIX paths, sorted.
    """
    found: list[str] = []
    for directory, subdirectories, names in os.walk(root, followlinks=False):
        subdirectories[:] = sorted(name for name in subdirectories if name not in IGNORED_DIRECTORIES)
        base: Path = Path(directory)
        for name in names:
            path: Path = base / name
            if path.is_file() and not path.is_symlink():
                found.append(path.relative_to(root).as_posix())
    return sorted(found)


def discover_files(root: Path, *, exclude: tuple[str, ...] = (), use_gitignore: bool = True) -> list[str]:
    """
        List the files of a project.

        Parameters
        ----------
        root : Path
            Project root.
        exclude : tuple[str, ...]
            Globs of files removed from the project.
        use_gitignore : bool
            In a git work tree, list only files git does not ignore.

        Returns
        ----------
        list[str]
            Relative POSIX paths, sorted.
    """
    paths: list[str] | None = _git_files(root) if use_gitignore else None
    if paths is None:
        paths = _walk_files(root)
    kept: list[str] = []
    for path in paths:
        parts: list[str] = path.split("/")
        if any(part in IGNORED_DIRECTORIES for part in parts[:-1]) or match_any_glob(path, exclude):
            continue
        full: Path = root / path
        if full.is_file() and not full.is_symlink():
            kept.append(path)
    return kept


def load_files(root: Path, paths: list[str], *, max_file_size: int, progress: Callable[..., None] | None = None) -> LoadedFiles:
    """
        Read project files into memory; files above the size cap are listed without content.

        Parameters
        ----------
        root : Path
            Project root.
        paths : list[str]
            Relative POSIX paths.
        max_file_size : int
            Size cap, in bytes.
        progress : Callable[..., None] | None
            Called with (`PROGRESS_LOADING`, files read, files) every `LOAD_BATCH` files and after the last one.

        Returns
        ----------
        LoadedFiles
            Contents and skipped files.

        Raises
        ----------
        ProjectEnvironmentError
            No file at all could be read.
    """
    contents: dict[str, bytes] = {}
    skipped: dict[str, str] = {}
    if progress is not None and paths:
        progress(PROGRESS_LOADING, 0, len(paths))
    for done, path in enumerate(paths):
        if progress is not None and done and done % LOAD_BATCH == 0:
            progress(PROGRESS_LOADING, done, len(paths))
        full: Path = root / path
        try:
            size: int = full.stat().st_size
            if size > max_file_size:
                skipped[path] = f"larger than {max_file_size} bytes"
                continue
            contents[path] = full.read_bytes()
        except OSError as error:
            skipped[path] = f"unreadable ({error.strerror})"
    if progress is not None and paths:
        progress(PROGRESS_LOADING, len(paths), len(paths))
    if paths and not contents and all(reason.startswith("unreadable") for reason in skipped.values()):
        raise ProjectEnvironmentError(f"No file of '{root}' could be read.")
    return LoadedFiles(contents, skipped)


def read_project_files(root: Path, paths: Iterable[str]) -> Mapping[str, str]:
    """
        Read, once per run, the project files the languages of the run declare (`Language.project_files`, such as
        `pyproject.toml`), from the project root. A declared file the project does not have is left out.

        Parameters
        ----------
        root : Path
            Project root.
        paths : Iterable[str]
            Relative POSIX paths.

        Returns
        ----------
        Mapping[str, str]
            Text by relative path, sorted by path.

        Raises
        ----------
        ProjectConfigError
            A declared file is not a regular file, is larger than PROJECT_FILE_MAX_SIZE, is not valid UTF-8, or cannot be
            read.
    """
    texts: dict[str, str] = {}
    for path in sorted(set(paths)):
        full: Path = root / path
        if not full.exists() and not full.is_symlink():
            continue
        try:
            if not full.is_file():
                raise ProjectConfigError("Unreadable project file: it is not a regular file.", PROJECT_FILE_HINT, path=path)
            if full.stat().st_size > PROJECT_FILE_MAX_SIZE:
                raise ProjectConfigError(f"Unreadable project file: it is larger than {PROJECT_FILE_MAX_SIZE} bytes.", PROJECT_FILE_HINT, path=path)
            texts[path] = full.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise ProjectConfigError("Unreadable project file: it is not valid UTF-8.", PROJECT_FILE_HINT, path=path) from None
        except OSError as error:
            raise ProjectConfigError(f"Unreadable project file: {error.strerror}.", PROJECT_FILE_HINT, path=path) from None
    return MappingProxyType(texts)
