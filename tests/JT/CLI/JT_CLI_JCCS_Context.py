from dataclasses import FrozenInstanceError
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_error import JErrorKey
from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.context import CommandArguments, FlagValue, ParsedArguments
from tests.JT.helpers import expect_error, suite_exit_code


def _command(name: str, *flags: FlagValue[Any]) -> CommandArguments:
    """
        Build the parsed flags of one command.

        Parameters
        ----------
        name : str
            Command name.
        *flags : FlagValue[Any]
            Parsed flags, in definition order.

        Returns
        ----------
        CommandArguments
            The parsed command.
    """
    return CommandArguments(name=name, flags=MappingProxyType({flag.name: flag for flag in flags}))


def _parsed() -> ParsedArguments:
    """
        Build `prog --color run --mode fast` where `mode` and `color` exist on both commands.

        Returns
        ----------
        ParsedArguments
            The parse result.
    """
    root: CommandArguments = _command(
        "prog",
        FlagValue("color", True, is_called=True, count=1, token="--color"),
        FlagValue("mode", "safe"),
        FlagValue("verbose", False),
    )
    run: CommandArguments = _command(
        "run",
        FlagValue("mode", "fast", is_called=True, count=1, token="--mode"),
        FlagValue("color", False),
        FlagValue("jobs", 4),
    )
    return ParsedArguments(commands=(root, run))


# ---------------------------------------------------------------------------
# FlagValue
# ---------------------------------------------------------------------------

def JT_flag_value_defaults() -> None:
    """
        A FlagValue is "not called" by default.

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagValue[int] = FlagValue("jobs", 4)

    Assertion.eq(flag.value, 4, "invalid value")
    Assertion(not flag.is_called, "flag called by default")
    Assertion.eq(flag.count, 0, "invalid default count")
    Assertion(flag.token is None, "token should be None")


def JT_flag_value_frozen() -> None:
    """
        FlagValue is immutable.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FrozenInstanceError, setattr, FlagValue("jobs", 4), "value", 8, message="FlagValue is mutable")


# ---------------------------------------------------------------------------
# CommandArguments
# ---------------------------------------------------------------------------

def JT_command_arguments_access() -> None:
    """
        Flags are accessed with `in` and `[]`.

        Returns
        ----------
        None
            Nothing.
    """
    command: CommandArguments = _parsed().command

    Assertion("mode" in command, "defined flag not contained")
    Assertion("verbose" not in command, "flag of another command contained")
    Assertion.eq(command["jobs"].value, 4, "invalid flag value")


def JT_command_arguments_unknown_flag() -> None:
    """
        Accessing an undefined flag raises JErrorKey.

        Returns
        ----------
        None
            Nothing.
    """
    command: CommandArguments = _parsed().command

    error: JErrorKey | None = expect_error(JErrorKey, command.__getitem__, "ghost")

    if error is not None:
        Assertion.contain(error.message, "ghost", "flag name missing from the message")


def JT_command_arguments_iteration() -> None:
    """
        Iterating yields every flag in definition order; `called` only the called ones.

        Returns
        ----------
        None
            Nothing.
    """
    command: CommandArguments = _parsed().command

    Assertion.eq([flag.name for flag in command], ["mode", "color", "jobs"], "invalid iteration order")
    Assertion.eq([flag.name for flag in command.called], ["mode"], "invalid called flags")


# ---------------------------------------------------------------------------
# ParsedArguments
# ---------------------------------------------------------------------------

def JT_parsed_arguments_chain() -> None:
    """
        root, command and path describe the selected command chain.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parsed()

    Assertion.eq(parsed.root.name, "prog", "invalid root")
    Assertion.eq(parsed.command.name, "run", "invalid selected command")
    Assertion.eq(parsed.path, ("run",), "invalid path")


def JT_parsed_arguments_root_only() -> None:
    """
        Without subcommand, the root is the selected command and the path is empty.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = ParsedArguments(commands=(_command("prog", FlagValue("color", False)),))

    Assertion(parsed.command is parsed.root, "root is not the selected command")
    Assertion.eq(parsed.path, (), "path should be empty")


def JT_parsed_arguments_called_deepest_wins() -> None:
    """
        A flag called on the deepest command wins over its ancestors.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parsed()

    Assertion.eq(parsed.value("mode"), "fast", "deepest called flag not returned")
    Assertion.eq(parsed.flag("mode").token, "--mode", "invalid token")


def JT_parsed_arguments_called_ancestor_wins() -> None:
    """
        A flag called only on an ancestor wins over an uncalled deeper definition.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parsed()

    Assertion(parsed.is_called("color"), "called ancestor flag not found")
    Assertion.eq(parsed.value("color"), True, "ancestor value not returned")


def JT_parsed_arguments_uncalled_uses_deepest() -> None:
    """
        A flag called nowhere returns its deepest definition (so its default applies).

        Returns
        ----------
        None
            Nothing.
    """
    root: CommandArguments = _command("prog", FlagValue("jobs", 1))
    run: CommandArguments = _command("run", FlagValue("jobs", 8))
    parsed: ParsedArguments = ParsedArguments(commands=(root, run))

    Assertion.eq(parsed.value("jobs"), 8, "deepest default not used")
    Assertion(not parsed.is_called("jobs"), "uncalled flag reported as called")
    Assertion.eq(_parsed().value("verbose"), False, "root-only flag not found")


def JT_parsed_arguments_unknown_flag() -> None:
    """
        A flag defined nowhere in the chain raises JErrorKey from flag, value and is_called.

        Returns
        ----------
        None
            Nothing.
    """
    parsed: ParsedArguments = _parsed()

    error: JErrorKey | None = expect_error(JErrorKey, parsed.flag, "ghost")

    if error is not None:
        Assertion.contain(error.message, "prog run", "command path missing from the message")

    expect_error(JErrorKey, parsed.value, "ghost", message="value() accepted an unknown flag")
    expect_error(JErrorKey, parsed.is_called, "ghost", message="is_called() accepted an unknown flag")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/context.py.
JTT_JCCS_CLI_Context: JarTest = JarTest()
JTT_JCCS_CLI_Context.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_CLI_Context.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_CLI_Context))
