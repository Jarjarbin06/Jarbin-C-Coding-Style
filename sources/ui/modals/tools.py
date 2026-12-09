from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import events, on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DirectoryTree, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from sources.ui.modals.dialogs import JccsModal
from sources.ui.shell.tab import MenuEntry


@dataclass(frozen=True, slots=True)
class Hunk:
    """
        One hunk of a diff preview.
        (dataclass)

        Attributes
        ----------
        title : str
            Header of the hunk (`src/parse.c: C-L3 space after a comma`).
        lines : tuple[str, ...]
            Unified diff lines (`@@`, `+`, `-`, ` `).
    """

    title: str
    lines: tuple[str, ...]


def diff_text(lines: Iterable[str], skipped: bool = False) -> Text:
    """
        Coloured unified diff (ui/03 section 5.21): `+` and `-` prefixes always carry the meaning, colour adds to it.

        Parameters
        ----------
        lines : Iterable[str]
            Diff lines.
        skipped : bool
            Whether the hunk is skipped (dimmed).

        Returns
        ----------
        Text
            The text.
    """
    text: Text = Text()
    for line in lines:
        style: str = ""
        if line.startswith("@@"):
            style = "bold"
        elif line.startswith("+") and not line.startswith("+++"):
            style = "green"
        elif line.startswith("-") and not line.startswith("---"):
            style = "red"
        text.append(line + "\n", style=("dim " + style) if skipped else style)
    return text


