from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec
from sources.cli.context import FlagValue, ParsedArguments
from sources.cli.converters import non_empty_path
from sources.cli.parser import ArgumentParser, is_flag_token
from sources.enums import RepeatPolicy, SeverityLevel
from sources.errors.internal import FlagDefinitionError
from sources.errors.usage import (
    ConflictingFlagsError,
    DuplicateFlagError,
    InvalidFlagValueError,
    MissingFlagValueError,
    MissingRequiredFlagError,
    UnexpectedArgumentError,
    UnexpectedFlagValueError,
    UnknownCommandError,
    UnknownFlagError,
)
from tests.JT.helpers import expect_error, suite_exit_code


# Subcommand exercising every flag shape, repeat policy and relation.
LEAF_COMMAND: CommandSpec = CommandSpec(
    name="leaf",
    description="Leaf command.",
    flags=(
        FlagSpec(name="fast", short="-f", long="--fast", description="Fast mode."),
        FlagSpec(
            name="out", short="-o", long="--out", description="Output path.",
            values=(ValueSpec("path", non_empty_path),),
        ),
        FlagSpec(
            name="level", long="--level", description="Severity level.",
            values=(ValueSpec("level", SeverityLevel),), default=SeverityLevel.MINOR,
        ),
        FlagSpec(
            name="pair", long="--pair", description="Key/value pair.",
            values=(ValueSpec("key"), ValueSpec("value")),
        ),
        FlagSpec(
            name="items", short="-i", long="--items", description="Items.",
            values=(ValueSpec("item"),), variadic=True, repeat=RepeatPolicy.ACCUMULATE, default=(),
        ),
        FlagSpec(
            name="groups", long="--groups", description="Grouped values.",
            values=(ValueSpec("a"), ValueSpec("b")), variadic=True, default=(),
        ),
        FlagSpec(
            name="count", short="-n", long="--count", description="A count.",
            values=(ValueSpec("n", int),), repeat=RepeatPolicy.LAST_WINS,
        ),
        FlagSpec(
            name="tag", short="-t", long="--tag", description="A tag.",
            values=(ValueSpec("tag"),), repeat=RepeatPolicy.ACCUMULATE, default=(),
        ),
        FlagSpec(name="loud", short="-l", long="--loud", description="Loud output."),
        FlagSpec(name="quiet", short="-q", long="--quiet", description="Quiet output.", conflicts=("loud",)),
        FlagSpec(name="dry", long="--dry", description="Dry run.", requires=("fast",)),
        FlagSpec(name="plain", long="--plain", description="Plain output.", conflicts=("color",)),
        FlagSpec(name="red", long="--red", description="Red."),
        FlagSpec(name="blue", long="--blue", description="Blue."),
    ),
    exclusive_groups=(("red", "blue"),),
)

# Subcommand without any flag.
OTHER_COMMAND: CommandSpec = CommandSpec(name="other", description="Other command.")

# Root of the test command tree.
TEST_ROOT: CommandSpec = CommandSpec(
    name="prog",
    description="Test program.",
    flags=(
        FlagSpec(name="color", long="--color", description="Colors.", inherited=True),
        FlagSpec(name="version", short="-v", long="--version", description="Version."),
        FlagSpec(
            name="names", long="--names", description="Names.",
            values=(ValueSpec("name"),), variadic=True, inherited=True, default=(),
        ),
    ),
    subcommands=(LEAF_COMMAND, OTHER_COMMAND),
)

# Parser shared by every test (it is stateless).
PARSER: ArgumentParser = ArgumentParser(TEST_ROOT)


def _parse(*argv: str) -> ParsedArguments:
    """
        Parse tokens with the test parser.

        Parameters
        ----------
        *argv : str
            Tokens, without the program name.

        Returns
        ----------
        ParsedArguments
            The parse result.

        Raises
        ----------
        UsageError
            The command line is invalid.
    """
    return PARSER.parse(argv)


# ---------------------------------------------------------------------------
# is_flag_token
# ---------------------------------------------------------------------------

def JT_is_flag_token() -> None:
    """
        Flags are "-x", "-xyz", "--long" and "--long=value"; "-", "--", numbers and words are not.

        Returns
        ----------
        None
            Nothing.
    """
    for token in ("-x", "-xyz", "--long", "--long=value", "-1a"):
        Assertion(is_flag_token(token), f"'{token}' not seen as a flag")

    for token in ("-", "--", "-1", "-0.5", "-42", "word", ""):
        Assertion(not is_flag_token(token), f"'{token}' seen as a flag")


