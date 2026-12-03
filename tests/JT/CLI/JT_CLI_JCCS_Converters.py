from math import inf
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.converters import (
    AUTO_KEYWORD,
    non_empty_path,
    non_empty_str,
    non_negative_int,
    positive_float,
    positive_int,
    positive_int_or_auto,
)
from sources.errors.exceptions import ValueConversionError
from tests.JT.helpers import expect_error, suite_exit_code


# ---------------------------------------------------------------------------
# Paths and strings
# ---------------------------------------------------------------------------

def JT_non_empty_path_valid() -> None:
    """
        A non-empty value becomes an unresolved Path.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(non_empty_path("src/main.c"), Path("src/main.c"), "invalid path")
    Assertion.eq(non_empty_path("../x"), Path("../x"), "path must not be resolved")


def JT_non_empty_path_dash() -> None:
    """
        "-" is kept as is (stdin/stdout).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(non_empty_path("-"), Path("-"), "dash not kept")


def JT_non_empty_path_empty() -> None:
    """
        An empty path is rejected with a reason and the raw value.

        Returns
        ----------
        None
            Nothing.
    """
    error: ValueConversionError | None = expect_error(ValueConversionError, non_empty_path, "")

    if error is not None:
        Assertion.eq(error.reason, "path must not be empty", "invalid reason")
        Assertion.eq(error.raw, "", "invalid raw value")


def JT_non_empty_str() -> None:
    """
        Non-empty strings are returned unchanged, empty ones are rejected.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(non_empty_str("main"), "main", "value changed")
    Assertion.eq(non_empty_str(" "), " ", "whitespace must be accepted")

    error: ValueConversionError | None = expect_error(ValueConversionError, non_empty_str, "")

    if error is not None:
        Assertion.eq(error.reason, "value must not be empty", "invalid reason")


# ---------------------------------------------------------------------------
# Integers
# ---------------------------------------------------------------------------

def JT_non_negative_int_valid() -> None:
    """
        Zero and positive integers are accepted.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(non_negative_int("0"), 0, "invalid 0")
    Assertion.eq(non_negative_int("42"), 42, "invalid 42")
    Assertion.eq(non_negative_int("+7"), 7, "invalid +7")


def JT_non_negative_int_negative() -> None:
    """
        Negative integers are rejected.

        Returns
        ----------
        None
            Nothing.
    """
    error: ValueConversionError | None = expect_error(ValueConversionError, non_negative_int, "-1")

    if error is not None:
        Assertion.eq(error.reason, "must be >= 0", "invalid reason")


def JT_non_negative_int_not_integer() -> None:
    """
        Non-integer values are rejected as "not an integer".

        Returns
        ----------
        None
            Nothing.
    """
    for raw in ("abc", "1.5", "", "1e3"):
        error: ValueConversionError | None = expect_error(
            ValueConversionError, non_negative_int, raw, message=f"'{raw}' accepted"
        )

        if error is not None:
            Assertion.eq(error.reason, "not an integer", f"invalid reason for '{raw}'")
            Assertion.eq(error.raw, raw, f"invalid raw value for '{raw}'")


def JT_positive_int() -> None:
    """
        positive_int accepts integers >= 1 only.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(positive_int("1"), 1, "invalid 1")
    Assertion.eq(positive_int("16"), 16, "invalid 16")

    error: ValueConversionError | None = expect_error(ValueConversionError, positive_int, "0")

    if error is not None:
        Assertion.eq(error.reason, "must be >= 1", "invalid reason")

    expect_error(ValueConversionError, positive_int, "x", message="non-integer accepted")


def JT_positive_int_or_auto() -> None:
    """
        The `auto` keyword maps to None, anything else must be an integer >= 1.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(AUTO_KEYWORD, "auto", "invalid auto keyword")
    Assertion(positive_int_or_auto("auto") is None, "auto not mapped to None")
    Assertion.eq(positive_int_or_auto("4"), 4, "invalid 4")

    expect_error(ValueConversionError, positive_int_or_auto, "0", message="0 accepted")
    expect_error(ValueConversionError, positive_int_or_auto, "AUTO", message="keyword must be case-sensitive")


# ---------------------------------------------------------------------------
# Floats
# ---------------------------------------------------------------------------

def JT_positive_float_valid() -> None:
    """
        Strictly positive numbers are accepted and returned as float.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(positive_float("0.5"), 0.5, "invalid 0.5")
    Assertion.eq(positive_float("2"), 2.0, "integer input not returned as float")
    Assertion.eq(positive_float("inf"), inf, "invalid inf")


def JT_positive_float_invalid() -> None:
    """
        Zero, negative numbers and NaN are rejected as "must be > 0"; text as "not a number".

        Returns
        ----------
        None
            Nothing.
    """
    for raw in ("0", "-1.5", "nan"):
        error: ValueConversionError | None = expect_error(
            ValueConversionError, positive_float, raw, message=f"'{raw}' accepted"
        )

        if error is not None:
            Assertion.eq(error.reason, "must be > 0", f"invalid reason for '{raw}'")

    error = expect_error(ValueConversionError, positive_float, "fast")

    if error is not None:
        Assertion.eq(error.reason, "not a number", "invalid reason for text")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/converters.py.
JTT_JCCS_CLI_Converters: JarTest = JarTest()
JTT_JCCS_CLI_Converters.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_CLI_Converters.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_CLI_Converters))
