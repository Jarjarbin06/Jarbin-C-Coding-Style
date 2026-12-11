from jarbin_toolkit_error import JErrorValue, JException
from jarbin_toolkit_jartest import JarTest, Assertion

from sources.enums import ExitCode
from sources.errors.base import JccsError, error_message
from sources.errors.config import ConfigError
from sources.errors.internal import FlagDefinitionError, InternalError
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
    UsageError,
    ValueConversionError,
)
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# Base errors
# ---------------------------------------------------------------------------

def JT_jccs_error_message_only() -> None:
    """
        A JccsError without hint keeps its message unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    error: JccsError = JccsError("something broke")

    Assertion.eq(error.message, "something broke", "invalid message")
    Assertion(error.hint is None, "hint should be None")
    Assertion.eq(error.exit_code, ExitCode.INTERNAL, "invalid default exit code")


def JT_jccs_error_with_hint() -> None:
    """
        The hint is appended to the message on its own line.

        Returns
        ----------
        None
            Nothing.
    """
    error: JccsError = JccsError("something broke", "try again")

    Assertion.eq(error.message, "something broke\ntry again", "hint not appended")
    Assertion.eq(error.hint, "try again", "invalid hint")


def JT_jccs_error_is_jexception() -> None:
    """
        JccsError is built on jarbin-toolkit-error and renders its message.

        Returns
        ----------
        None
            Nothing.
    """
    error: JccsError = JccsError("rendered message")

    Assertion(isinstance(error, JException), "JccsError is not a JException")
    Assertion(isinstance(error, Exception), "JccsError is not an Exception")
    Assertion.contain(str(error), "rendered message", "message not rendered")


def JT_value_conversion_error() -> None:
    """
        ValueConversionError keeps the reason and the raw value, and is a JErrorValue.

        Returns
        ----------
        None
            Nothing.
    """
    error: ValueConversionError = ValueConversionError("must be >= 1", "0")

    Assertion.eq(error.reason, "must be >= 1", "invalid reason")
    Assertion.eq(error.raw, "0", "invalid raw value")
    Assertion(isinstance(error, JErrorValue), "not a JErrorValue")
    Assertion(not isinstance(error, JccsError), "conversion errors must not reach the entry point as JccsError")


# ---------------------------------------------------------------------------
# Hierarchy and exit codes
# ---------------------------------------------------------------------------

def JT_config_error_key_and_locate() -> None:
    """
        A ConfigError raised without location may name its key; `locate` gives it a file and a line afterwards and
        rebuilds the message, keeping the hint and the key; a subclass keeps its class and code.

        Returns
        ----------
        None
            Nothing.
    """

    class WidthError(ConfigError):
        """
            An addon configuration error.
            (JException -> JccsError -> ConfigError)
        """

        code = "demo:E9"

    error: WidthError = WidthError("Invalid width.", "Use a number.", key="width")
    Assertion.eq((error.path, error.line, error.key, error.detail, error_message(error)), (None, None, "width", "Invalid width.", "Invalid width."), "unlocated")
    error.locate(".JCCS/.jccs.ini", 7)
    Assertion.eq((error.path, error.line, error.key, error_message(error), error.hint, error.code, int(error.exit_code)),
                 (".JCCS/.jccs.ini", 7, "width", ".JCCS/.jccs.ini:7: Invalid width.", "Use a number.", "demo:E9", 3), "located")
    error.locate("other.ini", None)
    Assertion.eq(error_message(error), "other.ini: Invalid width.", "located again without line")
    Assertion.eq(ConfigError("x", path="a.ini", line=2).key, None, "default key")


def JT_internal_errors_exit_code() -> None:
    """
        Definition errors are internal errors and exit with ExitCode.INTERNAL.

        Returns
        ----------
        None
            Nothing.
    """
    error: FlagDefinitionError = FlagDefinitionError("bad flag")

    Assertion(isinstance(error, InternalError), "FlagDefinitionError is not an InternalError")
    Assertion(isinstance(error, JccsError), "InternalError is not a JccsError")
    Assertion.eq(error.exit_code, ExitCode.INTERNAL, "invalid exit code")


def JT_usage_errors_exit_code() -> None:
    """
        Every command-line error is a UsageError and exits with ExitCode.USAGE.

        Returns
        ----------
        None
            Nothing.
    """
    errors: list[UsageError] = [
        UnknownFlagError("--x", "check"),
        UnknownCommandError("chek", "jccs"),
        UnexpectedArgumentError("foo", "check"),
        MissingFlagValueError("-o", "-o, --output <path>"),
        UnexpectedFlagValueError("--fix"),
        InvalidFlagValueError("-p", "n", "x", "not an integer"),
        DuplicateFlagError("-o"),
        ConflictingFlagsError(("-s", "-V")),
        MissingRequiredFlagError("--diff", "--fix"),
    ]

    for error in errors:
        Assertion(isinstance(error, UsageError), f"{type(error).__name__} is not a UsageError")
        Assertion.eq(error.exit_code, ExitCode.USAGE, f"invalid exit code for {type(error).__name__}")


# ---------------------------------------------------------------------------
# Usage errors
# ---------------------------------------------------------------------------

def JT_unknown_flag_without_suggestion() -> None:
    """
        UnknownFlagError without close match has no hint.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError = UnknownFlagError("--zzz", "check")

    Assertion.eq(error.message, "Unknown flag '--zzz' for 'check'.", "invalid message")
    Assertion(error.hint is None, "hint should be None")
    Assertion.eq(error.token, "--zzz", "invalid token")
    Assertion.eq(error.command, "check", "invalid command")


