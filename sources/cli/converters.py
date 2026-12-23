from pathlib import Path

from sources.errors.usage import ValueConversionError
from sources.utils.sizes import MAX_MEMORY_FLOOR, MAX_MEMORY_NONE, MEMORY_UNITS, parse_memory_size


# Literal accepted by `positive_int_or_auto` to let JCCS choose the value.
AUTO_KEYWORD: str = "auto"



def _parse_int(raw: str) -> int:
    """
        Parse a base-10 integer.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        int
            The parsed integer.

        Raises
        ----------
        ValueConversionError
            The value is not an integer.
    """
    try:
        return int(raw)
    except ValueError as error:
        raise ValueConversionError("not an integer", raw) from error


def _parse_float(raw: str) -> float:
    """
        Parse a decimal number.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        float
            The parsed number.

        Raises
        ----------
        ValueConversionError
            The value is not a number.
    """
    try:
        return float(raw)
    except ValueError as error:
        raise ValueConversionError("not a number", raw) from error


def non_empty_path(raw: str) -> Path:
    """
        Convert a flag value into a path. `-` is kept as is and means stdin/stdout.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        Path
            The converted path (not resolved, existence not checked).

        Raises
        ----------
        ValueConversionError
            The value is empty.
    """
    if not raw:
        raise ValueConversionError("path must not be empty", raw)
    return Path(raw)


def non_empty_str(raw: str) -> str:
    """
        Accept any non-empty string.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        str
            The value unchanged.

        Raises
        ----------
        ValueConversionError
            The value is empty.
    """
    if not raw:
        raise ValueConversionError("value must not be empty", raw)
    return raw


def non_negative_int(raw: str) -> int:
    """
        Convert a flag value into an integer >= 0.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        int
            The converted integer.

        Raises
        ----------
        ValueConversionError
            The value is not an integer or is negative.
    """
    value: int = _parse_int(raw)
    if value < 0:
        raise ValueConversionError("must be >= 0", raw)
    return value


def positive_int(raw: str) -> int:
    """
        Convert a flag value into an integer >= 1.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        int
            The converted integer.

        Raises
        ----------
        ValueConversionError
            The value is not an integer or is lower than 1.
    """
    value: int = _parse_int(raw)
    if value < 1:
        raise ValueConversionError("must be >= 1", raw)
    return value


def positive_int_or_auto(raw: str) -> int | None:
    """
        Convert a flag value into an integer >= 1, or None for `auto`.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        int | None
            The converted integer, or None when the user asked for `auto`.

        Raises
        ----------
        ValueConversionError
            The value is neither `auto` nor an integer >= 1.
    """
    if raw == AUTO_KEYWORD:
        return None
    try:
        return positive_int(raw)
    except ValueConversionError as error:
        raise ValueConversionError(f"expected a number >= 1 or {AUTO_KEYWORD}", raw) from error


def positive_float(raw: str) -> float:
    """
        Convert a flag value into a float > 0.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        float
            The converted float.

        Raises
        ----------
        ValueConversionError
            The value is not a number or is not strictly positive.
    """
    value: float = _parse_float(raw)
    if not value > 0:
        raise ValueConversionError("must be > 0", raw)
    return value


def watch_interval(raw: str) -> float:
    """
        Convert a `watch --interval` value: seconds from 0.1 to 10 (plan 14, section 4.1).

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        float
            The seconds.

        Raises
        ----------
        ValueConversionError
            The value is not a number or is out of range.
    """
    value: float = _parse_float(raw)
    if not 0.1 <= value <= 10:
        raise ValueConversionError("must be between 0.1 and 10 seconds", raw)
    return value


def watch_debounce(raw: str) -> float:
    """
        Convert a `watch --debounce` value: seconds from 0 to 5 (plan 14, section 4.1).

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        float
            The seconds.

        Raises
        ----------
        ValueConversionError
            The value is not a number or is out of range.
    """
    value: float = _parse_float(raw)
    if not 0 <= value <= 5:
        raise ValueConversionError("must be between 0 and 5 seconds", raw)
    return value


def watch_format(raw: str) -> str:
    """
        Convert a `watch -f` value: `text` or `json` (plan 14, section 4.3).

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        str
            The format.

        Raises
        ----------
        ValueConversionError
            Another format (junit, sarif and github are not available with watch).
    """
    if raw not in ("text", "json"):
        raise ValueConversionError("must be text or json with watch (write other formats with --report FORMAT:PATH)", raw)
    return raw


# Requirement of the values each converter accepts, shown by the shell completion when a value is typed (`zsh`
# message, `fish` description); a ValueSpec `requirement` wins over it.
CONVERTER_REQUIREMENTS: dict[object, str] = {
    int: "integer",
    non_negative_int: "number >= 0",
    positive_int: "number >= 1",
    positive_int_or_auto: f"number >= 1 or {AUTO_KEYWORD}",
    positive_float: "number > 0",
    watch_interval: "seconds, 0.1 to 10",
    watch_debounce: "seconds, 0 to 5",
}


def memory_size(raw: str) -> str:
    """
        Check a `--max-memory` value (`parse_memory_size`) and keep it as written, `none` included.

        Parameters
        ----------
        raw : str
            The value as typed by the user.

        Returns
        ----------
        str
            The value.

        Raises
        ----------
        ValueConversionError
            The value is not a size or is below the smallest budget (exit 2).
    """
    if not raw.strip():
        raise ValueConversionError(f"must be a memory size such as 768M or 1G, or {MAX_MEMORY_NONE}", raw)
    try:
        parse_memory_size(raw)
    except ValueError as error:
        raise ValueConversionError(str(error), raw) from None
    return raw.strip()