# ---------------------------------------------------------------------------
# Parser setup
# ---------------------------------------------------------------------------

def JT_parser_validates_tree() -> None:
    """
        Building a parser validates the whole command tree.

        Returns
        ----------
        None
            Nothing.
    """
    invalid: CommandSpec = CommandSpec(
        "prog", "Program.",
        flags=(FlagSpec(name="fast", long="--fast", description="Fast.", conflicts=("ghost",)),),
    )

    expect_error(FlagDefinitionError, ArgumentParser, invalid, message="invalid tree accepted")
    Assertion(PARSER.root is TEST_ROOT, "root not kept")


def JT_parser_empty_command_line() -> None:
    """
        An empty command line selects the root and reports every default.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse()

    Assertion.eq(parsed.path, (), "a subcommand was selected")
    Assertion.eq(parsed.value("color"), False, "invalid switch default")
    Assertion.eq(parsed.value("names"), (), "invalid variadic default")
    Assertion.eq(parsed.root.called, (), "flags reported as called")


def JT_parser_subcommand_defaults() -> None:
    """
        Every flag of the selected subcommand is present with its default.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf")

    Assertion.eq(parsed.path, ("leaf",), "subcommand not selected")
    Assertion.eq(parsed.value("level"), SeverityLevel.MINOR, "invalid declared default")
    Assertion.eq(parsed.value("items"), (), "invalid accumulate default")
    Assertion(parsed.value("out") is None, "undeclared default should be None")
    Assertion.eq(parsed.value("fast"), False, "invalid switch default")
    Assertion.eq(parsed.flag("fast").count, 0, "invalid count")
    Assertion(parsed.flag("fast").token is None, "token should be None")


def JT_parser_is_reusable() -> None:
    """
        Successive parses are independent.

        Returns
        ----------
        None
            Nothing.
    """
    first: ParsedArguments = _parse("leaf", "--fast")
    second: ParsedArguments = _parse("leaf")

    Assertion(first.is_called("fast"), "first parse lost its flag")
    Assertion(not second.is_called("fast"), "state leaked between parses")


def JT_parser_parse_sys_argv() -> None:
    """
        parse_sys_argv skips the program name.

        Returns
        ----------
        None
            Nothing.
    """
    import sys

    saved: list[str] = sys.argv
    sys.argv = ["prog", "leaf", "--fast"]

    try:
        parsed: ParsedArguments = PARSER.parse_sys_argv()
    finally:
        sys.argv = saved

    Assertion.eq(parsed.path, ("leaf",), "invalid path")
    Assertion(parsed.is_called("fast"), "flag not parsed")


# ---------------------------------------------------------------------------
# Switches
# ---------------------------------------------------------------------------

def JT_parser_switch_long_and_short() -> None:
    """
        A switch is True when called, with its count and token.

        Returns
        ----------
        None
            Nothing.
    """
    long: ParsedArguments = _parse("leaf", "--fast")
    short: ParsedArguments = _parse("leaf", "-f")

    Assertion.eq(long.value("fast"), True, "long switch not set")
    Assertion.eq(long.flag("fast").token, "--fast", "invalid long token")
    Assertion.eq(long.flag("fast").count, 1, "invalid count")
    Assertion.eq(short.flag("fast").token, "-f", "invalid short token")


def JT_parser_switch_bundle() -> None:
    """
        Short switches can be bundled ("-fl").

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf", "-fl")

    Assertion(parsed.is_called("fast"), "first switch of bundle not set")
    Assertion(parsed.is_called("loud"), "second switch of bundle not set")


def JT_parser_switch_with_value() -> None:
    """
        A value attached to a switch is rejected.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnexpectedFlagValueError | None = expect_error(UnexpectedFlagValueError, _parse, "leaf", "--fast=yes")

    if error is not None:
        Assertion.eq(error.token, "--fast", "invalid token")


