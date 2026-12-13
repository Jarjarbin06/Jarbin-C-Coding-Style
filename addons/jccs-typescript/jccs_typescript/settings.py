"""
    The `[addon:typescript]` keys read by the addon (plan 27, section 11.2): `tsconfig` (the tsconfig file the frontend
    reads), `entry_points` (globs of the modules whose exports are the public API) and `test_files` (globs of the test
    files). Every reader goes through these functions, so that a value is interpreted the same way everywhere; the
    problems they find are raised by `jccs_typescript.errors:validate_settings` when the configuration loads.
"""
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from jccs_typescript.constants import (
    DEFAULT_ENTRY_POINTS, DEFAULT_TEST_FILES, DEFAULT_TSCONFIG, ENTRY_POINTS_KEY, TEST_FILES_KEY, TSCONFIG_KEY,
)


__all__ = ["entry_points_of", "glob_problem", "test_files_of", "tsconfig_of", "tsconfig_problem"]


# A Windows drive at the start of a path (`C:`), which is never inside the project.
DRIVE_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z]:")


def _globs(settings: Mapping[str, Any], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """
        Globs of a list key, stripped, empty items dropped.

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values.
        key : str
            The key.
        default : tuple[str, ...]
            Value when the key is absent.

        Returns
        ----------
        tuple[str, ...]
            The globs.
    """
    value: Any = settings.get(key, default) if isinstance(settings, Mapping) else default
    if value is None:
        return default
    items: list[Any] = [value] if isinstance(value, str) else list(value)
    return tuple(str(item).strip() for item in items if str(item).strip())


def tsconfig_of(settings: Mapping[str, Any]) -> str:
    """
        Path of the tsconfig file, relative to the project root, in POSIX form.

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values (empty when the section is absent).

        Returns
        ----------
        str
            The path (`tsconfig.json` by default).
    """
    value: Any = settings.get(TSCONFIG_KEY, DEFAULT_TSCONFIG) if isinstance(settings, Mapping) else DEFAULT_TSCONFIG
    text: str = str(value).strip().replace("\\", "/") if value is not None else ""
    return text or DEFAULT_TSCONFIG


def entry_points_of(settings: Mapping[str, Any]) -> tuple[str, ...]:
    """
        Globs of the entry points (empty: the `main`, `types` and `exports` of `package.json`).

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values.

        Returns
        ----------
        tuple[str, ...]
            The globs.
    """
    return _globs(settings, ENTRY_POINTS_KEY, DEFAULT_ENTRY_POINTS)


def test_files_of(settings: Mapping[str, Any]) -> tuple[str, ...]:
    """
        Globs of the test files.

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values.

        Returns
        ----------
        tuple[str, ...]
            The globs.
    """
    return _globs(settings, TEST_FILES_KEY, DEFAULT_TEST_FILES)


def tsconfig_problem(path: str) -> str | None:
    """
        Why a tsconfig path cannot be used: it must be relative and stay inside the project.

        Parameters
        ----------
        path : str
            The configured path.

        Returns
        ----------
        str | None
            The problem, or None for a usable path.
    """
    text: str = path.strip().replace("\\", "/")
    if not text:
        return "is empty"
    if text.startswith("/") or DRIVE_PATTERN.match(text):
        return "is absolute: it must be relative to the project root"
    depth: int = 0
    for part in PurePosixPath(text).parts:
        if part == "..":
            depth -= 1
            if depth < 0:
                return "leaves the project"
        elif part != ".":
            depth += 1
    if depth <= 0:
        return "names no file"
    return None


def glob_problem(pattern: str) -> str | None:
    """
        Why a glob of `entry_points` or `test_files` is invalid: absolute, leaving the project, or with an unclosed
        `[` set.

        Parameters
        ----------
        pattern : str
            The glob.

        Returns
        ----------
        str | None
            The problem, or None for a valid glob.
    """
    text: str = pattern.strip()
    if not text:
        return "is empty"
    if text.startswith("/") or DRIVE_PATTERN.match(text):
        return "is absolute: globs are relative to the project root"
    if ".." in PurePosixPath(text.replace("\\", "/")).parts:
        return "leaves the project"
    position: int = 0
    while position < len(text):
        if text[position] == "[":
            closing: int = text.find("]", position + 2)
            if closing < 0:
                return "has an unclosed '['"
            position = closing
        position += 1
    return None
