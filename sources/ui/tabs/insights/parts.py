from collections.abc import Callable
from typing import Any

from textual import events
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Static


class ClickText(Static):
    """
        A line of text that runs an action when clicked (toolbar controls, equivalent commands, left-out lines).
        (Static -> ClickText)

        Attributes
        ----------
        action : Callable[[], Any] | None
            Run on a click.
    """

    def __init__(self, text: str = "", *, action: Callable[[], Any] | None = None, id: str | None = None, classes: str | None = None) -> None:
        """
            Create the text.

            Parameters
            ----------
            text : str
                Text.
            action : Callable[[], Any] | None
                Run on a click.
            id : str | None
                Widget id.
            classes : str | None
                CSS classes.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(text, id=id, classes=f"click-text {classes or ''}".strip(), markup=False)
        self.action: Callable[[], Any] | None = action

    def on_click(self, event: events.Click) -> None:
        """
            Run the action.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if self.action is not None and event.button == 1:
            event.stop()
            self.action()


class EmptyBlock(Vertical):
    """
        Empty or error state of a sub-tab (ui/03 sections 5.26 and 5.27): a first line, a second line with the next
        action, and buttons; the buttons shown are chosen by `show`.
        (Vertical -> EmptyBlock)

        Attributes
        ----------
        message : str
            Both lines as shown (tests, copies).
    """

    def __init__(self, buttons: list[tuple[str, str]], *, id: str | None = None) -> None:
        """
            Create the block.

            Parameters
            ----------
            buttons : list[tuple[str, str]]
                (id suffix, label) of every button it can show.
            id : str | None
                Widget id (button ids are `<id>-<suffix>`).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=id, classes="insights-empty")
        self._buttons: list[tuple[str, str]] = buttons
        self.message: str = ""

    def compose(self) -> Any:
        """
            Build the block.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static("", classes="insights-empty-title", markup=False)
        yield Static("", classes="insights-empty-text", markup=False)
        with Horizontal(classes="insights-empty-buttons"):
            for suffix, label in self._buttons:
                yield Button(label, id=f"{self.id}-{suffix}")

    def show(self, title: str, text: str, buttons: tuple[str, ...], disabled: dict[str, str] | None = None) -> None:
        """
            Show the block with some buttons.

            Parameters
            ----------
            title : str
                First line.
            text : str
                Second line.
            buttons : tuple[str, ...]
                Suffixes of the buttons shown.
            disabled : dict[str, str] | None
                Disabled buttons and why (tooltip).

            Returns
            ----------
            None
                Nothing.
        """
        self.display = True
        self.message = f"{title}\n{text}"
        self.query_one(".insights-empty-title", Static).update(title)
        self.query_one(".insights-empty-text", Static).update(text)
        for suffix, _ in self._buttons:
            button: Button = self.query_one(f"#{self.id}-{suffix}", Button)
            button.display = suffix in buttons
            reason: str | None = (disabled or {}).get(suffix)
            button.disabled = reason is not None
            button.tooltip = reason
