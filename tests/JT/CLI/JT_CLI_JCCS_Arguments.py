from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cli.arguments import (
    CommandSpec,
    FlagSpec,
    ValueSpec,
    resolve_flag_name,
    validate_command_tree,
)
from sources.cli.converters import non_empty_path, positive_int
from sources.enums import RepeatPolicy, SeverityLevel
from sources.errors.internal import FlagDefinitionError
from sources.errors.usage import ValueConversionError
from tests.JT.helpers import expect_error, suite_exit_code


def _flag(**overrides: Any) -> FlagSpec:
    """
        Build a valid switch, with some fields overridden.

        Parameters
        ----------
        **overrides : Any
            FlagSpec fields to change.

        Returns
        ----------
        FlagSpec
            The flag.

        Raises
        ----------
        FlagDefinitionError
            The overrides make the definition invalid.
    """
    fields: dict[str, Any] = {"name": "fast", "description": "Fast mode.", "long": "--fast"}
    fields.update(overrides)
    return FlagSpec(**fields)


# ---------------------------------------------------------------------------
# ValueSpec
# ---------------------------------------------------------------------------

def JT_value_spec_invalid() -> None:
    """
        A value needs a metavar and a callable converter.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, ValueSpec, "", message="empty metavar accepted")
    expect_error(FlagDefinitionError, ValueSpec, "n", 42, message="non-callable converter accepted")


def JT_value_spec_display() -> None:
    """
        Values render as "<metavar>", enumerations as "<a|b|...>".

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ValueSpec("path", non_empty_path).display(), "<path>", "invalid plain display")
    Assertion.eq(ValueSpec("level", SeverityLevel).display(), "<info|minor|major|fatal>", "invalid enum display")


def JT_value_spec_choices() -> None:
    """
        Only Enum converters expose choices.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(ValueSpec("n", int).choices is None, "int must not have choices")
    Assertion(ValueSpec("text").choices is None, "default str converter must not have choices")
    Assertion.eq(
        ValueSpec("level", SeverityLevel).choices,
        ("info", "minor", "major", "fatal"),
        "invalid enum choices"
    )


def JT_value_spec_convert() -> None:
    """
        convert applies the converter (default: str).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ValueSpec("text").convert("abc"), "abc", "default converter changed the value")
    Assertion.eq(ValueSpec("n", positive_int).convert("3"), 3, "converter not applied")
    Assertion.eq(ValueSpec("level", SeverityLevel).convert("major"), SeverityLevel.MAJOR, "enum not converted")


def JT_value_spec_convert_normalises_errors() -> None:
    """
        ValueError/TypeError raised by plain converters become ValueConversionError keeping the raw value.

        Returns
        ----------
        None
            Nothing.
    """
    error: ValueConversionError | None = expect_error(ValueConversionError, ValueSpec("n", int).convert, "x")

    if error is not None:
        Assertion.eq(error.raw, "x", "raw value lost")
        Assertion(isinstance(error.__cause__, ValueError), "original error not chained")

    expect_error(
        ValueConversionError, ValueSpec("level", SeverityLevel).convert, "huge", message="bad enum value accepted"
    )


def JT_value_spec_convert_keeps_conversion_errors() -> None:
    """
        A ValueConversionError raised by a JCCS converter passes through with its own reason.

        Returns
        ----------
        None
            Nothing.
    """
    error: ValueConversionError | None = expect_error(ValueConversionError, ValueSpec("n", positive_int).convert, "0")

    if error is not None:
        Assertion.eq(error.reason, "must be >= 1", "reason replaced")


def JT_value_spec_frozen() -> None:
    """
        ValueSpec is immutable.

        Returns
        ----------
        None
            Nothing.
    """
    spec: ValueSpec = ValueSpec("path")

    expect_error(FrozenInstanceError, setattr, spec, "metavar", "other", message="ValueSpec is mutable")


# ---------------------------------------------------------------------------
# FlagSpec — validation
# ---------------------------------------------------------------------------

def JT_flag_spec_valid() -> None:
    """
        A minimal switch is valid.

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagSpec = _flag()

    Assertion.eq(flag.name, "fast", "invalid name")
    Assertion.eq(flag.repeat, RepeatPolicy.FORBID, "default repeat policy must be FORBID")
    Assertion(not flag.inherited, "flags must not be inherited by default")


def JT_flag_spec_invalid_name() -> None:
    """
        Flag names must be snake_case.

        Returns
        ----------
        None
            Nothing.
    """
    for name in ("Fast", "no-color", "_fast", "1fast", ""):
        expect_error(FlagDefinitionError, _flag, name=name, message=f"name '{name}' accepted")


def JT_flag_spec_no_description() -> None:
    """
        A flag needs a description.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, _flag, description="", message="empty description accepted")