def JT_parser_switch_repeated() -> None:
    """
        A FORBID switch given twice is rejected.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(DuplicateFlagError, _parse, "leaf", "-f", "--fast", message="repeated switch accepted")


# ---------------------------------------------------------------------------
# Single values
# ---------------------------------------------------------------------------

def JT_parser_value_forms() -> None:
    """
        A value can follow the flag, be attached with "=" (long) or be glued (short).

        Returns
        ----------
        None
            Nothing.
    """
    for argv in (("--out", "a.json"), ("--out=a.json",), ("-o", "a.json"), ("-oa.json",)):
        parsed: ParsedArguments = _parse("leaf", *argv)

        Assertion.eq(parsed.value("out"), Path("a.json"), f"invalid value for {argv}")


def JT_parser_value_after_switch_bundle() -> None:
    """
        In a bundle, the first valued flag takes the rest of the token, or the next token.

        Returns
        ----------
        None
            Nothing.
    """
    separate: ParsedArguments = _parse("leaf", "-fo", "x")
    glued: ParsedArguments = _parse("leaf", "-fn5")
    swallowed: ParsedArguments = _parse("leaf", "-of")

    Assertion(separate.is_called("fast"), "switch before valued flag lost")
    Assertion.eq(separate.value("out"), Path("x"), "next token not used as value")
    Assertion.eq(glued.value("count"), 5, "glued value not used")
    Assertion.eq(swallowed.value("out"), Path("f"), "rest of the bundle not used as value")
    Assertion(not swallowed.is_called("fast"), "letters after a valued flag parsed as flags")


def JT_parser_value_dash_and_negative() -> None:
    """
        "-" and negative numbers are values, not flags.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_parse("leaf", "--out", "-").value("out"), Path("-"), "dash not accepted as value")
    Assertion.eq(_parse("leaf", "-n", "-3").value("count"), -3, "negative number not accepted as value")


def JT_parser_value_missing() -> None:
    """
        A missing value (end of line, next flag or "--") is rejected with the flag usage.

        Returns
        ----------
        None
            Nothing.
    """
    error: MissingFlagValueError | None = expect_error(MissingFlagValueError, _parse, "leaf", "--out")

    if error is not None:
        Assertion.eq(error.usage, "-o, --out <path>", "invalid usage")

    expect_error(MissingFlagValueError, _parse, "leaf", "--out", "--fast", message="flag used as value")
    expect_error(MissingFlagValueError, _parse, "leaf", "--out", "--", "x", message="'--' used as value")


def JT_parser_value_conversion() -> None:
    """
        Values are converted; enumeration values are matched exactly.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_parse("leaf", "--level", "fatal").value("level"), SeverityLevel.FATAL, "enum not converted")
    Assertion.eq(_parse("leaf", "-n", "12").value("count"), 12, "int not converted")


def JT_parser_value_invalid() -> None:
    """
        Rejected values raise InvalidFlagValueError, listing choices for enumerations.

        Returns
        ----------
        None
            Nothing.
    """
    error: InvalidFlagValueError | None = expect_error(InvalidFlagValueError, _parse, "leaf", "--level", "huge")

    if error is not None:
        Assertion.eq(error.token, "--level", "invalid token")
        Assertion.eq(error.metavar, "level", "invalid metavar")
        Assertion.eq(error.raw, "huge", "invalid raw value")
        Assertion.eq(error.hint, "Expected one of: info, minor, major, fatal.", "invalid hint")

    error = expect_error(InvalidFlagValueError, _parse, "leaf", "--out=")

    if error is not None:
        Assertion.contain(error.message, "path must not be empty", "converter reason lost")

    expect_error(InvalidFlagValueError, _parse, "leaf", "-n", "x", message="non-integer accepted")


def JT_parser_value_repeated() -> None:
    """
        A FORBID flag given twice is rejected, naming the second occurrence.

        Returns
        ----------
        None
            Nothing.
    """
    error: DuplicateFlagError | None = expect_error(DuplicateFlagError, _parse, "leaf", "--out", "a", "-o", "b")

    if error is not None:
        Assertion.eq(error.token, "-o", "invalid token")


# ---------------------------------------------------------------------------
# Several values
# ---------------------------------------------------------------------------

def JT_parser_multi_values() -> None:
    """
        A flag with several values returns a tuple and needs all of them.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_parse("leaf", "--pair", "k", "v").value("pair"), ("k", "v"), "invalid pair")

    expect_error(MissingFlagValueError, _parse, "leaf", "--pair", "k", message="incomplete pair accepted")
    expect_error(MissingFlagValueError, _parse, "leaf", "--pair=k", "v", message="attached value accepted on pair")


