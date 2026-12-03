from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from jarbin_toolkit_error import JErrorKey


@dataclass(frozen=True, slots=True)
class FlagValue[T]:
    """
        Parsed state of one flag.
        (dataclass)

        Attributes
        ----------
        name : str
            Flag name, e.g. "no_color".
        value : T
            Converted value, or the flag default when it was not called.
        is_called : bool
            Whether the flag appeared on the command line.
        count : int
            Number of times the flag appeared.
        token : str | None
            Token used by the first occurrence (e.g. "-o"), None when not called.
    """

    name: str
    value: T
    is_called: bool = False
    count: int = 0
    token: str | None = None


@dataclass(frozen=True, slots=True)
class CommandArguments:
    """
        Parsed flags of one command of the selected chain. Every flag defined on the command is present,
        called or not.
        (dataclass)

        Attributes
        ----------
        name : str
            Command name.
        flags : Mapping[str, FlagValue[Any]]
            Parsed flags, by name (read-only).
        operands : tuple[Any, ...]
            Converted positional arguments, in command-line order.
    """

    name: str
    flags: Mapping[str, FlagValue[Any]]
    operands: tuple[Any, ...] = ()

    def __contains__(self, name: object) -> bool:
        """
            Whether the command defines a flag with this name.

            Parameters
            ----------
            name : object
                Flag name.

            Returns
            ----------
            bool
                True if the flag exists on this command.
        """
        return name in self.flags

    def __getitem__(self, name: str) -> FlagValue[Any]:
        """
            Get a flag of this command.

            Parameters
            ----------
            name : str
                Flag name.

            Returns
            ----------
            FlagValue[Any]
                The parsed flag.

            Raises
            ----------
            JErrorKey
                The command defines no flag with this name.
        """
        flag: FlagValue[Any] | None = self.flags.get(name)
        if flag is None:
            raise JErrorKey(f"Command '{self.name}' defines no flag named '{name}'.", key=name)
        return flag

    def __iter__(self) -> Iterator[FlagValue[Any]]:
        """
            Iterate over every flag of this command.

            Returns
            ----------
            Iterator[FlagValue[Any]]
                The parsed flags, in definition order.
        """
        return iter(self.flags.values())

    @property
    def called(self) -> tuple[FlagValue[Any], ...]:
        """
            Flags of this command that appeared on the command line.

            Returns
            ----------
            tuple[FlagValue[Any], ...]
                The called flags, in definition order.
        """
        return tuple(flag for flag in self.flags.values() if flag.is_called)


@dataclass(frozen=True, slots=True)
class ParsedArguments:
    """
        Result of parsing a command line: the chain of selected commands, from the root (program) to the
        deepest selected subcommand.
        (dataclass)

        Attributes
        ----------
        commands : tuple[CommandArguments, ...]
            Parsed commands, root first; never empty.
    """

    commands: tuple[CommandArguments, ...]

    @property
    def root(self) -> CommandArguments:
        """
            Parsed global flags (the program itself).

            Returns
            ----------
            CommandArguments
                The root command.
        """
        return self.commands[0]

    @property
    def command(self) -> CommandArguments:
        """
            Deepest selected command (the root when no subcommand was given).

            Returns
            ----------
            CommandArguments
                The selected command.
        """
        return self.commands[-1]

    @property
    def operands(self) -> tuple[Any, ...]:
        """
            Positional arguments of the selected command.

            Returns
            ----------
            tuple[Any, ...]
                The converted operands (empty when none was given).
        """
        return self.command.operands

    @property
    def path(self) -> tuple[str, ...]:
        """
            Names of the selected subcommands, without the program name.

            Returns
            ----------
            tuple[str, ...]
                E.g. ("check",), or () when no subcommand was given.
        """
        return tuple(command.name for command in self.commands[1:])

    def flag(self, name: str) -> FlagValue[Any]:
        """
            Get a flag as seen from the selected command. Commands are searched from the deepest to the root:
            the first one where the flag was called wins; if it was called nowhere, the deepest definition
            is returned (so its default applies).

            Parameters
            ----------
            name : str
                Flag name.

            Returns
            ----------
            FlagValue[Any]
                The parsed flag.

            Raises
            ----------
            JErrorKey
                No command of the chain defines this flag.
        """
        fallback: FlagValue[Any] | None = None
        for command in reversed(self.commands):
            current: FlagValue[Any] | None = command.flags.get(name)
            if current is None:
                continue
            if current.is_called:
                return current
            if fallback is None:
                fallback = current
        if fallback is None:
            path: str = " ".join(command.name for command in self.commands)
            raise JErrorKey(f"No command of '{path}' defines a flag named '{name}'.", key=name)
        return fallback

    def value(self, name: str) -> Any:
        """
            Shortcut for `flag(name).value`.

            Parameters
            ----------
            name : str
                Flag name.

            Returns
            ----------
            Any
                The value of the flag.

            Raises
            ----------
            JErrorKey
                No command of the chain defines this flag.
        """
        return self.flag(name).value

    def is_called(self, name: str) -> bool:
        """
            Shortcut for `flag(name).is_called`.

            Parameters
            ----------
            name : str
                Flag name.

            Returns
            ----------
            bool
                Whether the flag appeared on the command line.

            Raises
            ----------
            JErrorKey
                No command of the chain defines this flag.
        """
        return self.flag(name).is_called
