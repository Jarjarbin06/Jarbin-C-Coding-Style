from enum import Enum
from pathlib import Path
from typing import Any

from sources.cli.arguments import CommandSpec, FlagSpec


# Indentation of the entries of a help section.
HELP_INDENT: str = "  "

# Minimum number of spaces between an entry and its description.
HELP_GAP: int = 3


def _program_line(chain: tuple[CommandSpec, ...]) -> str:
    """
        Command path as typed by the user, e.g. "jccs check".

        Parameters
        ----------
        chain : tuple[CommandSpec, ...]
            Commands from the root to the current one.

        Returns
        ----------
        str
            The command path.
    """
    return " ".join(command.name for command in chain)


def render_usage(chain: tuple[CommandSpec, ...]) -> str:
    """
        Short usage line of a command, e.g. "Usage: jccs check [FLAGS] [<path> ...]".

        Parameters
        ----------
        chain : tuple[CommandSpec, ...]
            Commands from the root to the current one.

        Returns
        ----------
        str
            The usage line.
    """
    command: CommandSpec = chain[-1]
    parts: list[str] = [f"Usage: {_program_line(chain)}"]
    if command.flags or len(chain) > 1:
        parts.append("[FLAGS]")
    if command.subcommands:
        parts.append("<" + "|".join(command.subcommand_names) + ">")
        parts.append("[...]")
    if command.operands is not None:
        parts.append(command.operands.display() if command.single_operand else f"[{command.operands.display()} ...]")
    return " ".join(parts)


def _default_text(flag: FlagSpec) -> str:
    """
        Default value of a flag as shown in help, or "" when there is nothing worth showing.

        Parameters
        ----------
        flag : FlagSpec
            The flag.

        Returns
        ----------
        str
            The default text.
    """
    value: Any = flag.default_value
    if flag.is_switch or value is None or value == () or value is False:
        return ""
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, Path):
        value = str(value)
    return f" (default: {value})"


def _table(entries: list[tuple[str, str]]) -> list[str]:
    """
        Align two-column help entries.

        Parameters
        ----------
        entries : list[tuple[str, str]]
            (left, right) pairs.

        Returns
        ----------
        list[str]
            The aligned lines.
    """
    width: int = max((len(left) for left, _ in entries), default=0) + HELP_GAP
    return [f"{HELP_INDENT}{left.ljust(width)}{right}".rstrip() for left, right in entries]


def render_help(chain: tuple[CommandSpec, ...]) -> str:
    """
        Full help of a command: description, usage, subcommands, own flags and flags inherited from its
        ancestors (generated from the specifications, never written by hand).

        Parameters
        ----------
        chain : tuple[CommandSpec, ...]
            Commands from the root to the current one.

        Returns
        ----------
        str
            The help text (without final newline).
    """
    command: CommandSpec = chain[-1]
    lines: list[str] = [f"{_program_line(chain)} - {command.description}", "", render_usage(chain)]
    if command.operands is not None:
        lines.extend(["", "Arguments:"])
        display: str = command.operands.display() if command.single_operand else f"{command.operands.display()} ..."
        lines.extend(_table([(display, command.operand_help)]))
    if command.subcommands:
        lines.extend(["", "Commands:"])
        lines.extend(_table([(subcommand.name, subcommand.description) for subcommand in command.subcommands]))
    if command.flags:
        lines.extend(["", "Flags:"])
        lines.extend(_table([(flag.usage(), flag.description + _default_text(flag)) for flag in command.flags]))
    inherited: list[FlagSpec] = [flag for ancestor in chain[:-1] for flag in ancestor.flags if flag.inherited]
    if inherited:
        lines.extend(["", "Global flags:"])
        lines.extend(_table([(flag.usage(), flag.description) for flag in inherited]))
    if command.subcommands:
        lines.extend(["", f"Run '{_program_line(chain)} <command> --help' for the help of a command."])
    return "\n".join(lines)


def command_chain(root: CommandSpec, path: tuple[str, ...]) -> tuple[CommandSpec, ...]:
    """
        Specifications of the commands named by a parsed path.

        Parameters
        ----------
        root : CommandSpec
            Root of the command tree.
        path : tuple[str, ...]
            Names of the selected subcommands (without the program).

        Returns
        ----------
        tuple[CommandSpec, ...]
            The chain, root first.

        Raises
        ----------
        KeyError
            A name does not match a subcommand.
    """
    chain: list[CommandSpec] = [root]
    for name in path:
        subcommand: CommandSpec | None = chain[-1].find_subcommand(name)
        if subcommand is None:
            raise KeyError(name)
        chain.append(subcommand)
    return tuple(chain)
