"""
    Typed values of `[addon:python]` (plan 23, sections 8.2 and 8.3): the target version of the parser and the module
    lists. Every function here is pure: the caller gives the text of `pyproject.toml` when it has one.
"""
import re
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from jccs_python.addon import DEFAULT_TARGET_VERSION, DEFAULT_TEST_FILES
from jccs_python.errors import ModuleNameError, TargetVersionError


__all__ = [
    "MINIMUM_TARGET",
    "PythonSettings",
    "module_names",
    "read_settings",
    "requires_python_bound",
    "resolve_target_version",
    "running_version",
    "validate_settings",
]


# Oldest version `ast.parse(feature_version=)` is asked for (plan 23, section 8.3).
MINIMUM_TARGET: tuple[int, int] = (3, 7)

# Key of `[addon:python]` holding the target version.
TARGET_VERSION_KEY: str = "target_version"

# Key of `[addon:python]` holding the first-party top-level modules.
FIRST_PARTY_KEY: str = "known_first_party"

# Key of `[addon:python]` holding the third-party top-level modules.
THIRD_PARTY_KEY: str = "known_third_party"

# Key of `[addon:python]` holding the test file globs.
TEST_FILES_KEY: str = "test_files"

# A `target_version` value: `3.N`.
VERSION_PATTERN: re.Pattern[str] = re.compile(r"(\d+)\.(\d+)")

# One PEP 440 specifier of `requires-python`: operator and version (`>=3.10`, `~=3.11.2`, `==3.12.*`).
SPECIFIER_PATTERN: re.Pattern[str] = re.compile(r"\s*(~=|===|==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)(\.\*)?\s*")

# Specifier operators that give a lower bound (`!=`, `<` and `<=` give none).
LOWER_BOUND_OPERATORS: frozenset[str] = frozenset({"~=", "===", "==", ">=", ">"})

# Line of a TOML error in its message (`TOMLDecodeError.lineno` exists from Python 3.14 only).
TOML_LINE_PATTERN: re.Pattern[str] = re.compile(r"\(at line (\d+), column \d+\)")

# The `requires-python` key of `pyproject.toml`, to locate the errors of its value.
REQUIRES_PYTHON_PATTERN: re.Pattern[str] = re.compile(r"^[ \t]*[\"']?requires-python[\"']?[ \t]*=", re.MULTILINE)

# A dotted module name (`pkg`, `pkg.sub`).
MODULE_PATTERN: re.Pattern[str] = re.compile(r"[^\W\d]\w*(\.[^\W\d]\w*)*")


@dataclass(frozen=True, slots=True)
class PythonSettings:
    """
        The `[addon:python]` values the frontend and the primitives read, validated.
        (dataclass)

        Attributes
        ----------
        target_version : str
            `auto` or `3.N`, as written.
        known_first_party : tuple[str, ...]
            Top-level modules of the project.
        known_third_party : tuple[str, ...]
            Top-level modules installed from outside.
        test_files : tuple[str, ...]
            Globs of the test modules.
    """

    target_version: str = DEFAULT_TARGET_VERSION
    known_first_party: tuple[str, ...] = ()
    known_third_party: tuple[str, ...] = ()
    test_files: tuple[str, ...] = DEFAULT_TEST_FILES


def running_version() -> tuple[int, int]:
    """
        Major and minor version of the interpreter running JCCS.

        Returns
        ----------
        tuple[int, int]
            The version.
    """
    return sys.version_info.major, sys.version_info.minor


def _checked(version: tuple[int, int], origin: str, running: tuple[int, int], path: str | None = None, line: int | None = None) -> tuple[int, int]:
    """
        Refuse a version outside 3.7 to the running interpreter.

        Parameters
        ----------
        version : tuple[int, int]
            The version.
        origin : str
            Where it comes from, for the message.
        running : tuple[int, int]
            The running interpreter.
        path : str | None
            File it was read from (None: the `target_version` key).
        line : int | None
            Line of the value in that file.

        Returns
        ----------
        tuple[int, int]
            The version.

        Raises
        ----------
        TargetVersionError
            The version is too old, or newer than the interpreter.
    """
    key: str | None = None if path is not None else TARGET_VERSION_KEY
    if version < MINIMUM_TARGET or version[0] != MINIMUM_TARGET[0]:
        raise TargetVersionError(f"{origin} ({version[0]}.{version[1]}) is older than Python 3.7.", TargetVersionError.advice, path=path, line=line, key=key)
    if version > running:
        raise TargetVersionError(f"{origin} ({version[0]}.{version[1]}) is newer than the running Python {running[0]}.{running[1]}: its syntax cannot be parsed.",
                                 TargetVersionError.advice, path=path, line=line, key=key)
    return version


def requires_python_bound(specifier: str, path: str | None = None, line: int | None = None) -> tuple[int, int] | None:
    """
        Lowest major and minor version a `requires-python` specifier allows (`>=3.10,<4` -> 3.10).

        Parameters
        ----------
        specifier : str
            The PEP 440 specifier set.
        path : str | None
            File it was read from, for errors.
        line : int | None
            Line of the specifier in that file, for errors.

        Returns
        ----------
        tuple[int, int] | None
            The bound, or None when no specifier gives a lower bound.

        Raises
        ----------
        TargetVersionError
            The specifier is not a PEP 440 specifier set.
    """
    bound: tuple[int, int] | None = None
    for part in specifier.split(","):
        if not part.strip():
            continue
        match: re.Match[str] | None = SPECIFIER_PATTERN.fullmatch(part)
        if match is None:
            raise TargetVersionError(f"Invalid requires-python specifier {part.strip()!r}.", TargetVersionError.advice, path=path, line=line)
        if match.group(1) not in LOWER_BOUND_OPERATORS:
            continue
        numbers: list[int] = [int(item) for item in match.group(2).split(".")]
        version: tuple[int, int] = (numbers[0], numbers[1] if len(numbers) > 1 else 0)
        bound = version if bound is None else max(bound, version)
    return bound


