from collections.abc import Sequence

from sources.enums import ExitCode
from sources.errors.base import JccsError, error_message, suggestion_hint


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
        key : str | None
            Configuration key the problem is about, when the raiser knows it but not the file: an addon that validates
            its `[addon:<name>]` values names the key, and JCCS fills `path` and `line` (`locate`).
        detail : str
            Description of the problem, without the location.
    """

    exit_code: ExitCode = ExitCode.CONFIG

    def __init__(self, message: str, hint: str | None = None, *, path: str | None = None, line: int | None = None, key: str | None = None) -> None:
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
            key : str | None
                Configuration key the problem is about (located later by `locate`).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(_located(message, path, line), hint)
        self.path: str | None = path
        self.line: int | None = line
        self.key: str | None = key
        self.detail: str = message

    def locate(self, path: str, line: int | None) -> None:
        """
            Give the error the file and line it was found at, when the raiser did not know them (an addon validating
            its settings, plan 18 section 7.3). The message becomes `path:line: <description>`.

            Parameters
            ----------
            path : str
                File the problem was found in.
            line : int | None
                1-based line of the problem in that file, or None.

            Returns
            ----------
            None
                Nothing.
        """
        ConfigError.__init__(self, getattr(self, "detail", error_message(self)), self.hint, path=path, line=line, key=getattr(self, "key", None))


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
        The project configuration (`.JCCS/jccs.ini`) is invalid.
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class PresetError(ConfigError):
    """
        A preset of `jccs init --preset` is invalid: bad `[preset]` section, broken `extends` chain, or content that
        `jccs.ini` does not accept (plan 16, section 2).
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
        super().__init__(f"Unknown rule selector '{selector}'.", suggestion_hint([item for item in suggestions if item != selector]), path=path)
        self.selector: str = selector


class BareRuleIdError(UnknownSelectorError):
    """
        A 2.x rule ID (`<category>/<name>`, a bare category) used where JCCS 3.0.0 needs a qualified ID or a code
        (plan 22, SET-04).
        (JException -> JccsError -> ConfigError -> UnknownSelectorError)

        Attributes
        ----------
        selector : str
            The selector as written by the user.
    """

    def __init__(self, selector: str, suggestion: str | None, guide: str, *, path: str | None = None) -> None:
        """
            Create the error.

            Parameters
            ----------
            selector : str
                The selector as written by the user.
            suggestion : str | None
                The qualified form to use (`jccs:epitech/functions/number_of_lines (C-F4)`), or None.
            guide : str
                Link to the migration guide.
            path : str | None
                File the selector was found in.

            Returns
            ----------
            None
                Nothing.
        """
        message: str = f"'{selector}' is not a rule ID in JCCS 3.0.0" + (f"; did you mean {suggestion}?" if suggestion else ".")
        ConfigError.__init__(self, message, f"Rule IDs are qualified since 3.0.0. See the migration guide: {guide}", path=path)
        self.selector: str = selector
