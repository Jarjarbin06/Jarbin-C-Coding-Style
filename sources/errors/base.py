from collections.abc import Sequence

from jarbin_toolkit_error import FormatType, JException

from sources.enums import ExitCode


# Exit codes of run outcomes, refused for error classes defined outside `sources` (plan 19, API-06).
OUTCOME_EXIT_CODES: frozenset[ExitCode] = frozenset({ExitCode.OK, ExitCode.FINDINGS, ExitCode.UPDATE_AVAILABLE, ExitCode.INTERRUPTED})

# Module prefix of the classes allowed to use any exit code.
INTERNAL_MODULE_PREFIX: str = "sources."


class InvalidErrorDefinition(TypeError):
    """
        An error class defined outside JCCS (an addon) uses the exit code of an outcome (plan 18, section 9.1). Raised
        when the class is created, so in the addon's own test suite, never at a user's run.
        (TypeError)
    """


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
        code : str | None
            Code of the error class (`<addon>:<id>`), explained by `jccs explain` (plan 18, section 9.1).
        advice : str | None
            How to solve the error, shown by `jccs explain` with the class docstring.
    """

    exit_code: ExitCode = ExitCode.INTERNAL
    code: str | None = None
    advice: str | None = None

    def __init_subclass__(cls, **kwargs: object) -> None:
        """
            Refuse an outcome exit code (0, 10, 84, 130) on an error class defined outside `sources` (API-06).

            Parameters
            ----------
            **kwargs : object
                Class keywords, passed on.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            InvalidErrorDefinition
                The class is defined outside `sources` and uses an outcome exit code.
        """
        super().__init_subclass__(**kwargs)
        if not cls.__module__.startswith(INTERNAL_MODULE_PREFIX) and cls.exit_code in OUTCOME_EXIT_CODES:
            raise InvalidErrorDefinition(
                f"Error class '{cls.__module__}.{cls.__qualname__}' uses exit code {int(cls.exit_code)} "
                f"({ExitCode(cls.exit_code).name}), which belongs to an outcome; use CONFIG, USAGE, ENVIRONMENT or INTERNAL."
            )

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


def error_message(error: JccsError) -> str:
    """
        Description of an error without its hint (JccsError stores them joined by a newline; some subclasses pass
        other arguments to the exception, so `args[0]` is not always the message).

        Parameters
        ----------
        error : JccsError
            The error.

        Returns
        ----------
        str
            The description.
    """
    message: str = str(getattr(error, "message", "") or (error.args[0] if error.args else ""))
    hint: str | None = error.hint
    if hint and message.endswith("\n" + hint):
        message = message[:-len(hint) - 1]
    return message


def suggestion_hint(suggestions: Sequence[str]) -> str | None:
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