def JT_flag_spec_no_token() -> None:
    """
        A flag needs a short or a long token.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, _flag, long=None, message="flag without token accepted")
    Assertion.eq(_flag(long=None, short="-f").tokens, ("-f",), "short-only flag rejected")


def JT_flag_spec_invalid_tokens() -> None:
    """
        Short tokens are "-x", long tokens are "--kebab-case".

        Returns
        ----------
        None
            Nothing.
    """
    for short in ("f", "-ab", "--f", "-_", "-"):
        expect_error(FlagDefinitionError, _flag, short=short, message=f"short '{short}' accepted")

    for long in ("fast", "-fast", "--Fast", "--fast_mode", "---fast", "--"):
        expect_error(FlagDefinitionError, _flag, long=long, message=f"long '{long}' accepted")


def JT_flag_spec_variadic_without_values() -> None:
    """
        A variadic flag must declare its values.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, _flag, variadic=True, message="variadic switch accepted")


def JT_flag_spec_switch_constraints() -> None:
    """
        A switch can neither accumulate nor have a default; LAST_WINS is allowed.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, _flag, repeat=RepeatPolicy.ACCUMULATE, message="accumulating switch accepted")
    expect_error(FlagDefinitionError, _flag, default=True, message="switch default accepted")
    Assertion.eq(_flag(repeat=RepeatPolicy.LAST_WINS).repeat, RepeatPolicy.LAST_WINS, "LAST_WINS switch rejected")


def JT_flag_spec_self_reference() -> None:
    """
        A flag cannot conflict with or require itself.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, _flag, conflicts=("fast",), message="self-conflict accepted")
    expect_error(FlagDefinitionError, _flag, requires=("fast",), message="self-requirement accepted")


def JT_flag_spec_conflicts_and_requires_overlap() -> None:
    """
        A flag cannot both conflict with and require the same flag.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(
        FlagDefinitionError, _flag, conflicts=("slow", "loud"), requires=("loud",), message="overlap accepted"
    )


# ---------------------------------------------------------------------------
# FlagSpec — properties
# ---------------------------------------------------------------------------

def JT_flag_spec_switch_properties() -> None:
    """
        A switch has no values and defaults to False.

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagSpec = _flag(short="-f")

    Assertion(flag.is_switch, "flag without values is not a switch")
    Assertion.eq(flag.arity, 0, "invalid arity")
    Assertion.eq(flag.default_value, False, "switch default is not False")


def JT_flag_spec_valued_properties() -> None:
    """
        A valued flag reports its arity and declared default.

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagSpec = _flag(
        name="pair", long="--pair", values=(ValueSpec("key"), ValueSpec("value")), default=("a", "b")
    )

    Assertion(not flag.is_switch, "valued flag reported as switch")
    Assertion.eq(flag.arity, 2, "invalid arity")
    Assertion.eq(flag.default_value, ("a", "b"), "declared default not returned")
    Assertion(_flag(name="out", values=(ValueSpec("path"),)).default_value is None, "default should be None")


def JT_flag_spec_tokens_and_display_name() -> None:
    """
        Tokens list the short one first; the display name prefers the long one.

        Returns
        ----------
        None
            Nothing.
    """
    both: FlagSpec = _flag(short="-f")
    short_only: FlagSpec = _flag(short="-f", long=None)

    Assertion.eq(both.tokens, ("-f", "--fast"), "invalid token order")
    Assertion.eq(both.display_name, "--fast", "long token not preferred")
    Assertion.eq(short_only.display_name, "-f", "short token not used as fallback")


def JT_flag_spec_usage() -> None:
    """
        usage renders tokens, values and the variadic marker.

        Returns
        ----------
        None
            Nothing.
    """
    switch: FlagSpec = _flag(short="-f")
    single: FlagSpec = _flag(name="out", short="-o", long="--output", values=(ValueSpec("path"),))
    variadic: FlagSpec = _flag(
        name="only", short="-R", long="--only", values=(ValueSpec("category"), ValueSpec("rule")), variadic=True
    )
    choices: FlagSpec = _flag(name="level", long="--level", values=(ValueSpec("level", SeverityLevel),))

    Assertion.eq(switch.usage(), "-f, --fast", "invalid switch usage")
    Assertion.eq(single.usage(), "-o, --output <path>", "invalid single usage")
    Assertion.eq(variadic.usage(), "-R, --only <category> <rule> ...", "invalid variadic usage")
    Assertion.eq(choices.usage(), "--level <info|minor|major|fatal>", "invalid choices usage")


# ---------------------------------------------------------------------------
# CommandSpec
# ---------------------------------------------------------------------------

def JT_command_spec_invalid_name() -> None:
    """
        Command names must be kebab-case and start with a letter.

        Returns
        ----------
        None
            Nothing.
    """
    for name in ("Check", "check_all", "1check", "-check", ""):
        expect_error(FlagDefinitionError, CommandSpec, name, "A command.", message=f"name '{name}' accepted")

    Assertion.eq(CommandSpec("check-all", "A command.").name, "check-all", "kebab-case name rejected")


def JT_command_spec_no_description() -> None:
    """
        A command needs a description.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(FlagDefinitionError, CommandSpec, "check", "", message="empty description accepted")


def JT_command_spec_duplicates() -> None:
    """
        Flag names, flag tokens and subcommand names must be unique within a command.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(
        FlagDefinitionError, CommandSpec, "cmd", "A command.",
        flags=(_flag(), _flag(long="--quick")), message="duplicate flag name accepted"
    )
    expect_error(
        FlagDefinitionError, CommandSpec, "cmd", "A command.",
        flags=(_flag(), _flag(name="quick")), message="duplicate token accepted"
    )
    expect_error(
        FlagDefinitionError, CommandSpec, "cmd", "A command.",
        subcommands=(CommandSpec("sub", "Sub."), CommandSpec("sub", "Sub again.")),
        message="duplicate subcommand accepted"
    )


def JT_command_spec_invalid_exclusive_groups() -> None:
    """
        Exclusive groups need at least two distinct names.

        Returns
        ----------
        None
            Nothing.
    """
    flags: tuple[FlagSpec, ...] = (_flag(), _flag(name="slow", long="--slow"))

    expect_error(
        FlagDefinitionError, CommandSpec, "cmd", "A command.",
        flags=flags, exclusive_groups=(("fast",),), message="single-flag group accepted"
    )
    expect_error(
        FlagDefinitionError, CommandSpec, "cmd", "A command.",
        flags=flags, exclusive_groups=(("fast", "fast"),), message="group with duplicates accepted"
    )


def JT_command_spec_lookups() -> None:
    """
        Flags are found by name and by any token; subcommands by name.

        Returns
        ----------
        None
            Nothing.
    """
    fast: FlagSpec = _flag(short="-f")
    sub: CommandSpec = CommandSpec("sub", "Sub.")
    command: CommandSpec = CommandSpec("cmd", "A command.", flags=(fast,), subcommands=(sub,))

    Assertion(command.get_flag("fast") is fast, "flag not found by name")
    Assertion(command.find_flag("-f") is fast, "flag not found by short token")
    Assertion(command.find_flag("--fast") is fast, "flag not found by long token")
    Assertion(command.get_flag("slow") is None, "unknown name found")
    Assertion(command.find_flag("--slow") is None, "unknown token found")
    Assertion(command.find_subcommand("sub") is sub, "subcommand not found")
    Assertion(command.find_subcommand("other") is None, "unknown subcommand found")


def JT_command_spec_listings() -> None:
    """
        flag_tokens and subcommand_names follow definition order.

        Returns
        ----------
        None
            Nothing.
    """
    command: CommandSpec = CommandSpec(
        "cmd", "A command.",
        flags=(_flag(short="-f"), _flag(name="out", short="-o", long="--out", values=(ValueSpec("path"),))),
        subcommands=(CommandSpec("b", "B."), CommandSpec("a", "A.")),
    )

    Assertion.eq(command.flag_tokens, ("-f", "--fast", "-o", "--out"), "invalid flag tokens")
    Assertion.eq(command.subcommand_names, ("b", "a"), "invalid subcommand order")


def JT_command_spec_walk() -> None:
    """
        walk yields every command chain, depth first, root first in each chain.

        Returns
        ----------
        None
            Nothing.
    """
    leaf: CommandSpec = CommandSpec("leaf", "Leaf.")
    middle: CommandSpec = CommandSpec("middle", "Middle.", subcommands=(leaf,))
    other: CommandSpec = CommandSpec("other", "Other.")
    root: CommandSpec = CommandSpec("root", "Root.", subcommands=(middle, other))

    chains: list[list[str]] = [[command.name for command in chain] for chain in root.walk()]

    Assertion.eq(
        chains,
        [["root"], ["root", "middle"], ["root", "middle", "leaf"], ["root", "other"]],
        "invalid walk order"
    )


def JT_command_spec_frozen() -> None:
    """
        CommandSpec is immutable.

        Returns
        ----------
        None
            Nothing.
    """
    command: CommandSpec = CommandSpec("cmd", "A command.")

    expect_error(FrozenInstanceError, setattr, command, "name", "other", message="CommandSpec is mutable")


# ---------------------------------------------------------------------------
# resolve_flag_name
# ---------------------------------------------------------------------------

def JT_resolve_flag_name() -> None:
    """
        Own flags are visible; ancestor flags only when inherited; the nearest definition wins.

        Returns
        ----------
        None
            Nothing.
    """
    root_color: FlagSpec = _flag(name="color", long="--color", inherited=True)
    root_version: FlagSpec = _flag(name="version", long="--version")
    root_mode: FlagSpec = _flag(name="mode", long="--mode", inherited=True)
    child_mode: FlagSpec = _flag(name="mode", long="--mode")
    child: CommandSpec = CommandSpec("child", "Child.", flags=(child_mode,))
    root: CommandSpec = CommandSpec("root", "Root.", flags=(root_color, root_version, root_mode), subcommands=(child,))

    Assertion(resolve_flag_name((root,), "version") is root_version, "own flag not visible")
    Assertion(resolve_flag_name((root, child), "color") is root_color, "inherited flag not visible")
    Assertion(resolve_flag_name((root, child), "version") is None, "non-inherited flag visible from child")
    Assertion(resolve_flag_name((root, child), "mode") is child_mode, "nearest definition does not win")
    Assertion(resolve_flag_name((root, child), "missing") is None, "unknown flag resolved")


# ---------------------------------------------------------------------------
# validate_command_tree
# ---------------------------------------------------------------------------

def JT_validate_command_tree_valid() -> None:
    """
        References to own flags and to inherited ancestor flags are accepted.

        Returns
        ----------
        None
            Nothing.
    """
    color: FlagSpec = _flag(name="color", long="--color", inherited=True)
    plain: FlagSpec = _flag(name="plain", long="--plain", conflicts=("color",))
    loud: FlagSpec = _flag(name="loud", long="--loud", requires=("plain",))
    quiet: FlagSpec = _flag(name="quiet", long="--quiet")
    child: CommandSpec = CommandSpec(
        "child", "Child.", flags=(plain, loud, quiet), exclusive_groups=(("loud", "quiet"),)
    )
    root: CommandSpec = CommandSpec("root", "Root.", flags=(color,), subcommands=(child,))

    validate_command_tree(root)
    Assertion(True)


def JT_validate_command_tree_unknown_references() -> None:
    """
        Unknown names in conflicts, requires or exclusive groups are definition errors.

        Returns
        ----------
        None
            Nothing.
    """
    expect_error(
        FlagDefinitionError, validate_command_tree,
        CommandSpec("root", "Root.", flags=(_flag(conflicts=("ghost",)),)),
        message="unknown conflict accepted"
    )
    expect_error(
        FlagDefinitionError, validate_command_tree,
        CommandSpec("root", "Root.", flags=(_flag(requires=("ghost",)),)),
        message="unknown requirement accepted"
    )
    expect_error(
        FlagDefinitionError, validate_command_tree,
        CommandSpec("root", "Root.", flags=(_flag(),), exclusive_groups=(("fast", "ghost"),)),
        message="unknown exclusive group member accepted"
    )


def JT_validate_command_tree_non_inherited_reference() -> None:
    """
        A subcommand cannot reference a non-inherited flag of its parent.

        Returns
        ----------
        None
            Nothing.
    """
    child: CommandSpec = CommandSpec("child", "Child.", flags=(_flag(name="plain", long="--plain", conflicts=("color",)),))
    root: CommandSpec = CommandSpec("root", "Root.", flags=(_flag(name="color", long="--color"),), subcommands=(child,))

    expect_error(FlagDefinitionError, validate_command_tree, root, message="non-inherited reference accepted")


def JT_flag_spec_default_not_converted() -> None:
    """
        Defaults of any type are kept as declared (no conversion at definition time).

        Returns
        ----------
        None
            Nothing.
    """
    flag: FlagSpec = _flag(name="root", long="--root", values=(ValueSpec("path", non_empty_path),), default=Path(".."))

    Assertion.eq(flag.default_value, Path(".."), "default converted or lost")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cli/arguments.py.
JTT_JCCS_CLI_Arguments: JarTest = JarTest()
JTT_JCCS_CLI_Arguments.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_CLI_Arguments.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_CLI_Arguments))
