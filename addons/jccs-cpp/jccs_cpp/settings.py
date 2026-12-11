"""
    The `[addon:cpp]` keys read by the addon (plan 24, section 11.2): `standard` (read by the frontend and by the
    primitives with a minimum standard) and `project_name` (the `{PROJECT}` placeholder of guard and macro patterns).
    Every reader goes through these functions, so that a value is interpreted the same way everywhere, and
    `validate_settings` (the manifest validator) refuses a value when the configuration loads, before any file is
    analysed.
"""
import re
from collections.abc import Mapping
from typing import Any

from jccs_cpp.errors import CppSettingsError
from jccs_cpp.lexer import DEFAULT_STANDARD, STANDARDS


__all__ = ["PROJECT_NAME_KEY", "STANDARD_KEY", "project_identifier", "standard_of", "validate_settings"]


# Key of the C++ standard in `[addon:cpp]`.
STANDARD_KEY: str = "standard"

# Key of the project name in `[addon:cpp]`.
PROJECT_NAME_KEY: str = "project_name"

# Characters that cannot be part of an identifier; each run becomes one `_` in `{PROJECT}`.
NON_IDENTIFIER: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_]+")


def standard_of(settings: Mapping[str, Any]) -> int:
    """
        C++ standard of the project, from the `[addon:cpp]` values (the frontend reads `LanguageFrontend.settings`,
        primitives read `ProjectView.settings("cpp")`).

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:cpp]` values (empty when the section is absent).

        Returns
        ----------
        int
            11, 14, 17, 20 or 23 (the default, 20, when the key is absent or not a known standard).
    """
    value: Any = settings.get(STANDARD_KEY, DEFAULT_STANDARD) if isinstance(settings, Mapping) else DEFAULT_STANDARD
    try:
        standard: int = int(str(value).strip().removeprefix("c++").removeprefix("C++"))
    except ValueError:
        return DEFAULT_STANDARD
    return standard if standard in STANDARDS else DEFAULT_STANDARD


def project_identifier(settings: Mapping[str, Any], root_name: str) -> str:
    """
        `{PROJECT}` of the patterns: `project_name` (or the project directory name when it is empty), upper case, every
        run of non-identifier characters replaced by `_`, without leading or trailing `_`.

        Parameters
        ----------
        settings : Mapping[str, Any]
            Typed `[addon:cpp]` values.
        root_name : str
            Name of the project root directory.

        Returns
        ----------
        str
            The identifier (`MY_LIB`).

        Raises
        ----------
        CppSettingsError
            `project_name` is set and gives an empty identifier (`cpp:E0001`).
    """
    value: Any = settings.get(PROJECT_NAME_KEY, "") if isinstance(settings, Mapping) else ""
    configured: str = str(value).strip() if value is not None else ""
    identifier: str = NON_IDENTIFIER.sub("_", configured or root_name).strip("_").upper()
    if configured and not identifier:
        raise CppSettingsError(f"[addon:cpp] {PROJECT_NAME_KEY} = {configured!r} gives an empty identifier.")
    return identifier


def validate_settings(values: Mapping[str, Any]) -> None:
    """
        Settings validator of the manifest: refuses the `[addon:cpp]` values the addon cannot use, when the
        configuration loads. The error names its key, so that JCCS reports the line of that key.

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values of `[addon:cpp]`, defaults included.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        CppSettingsError
            `standard` is not 11, 14, 17, 20 or 23, or `project_name` gives an empty identifier (`cpp:E0001`).
    """
    standard: Any = values.get(STANDARD_KEY, DEFAULT_STANDARD)
    if str(standard).strip() not in {str(known) for known in STANDARDS}:
        raise CppSettingsError(f"[addon:cpp] {STANDARD_KEY} = {standard!r} is not a C++ standard the addon knows.",
                               "Set standard in [addon:cpp] to 11, 14, 17, 20 or 23.", key=STANDARD_KEY)
    try:
        project_identifier(values, "")
    except CppSettingsError as error:
        raise CppSettingsError(error.detail, CppSettingsError.advice, key=PROJECT_NAME_KEY) from None
