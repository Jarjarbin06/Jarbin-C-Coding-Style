import re
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.enums import ArgumentType
from sources.errors.exceptions import ValueConversionError
from sources.rules.arguments import ArgumentSpec, parse_template, split_list, types_compatible
from tests.JT.helpers import expect_error, suite_exit_code


def JT_argument_scalars() -> None:
    """
        int, float, bool, str and enum values are coerced and range-checked.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ArgumentSpec("n", ArgumentType.INT, minimum=1).coerce(" 20 "), 20, "invalid int")
    expect_error(ValueConversionError, ArgumentSpec("n", ArgumentType.INT, minimum=1).coerce, "0")
    expect_error(ValueConversionError, ArgumentSpec("n", ArgumentType.INT).coerce, "2.5")
    Assertion.eq(ArgumentSpec("f", ArgumentType.FLOAT).coerce("0.5"), 0.5, "invalid float")
    expect_error(ValueConversionError, ArgumentSpec("f", ArgumentType.FLOAT).coerce, "inf")
    Assertion(ArgumentSpec("b", ArgumentType.BOOL).coerce("true") is True, "invalid bool")
    expect_error(ValueConversionError, ArgumentSpec("b", ArgumentType.BOOL).coerce, "yes")
    Assertion.eq(ArgumentSpec("e", ArgumentType.ENUM, choices=("a", "b")).coerce("b"), "b", "invalid enum")
    expect_error(ValueConversionError, ArgumentSpec("e", ArgumentType.ENUM, choices=("a", "b")).coerce, "c")


def JT_argument_regex() -> None:
    """
        Regexes are compiled at load; invalid and oversized ones are rejected.

        Returns
        ----------
        None
            Nothing.
    """
    pattern = ArgumentSpec("r", ArgumentType.REGEX).coerce("^[a-z]+$")
    Assertion(isinstance(pattern, re.Pattern), "regex not compiled")
    expect_error(ValueConversionError, ArgumentSpec("r", ArgumentType.REGEX).coerce, "(")
    expect_error(ValueConversionError, ArgumentSpec("r", ArgumentType.REGEX).coerce, "a" * 1001)


def JT_argument_lists() -> None:
    """
        Lists split on lines when multi-line, else on commas; items are typed.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(split_list("a, b,,c"), ["a", "b", "c"], "invalid comma split")
    Assertion.eq(split_list("a,b\nc"), ["a,b", "c"], "multi-line list split on commas")
    numbers = ArgumentSpec("l", ArgumentType.LIST, item_type=ArgumentType.INT, minimum=0).coerce("1, 2")
    Assertion.eq(numbers, (1, 2), "invalid typed list")
    expect_error(ValueConversionError, ArgumentSpec("l", ArgumentType.LIST, item_type=ArgumentType.INT, minimum=0).coerce, "1, -2")
    Assertion.eq(ArgumentSpec("l", ArgumentType.LIST).coerce(""), (), "empty list not empty")


def JT_argument_word_set_and_path() -> None:
    """
        Word sets come inline or from a file next to the defining file; paths are resolved against it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        (base / "words.txt").write_text("# verbs\nGet\nset\n\n", encoding="utf-8")
        words = ArgumentSpec("w", ArgumentType.WORD_SET).coerce("file:words.txt", base)
        Assertion.eq(words, frozenset({"get", "set"}), "invalid word file")
        expect_error(ValueConversionError, ArgumentSpec("w", ArgumentType.WORD_SET).coerce, "file:missing.txt", base)
        Assertion.eq(ArgumentSpec("p", ArgumentType.PATH).coerce("data/x", base), base / "data" / "x", "invalid path")
    Assertion.eq(ArgumentSpec("w", ArgumentType.WORD_SET).coerce("A, b"), frozenset({"a", "b"}), "invalid inline word set")


def JT_argument_template() -> None:
    """
        Templates compile to anchored patterns with one named group per placeholder.

        Returns
        ----------
        None
            Nothing.
    """
    template = parse_template("/*\n** EPITECH PROJECT, {year}\n** {project}\n*/")
    Assertion.eq(template.placeholders, ("year", "project"), "invalid placeholders")
    pattern = template.compile({"year": r"\d{4}"})
    match = pattern.match("/*\n** EPITECH PROJECT, 2026\n** jccs\n*/\nint x;")
    Assertion(match is not None and match.group("year") == "2026", "template does not match")
    Assertion(pattern.match("/*\n** EPITECH PROJECT, 26\n** jccs\n*/") is None, "placeholder pattern ignored")


def JT_argument_type_compatibility() -> None:
    """
        `@argument` references need compatible types.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(types_compatible(ArgumentSpec("p", ArgumentType.FLOAT), ArgumentSpec("a", ArgumentType.INT)), "int cannot feed float")
    Assertion(not types_compatible(ArgumentSpec("p", ArgumentType.INT), ArgumentSpec("a", ArgumentType.FLOAT)), "float can feed int")
    Assertion(not types_compatible(ArgumentSpec("p", ArgumentType.LIST, item_type=ArgumentType.INT), ArgumentSpec("a", ArgumentType.LIST)), "list item types ignored")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/arguments.py.
JTT_JCCS_RULES_Arguments: JarTest = JarTest()
JTT_JCCS_RULES_Arguments.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Arguments.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Arguments))
