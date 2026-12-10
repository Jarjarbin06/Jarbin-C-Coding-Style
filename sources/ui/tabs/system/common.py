from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual.containers import Vertical
from textual.widget import Widget

from sources.ui.keymap import KeyBinding
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.system.keys import KEYS

if TYPE_CHECKING:
    from sources.ui.app import JccsApp
    from sources.ui.tabs.system.pane import Pane


def scope_bindings(scope: str) -> list[Any]:
    """
        Textual bindings of one sub-tab scope of KEYS.

        Parameters
        ----------
        scope : str
            `system.<sub-tab>`.

        Returns
        ----------
        list[Any]
            The bindings.
    """
    keys: tuple[KeyBinding, ...] = tuple(binding for binding in KEYS if binding.scope == scope)
    return textual_bindings(keys)


class SystemView(Vertical):
    """
        Base of a sub-tab of System (ui/09 section 2.1): knows the app and the pane, is told when it is shown.
        (Vertical -> SystemView)

        Attributes
        ----------
        SUB_TAB : str
            Sub-tab id.
    """

    SUB_TAB: str = ""

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the view.

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=f"system-{self.SUB_TAB}", classes="system-view", **kwargs)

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

    @property
    def pane(self) -> "Pane":
        """
            The System pane.

            Returns
            ----------
            Pane
                The pane.
        """
        return self.jccs.pane("system")  # type: ignore[return-value]

    def on_shown(self) -> None:
        """
            Called each time the sub-tab becomes visible.

            Returns
            ----------
            None
                Nothing.
        """

    def on_session_event(self, event: str) -> None:
        """
            Called when the session changes.

            Parameters
            ----------
            event : str
                Event name.

            Returns
            ----------
            None
                Nothing.
        """

    def default_focus(self) -> Widget | None:
        """
            Widget focused when the sub-tab is shown.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return None

    def export_directory(self) -> Path:
        """
            Default folder of an export: the project root, else the home directory (ui/09 sections 3.4, 5.5).

            Returns
            ----------
            Path
                The folder.
        """
        if self.jccs.session.root is not None:
            return self.jccs.session.root
        home: str = self.jccs.services.env.get("HOME", "")
        return Path(home) if home else self.jccs.services.cwd

    def set_mark(self, on: bool) -> None:
        """
            Set or clear the attention mark of this sub-tab (UIS-01).

            Parameters
            ----------
            on : bool
                Whether the mark is shown.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.set_mark(self.SUB_TAB, on)
