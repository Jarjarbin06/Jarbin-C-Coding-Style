import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import get_close_matches
from types import MappingProxyType
from typing import Any

from sources.cli.arguments import CommandSpec, FlagSpec, ValueSpec, resolve_flag_name, validate_command_tree
from sources.cli.context import CommandArguments, FlagValue, ParsedArguments
from sources.enums import RepeatPolicy
from sources.errors.exceptions import (
    ConflictingFlagsError,
    DuplicateFlagError,
    InvalidFlagValueError,
    InvalidOperandError,
    MissingFlagValueError,
    MissingRequiredFlagError,
    UnexpectedArgumentError,
    UnexpectedFlagValueError,
    UnknownCommandError,
    UnknownFlagError,
    ValueConversionError,
)


# Token that ends flag parsing: everything after it is positional.
END_OF_OPTIONS: str = "--"

# Prefix of long flag tokens.
LONG_PREFIX: str = "--"

# Prefix of short flag tokens.
SHORT_PREFIX: str = "-"

# Separator between a long flag and an attached value ("--output=report.json").
ATTACHED_VALUE_SEPARATOR: str = "="

# Negative numbers ("-1", "-0.5") are values, not short flags.
NEGATIVE_NUMBER_PATTERN: re.Pattern[str] = re.compile(r"-\d+(\.\d+)?")

# Maximum number of "did you mean" suggestions shown for an unknown flag or command.
MAX_SUGGESTIONS: int = 2

# Minimum similarity ratio (0..1) for a token to be suggested.
SUGGESTION_CUTOFF: float = 0.6


def is_flag_token(token: str) -> bool:
    """
        Whether a token looks like a flag (and therefore cannot be a value).

        Parameters
        ----------
        token : str
            Command-line token.

        Returns
        ----------
        bool
            True for "-x", "-xyz", "--long" and "--long=value"; False for "-", "--", negative numbers and plain words.
    """
    if token == END_OF_OPTIONS or not token.startswith(SHORT_PREFIX) or len(token) < 2:
        return False
    return NEGATIVE_NUMBER_PATTERN.fullmatch(token) is None


@dataclass(slots=True)
class _FlagState:
    """
        Mutable accumulator of one called flag during a parse (internal).
        (dataclass)

        Attributes
        ----------
        value : Any
            Current value, already shaped according to the repeat policy.
        count : int
            Number of occurrences so far.
        token : str
            Token used by the first occurrence.
    """

    value: Any
    count: int
    token: str


@dataclass(slots=True)
class _CommandState:
    """
        Mutable parse state of one selected command (internal).
        (dataclass)

        Attributes
        ----------
        spec : CommandSpec
            Definition of the command.
        called : dict[str, _FlagState]
            Called flags, by name.
        operands : list[Any]
            Converted positional arguments.
    """

    spec: CommandSpec
    called: dict[str, _FlagState] = field(default_factory=dict)
    operands: list[Any] = field(default_factory=list)

    def record(self, flag: FlagSpec, token: str, value: Any) -> None:
        """
            Record one occurrence of a flag, applying its repeat policy.

            Parameters
            ----------
            flag : FlagSpec
                Definition of the flag.
            token : str
                Token used for this occurrence.
            value : Any
                Shaped value of this occurrence.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            DuplicateFlagError
                The flag was already called and its policy is RepeatPolicy.FORBID.
        """
        if flag.repeat is RepeatPolicy.ACCUMULATE and not flag.variadic:
            value = (value,)
        current: _FlagState | None = self.called.get(flag.name)
        if current is None:
            self.called[flag.name] = _FlagState(value=value, count=1, token=token)
            return
        if flag.repeat is RepeatPolicy.FORBID:
            raise DuplicateFlagError(token)
        current.count += 1
        if flag.repeat is RepeatPolicy.ACCUMULATE:
            current.value = current.value + value
        else:
            current.value = value

    def freeze(self) -> CommandArguments:
        """
            Build the immutable result for this command.

            Returns
            ----------
            CommandArguments
                Every flag of the command, called or not.
        """
        flags: dict[str, FlagValue[Any]] = {}
        for flag in self.spec.flags:
            state: _FlagState | None = self.called.get(flag.name)
            if state is None:
                flags[flag.name] = FlagValue(name=flag.name, value=flag.default_value)
            else:
                flags[flag.name] = FlagValue(
                    name=flag.name, value=state.value, is_called=True, count=state.count, token=state.token
                )
        return CommandArguments(name=self.spec.name, flags=MappingProxyType(flags), operands=tuple(self.operands))


