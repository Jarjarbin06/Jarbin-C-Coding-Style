from collections.abc import Sequence

from jarbin_toolkit_error import FormatType, JException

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
