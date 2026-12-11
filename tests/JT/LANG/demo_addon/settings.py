"""
    Settings of the test-only `demo` addon: the validator of `[addon:demo]` (`Addon.validate_settings`), the reader of
    its project file `demo.toml` (`Language.project_files`), and the configuration errors both raise.

    `demo.toml` holds `keyword = <word>` lines and `#` comments; its keyword is used when `[addon:demo]` sets none. A
    keyword `CRASHVALIDATOR` makes the validator raise a `RuntimeError`, to test a validator bug.
"""
import re
from collections.abc import Mapping
from typing import Any

from jccs_api.errors import ConfigError


__all__ = ["DemoKeywordError", "DemoProjectFileError", "PROJECT_FILE", "project_keyword", "refuse_settings", "validate_settings"]


# Project file the demo frontend reads (`Language.project_files`).
PROJECT_FILE: str = "demo.toml"

# A function keyword: a word that is not a statement keyword of the language.
KEYWORD_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Words a function keyword cannot be: they open or close other statements.
RESERVED_WORDS: frozenset[str] = frozenset({"end", "while", "call"})

# Keyword that makes the validator raise something else than a configuration error (a deliberate addon bug).
CRASH_KEYWORD: str = "CRASHVALIDATOR"

# One meaningful line of `demo.toml`.
PROJECT_LINE_PATTERN: re.Pattern[str] = re.compile(r"\s*keyword\s*=\s*(?P<value>[A-Za-z_][A-Za-z0-9_]*)\s*")


class DemoKeywordError(ConfigError):
    """
        `[addon:demo] keyword` is not a usable function keyword.
        (JException -> JccsError -> ConfigError -> DemoKeywordError)

        Attributes
        ----------
        code : str
            `demo:E0001`.
        advice : str
            How to fix it.
    """

    code = "demo:E0001"
    advice = "Write a word that is not end, while or call."


class DemoProjectFileError(ConfigError):
    """
        `demo.toml` has a line that is not `keyword = <word>` or a comment.
        (JException -> JccsError -> ConfigError -> DemoProjectFileError)

        Attributes
        ----------
        code : str
            `demo:E0002`.
        advice : str
            How to fix it.
    """

    code = "demo:E0002"
    advice = "Write keyword = <word> lines and # comments only."


def validate_settings(values: Mapping[str, Any]) -> None:
    """
        Validate the typed `[addon:demo]` values beyond their types.

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values (the defaults when the section is absent).

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        DemoKeywordError
            `keyword` is not a word, or is a statement keyword.
        RuntimeError
            `keyword` is CRASH_KEYWORD (a deliberate bug).
    """
    keyword: str = str(values.get("keyword", ""))
    if keyword == CRASH_KEYWORD:
        raise RuntimeError("demo validator bug")
    if not KEYWORD_PATTERN.fullmatch(keyword) or keyword in RESERVED_WORDS:
        raise DemoKeywordError(f"Invalid function keyword {keyword!r} in [addon:demo].", DemoKeywordError.advice, key="keyword")


def refuse_settings(values: Mapping[str, Any]) -> None:
    """
        A validator that refuses any value without naming a key (tests locate the error at the section).

        Parameters
        ----------
        values : Mapping[str, Any]
            Typed values.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        DemoKeywordError
            Always.
    """
    raise DemoKeywordError(f"The demo settings {dict(values)!r} are refused.")


def project_keyword(files: Mapping[str, str], *, strict: bool) -> str | None:
    """
        Function keyword of `demo.toml`, the last `keyword = <word>` line.

        Parameters
        ----------
        files : Mapping[str, str]
            Project files of the frontend (`LanguageFrontend.project_files`).
        strict : bool
            Whether a malformed line raises (in `hints`) or is ignored (in `analyse`, which never raises).

        Returns
        ----------
        str | None
            The keyword, or None without file or keyword line.

        Raises
        ----------
        DemoProjectFileError
            `strict` and a line is malformed.
    """
    text: str | None = files.get(PROJECT_FILE)
    if text is None:
        return None
    found: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match: re.Match[str] | None = PROJECT_LINE_PATTERN.fullmatch(line)
        if match is not None:
            found = match.group("value")
        elif strict:
            raise DemoProjectFileError(f"Invalid line {line.strip()!r}.", DemoProjectFileError.advice, path=PROJECT_FILE, line=number)
    return found
