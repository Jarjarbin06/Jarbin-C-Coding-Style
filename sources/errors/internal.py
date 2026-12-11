from collections.abc import Sequence

from sources.enums import ExitCode
from sources.errors.base import JccsError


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


class CacheCodecError(InternalError):
    """
        A diagnostic cannot be encoded for the cache (unsupported value in its data), or a cached entry is not a
        valid encoded diagnostic. Never shown to the user: the caller skips caching the file, or treats the entry
        as a miss.
        (JException -> JccsError -> InternalError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.INTERNAL.
    """


class RegistryError(ValueError):
    """
        A name registered twice, registered after the freeze, or looked up but unknown.
        (ValueError)

        Attributes
        ----------
        suggestions : tuple[str, ...]
            Close qualified names, for an unknown name.
    """

    def __init__(self, message: str, suggestions: Sequence[str] = ()) -> None:
        """
            Create the error.

            Parameters
            ----------
            message : str
                What went wrong.
            suggestions : Sequence[str]
                Close qualified names.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message)
        self.suggestions: tuple[str, ...] = tuple(suggestions)


class GenerationError(Exception):
    """
        The code holds something the generator cannot document (an example that does not parse, a sample rule that
        does not exist, a new enum member without text).
        (Exception)
    """
