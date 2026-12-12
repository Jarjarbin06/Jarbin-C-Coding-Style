from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any

from sources.cli.converters import CONVERTER_REQUIREMENTS
from sources.enums import RepeatPolicy
from sources.errors.internal import FlagDefinitionError
from sources.errors.usage import ValueConversionError


# Callable turning one raw command-line string into a typed value; must raise ValueError or TypeError on bad input.
type Converter = Callable[[str], Any]

# Valid short flag token: one dash followed by one letter or digit (e.g. "-o").
SHORT_FLAG_PATTERN: re.Pattern[str] = re.compile(r"-[A-Za-z0-9]")

# Valid long flag token: two dashes followed by a lowercase kebab-case word (e.g. "--no-color").
LONG_FLAG_PATTERN: re.Pattern[str] = re.compile(r"--[a-z0-9][a-z0-9-]*")

# Valid flag identifier used in code and in results: lowercase snake_case (e.g. "no_color").
FLAG_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9_]*")

# Valid command name as typed on the command line: lowercase kebab-case (e.g. "check").
COMMAND_NAME_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z0-9-]*")


@dataclass(frozen=True, slots=True)
class ValueSpec:
    """
        Definition of one value taken by a flag.
        (dataclass)

        Attributes
        ----------
        metavar : str
            Name of the value shown in usage and errors, e.g. "path" for "<path>".
        converter : Converter
            Callable converting the raw string; an Enum subclass is accepted and its values become the choices.
        allowed : tuple[str, ...]
            Accepted raw values of a converter that is not an Enum (shown in usage and offered by completion);
            empty when any value may be accepted or the converter is an Enum.
        requirement : str
            What a valid value looks like ("seconds > 0", "glob, e.g. src/*.c"), shown by the shell completion; empty
            to use the requirement of the converter (CONVERTER_REQUIREMENTS).
    """

    metavar: str
    converter: Converter = str
    allowed: tuple[str, ...] = ()
    requirement: str = ""

    def __post_init__(self) -> None:
        """
            Validate the definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            FlagDefinitionError
                The metavar is empty or the converter is not callable.
        """
        if not self.metavar:
            raise FlagDefinitionError("A flag value must have a non-empty metavar.")
        if not callable(self.converter):
            raise FlagDefinitionError(f"Converter of value <{self.metavar}> is not callable.")

    @property
    def choices(self) -> tuple[str, ...] | None:
        """
            Accepted raw values: the values of an Enum converter, else `allowed`.

            Returns
            ----------
            tuple[str, ...] | None
                The accepted values, or None when any value may be accepted.
        """
        if isinstance(self.converter, type) and issubclass(self.converter, Enum):
            return tuple(str(member.value) for member in self.converter)
        return self.allowed or None

    @property
    def requirement_text(self) -> str:
        """
            What a valid value looks like: `requirement`, else the requirement of the converter, else the metavar.

            Returns
            ----------
            str
                The text, e.g. "number >= 0".
        """
        return self.requirement or CONVERTER_REQUIREMENTS.get(self.converter, "") or self.metavar

    def display(self) -> str:
        """
            Render the value for usage lines, e.g. "<path>" or "<text|json>".

            Returns
            ----------
            str
                The rendered value.
        """
        choices: tuple[str, ...] | None = self.choices
        if choices:
            return "<" + "|".join(choices) + ">"
        return f"<{self.metavar}>"

    def convert(self, raw: str) -> Any:
        """
            Convert one raw string with the converter. Converters should raise ValueConversionError;
            plain ValueError/TypeError (e.g. from `int` or an Enum) are normalised into it.

            Parameters
            ----------
            raw : str
                The value as typed by the user.

            Returns
            ----------
            Any
                The converted value.

            Raises
            ----------
            ValueConversionError
                The converter rejected the value.
        """
        try:
            return self.converter(raw)
        except (ValueError, TypeError) as error:
            if self.choices:
                raise ValueConversionError("not one of the accepted values", raw) from error
            raise ValueConversionError(str(error), raw) from error