class _ParseSession:
    """
        Single-use parse of one command line (internal). Keeps the cursor and the selected command chain so that
        `ArgumentParser` itself stays stateless and reusable.
        (object)

        Attributes
        ----------
        _tokens : tuple[str, ...]
            Tokens to parse.
        _index : int
            Position of the next token to read.
        _chain : list[_CommandState]
            Selected commands, root first.
        _options_ended : bool
            Whether END_OF_OPTIONS was met.
    """

    def __init__(self, root: CommandSpec, argv: Sequence[str]) -> None:
        """
            Prepare the session.

            Parameters
            ----------
            root : CommandSpec
                Root of the command tree (already validated).
            argv : Sequence[str]
                Tokens to parse, without the program name.

            Returns
            ----------
            None
                Nothing.
        """
        self._tokens: tuple[str, ...] = tuple(argv)
        self._index: int = 0
        self._chain: list[_CommandState] = [_CommandState(root)]
        self._options_ended: bool = False

    def run(self) -> ParsedArguments:
        """
            Parse every token, then check flag relations.

            Returns
            ----------
            ParsedArguments
                The parse result.

            Raises
            ----------
            UsageError
                The command line is invalid (any subclass, see sources.errors.exceptions).
        """
        while self._index < len(self._tokens):
            token: str = self._next()
            if not self._options_ended and token == END_OF_OPTIONS:
                self._options_ended = True
            elif not self._options_ended and token.startswith(LONG_PREFIX):
                self._handle_long(token)
            elif not self._options_ended and is_flag_token(token):
                self._handle_short_cluster(token)
            else:
                self._handle_positional(token)
        self._check_relations()
        return ParsedArguments(commands=tuple(state.freeze() for state in self._chain))

    def _next(self) -> str:
        """
            Consume and return the next token.

            Returns
            ----------
            str
                The token.
        """
        token: str = self._tokens[self._index]
        self._index += 1
        return token

    def _specs(self) -> tuple[CommandSpec, ...]:
        """
            Definitions of the selected commands, root first.

            Returns
            ----------
            tuple[CommandSpec, ...]
                The command chain.
        """
        return tuple(state.spec for state in self._chain)

    def _resolve_token(self, token: str) -> tuple[_CommandState, FlagSpec]:
        """
            Find which selected command owns a flag token: the deepest command first, then the inherited
            flags of its ancestors.

            Parameters
            ----------
            token : str
                Flag token without attached value, e.g. "--output".

            Returns
            ----------
            tuple[_CommandState, FlagSpec]
                The owning command state and the flag.

            Raises
            ----------
            UnknownFlagError
                No visible flag uses this token.
        """
        for depth, state in enumerate(reversed(self._chain)):
            flag: FlagSpec | None = state.spec.find_flag(token)
            if flag is not None and (depth == 0 or flag.inherited):
                return state, flag
        visible: list[str] = list(self._chain[-1].spec.flag_tokens)
        for state in self._chain[:-1]:
            visible.extend(token for flag in state.spec.flags if flag.inherited for token in flag.tokens)
        same_letter: list[str] = [candidate for candidate in visible if candidate.lower() == token.lower()]
        close: list[str] = get_close_matches(token, visible, n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF)
        suggestions: list[str] = list(dict.fromkeys(same_letter + close))[:MAX_SUGGESTIONS]
        raise UnknownFlagError(token, self._chain[-1].spec.name, suggestions)

    def _handle_long(self, token: str) -> None:
        """
            Handle "--name" and "--name=value".

            Parameters
            ----------
            token : str
                The token as typed by the user.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            UsageError
                Unknown flag or invalid value(s).
        """
        name, separator, attached = token.partition(ATTACHED_VALUE_SEPARATOR)
        state, flag = self._resolve_token(name)
        self._consume(state, flag, name, attached if separator else None)

    def _handle_short_cluster(self, token: str) -> None:
        """
            Handle "-x", "-xyz" (bundled switches) and "-ovalue" (attached value on the last valued flag).

            Parameters
            ----------
            token : str
                The token as typed by the user.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            UsageError
                Unknown flag or invalid value(s).
        """
        body: str = token[len(SHORT_PREFIX):]
        for position, character in enumerate(body):
            flag_token: str = SHORT_PREFIX + character
            state, flag = self._resolve_token(flag_token)
            if flag.is_switch:
                self._consume(state, flag, flag_token, None)
                continue
            rest: str = body[position + 1:]
            self._consume(state, flag, flag_token, rest or None)
            return

    def _handle_positional(self, token: str) -> None:
        """
            Handle a non-flag token: it selects a subcommand of the deepest selected command, or is one of its
            operands when it takes some.

            Parameters
            ----------
            token : str
                The token as typed by the user.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            UnknownCommandError
                The current command has subcommands but none matches.
            UnexpectedArgumentError
                The current command takes no positional argument.
            InvalidOperandError
                The operand converter rejected the token.
        """
        current: CommandSpec = self._chain[-1].spec
        if current.operands is not None:
            try:
                self._chain[-1].operands.append(current.operands.convert(token))
            except ValueConversionError as error:
                raise InvalidOperandError(current.operands.metavar, token, error.reason) from None
            return
        subcommand: CommandSpec | None = None if self._options_ended else current.find_subcommand(token)
        if subcommand is not None:
            self._chain.append(_CommandState(subcommand))
            return
        if current.subcommands and not self._options_ended:
            suggestions: list[str] = get_close_matches(
                token, current.subcommand_names, n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF
            )
            raise UnknownCommandError(token, current.name, suggestions)
        raise UnexpectedArgumentError(token, current.name)

    def _has_value_token(self, stop_at_subcommand: bool) -> bool:
        """
            Whether the next token can be consumed as a flag value.

            Parameters
            ----------
            stop_at_subcommand : bool
                Also stop on a token naming a subcommand of the deepest command (used by variadic flags).

            Returns
            ----------
            bool
                True if the next token exists and is a value.
        """
        if self._index >= len(self._tokens):
            return False
        token: str = self._tokens[self._index]
        if token == END_OF_OPTIONS or is_flag_token(token):
            return False
        return not (stop_at_subcommand and self._chain[-1].spec.find_subcommand(token) is not None)

    def _collect_raw_values(self, flag: FlagSpec, token: str, attached: str | None) -> tuple[str, ...]:
        """
            Read the raw values of one occurrence. An attached value is only accepted by single-value flags
            and then is the only value read, even for a variadic flag.

            Parameters
            ----------
            flag : FlagSpec
                Definition of the flag.
            token : str
                Token used for this occurrence.
            attached : str | None
                Value attached to the token, if any.

            Returns
            ----------
            tuple[str, ...]
                The raw values.

            Raises
            ----------
            MissingFlagValueError
                Not enough values, or a count that is not a multiple of the group size.
        """
        if attached is not None:
            if flag.arity != 1:
                raise MissingFlagValueError(token, flag.usage())
            return (attached,)
        raw: list[str] = []
        if not flag.variadic:
            for _ in range(flag.arity):
                if not self._has_value_token(stop_at_subcommand=False):
                    raise MissingFlagValueError(token, flag.usage())
                raw.append(self._next())
            return tuple(raw)
        while self._has_value_token(stop_at_subcommand=True):
            raw.append(self._next())
        if not raw or len(raw) % flag.arity:
            raise MissingFlagValueError(token, flag.usage())
        return tuple(raw)

    @staticmethod
    def _shape(flag: FlagSpec, token: str, raw: tuple[str, ...]) -> Any:
        """
            Convert raw values and shape them (see FlagSpec for the shapes).

            Parameters
            ----------
            flag : FlagSpec
                Definition of the flag.
            token : str
                Token used for this occurrence.
            raw : tuple[str, ...]
                Raw values, their count already validated.

            Returns
            ----------
            Any
                The shaped value.

            Raises
            ----------
            InvalidFlagValueError
                A converter rejected a value.
        """
        converted: list[Any] = []
        for position, item in enumerate(raw):
            value_spec: ValueSpec = flag.values[position % flag.arity]
            try:
                converted.append(value_spec.convert(item))
            except ValueConversionError as error:
                raise InvalidFlagValueError(token, value_spec.metavar, item, error.reason, value_spec.choices) from error
        if not flag.variadic:
            return converted[0] if flag.arity == 1 else tuple(converted)
        if flag.arity == 1:
            return tuple(converted)
        return tuple(tuple(converted[start:start + flag.arity]) for start in range(0, len(converted), flag.arity))

    def _consume(self, state: _CommandState, flag: FlagSpec, token: str, attached: str | None) -> None:
        """
            Read, convert and record one occurrence of a flag.

            Parameters
            ----------
            state : _CommandState
                Command owning the flag.
            flag : FlagSpec
                Definition of the flag.
            token : str
                Token used for this occurrence.
            attached : str | None
                Value attached to the token, if any.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            UsageError
                Invalid, missing or unexpected value, or forbidden repetition.
        """
        if flag.is_switch:
            if attached is not None:
                raise UnexpectedFlagValueError(token)
            state.record(flag, token, True)
            return
        raw: tuple[str, ...] = self._collect_raw_values(flag, token, attached)
        state.record(flag, token, self._shape(flag, token, raw))

    def _called_state(self, depth: int, name: str) -> _FlagState | None:
        """
            Find the called state of a flag name as seen from the command at `depth` in the chain.

            Parameters
            ----------
            depth : int
                Index of the command in the chain (0 = root).
            name : str
                Flag name.

            Returns
            ----------
            _FlagState | None
                The state if the visible flag with this name was called, None otherwise.
        """
        chain: list[_CommandState] = self._chain[:depth + 1]
        flag: FlagSpec | None = resolve_flag_name(tuple(state.spec for state in chain), name)
        if flag is None:
            return None
        for state in reversed(chain):
            if state.spec.get_flag(name) is flag:
                return state.called.get(name)
        return None

    def _check_relations(self) -> None:
        """
            Enforce `conflicts`, `requires` and `exclusive_groups` on the called flags.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ConflictingFlagsError
                Incompatible flags were called together.
            MissingRequiredFlagError
                A called flag requires a flag that was not called.
        """
        for depth, state in enumerate(self._chain):
            for flag in state.spec.flags:
                own: _FlagState | None = state.called.get(flag.name)
                if own is None:
                    continue
                for other_name in flag.conflicts:
                    other: _FlagState | None = self._called_state(depth, other_name)
                    if other is not None:
                        raise ConflictingFlagsError((own.token, other.token))
                for required_name in flag.requires:
                    if self._called_state(depth, required_name) is None:
                        required: FlagSpec | None = resolve_flag_name(self._specs()[:depth + 1], required_name)
                        raise MissingRequiredFlagError(own.token, required.display_name if required else required_name)
            for group in state.spec.exclusive_groups:
                tokens: list[str] = [
                    called.token for name in group if (called := self._called_state(depth, name)) is not None
                ]
                if len(tokens) > 1:
                    raise ConflictingFlagsError(tokens)


