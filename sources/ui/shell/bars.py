import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import events
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Footer, Static
from textual.widgets._footer import FooterKey

from sources.addons.discovery import addons_disabled
from sources.constants import PROGRAM_NAME, PROGRAM_VERSION
from sources.engine.progress import CheckProgress
from sources.ui.jobs import Job, JobKind, JobProgress
from sources.ui.text import home_relative, seconds

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Width under which the tab bar uses the short labels (ui/01 UIN-11).
SHORT_TABS_BELOW: int = 120

# Order in which header parts are dropped on narrow terminals, first dropped first (ui/01 UIN-01).
HEADER_DROP_ORDER: tuple[str, ...] = ("jobs", "live", "duration", "time", "run", "addons", "progress")

# Header tag shown while addons are disabled for the session (`--no-addons`, JCCS_DISABLE_ADDONS; ui/10 E138).
ADDONS_OFF_TAG: str = "addons off"



def check_progress_text(jobs: Iterable[Job]) -> str | None:
    """
        Progress of the first running check job that reports files (`Checking 80/150 files (53%)`), None when none
        does.

        Parameters
        ----------
        jobs : Iterable[Job]
            Running jobs.

        Returns
        ----------
        str | None
            The text.
    """
    for job in jobs:
        progress: JobProgress | None = job.progress
        if job.kind is JobKind.CHECK and progress is not None and progress.done is not None and progress.total:
            return CheckProgress(progress.phase, progress.done, progress.total).text()
    return None

class HeaderBar(Static):
    """
        One-line header (ui/01 section 2): product and version, project, run number, time, duration, verdict,
        limits, live mark, `addons off` (ui/10 E138), progress of a running check, running jobs, help button. Parts drop from the right on
        narrow terminals (UIN-01).
        (Static -> HeaderBar)
    """

    def __init__(self) -> None:
        """
            Create the header.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id="header")
        self._spans: list[tuple[int, int, str]] = []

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

    def parts(self) -> list[tuple[str, str, str]]:
        """
            Header parts in display order.

            Returns
            ----------
            list[tuple[str, str, str]]
                (name, text, style) triples; the name is also the click action.
        """
        app: JccsApp = self.jccs
        session = app.session
        symbols = app.symbols
        mark: str = f" {symbols['update']}" if getattr(app, "update_notice", None) else ""
        parts: list[tuple[str, str, str]] = [("product", f"{PROGRAM_NAME} {PROGRAM_VERSION}{mark}", "bold")]
        if session.root is None:
            parts.append(("project", "no project", ""))
        else:
            parts.append(("project", home_relative(session.root, app.services.env), ""))
            if session.run_number:
                parts.append(("run", f"run #{session.run_number}", ""))
            if session.last_run_time is not None:
                parts.append(("time", time.strftime("%H:%M:%S", time.localtime(session.last_run_time)), ""))
            if session.last_run_duration is not None:
                parts.append(("duration", seconds(session.last_run_duration), ""))
            parts.append(("verdict", app.verdict_text(), "bold"))
            limits: str | None = app.limits_text()
            if limits:
                parts.append(("limits", limits, "bold"))
        if session.live:
            parts.append(("live", f"{symbols['live']} {session.extra.get('live.label') or 'live'}" + ("" if session.root else " (waiting for a project)"), "bold"))
        if addons_disabled(app.services.env):
            parts.append(("addons", ADDONS_OFF_TAG, "bold"))
        if getattr(app, "restart_pending", False):
            parts.append(("restart", "restart needed", "bold"))
        progress: str | None = check_progress_text(app.jobs.running())
        if progress is not None:
            parts.append(("progress", progress, "bold"))
        running: int = len(app.jobs.running())
        if running:
            parts.append(("jobs", f"{running} job{'s' if running > 1 else ''}", ""))
        unread: int = app.notifications.unread
        if unread:
            parts.append(("notifications", f"{unread} unread", ""))
        return parts

    def render(self) -> Text:
        """
            Draw the header, dropping parts that do not fit.

            Returns
            ----------
            Text
                The line.
        """
        parts: list[tuple[str, str, str]] = self.parts()
        separator: str = f" {self.jccs.symbols['separator']} "
        width: int = max(self.size.width, 20) - 4
        drop: list[str] = list(HEADER_DROP_ORDER)

        def length(items: list[tuple[str, str, str]]) -> int:
            return sum(len(text) for _, text, _ in items) + len(separator) * (len(items) - 1)

        while length(parts) > width and drop:
            name: str = drop.pop(0)
            parts = [part for part in parts if part[0] != name]
        text: Text = Text()
        self._spans = []
        for index, (name, value, style) in enumerate(parts):
            if index:
                text.append(separator, style="dim")
            start: int = len(text.plain)
            text.append(value, style=style)
            self._spans.append((start, len(text.plain), name))
        padding: int = max(1, self.size.width - len(text.plain) - 3)
        text.append(" " * padding)
        start = len(text.plain)
        text.append("[?]", style="bold")
        self._spans.append((start, len(text.plain), "help"))
        return text

    def on_click(self, event: events.Click) -> None:
        """
            Run the action of the clicked part (ui/01 section 4).

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        for start, end, name in self._spans:
            if start <= event.x < end:
                self.jccs.header_clicked(name)
                return


