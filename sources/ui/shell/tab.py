from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.dom import NoActiveAppError
from textual.widget import Widget
from textual.widgets import Static

from sources.ui.keymap import KeyBinding

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


@dataclass(frozen=True, slots=True)
class PaletteEntry:
    """
        One entry a tab adds to the command palette (ui/01 section 10).
        (dataclass)

        Attributes
        ----------
        text : str
            Text searched and shown (`Open file: src/main.c`).
        run : Callable[[], Any]
            Called when the entry is chosen (UI thread).
        help : str
            Second line of the entry.
    """

    text: str
    run: Callable[[], Any]
    help: str = ""


@dataclass(frozen=True, slots=True)
class MenuEntry:
    """
        One entry of a context menu (ui/01 section 7).
        (dataclass)

        Attributes
        ----------
        label : str
            Text of the entry.
        run : Callable[[], Any] | None
            Called when chosen; None for a disabled entry.
        disabled_reason : str
            Why the entry is disabled (shown next to it).
        key : str
            Key of the same action, shown on the right.
    """

    label: str
    run: Callable[[], Any] | None
    disabled_reason: str = ""
    key: str = ""


def textual_bindings(keys: tuple[KeyBinding, ...], *, priority: bool = False) -> list[BindingType]:
    """
        Textual bindings of keymap entries; the action of `tab_<n>` becomes `goto_tab(<n>)`.

        Parameters
        ----------
        keys : tuple[KeyBinding, ...]
            Keymap entries.
        priority : bool
            Whether the bindings run before the focused widget.

        Returns
        ----------
        list[BindingType]
            The bindings.
    """
    result: list[BindingType] = []
    for binding in keys:
        action: str = binding.action.rsplit(".", 1)[-1]
        if action.startswith("tab_") and action[4:].isdigit():
            action = f"goto_tab({action[4:]})"
        result.append(Binding(",".join(binding.keys), action, binding.description, show=binding.show, priority=priority,
                              key_display=binding.display))
    return result


class TabPane(Vertical):
    """
        Base of the content of a tab (ui/00 section 3): the app shows one at a time and tells every one when the
        session changes. Subclasses set the class attributes and override the hooks.
        (Vertical -> TabPane)

        Attributes
        ----------
        TAB_ID : str
            Tab id (`findings`), also the keymap scope.
        TITLE : str
            Full name in the tab bar.
        SHORT : str
            Four-letter name below 120 columns (UIN-11).
        REQUIRES_PROJECT : bool
            Disabled without a project (ui/01 section 2).
        NEEDS_VALID_CONFIG : bool
            Disabled while the configuration is invalid (ui/10 E19).
        SUB_TABS : tuple[tuple[str, str], ...]
            (id, title) of each sub-tab, empty without sub-tabs.
        LAZY : bool
            Mounted the first time it is needed, not at start (`JccsApp.mount_pane`): its `on_session_event` and
            the methods other tabs call run before it is mounted too, so they touch widgets only when
            `is_mounted`, and its `on_mount` draws the current session.
    """

    TAB_ID: ClassVar[str] = ""
    TITLE: ClassVar[str] = ""
    SHORT: ClassVar[str] = ""
    REQUIRES_PROJECT: ClassVar[bool] = True
    NEEDS_VALID_CONFIG: ClassVar[bool] = False
    SUB_TABS: ClassVar[tuple[tuple[str, str], ...]] = ()
    LAZY: ClassVar[bool] = False

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the pane.

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=f"tab-{self.TAB_ID}", classes="tab-pane", **kwargs)
        self.sub_tab: str | None = self.SUB_TABS[0][0] if self.SUB_TABS else None
        self.badge: bool = False
        self.last_focus: Widget | None = None
        self._bound_app: Any = None

    def bind_app(self, app: Any) -> None:
        """
            Remember the app, for a lazy pane that is called before it is mounted (outside the app context, such as
            from a job thread callback).

            Parameters
            ----------
            app : Any
                The JccsApp.

            Returns
            ----------
            None
                Nothing.
        """
        self._bound_app = app

    @property
    def app(self) -> Any:
        """
            The app: Textual's lookup, else the app given to `bind_app` (a pane not mounted has no parent).

            Returns
            ----------
            Any
                The app.
        """
        try:
            return super().app
        except NoActiveAppError:
            if self._bound_app is None:
                raise
            return self._bound_app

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

    def on_session_event(self, event: str) -> None:
        """
            Called (UI thread) when the session changes: `project`, `report`, `config`, `history`, `install`,
            `live`, `run-settings`, `check-started`, `check-failed` (sources/ui/session.py).

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """

    def on_app_start(self) -> None:
        """
            Called once when the app starts, before the project opens, mounted or not (`LAZY`): session-wide
            set-up that must not wait for the first show.

            Returns
            ----------
            None
                Nothing.
        """

    def on_tab_shown(self) -> None:
        """
            Called each time the tab becomes the visible one.

            Returns
            ----------
            None
                Nothing.
        """

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show a sub-tab (keys `[` and `]`, clicks on the sub-tab bar). Subclasses with sub-tabs override it and
            call this base method.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        self.sub_tab = sub_tab
        self.jccs.refresh_sub_tabs()

    def unsaved_changes(self) -> int:
        """
            Number of unsaved changes (quit and leave guards, ui/01 section 13).

            Returns
            ----------
            int
                0 when nothing is pending.
        """
        return 0

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Entries of this tab in the command palette.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        return []

    def default_focus(self) -> Widget | None:
        """
            Widget focused when the tab is shown the first time.

            Returns
            ----------
            Widget | None
                The widget, or None for the first focusable one.
        """
        return None


class PlaceholderPane(TabPane):
    """
        Content of a tab whose screens are not built: an empty state that names the tab.
        (TabPane -> PlaceholderPane)
    """

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static(f"{self.TITLE}: nothing here yet.", classes="empty-state")