def JT_unknown_flag_one_suggestion() -> None:
    """
        UnknownFlagError with one close match suggests it.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError = UnknownFlagError("--fx", "check", ["--fix"])

    Assertion.eq(error.hint, "Did you mean '--fix'?", "invalid hint")


def JT_unknown_flag_two_suggestions() -> None:
    """
        Several suggestions are joined with "or", best first.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownFlagError = UnknownFlagError("--silen", "check", ["--silent", "--super-silent"])

    Assertion.eq(error.hint, "Did you mean '--silent' or '--super-silent'?", "invalid hint")


def JT_unknown_command() -> None:
    """
        UnknownCommandError keeps its context and suggests close commands.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnknownCommandError = UnknownCommandError("chek", "jccs", ["check"])

    Assertion.eq(error.message, "Unknown command 'chek' for 'jccs'.\nDid you mean 'check'?", "invalid message")
    Assertion.eq(error.token, "chek", "invalid token")
    Assertion.eq(error.command, "jccs", "invalid command")


def JT_unexpected_argument() -> None:
    """
        UnexpectedArgumentError names the argument and the command.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnexpectedArgumentError = UnexpectedArgumentError("src", "check")

    Assertion.eq(error.message, "Unexpected argument 'src' for 'check'.", "invalid message")
    Assertion(error.hint is None, "hint should be None")


def JT_missing_flag_value() -> None:
    """
        MissingFlagValueError shows the flag usage as hint.

        Returns
        ----------
        None
            Nothing.
    """
    error: MissingFlagValueError = MissingFlagValueError("-o", "-o, --output <path>")

    Assertion.eq(error.message, "Wrong number of values for '-o'.\nUsage: -o, --output <path>", "invalid message")
    Assertion.eq(error.usage, "-o, --output <path>", "invalid usage")


def JT_unexpected_flag_value() -> None:
    """
        UnexpectedFlagValueError names the switch.

        Returns
        ----------
        None
            Nothing.
    """
    error: UnexpectedFlagValueError = UnexpectedFlagValueError("--fix")

    Assertion.eq(error.message, "Flag '--fix' does not take a value.", "invalid message")
    Assertion.eq(error.token, "--fix", "invalid token")


def JT_invalid_flag_value_without_choices() -> None:
    """
        InvalidFlagValueError without choices has no hint.

        Returns
        ----------
        None
            Nothing.
    """
    error: InvalidFlagValueError = InvalidFlagValueError("--max-errors", "n", "-3", "must be >= 0")

    Assertion.eq(error.message, "Invalid value '-3' for <n> of '--max-errors': must be >= 0", "invalid message")
    Assertion(error.hint is None, "hint should be None")
    Assertion.eq(error.metavar, "n", "invalid metavar")
    Assertion.eq(error.raw, "-3", "invalid raw")


def JT_invalid_flag_value_with_choices() -> None:
    """
        InvalidFlagValueError lists the accepted values when there are choices.

        Returns
        ----------
        None
            Nothing.
    """
    error: InvalidFlagValueError = InvalidFlagValueError("-f", "format", "xml", "bad", ("text", "json"))

    Assertion.eq(error.hint, "Expected one of: text, json.", "invalid hint")


def JT_duplicate_flag() -> None:
    """
        DuplicateFlagError names the repeated flag.

        Returns
        ----------
        None
            Nothing.
    """
    error: DuplicateFlagError = DuplicateFlagError("--root")

    Assertion.eq(error.message, "Flag '--root' can only be given once.", "invalid message")


def JT_conflicting_flags() -> None:
    """
        ConflictingFlagsError lists every token and stores them as a tuple.

        Returns
        ----------
        None
            Nothing.
    """
    error: ConflictingFlagsError = ConflictingFlagsError(["-s", "-V", "--super-verbose"])

    Assertion.eq(error.message, "Flags '-s', '-V', '--super-verbose' cannot be used together.", "invalid message")
    Assertion.eq(error.tokens, ("-s", "-V", "--super-verbose"), "tokens not stored as a tuple")


def JT_missing_required_flag() -> None:
    """
        MissingRequiredFlagError names both flags.

        Returns
        ----------
        None
            Nothing.
    """
    error: MissingRequiredFlagError = MissingRequiredFlagError("--diff", "--fix")

    Assertion.eq(error.message, "Flag '--diff' requires '--fix'.", "invalid message")
    Assertion.eq(error.required, "--fix", "invalid required flag")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/errors/.
JTT_JCCS_Errors: JarTest = JarTest()
JTT_JCCS_Errors.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_Errors.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_Errors))