class TabButton(Static):
    """
        One tab of the tab bar, clickable.
        (Static -> TabButton)
    """

    def __init__(self, index: int, tab_id: str, on_press: Callable[[int], Any]) -> None:
        """
            Create the button.

            Parameters
            ----------
            index : int
                Tab number.
            tab_id : str
                Tab id.
            on_press : Callable[[int], Any]
                Called with the tab number on click.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=f"tabbtn-{tab_id}", classes="tab-button")
        self.index: int = index
        self._on_press: Callable[[int], Any] = on_press

    def on_click(self, event: events.Click) -> None:
        """
            Switch to the tab.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._on_press(self.index)


class TabBar(Horizontal):
    """
        Nine tabs `0` to `8` (ui/00 UIC-04): active one bold and underlined, disabled ones dimmed with the reason as
        tooltip, attention badge `•`, short labels below 120 columns (UIN-11).
        (Horizontal -> TabBar)
    """

    def __init__(self, tabs: list[tuple[str, str, str]], on_press: Callable[[int], Any]) -> None:
        """
            Create the bar.

            Parameters
            ----------
            tabs : list[tuple[str, str, str]]
                (id, title, short title) of each tab, in order.
            on_press : Callable[[int], Any]
                Called with the tab number on click.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id="tabbar")
        self._tabs: list[tuple[str, str, str]] = tabs
        self._on_press: Callable[[int], Any] = on_press

    def compose(self) -> Any:
        """
            Build the buttons.

            Returns
            ----------
            Any
                The widgets.
        """
        for index, (tab_id, _, _) in enumerate(self._tabs):
            yield TabButton(index, tab_id, self._on_press)

    def update_tabs(self, active: str, disabled: dict[str, str], badges: set[str]) -> None:
        """
            Redraw the labels.

            Parameters
            ----------
            active : str
                Id of the visible tab.
            disabled : dict[str, str]
                Reason of each disabled tab.
            badges : set[str]
                Tabs with an attention badge.

            Returns
            ----------
            None
                Nothing.
        """
        short: bool = self.app.size.width < SHORT_TABS_BELOW
        badge: str = self.app.symbols["badge"]  # type: ignore[attr-defined]
        for button in self.query(TabButton):
            tab_id, title, short_title = self._tabs[button.index]
            label: str = f"{button.index} {short_title if short else title}" + (badge if tab_id in badges else "")
            button.update(label)
            button.set_class(tab_id == active, "-active")
            button.set_class(tab_id in disabled, "-disabled")
            button.tooltip = disabled.get(tab_id) or (title if short else None)


class SubTabButton(Static):
    """
        One sub-tab, clickable.
        (Static -> SubTabButton)
    """

    def __init__(self, sub_tab: str, title: str, on_press: Callable[[str], Any]) -> None:
        """
            Create the button.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.
            title : str
                Label.
            on_press : Callable[[str], Any]
                Called with the sub-tab id on click.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(title, id=f"subtab-{sub_tab}", classes="subtab-button")
        self.sub_tab: str = sub_tab
        self._on_press: Callable[[str], Any] = on_press

    def on_click(self, event: events.Click) -> None:
        """
            Show the sub-tab.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._on_press(self.sub_tab)


class SubTabBar(Horizontal):
    """
        Sub-tabs of the visible tab (ui/01 section 2); hidden for tabs without sub-tabs. Keys `[` and `]`.
        (Horizontal -> SubTabBar)
    """

    def __init__(self, on_press: Callable[[str], Any]) -> None:
        """
            Create the bar.

            Parameters
            ----------
            on_press : Callable[[str], Any]
                Called with the sub-tab id on click.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id="subtabbar")
        self._on_press: Callable[[str], Any] = on_press
        self._shown: tuple[tuple[str, str], ...] = ()

    def mark_active(self, sub_tabs: tuple[tuple[str, str], ...], active: str | None) -> bool:
        """
            Mark the visible sub-tab without a worker, when the bar already shows these sub-tabs (each second).

            Parameters
            ----------
            sub_tabs : tuple[tuple[str, str], ...]
                (id, title) pairs.
            active : str | None
                Visible sub-tab.

            Returns
            ----------
            bool
                False when the buttons must be rebuilt (`show_sub_tabs`).
        """
        if sub_tabs != self._shown:
            return False
        self.display = bool(sub_tabs)
        for button in self.query(SubTabButton):
            button.set_class(button.sub_tab == active, "-active")
        return True

    async def show_sub_tabs(self, sub_tabs: tuple[tuple[str, str], ...], active: str | None) -> None:
        """
            Show the sub-tabs of a tab.

            Parameters
            ----------
            sub_tabs : tuple[tuple[str, str], ...]
                (id, title) pairs.
            active : str | None
                Visible sub-tab.

            Returns
            ----------
            None
                Nothing.
        """
        self.display = bool(sub_tabs)
        if sub_tabs != self._shown:
            self._shown = sub_tabs
            await self.remove_children()
            await self.mount_all([SubTabButton(sub_tab, title, self._on_press) for sub_tab, title in sub_tabs])
        for button in self.query(SubTabButton):
            button.set_class(button.sub_tab == active, "-active")


class NotificationLine(Static):
    """
        Text of the last toast for 10 s, then the oldest unread one; a click opens the notifications drawer
        (ui/01 section 2).
        (Static -> NotificationLine)
    """

    def __init__(self) -> None:
        """
            Create the line.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__("", id="notification-line")

    def on_click(self, event: events.Click) -> None:
        """
            Open the notifications drawer.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        self.app.run_action("notifications")


class Banner(Static):
    """
        One line at the top of a tab for a lasting condition (ui/10 section 2.1): degraded mode, stale data, invalid
        configuration.
        (Static -> Banner)
    """

    def __init__(self, text: str = "", severity: str = "warning", **kwargs: Any) -> None:
        """
            Create the banner.

            Parameters
            ----------
            text : str
                Text.
            severity : str
                `information`, `warning` or `error`.
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(Text(text), classes=f"banner -{severity}", **kwargs)
        self.display = bool(text)
        self._shown_text: str = text

    def show_text(self, text: str | None, severity: str = "warning") -> None:
        """
            Show or hide the banner (styles and text change only when they differ). The text is plain: messages quote
            configuration sections such as `[jccs]`, which markup would swallow.

            Parameters
            ----------
            text : str | None
                Text, None to hide.
            severity : str
                `information`, `warning` or `error`.

            Returns
            ----------
            None
                Nothing.
        """
        self.display = bool(text)
        self.update_classes({f"-{name}": name == severity for name in ("information", "warning", "error")})
        if (text or "") != self._shown_text:
            self._shown_text = text or ""
            self.update(Text(self._shown_text))


class JccsFooter(Footer):
    """
        Key footer that changes its keys only when the shown bindings change, and then in place: Textual's footer
        rebuilds every key widget on each focus change, about 30 ms per tab switch (textual is pinned: this follows
        `Footer.compose` of that version).
        (Footer -> JccsFooter)
    """

    def __init__(self) -> None:
        """
            Create the footer.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._shown_bindings: tuple[Any, ...] | None = None
        self._rebuild_pending: bool = False

    def bindings_signature(self) -> tuple[Any, ...]:
        """
            Everything of the screen bindings that the keys of the footer show.

            Returns
            ----------
            tuple[Any, ...]
                Comparable signature.
        """
        parts: list[Any] = [self.compact, self.show_command_palette]
        for key, (_, binding, enabled, tooltip) in self.screen.active_bindings.items():
            if binding.show or key == self.app.COMMAND_PALETTE_BINDING:
                group: Any = binding.group
                parts.append((key, binding.key, self.app.get_key_display(binding), binding.description,
                              binding.action, binding.show, enabled, tooltip, binding.tooltip,
                              None if group is None else (id(group), group.description, group.compact)))
        return tuple(parts)

    def bindings_changed(self, screen: Screen[Any]) -> None:
        """
            Rebuild the keys after a bindings change, once for every change before the next refresh, and only when
            what they show changed.

            Parameters
            ----------
            screen : Screen[Any]
                Screen whose bindings changed.

            Returns
            ----------
            None
                Nothing.
        """
        self._bindings_ready = True
        if not screen.app.app_focus:
            return
        if self.is_attached and screen is self.screen and not self._rebuild_pending:
            self._rebuild_pending = True
            self.call_after_refresh(self._recompose_if_changed)

    async def _recompose_if_changed(self) -> None:
        """
            Rebuild the keys when the signature differs from the one shown.

            Returns
            ----------
            None
                Nothing.
        """
        self._rebuild_pending = False
        if not self.is_attached:
            return
        signature: tuple[Any, ...] = self.bindings_signature()
        if signature == self._shown_bindings:
            return
        self._shown_bindings = signature
        if not await self._update_keys():
            await self.recompose()

    def key_entries(self) -> list[tuple[str, str, str, str, bool, str]] | None:
        """
            Keys the footer shows, as Textual's footer builds them (one per action, in binding order).

            Returns
            ----------
            list[tuple[str, str, str, str, bool, str]] | None
                (key, key display, description, action, disabled, tooltip) per key; None when a binding has a group
                (Textual then groups keys, only a rebuild draws that).
        """
        entries: dict[str, tuple[str, str, str, str, bool, str]] = {}
        for _, binding, enabled, tooltip in self.screen.active_bindings.values():
            if not binding.show:
                continue
            if binding.group is not None:
                return None
            if binding.action not in entries:
                entries[binding.action] = (binding.key, self.app.get_key_display(binding), binding.description,
                                           binding.action, not enabled, tooltip)
        return list(entries.values())

    async def _update_keys(self) -> bool:
        """
            Change the keys in place: reuse the key widgets, mount or remove only the difference in count.

            Returns
            ----------
            bool
                False when only a rebuild can draw the bindings (groups, or no key widget yet).
        """
        entries: list[tuple[str, str, str, str, bool, str]] | None = self.key_entries()
        if entries is None or not self._bindings_ready:
            return False
        keys: list[FooterKey] = [key for key in self.query_children(FooterKey) if not key.has_class("-command-palette")]
        if not keys and not entries:
            return True
        if not keys:
            return False
        for key, (name, display, description, action, disabled, tooltip) in zip(keys, entries):
            key.key, key.key_display, key.description, key.action = name, display, description, action
            key._disabled = disabled
            key.set_class(disabled, "-disabled")
            key.tooltip = tooltip or None
            key.refresh(layout=True)
        if len(keys) > len(entries):
            await self.remove_children(keys[len(entries):])
        elif len(entries) > len(keys):
            await self.mount_all([FooterKey(*entry).data_bind(compact=Footer.compact) for entry in entries[len(keys):]],
                                 after=keys[-1])
        self.styles.grid_size_columns = len(entries)
        return True