@dataclass(frozen=True, slots=True)
class FlagSpec:
    """
        Definition of one command-line flag. Pure data: it never parses anything by itself.

        Value shape returned by the parser when the flag is called:
            switch (no values)            -> True
            1 value                       -> the converted value
            n values                      -> tuple of n converted values
            variadic, 1 value per group   -> tuple of converted values
            variadic, n values per group  -> tuple of n-tuples
            RepeatPolicy.ACCUMULATE       -> tuple of the above, one per occurrence (variadic ones are flattened)
        (dataclass)

        Attributes
        ----------
        name : str
            Identifier used in code and in parse results (snake_case, unique within its command).
        description : str
            One-line description used by help output.
        short : str | None
            Short token, e.g. "-o".
        long : str | None
            Long token, e.g. "--output".
        values : tuple[ValueSpec, ...]
            Values taken by one occurrence (or by one group when variadic); empty for a switch.
        variadic : bool
            Whether the group of values may repeat one or more times after a single flag token.
        repeat : RepeatPolicy
            Behaviour when the flag appears several times.
        default : Any
            Value reported when the flag is not called (switches always default to False).
        inherited : bool
            Whether subcommands also accept this flag (e.g. "--no-color" given after the subcommand).
        conflicts : tuple[str, ...]
            Names of flags that cannot be called together with this one.
        requires : tuple[str, ...]
            Names of flags that must also be called when this one is.
        since : str
            Version that added the flag; empty for the flags of the first release (2.0.0).
    """

    name: str
    description: str
    short: str | None = None
    long: str | None = None
    values: tuple[ValueSpec, ...] = ()
    variadic: bool = False
    repeat: RepeatPolicy = RepeatPolicy.FORBID
    default: Any = None
    inherited: bool = False
    conflicts: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()
    since: str = ""

    def __post_init__(self) -> None:
        """
            Validate the definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            FlagDefinitionError
                The definition is inconsistent (see messages).
        """
        if not FLAG_NAME_PATTERN.fullmatch(self.name):
            raise FlagDefinitionError(f"Invalid flag name '{self.name}': expected snake_case.")
        if not self.description:
            raise FlagDefinitionError(f"Flag '{self.name}' has no description.")
        if self.short is None and self.long is None:
            raise FlagDefinitionError(f"Flag '{self.name}' needs a short or a long token.")
        if self.short is not None and not SHORT_FLAG_PATTERN.fullmatch(self.short):
            raise FlagDefinitionError(f"Invalid short token '{self.short}' for flag '{self.name}'.")
        if self.long is not None and not LONG_FLAG_PATTERN.fullmatch(self.long):
            raise FlagDefinitionError(f"Invalid long token '{self.long}' for flag '{self.name}'.")
        if self.variadic and not self.values:
            raise FlagDefinitionError(f"Variadic flag '{self.name}' must declare at least one value.")
        if self.is_switch and self.repeat is RepeatPolicy.ACCUMULATE:
            raise FlagDefinitionError(f"Switch '{self.name}' cannot accumulate; use LAST_WINS and read the count.")
        if self.is_switch and self.default is not None:
            raise FlagDefinitionError(f"Switch '{self.name}' cannot have a default (it is always False).")
        if self.name in self.conflicts or self.name in self.requires:
            raise FlagDefinitionError(f"Flag '{self.name}' cannot conflict with or require itself.")
        overlap: set[str] = set(self.conflicts) & set(self.requires)
        if overlap:
            raise FlagDefinitionError(f"Flag '{self.name}' both conflicts with and requires {sorted(overlap)}.")

    @property
    def is_switch(self) -> bool:
        """
            Whether the flag takes no value.

            Returns
            ----------
            bool
                True for a switch.
        """
        return not self.values

    @property
    def arity(self) -> int:
        """
            Number of values taken by one occurrence (or by one group when variadic).

            Returns
            ----------
            int
                The number of values.
        """
        return len(self.values)

    @property
    def tokens(self) -> tuple[str, ...]:
        """
            Every token that calls the flag, short first.

            Returns
            ----------
            tuple[str, ...]
                The tokens.
        """
        return tuple(token for token in (self.short, self.long) if token is not None)

    @property
    def display_name(self) -> str:
        """
            Preferred token to show in messages (long when available).

            Returns
            ----------
            str
                The token.
        """
        return self.long if self.long is not None else str(self.short)

    @property
    def default_value(self) -> Any:
        """
            Value reported when the flag is not called.

            Returns
            ----------
            Any
                False for a switch, the declared default otherwise.
        """
        return False if self.is_switch else self.default

    def usage(self) -> str:
        """
            Render the usage line of the flag, e.g. "-R, --only <category> <rule> ...".

            Returns
            ----------
            str
                The usage line.
        """
        parts: list[str] = [", ".join(self.tokens)]
        parts.extend(value.display() for value in self.values)
        if self.variadic:
            parts.append("...")
        return " ".join(parts)


@dataclass(frozen=True, slots=True)
class CommandSpec:
    """
        Definition of a command: its flags and its subcommands. The program itself is the root command.
        (dataclass)

        Attributes
        ----------
        name : str
            Command name as typed on the command line (the program name for the root).
        description : str
            One-line description used by help output.
        flags : tuple[FlagSpec, ...]
            Flags owned by the command.
        subcommands : tuple[CommandSpec, ...]
            Nested commands; at most one of them is selected per level.
        exclusive_groups : tuple[tuple[str, ...], ...]
            Groups of flag names of which at most one may be called.
        operands : ValueSpec | None
            Positional arguments taken by the command (any number of them, each converted by this spec), or None
            when the command takes none. A command cannot have both operands and subcommands.
        operand_help : str
            Description of the operands in help output and in the generated reference.
        single_operand : bool
            Whether the command expects one operand (`<code>`) rather than a list (`[<path> ...]`); the handler
            checks the count.
    """

    name: str
    description: str
    flags: tuple[FlagSpec, ...] = ()
    subcommands: tuple[CommandSpec, ...] = ()
    exclusive_groups: tuple[tuple[str, ...], ...] = ()
    operands: ValueSpec | None = None
    operand_help: str = "Files or directories to process (default: the whole project)."
    single_operand: bool = False
    _flags_by_name: Mapping[str, FlagSpec] = field(init=False, repr=False, compare=False)
    _flags_by_token: Mapping[str, FlagSpec] = field(init=False, repr=False, compare=False)
    _subcommands_by_name: Mapping[str, CommandSpec] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """
            Validate the definition and build the lookup tables.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            FlagDefinitionError
                Invalid name, duplicate flag name/token, duplicate subcommand, invalid exclusive group, or operands
                together with subcommands.
        """
        if not COMMAND_NAME_PATTERN.fullmatch(self.name):
            raise FlagDefinitionError(f"Invalid command name '{self.name}': expected kebab-case.")
        if not self.description:
            raise FlagDefinitionError(f"Command '{self.name}' has no description.")
        by_name: dict[str, FlagSpec] = {}
        by_token: dict[str, FlagSpec] = {}
        for flag in self.flags:
            if flag.name in by_name:
                raise FlagDefinitionError(f"Duplicate flag name '{flag.name}' in command '{self.name}'.")
            by_name[flag.name] = flag
            for token in flag.tokens:
                if token in by_token:
                    raise FlagDefinitionError(
                        f"Token '{token}' used by both '{by_token[token].name}' and '{flag.name}' in '{self.name}'."
                    )
                by_token[token] = flag
        subcommands: dict[str, CommandSpec] = {}
        for subcommand in self.subcommands:
            if subcommand.name in subcommands:
                raise FlagDefinitionError(f"Duplicate subcommand '{subcommand.name}' in command '{self.name}'.")
            subcommands[subcommand.name] = subcommand
        for group in self.exclusive_groups:
            if len(group) < 2 or len(set(group)) != len(group):
                raise FlagDefinitionError(f"Invalid exclusive group {group} in command '{self.name}'.")
        if self.operands is not None and self.subcommands:
            raise FlagDefinitionError(f"Command '{self.name}' cannot take both operands and subcommands.")
        object.__setattr__(self, "_flags_by_name", MappingProxyType(by_name))
        object.__setattr__(self, "_flags_by_token", MappingProxyType(by_token))
        object.__setattr__(self, "_subcommands_by_name", MappingProxyType(subcommands))

    def get_flag(self, name: str) -> FlagSpec | None:
        """
            Find an owned flag by name.

            Parameters
            ----------
            name : str
                Flag name, e.g. "no_color".

            Returns
            ----------
            FlagSpec | None
                The flag, or None if this command does not own it.
        """
        return self._flags_by_name.get(name)

    def find_flag(self, token: str) -> FlagSpec | None:
        """
            Find an owned flag by token.

            Parameters
            ----------
            token : str
                Flag token, e.g. "-o" or "--output".

            Returns
            ----------
            FlagSpec | None
                The flag, or None if this command does not own it.
        """
        return self._flags_by_token.get(token)

    def find_subcommand(self, name: str) -> CommandSpec | None:
        """
            Find a direct subcommand by name.

            Parameters
            ----------
            name : str
                Subcommand name, e.g. "check".

            Returns
            ----------
            CommandSpec | None
                The subcommand, or None if it does not exist.
        """
        return self._subcommands_by_name.get(name)

    @property
    def flag_tokens(self) -> tuple[str, ...]:
        """
            Every token owned by this command.

            Returns
            ----------
            tuple[str, ...]
                The tokens.
        """
        return tuple(self._flags_by_token)

    @property
    def subcommand_names(self) -> tuple[str, ...]:
        """
            Names of the direct subcommands.

            Returns
            ----------
            tuple[str, ...]
                The names, in definition order.
        """
        return tuple(self._subcommands_by_name)

    def walk(self, parents: tuple[CommandSpec, ...] = ()) -> Iterator[tuple[CommandSpec, ...]]:
        """
            Iterate over this command and all its descendants, depth first.

            Parameters
            ----------
            parents : tuple[CommandSpec, ...]
                Ancestors of this command (used by the recursion).

            Returns
            ----------
            Iterator[tuple[CommandSpec, ...]]
                For each command, its chain from the root (the command itself is last).
        """
        chain: tuple[CommandSpec, ...] = (*parents, self)
        yield chain
        for subcommand in self.subcommands:
            yield from subcommand.walk(chain)