class ArgumentParser:
    """
        Command-line parser driven by a CommandSpec tree. Stateless and reusable: every call to `parse`
        runs in its own session.
        (object)

        Attributes
        ----------
        root : CommandSpec
            Root of the command tree (the program).
    """

    def __init__(self, root: CommandSpec) -> None:
        """
            Create the parser and validate the whole command tree once.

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
                The command tree is inconsistent.
        """
        validate_command_tree(root)
        self._root: CommandSpec = root

    @property
    def root(self) -> CommandSpec:
        """
            Root of the command tree.

            Returns
            ----------
            CommandSpec
                The root command.
        """
        return self._root

    def parse(self, argv: Sequence[str]) -> ParsedArguments:
        """
            Parse a list of tokens.

            Parameters
            ----------
            argv : Sequence[str]
                Tokens to parse, WITHOUT the program name.

            Returns
            ----------
            ParsedArguments
                The parse result.

            Raises
            ----------
            UsageError
                The command line is invalid (any subclass, see sources.errors.exceptions).
        """
        return _ParseSession(self._root, argv).run()

    def parse_sys_argv(self) -> ParsedArguments:
        """
            Parse the arguments of the current process (`sys.argv[1:]`).

            Returns
            ----------
            ParsedArguments
                The parse result.

            Raises
            ----------
            UsageError
                The command line is invalid (any subclass, see sources.errors.exceptions).
        """
        return self.parse(sys.argv[1:])