def JT_parser_variadic() -> None:
    """
        A variadic flag takes values until the next flag.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf", "-i", "a", "b", "c", "--fast")

    Assertion.eq(parsed.value("items"), ("a", "b", "c"), "invalid variadic values")
    Assertion(parsed.is_called("fast"), "flag after variadic values lost")
    Assertion.eq(_parse("leaf", "--items=a").value("items"), ("a",), "attached variadic value lost")

    expect_error(MissingFlagValueError, _parse, "leaf", "-i", "--fast", message="empty variadic accepted")


def JT_parser_variadic_groups() -> None:
    """
        A variadic flag with several values returns one tuple per complete group.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf", "--groups", "a", "b", "c", "d")

    Assertion.eq(parsed.value("groups"), (("a", "b"), ("c", "d")), "invalid groups")

    expect_error(MissingFlagValueError, _parse, "leaf", "--groups", "a", "b", "c", message="incomplete group accepted")


def JT_parser_variadic_stops_at_subcommand() -> None:
    """
        A variadic flag stops before a token naming a subcommand.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("--names", "x", "y", "leaf", "--fast")

    Assertion.eq(parsed.value("names"), ("x", "y"), "subcommand swallowed by variadic flag")
    Assertion.eq(parsed.path, ("leaf",), "subcommand not selected")


# ---------------------------------------------------------------------------
# Repeat policies
# ---------------------------------------------------------------------------

def JT_parser_repeat_last_wins() -> None:
    """
        LAST_WINS keeps the last value and counts every occurrence.

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagValue[Any] = _parse("leaf", "--count", "1", "-n", "2").flag("count")

    Assertion.eq(flag.value, 2, "last value not kept")
    Assertion.eq(flag.count, 2, "invalid count")
    Assertion.eq(flag.token, "--count", "token of the first occurrence not kept")


def JT_parser_repeat_accumulate() -> None:
    """
        ACCUMULATE collects one value per occurrence.

        Returns
        ----------
        None
            Nothing.
    """
    single: ParsedArguments = _parse("leaf", "--tag", "a")
    many: ParsedArguments = _parse("leaf", "-t", "a", "--tag", "b", "-tc")

    Assertion.eq(single.value("tag"), ("a",), "single occurrence not wrapped in a tuple")
    Assertion.eq(many.value("tag"), ("a", "b", "c"), "occurrences not accumulated")
    Assertion.eq(many.flag("tag").count, 3, "invalid count")


def JT_parser_repeat_accumulate_variadic() -> None:
    """
        ACCUMULATE on a variadic flag flattens every occurrence.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf", "-i", "a", "b", "--fast", "-i", "c")

    Assertion.eq(parsed.value("items"), ("a", "b", "c"), "variadic occurrences not flattened")


# ---------------------------------------------------------------------------
# Subcommands and positional tokens
# ---------------------------------------------------------------------------

def JT_parser_unknown_subcommand() -> None:
    """
        An unknown subcommand is rejected with suggestions.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownCommandError | None = expect_error(UnknownCommandError, _parse, "lef")

    if error is not None:
        Assertion.eq(error.command, "prog", "invalid command")
        Assertion.eq(error.hint, "Did you mean 'leaf'?", "invalid suggestion")


def JT_parser_unexpected_positional() -> None:
    """
        A positional token given to a command without subcommands is rejected.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnexpectedArgumentError | None = expect_error(UnexpectedArgumentError, _parse, "leaf", "src")

    if error is not None:
        Assertion.eq(error.token, "src", "invalid token")
        Assertion.eq(error.command, "leaf", "invalid command")

    expect_error(UnexpectedArgumentError, _parse, "other", "leaf", message="nested subcommand accepted")


def JT_parser_end_of_options() -> None:
    """
        After "--", subcommand names and flags are plain positional tokens.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnexpectedArgumentError | None = expect_error(UnexpectedArgumentError, _parse, "--", "leaf")

    if error is not None:
        Assertion.eq(error.token, "leaf", "subcommand selected after '--'")

    error = expect_error(UnexpectedArgumentError, _parse, "leaf", "--", "--fast")

    if error is not None:
        Assertion.eq(error.token, "--fast", "flag parsed after '--'")

    Assertion.eq(_parse("leaf", "--").path, ("leaf",), "trailing '--' rejected")


# ---------------------------------------------------------------------------
# Flag visibility
# ---------------------------------------------------------------------------

