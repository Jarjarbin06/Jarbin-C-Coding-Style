from typing import TYPE_CHECKING, Any

from rich.style import Style
from rich.text import Text
from textual.widget import Widget

from sources.ui.backend.rules import SEVERITIES

if TYPE_CHECKING:
    from sources.ui.tabs.rules.pane import Pane


# Theme variable of each severity (ui/03 section 3.3).
SEVERITY_VARIABLES: dict[str, str] = {"fatal": "jccs-fatal", "major": "jccs-major", "minor": "jccs-minor", "info": "jccs-info"}

# Symbol of each tri-state (ui/06 section 4.1).
STATE_SYMBOLS: dict[str, str] = {"on": "checked", "partly": "mixed", "off": "unchecked"}

# Text of the empty Detail and Editor sub-tabs (ui/06 section 2.1).
NO_SELECTION: str = "Select a rule in the Catalogue."

# Text shown while the first model builds (ui/06 section 3.1).
LOADING: str = "Loading rules..."


def rules_pane(widget: Widget) -> "Pane":
    """
        The Rules pane a widget belongs to.

        Parameters
        ----------
        widget : Widget
            A widget of the tab.

        Returns
        ----------
        Pane
            The pane.
    """
    from sources.ui.tabs.rules.pane import Pane

    for ancestor in widget.ancestors_with_self:
        if isinstance(ancestor, Pane):
            return ancestor
    return widget.app.pane("rules")  # type: ignore[attr-defined, no-any-return]


def severity_rank(severity: str) -> int:
    """
        Rank of a severity, 0 for the highest.

        Parameters
        ----------
        severity : str
            The severity.

        Returns
        ----------
        int
            The rank (len(SEVERITIES) for an unknown one).
    """
    return SEVERITIES.index(severity) if severity in SEVERITIES else len(SEVERITIES)


def monochrome(widget: Widget) -> bool:
    """
        Whether the UI runs without colours (`-mono`, ui/03 section 3.6).

        Parameters
        ----------
        widget : Widget
            Any widget.

        Returns
        ----------
        bool
            True in monochrome.
    """
    try:
        return widget.screen.has_class("-mono") or widget.app.screen_stack[0].has_class("-mono")
    except Exception:
        return False


def severity_style(widget: Widget, severity: str) -> Style:
    """
        Style of a severity from the theme variables (ui/03 section 3.3); bold only in monochrome.

        Parameters
        ----------
        widget : Widget
            Any widget (gives the app).
        severity : str
            The severity.

        Returns
        ----------
        Style
            The style.
    """
    if monochrome(widget):
        return Style(bold=severity in ("fatal", "major"))
    variables: dict[str, str] = getattr(widget.app, "theme_variables", {}) or {}
    colour: str | None = variables.get(SEVERITY_VARIABLES.get(severity, ""))
    try:
        return Style(color=colour) if colour else Style()
    except Exception:
        return Style()


def theme_style(widget: Widget, variable: str, **extra: Any) -> Style:
    """
        Style of a theme variable (`jccs-text-muted`...).

        Parameters
        ----------
        widget : Widget
            Any widget.
        variable : str
            Variable name without `$`.
        **extra : Any
            Other style attributes (bold...).

        Returns
        ----------
        Style
            The style.
    """
    if monochrome(widget):
        return Style(**extra)
    variables: dict[str, str] = getattr(widget.app, "theme_variables", {}) or {}
    colour: str | None = variables.get(variable)
    try:
        return Style(color=colour, **extra) if colour else Style(**extra)
    except Exception:
        return Style(**extra)


def box(widget: Widget, state: str) -> str:
    """
        Tri-state box of a state (`[x]`, `[-]`, `[ ]`).

        Parameters
        ----------
        widget : Widget
            Any widget (symbols).
        state : str
            `on`, `partly`, `off`.

        Returns
        ----------
        str
            The box.
    """
    symbols: Any = widget.app.symbols  # type: ignore[attr-defined]
    return str(symbols[STATE_SYMBOLS.get(state, "unchecked")])


def section_title(text: str) -> Text:
    """
        Bold title of a block.

        Parameters
        ----------
        text : str
            The title.

        Returns
        ----------
        Text
            The text.
    """
    return Text(text, style="bold")


def pad(text: str, width: int, ellipsis: str = "…") -> str:
    """
        Text cut or padded to a width.

        Parameters
        ----------
        text : str
            The text.
        width : int
            The width.
        ellipsis : str
            Mark of a cut text (the symbol set gives `...` in ASCII).

        Returns
        ----------
        str
            Exactly `width` characters.
    """
    if width <= 0:
        return ""
    if len(text) > width:
        return text[:max(width - len(ellipsis), 0)] + ellipsis if width > len(ellipsis) else text[:width]
    return text.ljust(width)