class DiffPreviewModal(JccsModal):
    """
        Preview of a file write (ui/01 section 11): one block per hunk, `y` accept, `n` skip, `a` accept all the
        rest, `Apply`, `Cancel`. Result: the indexes of the accepted hunks, or None when cancelled.
        (JccsModal -> DiffPreviewModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [
        Binding("escape", "close", "Cancel"),
        Binding("y", "accept", "Accept"),
        Binding("n", "skip", "Skip"),
        Binding("a", "accept_rest", "Accept all"),
        Binding("j,down", "next", "Next", show=False),
        Binding("k,up", "previous", "Previous", show=False),
    ]

    def __init__(self, title: str, hunks: list[Hunk], *, confirm: str = "Apply", per_hunk: bool = True,
                 accepted: set[int] | None = None) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title (`Preview of .JCCS/.jccs.ini`).
            hunks : list[Hunk]
                The hunks.
            confirm : str
                Label of the apply button.
            per_hunk : bool
                Whether hunks can be skipped one by one.
            accepted : set[int] | None
                Hunks accepted at start (default: all).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self.hunks: list[Hunk] = hunks
        self._confirm: str = confirm
        self._per_hunk: bool = per_hunk
        self.accepted: set[int] = set(range(len(hunks))) if accepted is None else set(accepted)
        self.current: int = 0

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
            with VerticalScroll(id="hunks"):
                for index, hunk in enumerate(self.hunks):
                    yield Static(id=f"hunk-{index}", classes="hunk", markup=False)
            yield Static("", id="hunk-count")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._confirm, id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Draw the hunks.

            Returns
            ----------
            None
                Nothing.
        """
        self._redraw()
        self.query_one("#hunks").focus()

    def _redraw(self) -> None:
        """
            Draw every hunk with its state.

            Returns
            ----------
            None
                Nothing.
        """
        symbols: Any = self.app.symbols  # type: ignore[attr-defined]
        for index, hunk in enumerate(self.hunks):
            widget: Static = self.query_one(f"#hunk-{index}", Static)
            state: str = "accepted" if index in self.accepted else "skipped"
            marker: str = symbols["cursor"] if index == self.current else " "
            header: Text = Text(f"{marker} [{state}] {hunk.title}\n", style="bold" if index == self.current else "")
            widget.update(header + diff_text(hunk.lines, index not in self.accepted))
            widget.set_class(index == self.current, "-current")
        count: Static = self.query_one("#hunk-count", Static)
        count.update(f"{len(self.accepted)} of {len(self.hunks)} accepted" + ("   y accept  n skip  a accept all" if self._per_hunk else ""))
        self.query_one("#confirm", Button).disabled = not self.accepted

    def _move(self, step: int) -> None:
        """
            Move to another hunk.

            Parameters
            ----------
            step : int
                +1 or -1.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.hunks:
            return
        self.current = max(0, min(len(self.hunks) - 1, self.current + step))
        self._redraw()
        self.query_one(f"#hunk-{self.current}").scroll_visible()

    def action_next(self) -> None:
        """
            Next hunk.

            Returns
            ----------
            None
                Nothing.
        """
        self._move(1)

    def action_previous(self) -> None:
        """
            Previous hunk.

            Returns
            ----------
            None
                Nothing.
        """
        self._move(-1)

    def action_accept(self) -> None:
        """
            Accept the current hunk and move on.

            Returns
            ----------
            None
                Nothing.
        """
        if self.hunks and self._per_hunk:
            self.accepted.add(self.current)
            self._move(1) if self.current < len(self.hunks) - 1 else self._redraw()

    def action_skip(self) -> None:
        """
            Skip the current hunk and move on.

            Returns
            ----------
            None
                Nothing.
        """
        if self.hunks and self._per_hunk:
            self.accepted.discard(self.current)
            self._move(1) if self.current < len(self.hunks) - 1 else self._redraw()

    def action_accept_rest(self) -> None:
        """
            Accept the current hunk and every one after it.

            Returns
            ----------
            None
                Nothing.
        """
        self.accepted.update(range(self.current, len(self.hunks)))
        self._redraw()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Apply or cancel.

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
        self.dismiss(sorted(self.accepted) if event.button.id == "confirm" else None)


class ContextMenu(JccsModal):
    """
        Context menu (ui/01 section 7, UIN-09): entries of the target; disabled ones show why. Opens at the pointer
        or under the selection. Result: None (the entry runs itself).
        (JccsModal -> ContextMenu)
    """

    def __init__(self, title: str, entries: list[MenuEntry], at: tuple[int, int] | None = None) -> None:
        """
            Create the menu.

            Parameters
            ----------
            title : str
                Target (`C-F4 at src/parse.c:12`).
            entries : list[MenuEntry]
                Entries.
            at : tuple[int, int] | None
                Screen offset (x, y) of the menu, None for the centre.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="context-menu-screen")
        self._title: str = title
        self.entries: list[MenuEntry] = entries
        self._at: tuple[int, int] | None = at

    def compose(self) -> Any:
        """
            Build the menu.

            Returns
            ----------
            Any
                The widgets.
        """
        options: list[Option] = []
        for index, entry in enumerate(self.entries):
            label: str = entry.label + (f"  ({entry.disabled_reason})" if entry.run is None and entry.disabled_reason else "")
            if entry.key:
                label += f"  {entry.key}"
            options.append(Option(label, id=str(index), disabled=entry.run is None))
        with Vertical(classes="context-menu"):
            yield Label(self._title, classes="dialog-title")
            yield OptionList(*options, id="menu")

    def on_mount(self) -> None:
        """
            Place the menu and focus it.

            Returns
            ----------
            None
                Nothing.
        """
        menu: Vertical = self.query_one(".context-menu", Vertical)
        if self._at is not None:
            width: int = min(60, max(24, max((len(entry.label) for entry in self.entries), default=10) + 20))
            x: int = max(0, min(self._at[0], self.app.size.width - width - 2))
            y: int = max(0, min(self._at[1], self.app.size.height - len(self.entries) - 5))
            menu.styles.offset = (x, y)
            menu.styles.width = width
        self.query_one("#menu", OptionList).focus()

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        """
            Run the chosen entry.

            Parameters
            ----------
            event : OptionList.OptionSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        entry: MenuEntry = self.entries[int(event.option.id or 0)]
        self.dismiss(None)
        if entry.run is not None:
            self.app.call_later(entry.run)


class FilePickerModal(JccsModal):
    """
        Choose a file or a directory (ui/01 section 11): a tree rooted at the project or `~`, a path field, `Enter`
        accepts the field. Result: the path, or None.
        (JccsModal -> FilePickerModal)
    """

    def __init__(self, title: str, root: Path, *, directory: bool = False, value: str = "", must_exist: bool = False,
                 confirm: str = "Choose") -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            root : Path
                Root of the tree.
            directory : bool
                Whether a directory is chosen.
            value : str
                Initial path in the field.
            must_exist : bool
                Whether the path must exist.
            confirm : str
                Label of the accept button.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._root: Path = root
        self._directory: bool = directory
        self._value: str = value
        self._must_exist: bool = must_exist
        self._confirm: str = confirm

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
            yield DirectoryTree(self._root, id="tree")
            yield Input(self._value, placeholder=str(self._root), id="path")
            yield Static("", id="error", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._confirm, id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the path field.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#path", Input).focus()

    def _resolve(self, value: str) -> Path | None:
        """
            Path of the field, checked.

            Parameters
            ----------
            value : str
                Text of the field.

            Returns
            ----------
            Path | None
                The path, None when invalid (the error is shown).
        """
        error: Static = self.query_one("#error", Static)
        if not value.strip():
            error.update("Give a path.")
            return None
        path: Path = Path(value.strip()).expanduser()
        if not path.is_absolute():
            path = self._root / path
        if self._must_exist and not path.exists():
            error.update(f"{path} does not exist.")
            return None
        if self._directory and path.exists() and not path.is_dir():
            error.update(f"{path} is not a directory.")
            return None
        error.update("")
        return path

    @on(DirectoryTree.FileSelected)
    def _file(self, event: DirectoryTree.FileSelected) -> None:
        """
            Put the selected file in the field.

            Parameters
            ----------
            event : DirectoryTree.FileSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.query_one("#path", Input).value = str(event.path)

    @on(DirectoryTree.DirectorySelected)
    def _directory_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        """
            Put the selected directory in the field.

            Parameters
            ----------
            event : DirectoryTree.DirectorySelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self._directory:
            self.query_one("#path", Input).value = str(event.path)

    @on(Input.Submitted, "#path")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Accept the field.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        path: Path | None = self._resolve(event.value)
        if path is not None:
            self.dismiss(path)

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
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        path: Path | None = self._resolve(self.query_one("#path", Input).value)
        if path is not None:
            self.dismiss(path)


class TooSmallScreen(JccsModal):
    """
        Full-screen replacement below 80x24 (ui/10 E6): jobs keep running; `Ctrl+Q` and `Ctrl+C` still quit.
        (JccsModal -> TooSmallScreen)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [Binding("ctrl+q,ctrl+c", "app.quit", "Quit", priority=True)]

    def compose(self) -> Any:
        """
            Build the message.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static("", id="too-small")

    def on_mount(self) -> None:
        """
            Show the size.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_size()

    def refresh_size(self) -> None:
        """
            Update the message with the current size.

            Returns
            ----------
            None
                Nothing.
        """
        width, height = self.app.size
        self.query_one("#too-small", Static).update(f"Terminal too small: {width}x{height}, need 80x24. Resize the terminal; nothing is lost.")

    def on_resize(self, event: events.Resize) -> None:
        """
            Follow the size.

            Parameters
            ----------
            event : events.Resize
                The resize.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_size()

    def action_close(self) -> None:
        """
            Escape does not close this screen.

            Returns
            ----------
            None
                Nothing.
        """
