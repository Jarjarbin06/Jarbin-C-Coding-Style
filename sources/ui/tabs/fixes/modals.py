from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Label, Static

from sources.ui.modals.dialogs import ConfirmModal


# Result of FixAllModal when the user writes the fixes.
ANSWER_WRITE: str = "write"

# Result of FixAllModal when the user opens Fixes > Session instead (ui/04 UIK-18).
ANSWER_REVIEW: str = "review"


class FixAllModal(ConfirmModal):
    """
        Confirmation of Fix all safe (Overview `f`, ui/04 section 4, UIK-18): `Write`, `Review first` and `Cancel`.
        Result: ANSWER_WRITE, ANSWER_REVIEW, or None when cancelled.
        (ConfirmModal -> FixAllModal)
    """

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog", id="fix-all-dialog"):
            yield Label(self._title, classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static(self._body, markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Review first", id="review")
                yield Button(self._confirm, id="confirm", variant="error" if self._destructive else "primary")

    def action_default(self) -> None:
        """
            `Enter`: the focused button, else the default one.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Any = self.focused
        if isinstance(focused, Button):
            self.dismiss(self._answer(focused.id))
        else:
            self.dismiss(None if self._destructive else ANSWER_WRITE)

    @staticmethod
    def _answer(button: str | None) -> str | None:
        """
            Result of a button.

            Parameters
            ----------
            button : str | None
                Button id.

            Returns
            ----------
            str | None
                The result.
        """
        return {"confirm": ANSWER_WRITE, "review": ANSWER_REVIEW}.get(button or "")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Close with the answer of the button.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        event.prevent_default()
        self.dismiss(self._answer(event.button.id))
