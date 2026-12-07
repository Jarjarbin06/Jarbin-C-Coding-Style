from collections.abc import Sequence

from jarbin_toolkit_error import FormatType, JErrorValue, JException

from sources.enums import ExitCode


class JccsError(JException):
    """
        Base class of every error raised by JCCS. Library code raises it, only the
        application entry point turns it into a message and an exit code.
        Rendering is delegated to jarbin-toolkit-error: the entry point picks the style through the
        `format` property (e.g. FormatType.PRETTY for users, FormatType.TRACEBACK for debugging).
        (JException)

        Attributes
        ----------
        exit_code : ExitCode
            Exit code the process must return when this error reaches the entry point.
        message : str
            Full text of the error (description, then the hint on its own line when there is one).
        hint : str | None
            Optional suggestion on how to fix the error.
    """

    exit_code: ExitCode = ExitCode.INTERNAL

    def __init__(self, message: str, hint: str | None = None, *, format: FormatType = FormatType.TRACEBACK) -> None:
        """
            Create the error.

            Parameters
            ----------
            message : str
                Human-readable description of the error.
            hint : str | None
                Optional suggestion on how to fix the error.
            format : FormatType
                jarbin-toolkit-error rendering style used by `str(error)`.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message if hint is None else f"{message}\n{hint}", format=format)
        self.hint: str | None = hint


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


class InternalError(JccsError):
    """
        Error caused by a bug in JCCS itself, never by the user.
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.INTERNAL.
    """

    exit_code: ExitCode = ExitCode.INTERNAL


class FlagDefinitionError(InternalError):
    """
        A flag or command definition is invalid (duplicate name, bad token, unknown reference...).
        Raised when the definitions are built, so it surfaces as soon as the program starts.
        (JException -> JccsError -> InternalError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.INTERNAL.
    """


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


def _suggestion_hint(suggestions: Sequence[str]) -> str | None:
    """
        Build a "did you mean" hint from a list of close matches.

        Parameters
        ----------
        suggestions : Sequence[str]
            Close matches, best first.

        Returns
        ----------
        str | None
            The hint, or None when there is no suggestion.
    """
    if not suggestions:
        return None
    return "Did you mean " + " or ".join(f"'{suggestion}'" for suggestion in suggestions) + "?"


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
        super().__init__(f"Unknown flag '{token}' for '{command}'.", _suggestion_hint(suggestions))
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
        super().__init__(f"Unknown command '{token}' for '{command}'.", _suggestion_hint(suggestions))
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


def _located(message: str, path: str | None, line: int | None) -> str:
    """
        Prefix a message with "path:line: " when a location is known.

        Parameters
        ----------
        message : str
            Description of the problem.
        path : str | None
            File the problem was found in.
        line : int | None
            1-based line of the problem in that file.

        Returns
        ----------
        str
            The located message.
    """
    if path is None:
        return message
    if line is None:
        return f"{path}: {message}"
    return f"{path}:{line}: {message}"


class ConfigError(JccsError):
    """
        A configuration file or a rule definition file is invalid.
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
        path : str | None
            File the problem was found in.
        line : int | None
            1-based line of the problem in that file.
    """

    exit_code: ExitCode = ExitCode.CONFIG

    def __init__(self, message: str, hint: str | None = None, *, path: str | None = None, line: int | None = None) -> None:
        """
            Create the error.

            Parameters
            ----------
            message : str
                Description of the problem.
            hint : str | None
                Optional suggestion on how to fix the problem.
            path : str | None
                File the problem was found in.
            line : int | None
                1-based line of the problem in that file.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(_located(message, path, line), hint)
        self.path: str | None = path
        self.line: int | None = line


class IniSyntaxError(ConfigError):
    """
        A rule file breaks the strict INI dialect (duplicate key, stray line, bad code line...).
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class RuleDefinitionError(ConfigError):
    """
        A rule file is syntactically valid INI but its content is not a valid rule (schema 2).
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class ProjectConfigError(ConfigError):
    """
        The project configuration (`.JCCS/.jccs.ini`) is invalid.
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class UnknownSelectorError(ConfigError):
    """
        A rule selector matches no known rule, category or check.
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        selector : str
            The selector as written by the user.
    """

    def __init__(self, selector: str, suggestions: Sequence[str] = (), *, path: str | None = None) -> None:
        """
            Create the error.

            Parameters
            ----------
            selector : str
                The selector as written by the user.
            suggestions : Sequence[str]
                Close matches among the known selectors.
            path : str | None
                File the selector was found in.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(f"Unknown rule selector '{selector}'.", _suggestion_hint(suggestions), path=path)
        self.selector: str = selector


class ProjectEnvironmentError(JccsError):
    """
        The project cannot be read or its JCCS directory cannot be created (filesystem, git...).
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT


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
        super().__init__(f"Unknown rule '{rule_id}'.", _suggestion_hint(suggestions))
        self.rule_id: str = rule_id


class HistoryStoreError(JccsError):
    """
        The history store of the global directory (`~/.JCCS-global/history.sqlite`) cannot be used: unreadable,
        corrupt, locked or written by a newer JCCS (plan 13, section 2.5).
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT
