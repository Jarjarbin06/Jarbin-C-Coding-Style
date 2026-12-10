import difflib
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sources.configs.project import load_project_config
from sources.constants import (
    ALL_BACKUPS,
    BACKUP_ORIGIN_FILE_NAME,
    CACHE_FILE_NAME,
    DEFAULT_CACHE_DIRECTORY,
    GENERATED_ENTRIES,
    PROJECT_BACKUP_RETENTION,
    PROJECT_BACKUPS_DIRECTORY_NAME,
    PROJECT_DIRECTORY_NAME,
)
from sources.errors.base import suggestion_hint
from sources.errors.config import ConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.errors.usage import UsageError
from sources.insights.store import private_creation, project_id


# Suffixes of the SQLite files that go with the cache database (write-ahead log, shared memory, rollback journal).
CACHE_SIDE_SUFFIXES: tuple[str, ...] = ("", "-wal", "-shm", "-journal")

# Characters of the project id kept in a backup key (`<folder name>-<id>`).
BACKUP_KEY_ID_LENGTH: int = 8

# Format of the name of one backup folder: UTC date and time.
BACKUP_STAMP_FORMAT: str = "%Y%m%dT%H%M%SZ"


@dataclass(frozen=True, slots=True)
class ProjectBackup:
    """
        One backup of a JCCS directory in the global directory, made by `--clean-all`.
        (dataclass)

        Attributes
        ----------
        key : str
            Name of the project folder of the backups, `<project folder name>-<id>`.
        path : Path
            Folder of this backup.
        origin : str
            Project root the backup was made from, as recorded ("" when the record is missing).
    """

    key: str
    path: Path
    origin: str


def _remove(path: Path) -> bool:
    """
        Remove a file, a symbolic link or a whole directory.

        Parameters
        ----------
        path : Path
            The entry.

        Returns
        ----------
        bool
            True when something was removed.

        Raises
        ----------
        OSError
            The entry cannot be removed.
    """
    if path.is_symlink() or path.is_file():
        path.unlink()
        return True
    if path.is_dir():
        shutil.rmtree(path)
        return True
    return False


def _cache_directory(root: Path, directory: Path) -> Path:
    """
        Result cache directory of a project: `cache_dir` of its config, or the default one when the config is
        invalid (cleaning must still work on a broken config).

        Parameters
        ----------
        root : Path
            Project root.
        directory : Path
            JCCS directory of the project.

        Returns
        ----------
        Path
            The cache directory.
    """
    try:
        return load_project_config(directory).cache_directory(root)
    except ConfigError:
        return root / DEFAULT_CACHE_DIRECTORY


def generated_entries(root: Path) -> list[Path]:
    """
        What `--clean` would remove in a project, without removing anything (ui/08 section 7.2, UIJ-07): the result
        cache directory when it is inside the JCCS directory, else only its database files, then GENERATED_ENTRIES.
        Only the entries that exist are listed.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[Path]
            The entries, cache first.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not directory.is_dir():
        return []
    cache: Path = _cache_directory(root, directory)
    candidates: list[Path] = []
    if cache.resolve().is_relative_to(directory.resolve()):
        candidates.append(cache)
    else:
        candidates.extend(cache / f"{CACHE_FILE_NAME}{suffix}" for suffix in CACHE_SIDE_SUFFIXES)
    candidates.extend(directory / name for name in GENERATED_ENTRIES)
    return [entry for entry in candidates if entry.is_symlink() or entry.exists()]


def clean_generated(root: Path) -> list[Path]:
    """
        `--clean`: remove what JCCS recreates on its own in a project: the result cache, the run logs, the fix
        journals and the status file (plan 05, section 10). The config, the custom rules and the `.gitignore`
        stay. A cache directory outside the JCCS directory is never removed: only its database files are.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        list[Path]
            The removed entries, cache first.

        Raises
        ----------
        ProjectEnvironmentError
            An entry cannot be removed.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    removed: list[Path] = []
    try:
        for entry in generated_entries(root):
            if _remove(entry):
                removed.append(entry)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot clean '{directory}': {error.strerror or error}.") from None
    return removed


