from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import DataTable, Input, Label, OptionList
from textual.widgets.option_list import Option

from sources.ui.keymap import SCOPE_GLOBAL, SCOPE_LIST, KeyBinding
from sources.ui.modals.dialogs import JccsModal
from sources.ui.notices import Notice
from sources.ui.text import clock_time

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


class NotificationsDrawer(JccsModal):
    """
        Every toast of the session, newest first, with its action (ui/01 section 9). Right drawer; opening it marks
        the toasts read.
        (JccsModal -> NotificationsDrawer)
    """

    BINDINGS = [Binding("escape,N", "close", "Close")]

    @property
    def jccs(self) -> "JccsApp":
        """
            The JCCS application.

            Returns
            ----------
            JccsApp
                The app.
        """
        return self.app  # type: ignore[return-value]

    def compose(self) -> Any:
        """
            Build the drawer.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="drawer -right", id="notifications-drawer"):
            yield Label("Notifications", classes="drawer-title")
            notices: list[Notice] = list(reversed(self.jccs.notifications.notices))
            if not notices:
                yield Label("No notification yet. Background jobs and live runs report here.", classes="empty-state")
            options: list[Option] = []
            for index, notice in enumerate(notices):
                marker: str = self.jccs.symbols["badge"] if not notice.read else " "
                text: Text = Text(f"{marker} {clock_time(notice.time)} {notice.severity:<11} {notice.text}")
                options.append(Option(text, id=str(index)))
            yield OptionList(*options, id="notifications-list")
        self._notices: list[Notice] = notices

    def on_mount(self) -> None:
        """
            Focus the list and mark every toast read.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#notifications-list", OptionList).focus()
        self.jccs.notifications.mark_all_read()
        self.jccs.refresh_shell()

    @on(OptionList.OptionSelected, "#notifications-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        """
            Run the action of the chosen toast.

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
        notice: Notice = self._notices[int(event.option.id or 0)]
        self.dismiss(None)
        if notice.action is not None:
            self.app.call_later(notice.action)


class HelpScreen(JccsModal):
    """
        Help of the current screen (ui/01 section 6): its bindings, then the list keys and the global ones;
        searchable. Generated from the keymap, so it never drifts (UIN-02).
        (JccsModal -> HelpScreen)
    """

    BINDINGS = [Binding("escape,question_mark,f1", "close", "Close")]

    def __init__(self, scopes: list[tuple[str, str]], keymap: tuple[KeyBinding, ...]) -> None:
        """
            Create the screen.

            Parameters
            ----------
            scopes : list[tuple[str, str]]
                (scope, title) pairs shown first, before the list and global keys.
            keymap : tuple[KeyBinding, ...]
                The keymap of the session (custom keys applied).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._scopes: list[tuple[str, str]] = [*scopes, (SCOPE_LIST, "Lists and tables"), (SCOPE_GLOBAL, "Everywhere")]
        self._keymap: tuple[KeyBinding, ...] = keymap

    def compose(self) -> Any:
        """
            Build the screen.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -full", id="help"):
            yield Label("Help", classes="dialog-title")
            yield Input(placeholder="Search a key or an action", id="help-search")
            table: DataTable[Any] = DataTable(id="help-table", cursor_type="row")
            table.add_columns("Where", "Key", "Action")
            yield table

    def on_mount(self) -> None:
        """
            Fill the table.

            Returns
            ----------
            None
                Nothing.
        """
        self._fill("")
        self.query_one("#help-table", DataTable).focus()

    def _fill(self, search: str) -> None:
        """
            Show the bindings that match a search.

            Parameters
            ----------
            search : str
                Text searched in keys and descriptions.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#help-table", DataTable)
        table.clear()
        needle: str = search.lower().strip()
        for scope, title in self._scopes:
            for binding in self._keymap:
                if binding.scope != scope:
                    continue
                keys: str = ", ".join(KeyBinding(binding.action, (key,), scope, "").display for key in binding.keys)
                if needle and needle not in keys.lower() and needle not in binding.description.lower():
                    continue
                table.add_row(title, keys, binding.description)

    @on(Input.Changed, "#help-search")
    def _search(self, event: Input.Changed) -> None:
        """
            Filter the table.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._fill(event.value)
