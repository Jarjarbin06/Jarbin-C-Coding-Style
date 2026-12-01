import os

from sources.enums import SeverityLevel

# jarbin-toolkit-console prints a banner and sleeps one second at import unless this variable is "1".
os.environ.setdefault("JARBIN_CONSOLE_NO_BANNER", "1")

from jarbin_toolkit_console import Text  # noqa: E402


class Style:
    """
        Adapter over jarbin-toolkit-console (plan 01, ARCH-04): the only place where terminal colours and
        text styles are produced. When disabled, every method returns its text unchanged.

        Attributes
        ----------
        enabled : bool
            Whether ANSI sequences are produced.
    """

    def __init__(self, enabled: bool) -> None:
        """
            Create the adapter.

            Parameters
            ----------
            enabled : bool
                Whether ANSI sequences are produced.

            Returns
            ----------
            None
                Nothing.
        """
        self.enabled: bool = enabled

    def bold(self, text: str) -> str:
        """
            Bold text.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_style_bold()) if self.enabled else text

    def dim(self, text: str) -> str:
        """
            Faint text (secondary information).

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_style_faint()) if self.enabled else text

    def success(self, text: str) -> str:
        """
            Text of a successful outcome.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_color_success()) if self.enabled else text

    def failure(self, text: str) -> str:
        """
            Text of a failed outcome.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_color_failure()) if self.enabled else text

    def error(self, text: str) -> str:
        """
            Text of an error message.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_color_error()) if self.enabled else text

    def notice(self, text: str) -> str:
        """
            Text of a hint or review item.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            str
                The styled text.
        """
        return str(Text(text).f_color_notice()) if self.enabled else text

    def severity(self, text: str, level: SeverityLevel) -> str:
        """
            Text coloured by severity (fatal / major: error, minor: warning, info: info).

            Parameters
            ----------
            text : str
                The text.
            level : SeverityLevel
                The severity.

            Returns
            ----------
            str
                The styled text.
        """
        if not self.enabled:
            return text
        styled: Text = Text(text)
        if level is SeverityLevel.FATAL:
            return str(styled.f_color_critical().f_style_bold())
        if level is SeverityLevel.MAJOR:
            return str(styled.f_color_error())
        if level is SeverityLevel.MINOR:
            return str(styled.f_color_warning())
        return str(styled.f_color_info())
