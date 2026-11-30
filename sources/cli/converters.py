from pathlib import Path

from sources.errors.exceptions import ValueConversionError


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
    return positive_int(raw)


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