def _pyproject_specifier(pyproject: str, path: str) -> str | None:
    """
        `[project] requires-python` of a `pyproject.toml`.

        Parameters
        ----------
        pyproject : str
            Text of the file.
        path : str
            Its path, for errors.

        Returns
        ----------
        str | None
            The specifier, or None when the file has no such key.

        Raises
        ----------
        TargetVersionError
            The file is not valid TOML, or the key is not a string.
    """
    try:
        data: dict[str, Any] = tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError as error:
        found: re.Match[str] | None = TOML_LINE_PATTERN.search(str(error))
        line: int | None = getattr(error, "lineno", None) or (int(found.group(1)) if found is not None else None)
        raise TargetVersionError(f"Cannot read {path}: {error}.", TargetVersionError.advice, path=path, line=line) from None
    project: Any = data.get("project")
    value: Any = project.get("requires-python") if isinstance(project, dict) else None
    if value is not None and not isinstance(value, str):
        raise TargetVersionError(f"requires-python of {path} is not a string.", TargetVersionError.advice, path=path, line=requires_python_line(pyproject))
    return value


def resolve_target_version(value: str, pyproject: str | None = None, running: tuple[int, int] | None = None, path: str = "pyproject.toml") -> tuple[int, int]:
    """
        Version the parser targets (plan 23, section 8.3): `3.N` as written, or for `auto` the lower bound of
        `requires-python` of `pyproject.toml`, else the running interpreter.

        Parameters
        ----------
        value : str
            `target_version` of `[addon:python]`.
        pyproject : str | None
            Text of `pyproject.toml` at the project root, or None without one.
        running : tuple[int, int] | None
            The running interpreter (None: this one).
        path : str
            Path of `pyproject.toml`, for errors.

        Returns
        ----------
        tuple[int, int]
            The target version.

        Raises
        ----------
        TargetVersionError
            The value, the file or its specifier is invalid, or the version is outside 3.7 to the interpreter.
    """
    current: tuple[int, int] = running if running is not None else running_version()
    text: str = str(value).strip()
    if text != DEFAULT_TARGET_VERSION:
        match: re.Match[str] | None = VERSION_PATTERN.fullmatch(text)
        if match is None:
            raise TargetVersionError(f"Invalid target_version {text!r}: expected auto or 3.N.", TargetVersionError.advice, key=TARGET_VERSION_KEY)
        return _checked((int(match.group(1)), int(match.group(2))), "target_version", current)
    if pyproject is None:
        return current
    specifier: str | None = _pyproject_specifier(pyproject, path)
    line: int | None = requires_python_line(pyproject)
    bound: tuple[int, int] | None = requires_python_bound(specifier, path, line) if specifier is not None else None
    return current if bound is None else _checked(bound, f"the lowest version allowed by requires-python of {path}", current, path, line)


def requires_python_line(pyproject: str) -> int | None:
    """
        Line of the `requires-python` key in the text of a `pyproject.toml`.

        Parameters
        ----------
        pyproject : str
            Text of the file.

        Returns
        ----------
        int | None
            1-based line, or None when the key is absent.
    """
    found: re.Match[str] | None = REQUIRES_PYTHON_PATTERN.search(pyproject)
    return pyproject.count("\n", 0, found.start()) + 1 if found is not None else None


def module_names(items: Iterable[Any], key: str) -> tuple[str, ...]:
    """
        Validate the items of a module list of `[addon:python]`.

        Parameters
        ----------
        items : Iterable[Any]
            The items.
        key : str
            Name of the key, for errors.

        Returns
        ----------
        tuple[str, ...]
            The names, stripped.

        Raises
        ----------
        ModuleNameError
            An item is not a dotted module name.
    """
    names: list[str] = []
    for item in items:
        name: str = str(item).strip()
        if not MODULE_PATTERN.fullmatch(name):
            raise ModuleNameError(f"{key} of [addon:python]: {name!r} is not a module name.", ModuleNameError.advice, key=key)
        names.append(name)
    return tuple(names)


def read_settings(values: Mapping[str, Any]) -> PythonSettings:
    """
        Validated `[addon:python]` values (keys left out take their defaults).

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values of `[addon:python]` (empty when the section is absent).

        Returns
        ----------
        PythonSettings
            The settings.

        Raises
        ----------
        ModuleNameError
            A module list holds an invalid name.
    """
    return PythonSettings(
        target_version=str(values.get(TARGET_VERSION_KEY) or DEFAULT_TARGET_VERSION),
        known_first_party=module_names(values.get(FIRST_PARTY_KEY) or (), FIRST_PARTY_KEY),
        known_third_party=module_names(values.get(THIRD_PARTY_KEY) or (), THIRD_PARTY_KEY),
        test_files=tuple(str(item) for item in values.get(TEST_FILES_KEY, DEFAULT_TEST_FILES) or ()),
    )


def validate_settings(values: Mapping[str, Any]) -> None:
    """
        Settings validator of the manifest: refuses the `[addon:python]` values the key types cannot, when the
        configuration loads. `target_version = auto` depends on `pyproject.toml` and is resolved by the frontend.

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values of `[addon:python]`, defaults included.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        TargetVersionError
            `target_version` is neither `auto` nor a version from 3.7 to the running interpreter (`python:E0001`).
        ModuleNameError
            An item of `known_first_party` or `known_third_party` is not a module name (`python:E0002`).
    """
    settings: PythonSettings = read_settings(values)
    if settings.target_version.strip() != DEFAULT_TARGET_VERSION:
        resolve_target_version(settings.target_version)
