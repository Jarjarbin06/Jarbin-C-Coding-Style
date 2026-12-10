from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Label, Static, TextArea

from sources.ui.modals.dialogs import JccsModal
from sources.ui.text import home_relative

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


def plain(*cells: str) -> tuple[Text, ...]:
    """
        Table cells as plain text: values such as globs (`[abc]*.c`) or section names are never read as markup.

        Parameters
        ----------
        *cells : str
            The cells.

        Returns
        ----------
        tuple[Text, ...]
            The cells.
    """
    return tuple(Text(cell) for cell in cells)


def shown_path(app: "JccsApp", path: Path | None) -> str:
    """
        A path as the project screens show it: relative to the root inside the project, else `~`-relative.

        Parameters
        ----------
        app : JccsApp
            The app.
        path : Path | None
            The path.

        Returns
        ----------
        str
            The text (`-` for None).
    """
    if path is None:
        return "-"
    root: Path | None = app.session.root
    if root is not None and path.is_relative_to(root) and path != root:
        return str(path.relative_to(root))
    return home_relative(path, app.services.env)


class ListEditModal(JccsModal):
    """
        Edit a list value (glob lists, selector lists, ui/08 section 4.4): one item per line; each line is checked
        with the validator. Result: the items, or None when cancelled.
        (JccsModal -> ListEditModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [Binding("escape", "close", "Cancel", show=False), Binding("ctrl+s", "accept", "Accept", show=False)]

    def __init__(self, title: str, items: list[str], validate: Callable[[str], str] | None = None, hint: str = "") -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            items : list[str]
                Current items.
            validate : Callable[[str], str] | None
                Message of an invalid item ("" when valid).
            hint : str
                Line under the title.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._items: list[str] = items
        self._validate: Callable[[str], str] | None = validate
        self._hint: str = hint

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide"):
            yield Label(self._title, classes="dialog-title")
            yield Static(self._hint or "One item per line. Ctrl+S accepts.", markup=False)
            yield TextArea("\n".join(self._items), id="list-items", soft_wrap=False, show_line_numbers=True)
            yield Static("", markup=False, id="error", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Accept", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the list.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#list-items", TextArea).focus()

    def items(self) -> list[str]:
        """
            Items typed, without blank lines.

            Returns
            ----------
            list[str]
                The items.
        """
        return [line.strip() for line in self.query_one("#list-items", TextArea).text.splitlines() if line.strip()]

    def action_accept(self) -> None:
        """
            Accept when every item is valid.

            Returns
            ----------
            None
                Nothing.
        """
        items: list[str] = self.items()
        for item in items:
            message: str = self._validate(item) if self._validate is not None else ""
            if message:
                self.query_one("#error", Static).update(f"{item}: {message}")
                return
        self.dismiss(items)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Accept or cancel.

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
        if event.button.id == "confirm":
            self.action_accept()
        else:
            self.dismiss(None)


class TextModal(JccsModal):
    """
        A read-only text (files a glob matches, the disk version of a file): close with `Escape`.
        (JccsModal -> TextModal)
    """

    def __init__(self, title: str, text: str) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            text : str
                Text.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._text: str = text

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide"):
            yield Label(self._title, classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static(self._text, markup=False, id="text-body")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Close", id="cancel", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the close button.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#cancel", Button).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Close.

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
        self.dismiss(None)
