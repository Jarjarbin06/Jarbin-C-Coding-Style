from collections.abc import Sequence

from jarbin_toolkit_error import JErrorValue

from sources.enums import ExitCode
from sources.errors.base import JccsError, suggestion_hint


class ValueConversionError(JErrorValue):
    """
        Raised by a flag value converter when a raw command-line string is not acceptable.
        The parser turns it into an InvalidFlagValueError carrying the flag context.
        (JException -> JErrorValue)

        Attributes
        ----------
        reason : str
            Short explanation of why the value was rejected, e.g. "must be >= 1".
        raw : str
            The rejected value as typed by the user.
    """

    def __init__(self, reason: str, raw: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            reason : str
                Short explanation of why the value was rejected.
            raw : str
                The rejected value as typed by the user.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(reason, value=raw)
        self.reason: str = reason
        self.raw: str = raw


class UsageError(JccsError):
    """
        The command line given by the user is invalid.
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.USAGE.
    """

    exit_code: ExitCode = ExitCode.USAGE


class UnknownFlagError(UsageError):
    """
        A token looks like a flag but no visible flag matches it.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The unknown flag as typed by the user.
        command : str
            Name of the command being parsed when the error occurred.
    """

    def __init__(self, token: str, command: str, suggestions: Sequence[str] = ()) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The unknown flag as typed by the user.
            command : str
                Name of the command being parsed when the error occurred.
            suggestions : Sequence[str]
                Close matches among the visible flags.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Unknown flag '{token}' for '{command}'.", suggestion_hint(suggestions))
        self.token: str = token
        self.command: str = command


class UnknownCommandError(UsageError):
    """
        A positional token does not match any subcommand of the current command.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The unknown subcommand as typed by the user.
        command : str
            Name of the command being parsed when the error occurred.
    """

    def __init__(self, token: str, command: str, suggestions: Sequence[str] = ()) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The unknown subcommand as typed by the user.
            command : str
                Name of the command being parsed when the error occurred.
            suggestions : Sequence[str]
                Close matches among the available subcommands.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Unknown command '{token}' for '{command}'.", suggestion_hint(suggestions))
        self.token: str = token
        self.command: str = command


class UnexpectedArgumentError(UsageError):
    """
        A positional token was given to a command that takes no positional argument.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The unexpected argument.
        command : str
            Name of the command being parsed when the error occurred.
    """

    def __init__(self, token: str, command: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The unexpected argument.
            command : str
                Name of the command being parsed when the error occurred.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Unexpected argument '{token}' for '{command}'.")
        self.token: str = token
        self.command: str = command


class MissingFlagValueError(UsageError):
    """
        A flag did not receive the number of values it expects.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The flag as typed by the user.
        usage : str
            Usage line of the flag, e.g. "-o, --output <path>".
    """

    def __init__(self, token: str, usage: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The flag as typed by the user.
            usage : str
                Usage line of the flag.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Wrong number of values for '{token}'.", f"Usage: {usage}")
        self.token: str = token
        self.usage: str = usage


class UnexpectedFlagValueError(UsageError):
    """
        A value was attached (`--flag=value`) to a flag that takes none.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The flag as typed by the user.
    """

    def __init__(self, token: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The flag as typed by the user.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Flag '{token}' does not take a value.")
        self.token: str = token


class InvalidFlagValueError(UsageError):
    """
        A value could not be converted to the type expected by its flag.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The flag as typed by the user.
        metavar : str
            Name of the expected value, e.g. "path".
        raw : str
            The value as typed by the user.
    """

    def __init__(self, token: str, metavar: str, raw: str, reason: str, choices: Sequence[str] | None = None) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The flag as typed by the user.
            metavar : str
                Name of the expected value.
            raw : str
                The value as typed by the user.
            reason : str
                Why the conversion failed.
            choices : Sequence[str] | None
                Accepted values, when the value is an enumeration.

            Returns
            ----------
            None
                Nothing.
        """
        hint: str | None = None
        if choices:
            hint = "Expected one of: " + ", ".join(choices) + "."
        super().__init__(f"Invalid value '{raw}' for <{metavar}> of '{token}': {reason}", hint)
        self.token: str = token
        self.metavar: str = metavar
        self.raw: str = raw


class DuplicateFlagError(UsageError):
    """
        A flag that may only appear once was given several times.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The repeated flag as typed by the user.
    """

    def __init__(self, token: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The repeated flag as typed by the user.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Flag '{token}' can only be given once.")
        self.token: str = token


class ConflictingFlagsError(UsageError):
    """
        Several flags that cannot be combined were given together.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        tokens : tuple[str, ...]
            The conflicting flags as typed by the user.
    """

    def __init__(self, tokens: Sequence[str]) -> None:
        """
            Create the error.

            Parameters
            ----------
            tokens : Sequence[str]
                The conflicting flags as typed by the user.

            Returns
            ----------
            None
                Nothing.
        """
        listed: str = ", ".join(f"'{token}'" for token in tokens)
        super().__init__(f"Flags {listed} cannot be used together.")
        self.tokens: tuple[str, ...] = tuple(tokens)


class MissingRequiredFlagError(UsageError):
    """
        A flag was given without another flag it depends on.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        token : str
            The flag as typed by the user.
        required : str
            Display name of the missing flag.
    """

    def __init__(self, token: str, required: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            token : str
                The flag as typed by the user.
            required : str
                Display name of the missing flag.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Flag '{token}' requires '{required}'.")
        self.token: str = token
        self.required: str = required


class InvalidOperandError(UsageError):
    """
        A positional argument could not be converted to the type expected by its command.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        metavar : str
            Name of the expected operand, e.g. "path".
        raw : str
            The operand as typed by the user.
    """

    def __init__(self, metavar: str, raw: str, reason: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            metavar : str
                Name of the expected operand.
            raw : str
                The operand as typed by the user.
            reason : str
                Why the conversion failed.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Invalid <{metavar}> argument '{raw}': {reason}")
        self.metavar: str = metavar
        self.raw: str = raw


class FeatureUnavailableError(UsageError):
    """
        A flag or subcommand exists in the specification but is not implemented yet.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        feature : str
            The flag or subcommand as typed by the user.
    """

    def __init__(self, feature: str, hint: str | None = None) -> None:
        """
            Create the error.

            Parameters
            ----------
            feature : str
                The flag or subcommand as typed by the user.
            hint : str | None
                Optional suggestion (e.g. a working alternative).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"'{feature}' is not available yet in this version of JCCS.", hint)
        self.feature: str = feature


class MissingCommandError(UsageError):
    """
        No subcommand and no global action was given.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        usage : str
            Short usage of the program.
    """

    def __init__(self, usage: str) -> None:
        """
            Create the error.

            Parameters
            ----------
            usage : str
                Short usage of the program.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__("Missing subcommand.", usage)
        self.usage: str = usage


class UnknownRuleError(UsageError):
    """
        A `<category> <rule>` pair given on the command line names no known rule.
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        rule_id : str
            The rule ID as typed by the user.
    """

    def __init__(self, rule_id: str, suggestions: Sequence[str] = ()) -> None:
        """
            Create the error.

            Parameters
            ----------
            rule_id : str
                The rule ID as typed by the user.
            suggestions : Sequence[str]
                Close matches among the known rules.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Unknown rule '{rule_id}'.", suggestion_hint(suggestions))
        self.rule_id: str = rule_id


class UnknownPresetError(UsageError):
    """
        `jccs init --preset` names no known preset and no existing file (plan 16, section 2.4).
        (JException -> JccsError -> UsageError)

        Attributes
        ----------
        preset : str
            The value as typed by the user.
    """

    def __init__(self, preset: str, suggestions: Sequence[str] = (), is_path: bool = False) -> None:
        """
            Create the error.

            Parameters
            ----------
            preset : str
                The value as typed by the user.
            suggestions : Sequence[str]
                Close matches among the available presets.
            is_path : bool
                Whether the value names a file.

            Returns
            ----------
            None
                Nothing.
        """
        if is_path:
            super().__init__(f"No preset file at '{preset}'.", "Give the path of an existing .ini preset file.")
        else:
            super().__init__(f"Unknown preset '{preset}'.", suggestion_hint(suggestions) or "List the presets with: jccs init --list-presets")
        self.preset: str = preset