def resolve_flag_name(chain: tuple[CommandSpec, ...], name: str) -> FlagSpec | None:
    """
        Resolve a flag name as seen from the last command of a chain: its own flags first,
        then the inherited flags of its ancestors, nearest first.

        Parameters
        ----------
        chain : tuple[CommandSpec, ...]
            Commands from the root to the current one.
        name : str
            Flag name to resolve.

        Returns
        ----------
        FlagSpec | None
            The visible flag, or None if no visible flag has this name.
    """
    for depth, command in enumerate(reversed(chain)):
        flag: FlagSpec | None = command.get_flag(name)
        if flag is not None and (depth == 0 or flag.inherited):
            return flag
    return None


def validate_command_tree(root: CommandSpec) -> None:
    """
        Check cross-command consistency that a single CommandSpec cannot check on its own:
        every name used in `conflicts`, `requires` and `exclusive_groups` must be visible from its command.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        FlagDefinitionError
            A referenced flag name is not visible from where it is used.
    """
    for chain in root.walk():
        command: CommandSpec = chain[-1]
        references: list[tuple[str, str]] = []
        for flag in command.flags:
            references.extend((flag.name, name) for name in (*flag.conflicts, *flag.requires))
        for group in command.exclusive_groups:
            references.extend(("exclusive group", name) for name in group)
        for owner, name in references:
            if resolve_flag_name(chain, name) is None:
                raise FlagDefinitionError(f"'{owner}' in command '{command.name}' references unknown flag '{name}'.")
