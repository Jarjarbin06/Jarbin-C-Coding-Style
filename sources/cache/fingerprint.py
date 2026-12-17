import hashlib
import os
from pathlib import Path
from typing import Any

from sources.constants import CACHE_SCHEMA_VERSION, PROGRAM_VERSION
from sources.enums import AddonSource


# Directory of the installed `sources` package, hashed by default.
SOURCES_DIRECTORY: Path = Path(__file__).resolve().parent.parent

# Directory names never hashed (byte-code caches change without any change of behaviour).
CACHE_IGNORED_DIRECTORIES: frozenset[str] = frozenset({"__pycache__"})

# File suffixes never hashed (byte code).
IGNORED_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo")

# Directory of the installed `jccs_api` package, hashed with the addons of a run (ADD-11).
API_DIRECTORY: Path = SOURCES_DIRECTORY.parent / "jccs_api"

# Fingerprint of the installed package, computed once per process by `engine_fingerprint()`.
_INSTALLED_FINGERPRINT: list[str] = []

# Hash of each package directory of an addon (and of `jccs_api`), computed once per process by `run_fingerprint()`.
_DIRECTORY_HASHES: dict[Path, str] = {}


def _package_files(root: Path, *, skip_hidden: bool = False) -> list[Path]:
    """
        Files of a package directory that define the engine's behaviour (code, rule files, data).

        Parameters
        ----------
        root : Path
            Package directory.
        skip_hidden : bool
            Whether directories and files whose name starts with a dot are left out (the source directory of a path
            addon may hold `.git` or `.venv`).

        Returns
        ----------
        list[Path]
            Files, sorted by relative POSIX path.
    """
    files: list[tuple[str, Path]] = []
    directory: str
    names: list[str]
    filenames: list[str]
    for directory, names, filenames in os.walk(root):
        names[:] = [name for name in names if name not in CACHE_IGNORED_DIRECTORIES and not (skip_hidden and name.startswith("."))]
        for filename in filenames:
            if filename.endswith(IGNORED_SUFFIXES) or (skip_hidden and filename.startswith(".")):
                continue
            path: Path = Path(directory) / filename
            files.append((path.relative_to(root).as_posix(), path))
    files.sort()
    return [path for _, path in files]


def _hash_package(root: Path, *, skip_hidden: bool = False) -> str:
    """
        Hash the relative path and the bytes of every file of a package directory, with the program version and
        the cache schema version.

        Parameters
        ----------
        root : Path
            Package directory.
        skip_hidden : bool
            Whether hidden directories and files are left out.

        Returns
        ----------
        str
            Hexadecimal sha256.
    """
    digest: "hashlib._Hash" = hashlib.sha256()
    digest.update(f"jccs {PROGRAM_VERSION} cache schema {CACHE_SCHEMA_VERSION}\0".encode("utf-8"))
    for path in _package_files(root, skip_hidden=skip_hidden):
        content: bytes = path.read_bytes()
        digest.update(f"{path.relative_to(root).as_posix()}\0{len(content)}\0".encode("utf-8"))
        digest.update(content)
    return digest.hexdigest()


def engine_fingerprint(root: Path | None = None) -> str:
    """
        Identity of the engine that produced cached results: a hash of every file of the installed `sources`
        package (code, built-in rule files, data), of PROGRAM_VERSION and of the cache schema version. Any change
        of the program invalidates the whole cache (plan 09, section 6).

        Parameters
        ----------
        root : Path | None
            Package directory to hash; None for the installed `sources` package (computed once per process).

        Returns
        ----------
        str
            Hexadecimal sha256.
    """
    if root is not None:
        return _hash_package(root)
    if not _INSTALLED_FINGERPRINT:
        _INSTALLED_FINGERPRINT.append(_hash_package(SOURCES_DIRECTORY))
    return _INSTALLED_FINGERPRINT[0]


def _directory_hash(root: Path) -> str:
    """
        Hash of a directory of an addon or of `jccs_api`, computed once per process and directory (hidden entries
        left out).

        Parameters
        ----------
        root : Path
            The directory.

        Returns
        ----------
        str
            Hexadecimal sha256 ("" when the directory does not exist).
    """
    resolved: Path = root.resolve()
    if resolved not in _DIRECTORY_HASHES:
        _DIRECTORY_HASHES[resolved] = _hash_package(resolved, skip_hidden=True) if resolved.is_dir() else ""
    return _DIRECTORY_HASHES[resolved]


def addon_directory(addon: Any) -> Path | None:
    """
        Directory whose files define an addon: the source directory of a path addon (JCCS_ADDON_PATH), else the
        package directory of its manifest module.

        Parameters
        ----------
        addon : LoadedAddon
            The addon.

        Returns
        ----------
        Path | None
            The directory, or None when it cannot be located.
    """
    if addon.candidate.source is AddonSource.PATH and addon.candidate.location is not None:
        return addon.candidate.location
    return addon.manifest.package_directory()


def run_fingerprint(addons: Any = None) -> str:
    """
        Identity of the engine of a run (plan 18, section 10.4; ADD-11): `engine_fingerprint()` without addons, so
        that vanilla caches stay valid; with addons, a hash of it, of the `jccs_api` package and, for each enabled
        addon in load order, its name, its version and a hash of its files. Enabling, disabling or updating an addon
        changes it, so the whole cache is rebuilt once.

        Parameters
        ----------
        addons : AddonSet | None
            Addons of the run (None or empty: vanilla).

        Returns
        ----------
        str
            Hexadecimal sha256.
    """
    base: str = engine_fingerprint()
    if addons is None or not len(addons):
        return base
    digest: "hashlib._Hash" = hashlib.sha256()
    digest.update(f"{base}\0jccs_api\0{_directory_hash(API_DIRECTORY)}\0".encode("utf-8"))
    for addon in addons:
        directory: Path | None = addon_directory(addon)
        files: str = _directory_hash(directory) if directory is not None else ""
        digest.update(f"addon\0{addon.name}\0{addon.version}\0{files}\0".encode("utf-8"))
    return digest.hexdigest()