def JT_parser_inherited_flag() -> None:
    """
        Inherited flags are accepted after the subcommand and recorded on their owner.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parse("leaf", "--color", "--names", "z")

    Assertion(parsed.root["color"].is_called, "inherited switch not recorded on the root")
    Assertion.eq(parsed.root["names"].value, ("z",), "inherited variadic not recorded on the root")
    Assertion("color" not in parsed.command, "inherited flag copied to the subcommand")


def JT_parser_non_inherited_flag() -> None:
    """
        Non-inherited parent flags are unknown after the subcommand, and child flags before it.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError | None = expect_error(UnknownFlagError, _parse, "leaf", "-v")

    if error is not None:
        Assertion.eq(error.command, "leaf", "invalid command")

    error = expect_error(UnknownFlagError, _parse, "--fast", "leaf")

    if error is not None:
        Assertion.eq(error.command, "prog", "child flag accepted on the root")


def JT_parser_unknown_flag_suggestions() -> None:
    """
        Unknown flags suggest close tokens, including same letter with another case.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError | None = expect_error(UnknownFlagError, _parse, "leaf", "--fats")

    if error is not None:
        Assertion(
            error.hint is not None and error.hint.startswith("Did you mean '--fast'"),
            "best long suggestion not first"
        )

    error = expect_error(UnknownFlagError, _parse, "leaf", "-F")

    if error is not None:
        Assertion(error.hint is not None, "no suggestion for another case")

        if error.hint is not None:
            Assertion.contain(error.hint, "'-f'", "same letter not suggested")

    error = expect_error(UnknownFlagError, _parse, "leaf", "--zzzzzz")

    if error is not None:
        Assertion(error.hint is None, "suggestion for an unrelated token")


def JT_parser_unknown_flag_in_bundle() -> None:
    """
        An unknown letter inside a bundle is reported on its own.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError | None = expect_error(UnknownFlagError, _parse, "leaf", "-fz")

    if error is not None:
        Assertion.eq(error.token, "-z", "invalid token")


# ---------------------------------------------------------------------------
# Relations
# ---------------------------------------------------------------------------

def JT_parser_conflicts() -> None:
    """
        Conflicting flags are rejected whatever their order.

        Returns
        ----------
        None
            Nothing.
    """
    for argv in (("-l", "-q"), ("-q", "-l"), ("-ql",)):
        error: ConflictingFlagsError | None = expect_error(
            ConflictingFlagsError, _parse, "leaf", *argv, message=f"{argv} accepted"
        )

        if error is not None:
            Assertion.eq(sorted(error.tokens), ["-l", "-q"], f"invalid tokens for {argv}")

    Assertion(_parse("leaf", "-q").is_called("quiet"), "flag alone rejected")


def JT_parser_conflicts_across_commands() -> None:
    """
        A conflict with an inherited parent flag applies wherever the parent flag is given.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(ConflictingFlagsError, _parse, "--color", "leaf", "--plain", message="conflict before subcommand")
    expect_error(ConflictingFlagsError, _parse, "leaf", "--plain", "--color", message="conflict after subcommand")


def JT_parser_requires() -> None:
    """
        A flag given without its required flag is rejected, naming the required flag.

        Returns
        ----------
        None
            Nothing.
    """
    error: MissingRequiredFlagError | None = expect_error(MissingRequiredFlagError, _parse, "leaf", "--dry")

    if error is not None:
        Assertion.eq(error.token, "--dry", "invalid token")
        Assertion.eq(error.required, "--fast", "invalid required flag")

    Assertion(_parse("leaf", "--dry", "-f").is_called("dry"), "satisfied requirement rejected")


def JT_parser_exclusive_group() -> None:
    """
        At most one flag of an exclusive group may be given.

        Returns
        ----------
        None
            Nothing.
    """
    error: ConflictingFlagsError | None = expect_error(ConflictingFlagsError, _parse, "leaf", "--blue", "--red")

    if error is not None:
        Assertion.eq(error.tokens, ("--red", "--blue"), "tokens not in group order")

    Assertion(_parse("leaf", "--red").is_called("red"), "single group member rejected")


# ---------------------------------------------------------------------------
# Input types
# ---------------------------------------------------------------------------

def _argv(*tokens: str) -> Sequence[str]:
    """
        Keep a list of tokens as a sequence (used to check that any Sequence is accepted).

        Parameters
        ----------
        *tokens : str
            Tokens.

        Returns
        ----------
        Sequence[str]
            The tokens as a list.
    """
    return list(tokens)


def JT_parser_accepts_any_sequence() -> None:
    """
        parse accepts lists as well as tuples.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(PARSER.parse(_argv("leaf", "-f")).is_called("fast"), "list not accepted")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/parser.py.
JTT_JCCS_CLI_Parser: JarTest = JarTest()
JTT_JCCS_CLI_Parser.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_CLI_Parser.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_CLI_Parser))
