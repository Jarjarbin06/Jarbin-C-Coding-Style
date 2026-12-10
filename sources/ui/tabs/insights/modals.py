from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from textual import on
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, SelectionList, Static
from textual.widgets.selection_list import Selection

from sources.ui.modals.dialogs import JccsModal


class CompareModal(JccsModal):
    """
        Compare a recorded run with the current report, or two runs (ui/07 section 4.4). Result: `findings` when
        `Show new in Findings` is pressed, else None.
        (JccsModal -> CompareModal)

        Attributes
        ----------
        text : str
            The comparison as text (`Y` copies it).
    """

    BINDINGS: list[BindingType] = [
        Binding("Y", "copy_text", "Copy as text", show=False),
    ]

    def __init__(self, header: tuple[str, str], lines: Sequence[tuple[str, str, str, str]], notes: Sequence[str], *,
                 new_fixed: tuple[int, int] | None = None, on_copy: Callable[[str], Any] | None = None) -> None:
        """
            Create the modal.

            Parameters
            ----------
            header : tuple[str, str]
                Titles of the left and right columns.
            lines : Sequence[tuple[str, str, str, str]]
                Label, left, right, change.
            notes : Sequence[str]
                Lines under the table (selection, partial, findings).
            new_fixed : tuple[int, int] | None
                New and fixed findings against the snapshot run, None when not comparable.
            on_copy : Callable[[str], Any] | None
                Copies a text.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        width: int = max([len(header[0]), *(len(line[1]) for line in lines)]) + 2
        right: int = max([len(header[1]), *(len(line[2]) for line in lines)]) + 2
        rows: list[str] = [f"{'':<10}{header[0]:>{width}}{header[1]:>{right}}{'Change':>10}"]
        rows += [f"{label:<10}{left:>{width}}{current:>{right}}{change:>10}" for label, left, current, change in lines]
        self.text: str = "\n".join(rows + [""] + list(notes)) + "\n"
        self._new_fixed: tuple[int, int] | None = new_fixed
        self._on_copy: Callable[[str], Any] | None = on_copy

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide", id="insights-compare"):
            yield Label("Compare", classes="dialog-title")
            yield Static(self.text.rstrip("\n"), id="compare-text", markup=False)
            if self._new_fixed is not None:
                yield Static(f"New {self._new_fixed[0]}  Fixed {self._new_fixed[1]}", id="compare-findings", markup=False)
            with Horizontal(classes="dialog-buttons"):
                if self._new_fixed is not None:
                    yield Button("Show new in Findings", id="findings")
                yield Button("Copy as text (Y)", id="copy")
                yield Button("Close", id="close", variant="primary")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons.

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
        if event.button.id == "copy":
            self.action_copy_text()
        elif event.button.id == "findings":
            self.dismiss("findings")
        else:
            self.dismiss(None)

    def action_copy_text(self) -> None:
        """
            Copy the comparison as text (`Y`).

            Returns
            ----------
            None
                Nothing.
        """
        if self._on_copy is not None:
            self._on_copy(self.text)


class ChecklistModal(JccsModal):
    """
        A checklist (Stats sections, run table columns): `Space` toggles, `Enter` accepts; at least one entry stays
        checked. Result: the checked values, or None.
        (JccsModal -> ChecklistModal)
    """

    def __init__(self, title: str, entries: Sequence[tuple[str, str, bool]], *, minimum: int = 1) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            entries : Sequence[tuple[str, str, bool]]
                Value, label, checked.
            minimum : int
                Entries that must stay checked.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._entries: list[tuple[str, str, bool]] = list(entries)
        self._minimum: int = minimum

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield SelectionList[str](*(Selection(label, value, checked) for value, label, checked in self._entries), id="checklist")
            yield Static("", id="error", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Apply", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the list.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#checklist", SelectionList).focus()

    def _accept(self) -> None:
        """
            Close with the checked values, unless fewer than the minimum are checked.

            Returns
            ----------
            None
                Nothing.
        """
        selected: list[str] = list(self.query_one("#checklist", SelectionList).selected)
        if len(selected) < self._minimum:
            self.query_one("#error", Static).update("At least one section." if self._minimum == 1 else f"At least {self._minimum}.")
            return
        order: list[str] = [value for value, _, _ in self._entries]
        self.dismiss(sorted(selected, key=order.index))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons.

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
        else:
            self._accept()


class BadgeModal(JccsModal):
    """
        Save the badge (ui/07 section 6.7, UII-14): a text preview, the path field; it stays open after the save so
        that `o` opens the file, and after an error so that another path can be picked. Result: None.
        (JccsModal -> BadgeModal)

        Attributes
        ----------
        saved : Path | None
            The file written, None before a save.
    """

    BINDINGS: list[BindingType] = [Binding("o", "open_badge", "Open the saved badge", show=False)]

    def __init__(self, preview: str, path: Path, save: Callable[[Path, "BadgeModal"], Any], opener: Callable[[Path], Any]) -> None:
        """
            Create the modal.

            Parameters
            ----------
            preview : str
                Text preview of the badge.
            path : Path
                Default path.
            save : Callable[[Path, BadgeModal], Any]
                Called with the chosen path (asks to replace, then runs the export job).
            opener : Callable[[Path], Any]
                Opens a saved file.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._preview: str = preview
        self._path: Path = path
        self._save: Callable[[Path, BadgeModal], Any] = save
        self._opener: Callable[[Path], Any] = opener
        self.saved: Path | None = None

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide", id="insights-badge"):
            yield Label("Save badge", classes="dialog-title")
            yield Static(self._preview, id="badge-preview", markup=False)
            yield Label("File (missing folders are created):")
            yield Input(str(self._path), id="badge-path")
            yield Static("", id="badge-status", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Close", id="cancel")
                yield Button("Save", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the path.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#badge-path", Input).focus()

    def _submit(self) -> None:
        """
            Save to the path of the field.

            Returns
            ----------
            None
                Nothing.
        """
        value: str = self.query_one("#badge-path", Input).value.strip()
        if not value:
            self.query_one("#badge-status", Static).update("Give a path.")
            return
        path: Path = Path(value).expanduser()
        if not path.is_absolute():
            path = self._path.parent / path
        self._save(path, self)

    def saved_to(self, path: Path) -> None:
        """
            Say that the badge was written; `o` opens it.

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        self.saved = path
        self.query_one("#badge-status", Static).update(f"Saved {path}. o opens it.")
        self.query_one("#cancel", Button).focus()

    def failed(self, message: str) -> None:
        """
            Say why the badge was not written (the modal stays open).

            Parameters
            ----------
            message : str
                The message.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#badge-status", Static).update(f"Not saved: {message} Pick another path.")

    @on(Input.Submitted, "#badge-path")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            `Enter` in the field saves.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._submit()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons.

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
        else:
            self._submit()

    def action_open_badge(self) -> None:
        """
            Open the saved badge (`o`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.saved is not None:
            self._opener(self.saved)


class RecordedFindingsModal(JccsModal):
    """
        Read-only table of the snapshot diagnostics (ui/07 section 4.4): code, check, severity, path, line, counted,
        review, fixable; no message (the snapshot has none). `Enter` opens the File screen. Result: (path, line) or
        None.
        (JccsModal -> RecordedFindingsModal)
    """

    def __init__(self, title: str, rows: Sequence[tuple[str, str, str, str, int, bool, bool, bool]]) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            rows : Sequence[tuple[str, str, str, str, int, bool, bool, bool]]
                Code, check, severity, path, line, counted, review, fixable.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._rows: list[tuple[str, str, str, str, int, bool, bool, bool]] = list(rows)

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -full", id="insights-recorded"):
            yield Label(self._title, classes="dialog-title")
            yield DataTable(id="recorded-table", cursor_type="row", zebra_stripes=True)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Close", id="cancel", variant="primary")

    def on_mount(self) -> None:
        """
            Fill and focus the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[str] = self.query_one("#recorded-table", DataTable)
        table.add_columns("Code", "Check", "Severity", "Path", "Line", "Counted", "Review", "Fixable")
        for index, (code, check, severity, path, line, counted, review, fixable) in enumerate(self._rows):
            table.add_row(code, check or "-", severity, path, str(line), "yes" if counted else "no", "yes" if review else "no",
                          "yes" if fixable else "no", key=str(index))
        table.focus()

    @on(DataTable.RowSelected)
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            Open the File screen at the row.

            Parameters
            ----------
            event : DataTable.RowSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        row: tuple[str, str, str, str, int, bool, bool, bool] = self._rows[int(str(event.row_key.value))]
        self.dismiss((row[3], row[4]))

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
