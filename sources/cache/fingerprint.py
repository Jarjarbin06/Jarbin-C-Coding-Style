import hashlib
import os
from pathlib import Path

from sources.cache.store import CACHE_SCHEMA_VERSION
from sources.constants import PROGRAM_VERSION


# Directory of the installed `sources` package, hashed by default.
SOURCES_DIRECTORY: Path = Path(__file__).resolve().parent.parent

# Directory names never hashed (byte-code caches change without any change of behaviour).
IGNORED_DIRECTORIES: frozenset[str] = frozenset({"__pycache__"})

# File suffixes never hashed (byte code).
IGNORED_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo")

# Fingerprint of the installed package, computed once per process by `engine_fingerprint()`.
_INSTALLED_FINGERPRINT: list[str] = []


def _package_files(root: Path) -> list[Path]:
    """
        Files of a package directory that define the engine's behaviour (code, rule files, data).

        Parameters
        ----------
        root : Path
            Package directory.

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
        names[:] = [name for name in names if name not in IGNORED_DIRECTORIES]
        for filename in filenames:
            if filename.endswith(IGNORED_SUFFIXES):
                continue
            path: Path = Path(directory) / filename
            files.append((path.relative_to(root).as_posix(), path))
    files.sort()
    return [path for _, path in files]


def _hash_package(root: Path) -> str:
    """
        Hash the relative path and the bytes of every file of a package directory, with the program version and
        the cache schema version.

        Parameters
        ----------
        root : Path
            Package directory.

        Returns
        ----------
        str
            Hexadecimal sha256.
    """
    digest: "hashlib._Hash" = hashlib.sha256()
    digest.update(f"jccs {PROGRAM_VERSION} cache schema {CACHE_SCHEMA_VERSION}\0".encode("utf-8"))
    for path in _package_files(root):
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