def backup_key(root: Path) -> str:
    """
        Name of the backup folder of a project: its folder name and the start of its id, so that two projects
        with the same folder name never share backups.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        str
            `<folder name>-<id>`.
    """
    return f"{root.resolve().name or 'root'}-{project_id(root)[:BACKUP_KEY_ID_LENGTH]}"


def backup_project(root: Path, global_directory: Path, now: datetime | None = None) -> ProjectBackup | None:
    """
        Copy the JCCS directory of a project, without what `--clean` removes, into
        `<global>/backups/<key>/<UTC time>/`, then keep the last PROJECT_BACKUP_RETENTION backups of the project.

        Parameters
        ----------
        root : Path
            Project root.
        global_directory : Path
            Global directory (created when missing, private to the user).
        now : datetime | None
            Time of the backup (default: now).

        Returns
        ----------
        ProjectBackup | None
            The backup, or None when there is nothing to save (no JCCS directory, or only generated files).

        Raises
        ----------
        ProjectEnvironmentError
            The backup cannot be written.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    if not directory.is_dir():
        return None
    cache: Path = _cache_directory(root, directory).resolve()
    kept: list[Path] = [
        entry for entry in sorted(directory.iterdir())
        if entry.name not in GENERATED_ENTRIES and entry.resolve() != cache
    ]
    if not kept:
        return None
    key: str = backup_key(root)
    project_folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME / key
    stamp: str = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(BACKUP_STAMP_FORMAT)
    try:
        with private_creation():
            project_folder.mkdir(parents=True, exist_ok=True)
            target: Path = project_folder / stamp
            index: int = 1
            while target.exists():
                index += 1
                target = project_folder / f"{stamp}-{index}"
            target.mkdir()
            for entry in kept:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.copytree(entry, target / entry.name, symlinks=True)
                else:
                    shutil.copy2(entry, target / entry.name, follow_symlinks=False)
            (target / BACKUP_ORIGIN_FILE_NAME).write_text(f"{root.resolve()}\n", encoding="utf-8")
        for old in sorted(path for path in project_folder.iterdir() if path.is_dir())[:-PROJECT_BACKUP_RETENTION]:
            shutil.rmtree(old)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot back up '{directory}' into '{project_folder}': {error.strerror or error}.") from None
    return ProjectBackup(key, target, str(root.resolve()))


def remove_project_directory(root: Path) -> bool:
    """
        `--clean-all`: remove the whole JCCS directory of a project (after `backup_project`).

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        bool
            True when a directory was removed.

        Raises
        ----------
        ProjectEnvironmentError
            The directory cannot be removed.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    try:
        return _remove(directory)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot remove '{directory}': {error.strerror or error}.") from None


def _read_origin(backup: Path) -> str:
    """
        Project root recorded in a backup.

        Parameters
        ----------
        backup : Path
            Folder of the backup.

        Returns
        ----------
        str
            The root, or "" when the record is missing or unreadable.
    """
    try:
        return (backup / BACKUP_ORIGIN_FILE_NAME).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _backup_keys(global_directory: Path) -> list[str]:
    """
        Backup keys of the global directory that hold at least one backup.

        Parameters
        ----------
        global_directory : Path
            Global directory.

        Returns
        ----------
        list[str]
            The keys, sorted.
    """
    folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME
    if not folder.is_dir():
        return []
    return sorted(path.name for path in folder.iterdir() if path.is_dir() and any(child.is_dir() for child in path.iterdir()))


