from collections.abc import Callable
from typing import Any

from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.widgets import Static


class CheckTile(Static):
    """
        A focusable, clickable block of the Overview (ui/04 section 4, ui/03 tiles): `Enter` or a click runs its
        action; a tile without an action is plain text. Used for the verdict, the score, the limits, the severity
        tiles and the panels.
        (Static -> CheckTile)

        Attributes
        ----------
        action : Callable[[], Any] | None
            What `Enter` and a click do.
    """

    BINDINGS = [Binding("enter", "activate", "Open", show=False)]

    def __init__(self, text: str | Text = "", *, action: Callable[[], Any] | None = None, **kwargs: Any) -> None:
        """
            Create the tile.

            Parameters
            ----------
            text : str | Text
                Content.
            action : Callable[[], Any] | None
                What `Enter` and a click do.
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(text, markup=False, **kwargs)
        self.action: Callable[[], Any] | None = action
        self.can_focus = action is not None
        self.add_class("check-tile")

    def set_action(self, action: Callable[[], Any] | None) -> None:
        """
            Change the action (None makes the tile plain text, not focusable).

            Parameters
            ----------
            action : Callable[[], Any] | None
                The action.

            Returns
            ----------
            None
                Nothing.
        """
        self.action = action
        self.can_focus = action is not None
        self.set_class(action is not None, "-clickable")

    def action_activate(self) -> None:
        """
            `Enter`: run the action.

            Returns
            ----------
            None
                Nothing.
        """
        if self.action is not None:
            self.action()

    def on_click(self, event: events.Click) -> None:
        """
            A click runs the action.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if self.action is not None:
            event.stop()
            self.action()


class PlainText(Static):
    """
        A Static without markup: texts with brackets (`[jccs] include`, `[ ]`, rule ids) are shown as written.
        (Static -> PlainText)
    """

    def __init__(self, text: str | Text = "", **kwargs: Any) -> None:
        """
            Create the text.

            Parameters
            ----------
            text : str | Text
                Content.
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(text, markup=False, **kwargs)
