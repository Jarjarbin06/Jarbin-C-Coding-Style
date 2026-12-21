from typing import Any, ClassVar

from textual.widget import Widget
from textual.widgets import ContentSwitcher

from sources.constants import AFTER_CHECK, EVENT_CHECK_FAILED, EVENT_CONFIG, EVENT_PROJECT, EVENT_REPORT
from sources.ui.jobs import Job
from sources.ui.shell.tab import PaletteEntry, TabPane
from sources.ui.tabs.fixes import actions
from sources.ui.tabs.fixes.diff_view import DiffScreen
from sources.ui.tabs.fixes.journals_view import JournalsView
from sources.ui.tabs.fixes.session_view import SessionView


# Sub-tab of the fix session.
SUB_SESSION: str = "session"

# Sub-tab of the fix journals.
SUB_JOURNALS: str = "journals"


class Pane(TabPane):
    """
        The Fixes tab (`5`, ui/04 section 7): sub-tabs Session (accept or skip each safe fix, apply) and Journals
        (rollback). Also the state the other tabs' fix actions share: `Keep a journal` and the running write.
        (TabPane -> Pane)

        Attributes
        ----------
        keep_journal : bool
            `Keep a journal` (on at each start, never persisted, ui/04 UIK-22).
        include_unsafe : bool
            `Include unsafe fixes` (off at each start and project change, never persisted; plan 31, FIXQ-03).
        writes : int
            Write jobs started from any tab that have not ended.
    """

    LAZY: ClassVar[bool] = True

    SUB_TABS: ClassVar[tuple[tuple[str, str], ...]] = ((SUB_SESSION, "Session"), (SUB_JOURNALS, "Journals"))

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
        super().__init__(**kwargs)
        self.keep_journal: bool = True
        self.include_unsafe: bool = False
        self.writes: int = 0

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        with ContentSwitcher(id="fixes-switcher", initial="fixes-session"):
            yield SessionView(id="fixes-session")
            yield JournalsView(id="fixes-journals")

    @property
    def session_view(self) -> SessionView:
        """
            The Session sub-tab.

            Returns
            ----------
            SessionView
                The view.
        """
        return self.query_one("#fixes-session", SessionView)

    @property
    def journals(self) -> JournalsView:
        """
            The Journals sub-tab.

            Returns
            ----------
            JournalsView
                The view.
        """
        return self.query_one("#fixes-journals", JournalsView)

    def _visible(self) -> bool:
        """
            Whether this tab is the one shown.

            Returns
            ----------
            bool
                True when shown.
        """
        return self.jccs.active_tab == self.TAB_ID

    # ------------------------------------------------------------------ hooks

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show Session or Journals.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        super().select_sub_tab(sub_tab)
        if not self.is_mounted:
            return
        self.query_one("#fixes-switcher", ContentSwitcher).current = f"fixes-{sub_tab}"
        self._show_current()

    def on_tab_shown(self) -> None:
        """
            Build the session, or read the journals, when the tab is shown.

            Returns
            ----------
            None
                Nothing.
        """
        self._show_current()

    def _show_current(self) -> None:
        """
            Bring the visible sub-tab up to date.

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.session.root is None:
            return
        if self.sub_tab == SUB_JOURNALS:
            if self.journals.dirty:
                self.journals.load()
        else:
            self.session_view.ensure()

    def on_session_event(self, event: str) -> None:
        """
            Follow the session: a new project resets, a new report rebuilds or marks the session stale and reloads
            the journals, a failed check disables Apply (ui/04 sections 7.5 and 8).

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """
        then: Any = None
        if event in (EVENT_PROJECT, EVENT_REPORT, EVENT_CHECK_FAILED):
            then = self.jccs.session.extra.pop(AFTER_CHECK, None)
        if event == EVENT_REPORT and callable(then):
            self.jccs.call_later(then)
        if not self.is_mounted:
            return
        if event == EVENT_PROJECT:
            self.keep_journal = True
            self.include_unsafe = False
            self.session_view.set_journal(True)
            self.session_view.set_unsafe(False)
            self.session_view.reset()
            self.journals.reset()
            return
        if event == EVENT_REPORT:
            self.session_view.report_changed(self._visible() and self.sub_tab == SUB_SESSION)
            self.journals.dirty = True
            if self._visible() and self.sub_tab == SUB_JOURNALS:
                self.journals.load()
            return
        if event == EVENT_CHECK_FAILED:
            self.session_view.refresh_view()
            return
        if event == EVENT_CONFIG:
            self.session_view.refresh_view()

    def unsaved_changes(self) -> int:
        """
            Accepted fixes not written (quit guard, ui/10 E67).

            Returns
            ----------
            int
                The count.
        """
        return self.session_view.unsaved() if self.is_mounted else 0

    def go_back(self) -> bool:
        """
            `q`: close a diff view of this tab.

            Returns
            ----------
            bool
                True when a diff view was closed.
        """
        if isinstance(self.app.screen, DiffScreen):
            self.app.screen.dismiss(None)
            return True
        return False

    def selected_code(self) -> str | None:
        """
            Code of the selected fix (global `E`).

            Returns
            ----------
            str | None
                The code.
        """
        return self.session_view.selected_code() if self.sub_tab == SUB_SESSION else None

    def default_focus(self) -> Widget | None:
        """
            The tree of the session, or the journals table.

            Returns
            ----------
            Widget | None
                The widget.
        """
        if self.sub_tab == SUB_JOURNALS:
            return self.query_one("#journals-table")
        return self.query_one("#fixes-list")

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette entries of the tab.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        app: Any = self.jccs
        if app.session.root is None:
            return []
        return [
            PaletteEntry("Fixes: fix all safe", lambda: actions.fix_all(app), "check --fix after a confirmation"),
            PaletteEntry("Fixes: open the session", lambda: app.show_tab("fixes", SUB_SESSION), "accept or skip each safe fix"),
            PaletteEntry("Fixes: diff of every safe fix", lambda: app.show_tab("fixes", SUB_SESSION, then=lambda: self.session_view.action_diff_all()), "check --fix --diff"),
            PaletteEntry("Fixes: journals", lambda: app.show_tab("fixes", SUB_JOURNALS), "roll back a fix (check --rollback)"),
        ]

    # ------------------------------------------------------------------ writes

    def write_started(self, job: Job) -> None:
        """
            A fix write started (any tab): the session toolbar is disabled.

            Parameters
            ----------
            job : Job
                The write.

            Returns
            ----------
            None
                Nothing.
        """
        self.writes += 1
        if self.is_mounted:
            self.session_view.write_started()

    def write_ended(self, job: Job, from_session: bool) -> None:
        """
            A fix write ended: the journals are read again.

            Parameters
            ----------
            job : Job
                The write.
            from_session : bool
                Whether it applied the session.

            Returns
            ----------
            None
                Nothing.
        """
        self.writes = max(0, self.writes - 1)
        if not self.is_mounted:
            return
        self.session_view.write_ended(job, from_session)
        self.session_view.writing = self.writes > 0
        self.journals.dirty = True
        if self._visible() and self.sub_tab == SUB_JOURNALS:
            self.journals.load()