def match_backup_key(global_directory: Path, name: str) -> str:
    """
        Backup key of a project, by its folder name (`demo`) or its backup key (`demo-1a2b3c4d`).

        Parameters
        ----------
        global_directory : Path
            Global directory.
        name : str
            Folder name of the project, or its backup key.

        Returns
        ----------
        str
            The backup key.

        Raises
        ----------
        UsageError
            No backup has this name, or several projects share this folder name.
    """
    folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME
    keys: list[str] = _backup_keys(global_directory)
    matches: list[str] = [key for key in keys if key == name] or [key for key in keys if key.rsplit("-", 1)[0] == name]
    if not matches:
        names: list[str] = sorted({key.rsplit("-", 1)[0] for key in keys})
        hint: str | None = suggestion_hint(difflib.get_close_matches(name, names, n=2))
        if hint is None:
            hint = f"Saved projects: {', '.join(names)}." if names else "No backup yet: --clean-all makes one."
        raise UsageError(f"No backup of a project named '{name}'.", hint)
    if len(matches) > 1:
        listed: str = ", ".join(f"{key} ({_read_origin(max((folder / key).iterdir()))})" for key in matches)
        raise UsageError(f"Several projects named '{name}' have a backup.", f"Give the full name: {listed}.")
    return matches[0]


def find_backup(global_directory: Path, name: str) -> ProjectBackup:
    """
        Latest backup of a project, by its folder name or its backup key (see match_backup_key).

        Parameters
        ----------
        global_directory : Path
            Global directory.
        name : str
            Folder name of the project, or its backup key.

        Returns
        ----------
        ProjectBackup
            The latest backup of that project.

        Raises
        ----------
        UsageError
            No backup has this name, or several projects share this folder name.
    """
    key: str = match_backup_key(global_directory, name)
    latest: Path = max(path for path in (global_directory / PROJECT_BACKUPS_DIRECTORY_NAME / key).iterdir() if path.is_dir())
    return ProjectBackup(key, latest, _read_origin(latest))


def count_backups(global_directory: Path, keys: list[str]) -> int:
    """
        Number of backups of some projects.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        keys : list[str]
            Backup keys.

        Returns
        ----------
        int
            The number of backup folders.
    """
    folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME
    return sum(1 for key in keys for path in (folder / key).iterdir() if path.is_dir())


def backup_keys_to_remove(global_directory: Path, name: str) -> list[str]:
    """
        `--clean-backups`: the backup keys a name selects: every key for ALL_BACKUPS, else the one of the project.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        name : str
            ALL_BACKUPS, a folder name or a backup key.

        Returns
        ----------
        list[str]
            The keys (empty when there is no backup at all).

        Raises
        ----------
        UsageError
            No backup has this name, or several projects share this folder name.
    """
    if name == ALL_BACKUPS:
        return _backup_keys(global_directory)
    return [match_backup_key(global_directory, name)]


def remove_backups(global_directory: Path, keys: list[str]) -> None:
    """
        Remove every backup of some projects; the `backups` folder itself goes when it is left empty. The rest of
        the global directory (history, config) is never touched.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        keys : list[str]
            Backup keys.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            A backup cannot be removed.
    """
    folder: Path = global_directory / PROJECT_BACKUPS_DIRECTORY_NAME
    try:
        for key in keys:
            shutil.rmtree(folder / key)
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot remove the backups of '{folder}': {error.strerror or error}.") from None


def restore_project(backup: ProjectBackup, root: Path) -> list[Path]:
    """
        `--restore`: copy a backup into the JCCS directory of a project. The saved files replace the files of the
        same name; the other files of the directory stay.

        Parameters
        ----------
        backup : ProjectBackup
            The backup.
        root : Path
            Project root to restore into.

        Returns
        ----------
        list[Path]
            The restored entries of the JCCS directory.

        Raises
        ----------
        ProjectEnvironmentError
            The backup cannot be read or the files cannot be written.
    """
    directory: Path = root / PROJECT_DIRECTORY_NAME
    restored: list[Path] = []
    try:
        directory.mkdir(exist_ok=True)
        for entry in sorted(backup.path.iterdir()):
            if entry.name == BACKUP_ORIGIN_FILE_NAME:
                continue
            target: Path = directory / entry.name
            if entry.is_dir() and not entry.is_symlink():
                if target.is_symlink() or target.is_file():
                    target.unlink()
                shutil.copytree(entry, target, symlinks=True, dirs_exist_ok=True)
            else:
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                shutil.copy2(entry, target, follow_symlinks=False)
            restored.append(target)
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot restore '{backup.path}' into '{directory}': {error.strerror or error}.") from None
    return restored
