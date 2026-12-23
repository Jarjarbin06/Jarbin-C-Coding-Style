import asyncio
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable
from importlib import import_module
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar

from textual import events
from textual.app import App, SystemCommand
from textual.binding import Binding
from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import ContentSwitcher

from sources.constants import (
    EVENT_CHECK_FAILED,
    EVENT_CHECK_STARTED,
    EVENT_CONFIG,
    EVENT_HISTORY,
    EVENT_INSTALL,
    EVENT_PROJECT,
    EVENT_REPORT,
    PROGRAM_NAME,
    RELOAD_HISTORY,
    RELOAD_INSTALL,
    RELOAD_PROJECT,
    RELOAD_REPORT,
    UI_DEFAULT_THEME,
)
from sources.engine.api import CheckReport
from sources.enums import ExitCode, UiScreen
from sources.errors.ui import JobRefused
from sources.integrations.update.notice import known_notice
from sources.services import Services
from sources.ui.clipboard import native_copy
from sources.ui.backend import Backend
from sources.ui.backend.check import CheckRun
from sources.ui.backend.core import GlobalInfo
from sources.ui.children import ChildLauncher
from sources.ui.console.runner import (
    ConsoleCompleter,
    ConsoleHistory,
)
from sources.ui.jobs import Executor, Job, JobKind, JobManager, JobSpec, JobState, LockGroup
from sources.ui.keymap import GLOBAL_KEYS, SCOPE_GLOBAL, TAB_PACKAGES, KeyBinding, all_keys, parse_custom_keys
from sources.ui.modals.dialogs import ConfirmModal, ErrorModal, ProgressModal
from sources.ui.modals.tools import ContextMenu, TooSmallScreen
from sources.ui.notices import Notice, NoticeCenter
from sources.ui.options import UiOptions
from sources.ui.session import ProjectSession
from sources.ui.shell.bars import HeaderBar, JccsFooter, NotificationLine, SubTabBar, TabBar
from sources.ui.shell.tab import MenuEntry, PaletteEntry, PlaceholderPane, TabPane, textual_bindings
from sources.ui.state import UiState
from sources.ui.symbols import choose_symbols
from sources.ui.themes import all_themes, resolve_theme


# Smallest usable terminal (plan 17 UI-13, ui/10 E6).
MINIMUM_SIZE: tuple[int, int] = (80, 24)

# Seconds after start before the lazy tabs are mounted in the background, and between two of them.
PREFETCH_DELAY: float = 1.0
PREFETCH_STEP: float = 0.2

# Seconds without key or mouse input before a background mount (a mount blocks the UI for up to 0.3 s).
PREFETCH_QUIET: float = 1.0

# Tab metadata: (id, title, short title, requires a project, needs a valid configuration), in tab order (UIC-04).
TAB_INFO: tuple[tuple[str, str, str, bool, bool], ...] = (
    ("projects", "Projects", "Prjs", False, False),
    ("overview", "Overview", "Over", True, True),
    ("findings", "Findings", "Find", True, True),
    ("rules", "Rules", "Rule", True, False),
    ("insights", "Insights", "Insg", True, False),
    ("fixes", "Fixes", "Fixs", True, True),
    ("live", "Live", "Live", True, False),
    ("project", "Project", "Proj", False, False),
    ("system", "System", "Syst", False, False),
)

# Directory of the Textual CSS files.
STYLES_DIRECTORY: Path = Path(__file__).parent / "styles"


def _pane_class(tab_id: str, title: str, short: str, requires_project: bool, needs_config: bool) -> type[TabPane]:
    """
        Pane class of a tab: `sources/ui/tabs/<id>/pane.py:Pane`, or a placeholder when it does not exist.

        Parameters
        ----------
        tab_id : str
            Tab id.
        title : str
            Title.
        short : str
            Short title.
        requires_project : bool
            Disabled without a project.
        needs_config : bool
            Disabled with an invalid configuration.

        Returns
        ----------
        type[TabPane]
            The class.
    """
    module_name: str = f"sources.ui.tabs.{tab_id}.pane"
    try:
        pane: type[TabPane] = getattr(import_module(module_name), "Pane")
    except ModuleNotFoundError as error:
        if error.name != module_name:
            raise
        pane = type(f"{tab_id.capitalize()}Placeholder", (PlaceholderPane,), {})
    pane.TAB_ID = tab_id
    pane.TITLE = title
    pane.SHORT = short
    pane.REQUIRES_PROJECT = requires_project
    pane.NEEDS_VALID_CONFIG = needs_config
    return pane


class JccsCommands(Provider):
    """
        Command palette of JCCS (ui/01 section 10, UIN-06): tabs, global actions, every tab's own entries, themes,
        recent console lines. Entries show their key.
        (Provider -> JccsCommands)
    """

    def _entries(self) -> list[PaletteEntry]:
        """
            Every entry.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        app: JccsApp = self.app  # type: ignore[assignment]
        return app.palette_entries()

    async def discover(self) -> Hits:
        """
            Entries shown before typing.

            Returns
            ----------
            Hits
                The hits.
        """
        for entry in self._entries():
            yield DiscoveryHit(entry.text, entry.run, help=entry.help or None)

    async def search(self, query: str) -> Hits:
        """
            Entries matching a query.

            Parameters
            ----------
            query : str
                Text typed.

            Returns
            ----------
            Hits
                The hits.
        """
        matcher = self.matcher(query)
        for entry in self._entries():
            score: float = matcher.match(entry.text)
            if score > 0:
                yield Hit(score, matcher.highlight(entry.text), entry.run, help=entry.help or None)


class JccsApp(App[int]):
    """
        `jccs ui` (plan 17, folder ui/): the shell, the jobs, the session and the nine tabs. Every JCCS call goes
        through `backend` (plan 17 section 3.1); every long action is a job (ui/02).
        (App -> JccsApp)

        Attributes
        ----------
        options : UiOptions
            How the UI was started.
        services : Services
            Seams of the process.
        backend : Backend
            Calls to JCCS code.
        session : ProjectSession
            State of the open project.
        jobs : JobManager
            Jobs of the session.
        notifications : NoticeCenter
            Toasts of the session.
        symbols : MappingProxyType[str, str]
            Symbol set.
        update_notice : str | None
            Notice text of a newer JCCS release known by the update state (plan 35, NOTICE-07), or None; read once.
        keymap : tuple[KeyBinding, ...]
            Keymap of the session (custom keys applied).
    """

    TITLE: str = PROGRAM_NAME
    CSS_PATH: ClassVar[list[Path]] = [STYLES_DIRECTORY / "app.tcss", *sorted(path for path in STYLES_DIRECTORY.glob("*.tcss") if path.name != "app.tcss")]
    COMMANDS = {JccsCommands}
    ENABLE_COMMAND_PALETTE: bool = True

    def __init__(self, options: UiOptions | None = None, services: Services | None = None, *,
                 backend: Backend | None = None, executor: Executor | None = None, launcher: ChildLauncher | None = None,
                 clock: Callable[[], float] = time.monotonic, wall_clock: Callable[[], float] = time.time,
                 start_tab: str | None = None, global_info: GlobalInfo | None = None,
                 clipboard: Callable[[str], str | None] | None = None) -> None:
        """
            Create the application (UIQ-15: every collaborator can be replaced).

            Parameters
            ----------
            options : UiOptions | None
                Start options (default: no project).
            services : Services | None
                Seams of the process (default: the real process).
            backend : Backend | None
                Calls to JCCS code (default: the engine).
            executor : Executor | None
                Runs job bodies (default: threads).
            launcher : ChildLauncher | None
                Starts child interpreters.
            clock : Callable[[], float]
                Monotonic clock.
            wall_clock : Callable[[], float]
                Wall-clock time.
            start_tab : str | None
                Tab shown first (tests; `--screen` goes through options).
            global_info : GlobalInfo | None
                Global directory information (default: read through the backend).
            clipboard : Callable[[str], str | None] | None
                Native clipboard copy, returning the tool used or None (default: `sources.ui.clipboard.native_copy`
                over the environment of the services).

            Returns
            ----------
            None
                Nothing.
        """
        self.options: UiOptions = options or UiOptions()
        self.services: Services = services or Services.from_process()
        self.backend: Backend = backend or Backend.engine(self.services, launcher)
        self.clock: Callable[[], float] = clock
        self.wall_clock: Callable[[], float] = wall_clock
        self.native_clipboard: Callable[[str], str | None] = clipboard or (lambda text: native_copy(text, self.services.env))
        self.global_info: GlobalInfo = global_info or self.backend.core.global_info()
        self.symbols: MappingProxyType[str, str] = choose_symbols(self.global_info.config.ui.symbols, self.services.stdout, self.services.env)
        self.update_notice: str | None = known_notice(self.services.env)
        self.session: ProjectSession = ProjectSession(rulesets=tuple(self.options.rulesets), no_suppressions=self.options.no_suppressions,
                                                      max_memory=self.options.max_memory)
        self.notifications: NoticeCenter = NoticeCenter()
        self.state: UiState = UiState(self.backend.core.state_file(self.global_info))
        self.console_history: ConsoleHistory = ConsoleHistory(self.backend.core.console_history_file(self.global_info))
        self.console_completer: ConsoleCompleter = ConsoleCompleter()
        from sources.ui.overlays.console import ConsoleState

        self.console_state: ConsoleState = ConsoleState()
        keymap, self.key_warnings = parse_custom_keys(self.global_info.config.ui.keys, all_keys())
        self.keymap: tuple[KeyBinding, ...] = keymap
        self._start_tab: str | None = start_tab
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread_id: int | None = None
        self._wall_offset: float = wall_clock() - clock()
        self._panes: dict[str, TabPane] = {}
        self._pane_waiters: dict[str, list[Callable[[], Any]]] = {}
        self._mounting: set[str] = set()
        self._wanted_tab: str = "projects"
        self._last_input: float = 0.0
        self._notices_shown: set[int] = set()
        self._active: str = "projects"
        self._too_small: TooSmallScreen | None = None
        self._last_verdict: bool | None = None
        self.crash: str | None = None
        self.restart_requested: bool = False
        self.restart_pending: bool = False
        super().__init__()
        self.jobs: JobManager = JobManager(self.services, self._post, executor=executor, clock=clock)
        self.jobs.subscribe(self._job_changed)
        self.jobs.subscribe(self._job_finished, finished_only=True)
        for binding in textual_bindings(tuple(binding for binding in self.keymap if binding.scope == SCOPE_GLOBAL)):
            self._bindings.bind(binding.key, binding.action, binding.description, show=binding.show,  # type: ignore[union-attr]
                                key_display=binding.key_display, priority=binding.key.startswith(("ctrl+q", "ctrl+c")))

    # ------------------------------------------------------------------ set-up

    def get_theme_variable_defaults(self) -> dict[str, str]:
        """
            Defaults of the `jccs-*` variables, so that the CSS parses before the themes are registered.

            Returns
            ----------
            dict[str, str]
                The variables of the default theme.
        """
        defaults: dict[str, str] = dict(super().get_theme_variable_defaults())
        theme = next(theme for theme in all_themes() if theme.name == UI_DEFAULT_THEME)
        defaults.update({key: value for key, value in theme.variables.items() if key.startswith("jccs-")})
        return defaults

    def compose(self) -> Any:
        """
            Build the shell (ui/01 section 2); a lazy pane (`TabPane.LAZY`) is mounted the first time it is needed
            (`mount_pane`).

            Returns
            ----------
            Any
                The widgets.
        """
        yield HeaderBar()
        yield TabBar([(tab_id, title, short) for tab_id, title, short, _, _ in TAB_INFO], self.goto_tab)
        yield SubTabBar(self._sub_tab_pressed)
        with ContentSwitcher(id="tabs", initial="tab-projects"):
            for tab_id, title, short, requires_project, needs_config in TAB_INFO:
                pane: TabPane = _pane_class(tab_id, title, short, requires_project, needs_config)()
                pane.bind_app(self)
                self._panes[tab_id] = pane
                if not pane.LAZY or tab_id == "projects":
                    yield pane
        yield NotificationLine()
        yield JccsFooter()

    def on_mount(self) -> None:
        """
            Register the themes, apply the settings, open the project and start (ui/10 section 3).

            Returns
            ----------
            None
                Nothing.
        """
        self._loop = asyncio.get_running_loop()
        self._thread_id = threading.get_ident()
        ui = self.global_info.config.ui
        for theme in all_themes():
            self.register_theme(theme)
        theme_name, theme_warning = resolve_theme(self.options.theme, self.state.get("theme") or ui.theme)
        self.theme = theme_name
        if self.options.monochrome:
            self.screen.add_class("-mono")
        if ui.animations is False or self.options.monochrome:
            self.animation_level = "none"
        for problem in (self.options.pin_warning, self.options.pool_warning, theme_warning, self.global_info.config_problem, *self.key_warnings):
            if problem:
                self.toast(problem, "warning")
        root: Path | None = self.options.root
        if root is None and not self.options.screen:
            last: Any = self.state.get("last_project")
            if isinstance(last, str) and last:
                if Path(last).is_dir():
                    root = Path(last)
                else:
                    self.toast(f"Last project {last} no longer exists: pick another one or add one with a.", "information")
        self.set_interval(1.0, self._tick)
        for pane in self._panes.values():
            pane.on_app_start()
        if self.options.prefetch_tabs:
            self.set_timer(PREFETCH_DELAY, self._prefetch_next)
        if self.options.watch:
            self.session.live = True
        if root is not None and self.options.config_file is None and self.options.config_error is None \
                and not (root / ".JCCS").is_dir() and not self._start_tab and not self.options.screen:
            from sources.ui.tabs.projects.opening import open_directory

            open_directory(self, root)
        elif root is not None:
            self.open_project(root, self.options.config_file, config_error=self.options.config_error,
                              tab=self._start_tab or (self.options.screen.value if self.options.screen else None))
        else:
            self.show_tab(self._start_tab or "projects")
            self.refresh_shell()
        self._check_size()

    def _post(self, callback: Callable[[], None]) -> None:
        """
            Run a callback in the UI thread, from any thread (given to the job manager).

            Parameters
            ----------
            callback : Callable[[], None]
                The callback.

            Returns
            ----------
            None
                Nothing.
        """
        if self._loop is None or self._loop.is_closed():
            return
        if threading.get_ident() == self._thread_id:
            self.call_later(callback)
            return
        try:
            self._loop.call_soon_threadsafe(self.call_later, callback)
        except RuntimeError:
            pass

    def wall_time(self, monotonic: float) -> float:
        """
            Wall-clock time of a monotonic time (jobs panel).

            Parameters
            ----------
            monotonic : float
                Time of the manager clock.

            Returns
            ----------
            float
                Seconds since the epoch.
        """
        return monotonic + self._wall_offset

    # ------------------------------------------------------------------ tabs

    @property
    def active_tab(self) -> str:
        """
            Id of the visible tab.

            Returns
            ----------
            str
                The id.
        """
        return self._active

    def pane(self, tab_id: str) -> TabPane:
        """
            Pane of a tab.

            Parameters
            ----------
            tab_id : str
                Tab id.

            Returns
            ----------
            TabPane
                The pane.
        """
        return self._panes[tab_id]

    def disabled_tabs(self) -> dict[str, str]:
        """
            Disabled tabs and why (ui/01 section 2, ui/10 E7 and E19).

            Returns
            ----------
            dict[str, str]
                Reason per tab id.
        """
        disabled: dict[str, str] = {}
        for tab_id, _, _, requires_project, needs_config in TAB_INFO:
            if requires_project and not self.session.has_project:
                disabled[tab_id] = "Open or create a project first."
            elif needs_config and self.session.config_error is not None:
                disabled[tab_id] = "The configuration is invalid."
        return disabled

    def goto_tab(self, index: int) -> None:
        """
            Show the tab of a number (keys `0` to `8`, clicks).

            Parameters
            ----------
            index : int
                Tab number.

            Returns
            ----------
            None
                Nothing.
        """
        if 0 <= index < len(TAB_INFO):
            self.show_tab(TAB_INFO[index][0])

    def mount_pane(self, tab_id: str) -> None:
        """
            Mount a lazy pane (hidden) when it is not mounted yet; `when_pane_ready` callbacks run once it is.

            Parameters
            ----------
            tab_id : str
                Tab id.

            Returns
            ----------
            None
                Nothing.
        """
        pane: TabPane = self._panes[tab_id]
        if pane.is_mounted or tab_id in self._mounting or not self.screen_stack:
            return
        try:
            switcher: ContentSwitcher = self.screen_stack[0].query_one("#tabs", ContentSwitcher)
        except NoMatches:
            return
        self._mounting.add(tab_id)
        pane.display = False
        waiting: Any = switcher.mount(pane)

        async def mounted() -> None:
            await waiting
            self._mounting.discard(tab_id)
            for callback in self._pane_waiters.pop(tab_id, []):
                callback()
        self.call_later(mounted)

    def _prefetch_next(self) -> None:
        """
            Mount the next lazy pane in the background when no key or mouse input came for `PREFETCH_QUIET` seconds,
            so that its first show is instant.

            Returns
            ----------
            None
                Nothing.
        """
        waiting: list[str] = [tab_id for tab_id, pane in self._panes.items() if not pane.is_mounted and tab_id not in self._mounting]
        if not waiting:
            return
        if time.monotonic() - self._last_input < PREFETCH_QUIET:
            self.set_timer(PREFETCH_QUIET, self._prefetch_next)
            return
        self.when_pane_ready(waiting[0], lambda: self.set_timer(PREFETCH_STEP, self._prefetch_next))

    async def on_event(self, event: events.Event) -> None:
        """
            Note the time of the last key or mouse input (background mounts wait for a quiet moment).

            Parameters
            ----------
            event : events.Event
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(event, (events.Key, events.MouseDown, events.MouseScrollDown, events.MouseScrollUp)):
            self._last_input = time.monotonic()
        await super().on_event(event)

    def mounts_pending(self) -> bool:
        """
            Whether a lazy pane is being mounted (its `when_pane_ready` callbacks have not run yet).

            Returns
            ----------
            bool
                True while a mount runs.
        """
        return bool(self._mounting)

    def when_pane_ready(self, tab_id: str, callback: Callable[[], Any]) -> None:
        """
            Run a callback that uses the widgets of a pane: now when the pane is mounted, else once `mount_pane`
            mounted it (callbacks run in the order they were given).

            Parameters
            ----------
            tab_id : str
                Tab id.
            callback : Callable[[], Any]
                What to run.

            Returns
            ----------
            None
                Nothing.
        """
        if self._panes[tab_id].is_mounted:
            callback()
            return
        self._pane_waiters.setdefault(tab_id, []).append(callback)
        self.mount_pane(tab_id)

    def show_tab(self, tab_id: str, sub_tab: str | None = None, then: Callable[[], Any] | None = None) -> bool:
        """
            Show a tab (and a sub-tab), unless it is disabled; focus is restored per tab (ui/01 section 5). A lazy
            pane is mounted first: the tab shows once it is, unless another tab was asked for meanwhile.

            Parameters
            ----------
            tab_id : str
                Tab id.
            sub_tab : str | None
                Sub-tab id.
            then : Callable[[], Any] | None
                Run once the tab is shown (after the mount of a lazy pane): use it for anything that touches the
                widgets of the pane.

            Returns
            ----------
            bool
                Whether the tab is shown (or will be, once mounted).
        """
        if tab_id == "history":
            tab_id, sub_tab = "insights", sub_tab or "history"
        reason: str | None = self.disabled_tabs().get(tab_id)
        if reason is not None:
            self.toast(reason, "warning")
            return False
        self._wanted_tab = tab_id

        def ready() -> None:
            if self._wanted_tab == tab_id and tab_id not in self.disabled_tabs():
                self._show_mounted(tab_id, sub_tab)
            if then is not None:
                then()
        self.when_pane_ready(tab_id, ready)
        return True

    def _show_mounted(self, tab_id: str, sub_tab: str | None) -> None:
        """
            Show a mounted tab (body of `show_tab`).

            Parameters
            ----------
            tab_id : str
                Tab id.
            sub_tab : str | None
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        previous: TabPane = self._panes[self._active]
        previous.last_focus = self.focused if self.focused is not None and previous in self.focused.ancestors_with_self else previous.last_focus
        self._active = tab_id
        base: Screen[Any] = self.screen_stack[0] if self.screen_stack else self.screen
        base.query_one("#tabs", ContentSwitcher).current = f"tab-{tab_id}"
        pane: TabPane = self._panes[tab_id]
        if sub_tab is not None and any(sub == sub_tab for sub, _ in pane.SUB_TABS):
            pane.select_sub_tab(sub_tab)
        pane.on_tab_shown()
        target: Any = pane.last_focus or pane.default_focus()
        if target is not None and target.is_mounted:
            self.call_later(target.focus)
        else:
            self.call_later(lambda: self._focus_first(pane))
        if self.session.root is not None:
            self.state.project(self.session.root)["tab"] = tab_id
        self.refresh_shell()

    def _focus_first(self, pane: TabPane) -> None:
        """
            Focus the first focusable widget of a pane.

            Parameters
            ----------
            pane : TabPane
                The pane.

            Returns
            ----------
            None
                Nothing.
        """
        for widget in pane.query("*"):
            if widget.focusable and widget.display:
                widget.focus()
                return

    def _sub_tab_pressed(self, sub_tab: str) -> None:
        """
            Click on a sub-tab.

            Parameters
            ----------
            sub_tab : str
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        self._panes[self._active].select_sub_tab(sub_tab)

    def refresh_sub_tabs(self) -> None:
        """
            Redraw the sub-tab bar of the visible tab.

            Returns
            ----------
            None
                Nothing.
        """
        pane: TabPane = self._panes[self._active]
        base: Screen[Any] = self.screen_stack[0] if self.screen_stack else self.screen
        try:
            bar: SubTabBar = base.query_one(SubTabBar)
        except NoMatches:
            return
        if not bar.mark_active(pane.SUB_TABS, pane.sub_tab):
            self.run_worker(bar.show_sub_tabs(pane.SUB_TABS, pane.sub_tab), group="shell", exclusive=False)

    def refresh_shell(self) -> None:
        """
            Redraw the header, the tab bar, the sub-tab bar and the notification line.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.screen_stack:
            return
        base: Screen[Any] = self.screen_stack[0]
        try:
            tab_bar: TabBar = base.query_one(TabBar)
            header: HeaderBar = base.query_one(HeaderBar)
            line: NotificationLine = base.query_one(NotificationLine)
        except NoMatches:
            return
        badges: set[str] = {tab_id for tab_id, pane in self._panes.items() if pane.badge}
        tab_bar.update_tabs(self._active, self.disabled_tabs(), badges)
        header.refresh()
        self.refresh_sub_tabs()
        notice: Notice | None = self.notifications.line(self.wall_clock())
        line.update(notice.text if notice is not None else "")

    def broadcast(self, event: str) -> None:
        """
            Tell every tab that the session changed (ui/02 section 7).

            Parameters
            ----------
            event : str
                Event name (sources/ui/session.py).

            Returns
            ----------
            None
                Nothing.
        """
        for pane in self._panes.values():
            try:
                pane.on_session_event(event)
            except Exception as error:
                self.log.error(f"{pane.TAB_ID}: {event}: {error}")
                self._record_crash()
                raise
        self.refresh_shell()

    def _tick(self) -> None:
        """
            Once a second: header clock, notification line.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_shell()

    # ------------------------------------------------------------------ project

    def open_project(self, root: Path, config_file: Path | None = None, *, config_error: str | None = None,
                     tab: str | None = None, check: bool = True) -> None:
        """
            Open a project: reset the session, validate the configuration (UIE-04), show a tab and start a check.

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Configuration given with `-c`.
            config_error : str | None
                Configuration error already known (None: validated here).
            tab : str | None
                Tab to show (default: the last one of the project, else Overview).
            check : bool
                Whether a check starts.

            Returns
            ----------
            None
                Nothing.
        """
        root = root.resolve()
        self.session.reset_project(root, config_file)
        self.session.config_error = config_error if config_error is not None else self.backend.core.validate_config(root, config_file)
        self.state.data["last_project"] = str(root)
        saved: dict[str, Any] = self.state.project(root)
        self.broadcast(EVENT_PROJECT)
        if self.session.config_error is not None:
            self.show_tab("project", "configuration")
            from sources.constants import MIGRATION_BANNER
            from sources.ui.backend.core import from_jccs_2

            self.toast(MIGRATION_BANNER if from_jccs_2(self.session.config_error) else f"Configuration invalid: {self.session.config_error}", "error")
            return
        wanted: str = tab or (saved.get("tab") if isinstance(saved.get("tab"), str) else None) or "overview"
        if not self.show_tab(wanted):
            self.show_tab("overview")
        if check:
            self.run_check()

    def close_project(self) -> None:
        """
            Close the project (Projects tab).

            Returns
            ----------
            None
                Nothing.
        """
        self.session.reset_project(None)
        self.broadcast(EVENT_PROJECT)
        self.show_tab("projects")

    def reload_project(self) -> None:
        """
            `Ctrl+R`: validate the configuration again, reload every tab and run a check.

            Returns
            ----------
            None
                Nothing.
        """
        self.global_info = self.backend.core.global_info()
        if self.session.root is None:
            self.broadcast(EVENT_CONFIG)
            return
        self.session.config_error = self.backend.core.validate_config(self.session.root, self.session.config_file)
        self.broadcast(EVENT_CONFIG)
        if self.session.config_error is None:
            self.run_check()

    # ------------------------------------------------------------------ checks

    def check_argv(self) -> tuple[str, ...]:
        """
            Command line of a check with the current run settings (ui/04 section 2.2): the Run panel module builds it;
            without it, the project and its configuration only, history off (UIC-08).

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        try:
            settings_module: Any = import_module("sources.ui.run_settings")
        except ModuleNotFoundError:
            settings_module = None
        if settings_module is not None and hasattr(settings_module, "check_argv"):
            return tuple(settings_module.check_argv(self.session))
        argv: list[str] = ["check", "-r", str(self.session.root)]
        if self.session.config_file is not None:
            argv += ["-c", str(self.session.config_file)]
        argv.append("--no-history")
        return tuple(argv)

    def run_check(self, argv: tuple[str, ...] | None = None, *, reason: str = "manual") -> Job | None:
        """
            Start a check of the open project (plan 17 UI-05): a new check drops the result of the previous one.

            Parameters
            ----------
            argv : tuple[str, ...] | None
                Command line (default: `check_argv()`).
            reason : str
                Why it runs (`manual`, `live`, `write`, `start`).

            Returns
            ----------
            Job | None
                The job, None without a project or with an invalid configuration.
        """
        root: Path | None = self.session.root
        if root is None:
            self.toast("Open or create a project first.", "warning")
            return None
        if self.session.config_error is not None:
            self.toast("The configuration is invalid: fix it in Project > Configuration.", "warning")
            return None
        arguments: tuple[str, ...] = argv or self.check_argv()
        self.session.generation += 1
        generation: int = self.session.generation
        started: float = self.clock()
        title: str = "Check" if reason == "manual" else (f"Live run #{self.session.run_number + 1}" if reason == "live" else f"Check ({reason})")
        spec: JobSpec = JobSpec(JobKind.CHECK, title, arguments,
                                self.backend.check.check_body(arguments), cwd=root, key=f"check:{root}",
                                on_done=lambda job: self._check_done(job, generation, started, reason))
        job: Job | None = self.submit(spec)
        if job is not None:
            self.session.running = True
            self.broadcast(EVENT_CHECK_STARTED)
        return job

    def _check_done(self, job: Job, generation: int, started: float, reason: str) -> None:
        """
            End of a check job: keep the report unless a newer check started (UI-05).

            Parameters
            ----------
            job : Job
                The job.
            generation : int
                Generation of the check.
            started : float
                Clock time of the submit.
            reason : str
                Why it ran.

            Returns
            ----------
            None
                Nothing.
        """
        if generation != self.session.generation:
            return
        self.session.running = False
        run: Any = job.result
        if job.state is JobState.CANCELLED:
            self.broadcast(EVENT_CHECK_FAILED)
            return
        if not isinstance(run, CheckRun) or run.report is None:
            output: str = job.output.text("stderr").strip()
            self.session.check_error = output or (str(job.error) if job.error is not None else "The check failed.")
            self.session.last_exit_code = int(job.exit_code) if job.exit_code is not None else int(ExitCode.INTERNAL)
            if job.exit_code is ExitCode.CONFIG:
                self.session.config_error = self.session.check_error
            self.broadcast(EVENT_CHECK_FAILED)
            if reason != "live":
                self.toast(f"Check failed: {self.session.check_error.splitlines()[0] if self.session.check_error else 'see the jobs panel'}", "error", self.action_jobs)
            return
        self.session.check_error = None
        self.session.report = run.report
        self.session.analysed = run.analysed
        self.session.run_number += 1
        self.session.last_run_time = self.wall_clock()
        self.session.last_run_duration = self.clock() - started
        self.session.last_exit_code = int(job.exit_code) if job.exit_code is not None else None
        self.broadcast(EVENT_REPORT)
        passed: bool = run.report.exit_code is ExitCode.OK
        if self._last_verdict is True and not passed and self.global_info.config.ui.bell:
            self.bell()
        self._last_verdict = passed

    def verdict_text(self) -> str:
        """
            Verdict of the header: `PASSED`, `FAILED 12`, `ERROR`, `checking...`.

            Returns
            ----------
            str
                The text.
        """
        symbols = self.symbols
        if self.session.running and self.session.report is None:
            return f"{symbols['spinner'][int(self.clock() * 10) % len(symbols['spinner'])]} checking"
        if self.session.check_error is not None:
            return f"{symbols['error']} ERROR"
        report: CheckReport | None = self.session.report
        if report is None:
            return "not checked"
        prefix: str = f"{symbols['spinner'][int(self.clock() * 10) % len(symbols['spinner'])]} " if self.session.running else ""
        suffix: str = " (stale)" if self._stale() else ""
        if report.exit_code is ExitCode.OK:
            return f"{prefix}{symbols['pass']} PASSED {report.outcome.counted}{suffix}"
        if report.exit_code is ExitCode.INTERNAL:
            return f"{prefix}{symbols['error']} ERROR{suffix}"
        return f"{prefix}{symbols['fail']} FAILED {report.outcome.counted}{suffix}"

    def _stale(self) -> bool:
        """
            Whether the report no longer matches the run settings or the files (ui/04 stale report).

            Returns
            ----------
            bool
                True when the Findings model gives stale reasons.
        """
        try:
            module: Any = import_module("sources.ui.tabs.findings.model")
        except ModuleNotFoundError:
            return False
        reasons: Any = getattr(module, "stale_reasons", None)
        try:
            return bool(reasons(self)) if callable(reasons) else False
        except Exception:
            return False

    def limits_text(self) -> str | None:
        """
            `[limits]` verdict of the header, None without limits.

            Returns
            ----------
            str | None
                The text.
        """
        report: CheckReport | None = self.session.report
        if report is None or report.outcome.limits is None:
            return None
        verdict: Any = report.outcome.limits
        passed: Any = verdict.passed
        passed = passed() if callable(passed) else passed
        return f"{verdict.name}: {'accepted' if passed else 'rejected'}"

    # ------------------------------------------------------------------ jobs

    def submit(self, spec: JobSpec) -> Job | None:
        """
            Submit a job; a refusal (update in progress) is a toast.

            Parameters
            ----------
            spec : JobSpec
                The job.

            Returns
            ----------
            Job | None
                The job, None when refused.
        """
        if self.restart_pending:
            self.toast("JCCS was updated: restart jccs ui before running anything else (System > Update).", "warning")
            return None
        try:
            return self.jobs.submit(spec)
        except JobRefused as error:
            self.toast(str(error), "warning")
            return None

    def rerun_job(self, job_id: int) -> Job | None:
        """
            Run a job again; a check goes through `run_check` so that its result is kept.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            Job | None
                The new job.
        """
        job: Job | None = self.jobs.get(job_id)
        if job is None:
            return None
        if job.kind is JobKind.CHECK:
            return self.run_check(job.argv)
        try:
            return self.jobs.rerun(job_id)
        except JobRefused as error:
            self.toast(str(error), "warning")
            return None

    def _job_changed(self, job: Job) -> None:
        """
            A job changed: show its notice once (`JobContext.notice`), redraw the header (running jobs).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if job.notice is not None and job.id not in self._notices_shown:
            self._notices_shown.add(job.id)
            self.toast(job.notice, "warning")
        if self.is_mounted:
            base: Screen[Any] = self.screen_stack[0] if self.screen_stack else self.screen
            for header in base.query(HeaderBar):
                header.refresh()

    def _job_finished(self, job: Job) -> None:
        """
            A job ended: reload what it invalidated (ui/02 section 7, UIJ-05) and ring the bell on failures.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if job.state is JobState.FAILED:
            if self.global_info.config.ui.bell:
                self.bell()
            if job.kind not in (JobKind.CHECK, JobKind.CONSOLE, JobKind.LIVE, JobKind.DOCTOR):
                self.toast(f"{job.title} failed: exit {int(job.exit_code) if job.exit_code is not None else 1}", "error", self.action_jobs)
        self.reload(job.spec.reloads, job)

    def reload(self, tags: Iterable[str], job: Job | None = None) -> None:
        """
            Reload what a job invalidated.

            Parameters
            ----------
            tags : Iterable[str]
                `report`, `project`, `history`, `install`.
            job : Job | None
                The job that ended.

            Returns
            ----------
            None
                Nothing.
        """
        tags = set(tags)
        if not tags:
            return
        if RELOAD_INSTALL in tags:
            self.broadcast(EVENT_INSTALL)
            if job is not None and job.state is JobState.DONE:
                self.restart_pending = True
                self.refresh_shell()
                self.ask_restart()
            return
        if RELOAD_PROJECT in tags:
            if self.session.root is not None:
                self.session.config_error = self.backend.core.validate_config(self.session.root, self.session.config_file)
            self.broadcast(EVENT_CONFIG)
        if RELOAD_HISTORY in tags:
            self.broadcast(EVENT_HISTORY)
        if RELOAD_REPORT in tags and self.session.root is not None and self.session.config_error is None:
            if job is None or job.kind is not JobKind.CHECK:
                self.run_check(reason="write")

    def console_job_done(self, job: Job) -> None:
        """
            End of a console command: a check typed in the console also updates the report (same project only).

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if job.argv[:1] == ("check",) and RELOAD_REPORT in job.spec.reloads and self.session.root is not None:
            self.run_check(reason="console")

    def ask_restart(self) -> None:
        """
            After an update: ask to restart the UI (ui/02 section 7).

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(self.screen, ProgressModal):
            self.set_timer(0.3, self.ask_restart)
            return

        def answer(restart: bool | None) -> None:
            if restart:
                self.restart_requested = True
                self.exit(int(ExitCode.OK))
        self.push_screen(ConfirmModal("Restart jccs ui?", "JCCS was updated. The UI still runs the old code until it restarts.", "Restart now"), answer)

    # ------------------------------------------------------------------ feedback

    def toast(self, text: str, severity: str = "information", action: Callable[[], Any] | None = None) -> None:
        """
            Show a toast and keep it in the notifications drawer (plan 17 section 7.2, ui/01 section 9).

            Parameters
            ----------
            text : str
                Text.
            severity : str
                `information`, `warning` or `error`.
            action : Callable[[], Any] | None
                What a click on the toast does in the drawer.

            Returns
            ----------
            None
                Nothing.
        """
        self.notifications.add(Notice(self.wall_clock(), severity, text, action))
        self.notify(text, severity=severity, timeout=4, markup=False)  # type: ignore[arg-type]
        if severity == "error" and self.global_info.config.ui.bell:
            self.bell()
        self.refresh_shell()

    def show_error(self, title: str, message: str, hint: str | None = None, *, log: bool = False, doctor: bool = False) -> None:
        """
            Show an ErrorModal (ui/01 section 11); `Show log` opens the jobs panel, `Run doctor` the System tab.

            Parameters
            ----------
            title : str
                What happened.
            message : str
                Why.
            hint : str | None
                What to do.
            log : bool
                Offer `Show log`.
            doctor : bool
                Offer `Run doctor`.

            Returns
            ----------
            None
                Nothing.
        """
        def answer(button: str | None) -> None:
            if button == "log":
                self.action_jobs()
            elif button == "doctor":
                self.show_tab("system", "doctor")
        self.push_screen(ErrorModal(title, message, hint, log=log, doctor=doctor), answer)

    def confirm(self, title: str, body: str, confirm: str, then: Callable[[], Any], *, destructive: bool = False) -> None:
        """
            Ask a ConfirmModal and run an action on yes.

            Parameters
            ----------
            title : str
                Question.
            body : str
                What changes.
            confirm : str
                Verb button.
            then : Callable[[], Any]
                Action on yes.
            destructive : bool
                Whether `Enter` cancels (UIN-07).

            Returns
            ----------
            None
                Nothing.
        """
        def answer(confirmed: bool | None) -> None:
            if confirmed:
                then()
        self.push_screen(ConfirmModal(title, body, confirm, destructive=destructive), answer)

    def copy_to_clipboard(self, text: str) -> None:
        """
            Copy a text everywhere it can reach: the native clipboard tool of the session (`wl-copy`, `xclip`, `xsel`,
            `clip.exe`, `pbcopy`, `termux-clipboard-set`, tmux buffer), then OSC 52 for terminals that support it
            (over SSH too). Every copy of the UI goes through here.

            Parameters
            ----------
            text : str
                Text.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            self.native_clipboard(text)
        except Exception:  # noqa: BLE001 - a clipboard tool must never crash the UI; OSC 52 still runs
            pass
        super().copy_to_clipboard(text)

    def copy(self, text: str, what: str = "") -> None:
        """
            Copy a text (native clipboard tool, then OSC 52) and say so.

            Parameters
            ----------
            text : str
                Text.
            what : str
                What was copied, for the toast.

            Returns
            ----------
            None
                Nothing.
        """
        self.copy_to_clipboard(text)
        self.toast(f"Copied {what or text}" if len(text) < 80 or what else "Copied")

    def open_menu(self, title: str, entries: list[MenuEntry], at: tuple[int, int] | None = None) -> None:
        """
            Open a context menu (ui/01 section 7).

            Parameters
            ----------
            title : str
                Target.
            entries : list[MenuEntry]
                Entries.
            at : tuple[int, int] | None
                Screen offset, None for the centre.

            Returns
            ----------
            None
                Nothing.
        """
        self.push_screen(ContextMenu(title, entries, at))

    def header_clicked(self, part: str) -> None:
        """
            Click on a header part (ui/01 section 4).

            Parameters
            ----------
            part : str
                Part name.

            Returns
            ----------
            None
                Nothing.
        """
        if part in ("verdict", "limits", "run"):
            self.show_tab("overview")
        elif part == "live":
            self.action_toggle_live()
        elif part in ("jobs", "progress"):
            self.action_jobs()
        elif part == "notifications":
            self.action_notifications()
        elif part == "help":
            self.action_help()
        elif part == "project":
            self.show_tab("projects")
        elif part == "restart":
            self.ask_restart()
        elif part == "addons":
            self.show_tab("project", "addons")

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Every palette entry (ui/01 section 10): tabs and sub-tabs, global actions, tab entries, themes, recent
            console lines.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        entries: list[PaletteEntry] = []
        disabled: dict[str, str] = self.disabled_tabs()
        for index, (tab_id, title, _, _, _) in enumerate(TAB_INFO):
            if tab_id not in disabled:
                entries.append(PaletteEntry(f"Go to: {title}", lambda tab_id=tab_id: self.show_tab(tab_id), f"key {index}"))
                for sub_tab, sub_title in self._panes[tab_id].SUB_TABS:
                    entries.append(PaletteEntry(f"Go to: {title} > {sub_title}", lambda tab_id=tab_id, sub_tab=sub_tab: self.show_tab(tab_id, sub_tab)))
        for binding in self.keymap:
            if binding.scope == SCOPE_GLOBAL and binding.palette and not binding.action.startswith("tab_"):
                entries.append(PaletteEntry(binding.description, lambda action=binding.action: self.run_action(action), f"key {binding.display}"))
        for pane in self._panes.values():
            if pane.TAB_ID not in disabled:
                entries.extend(pane.palette_entries())
        for theme in sorted(self.available_themes):
            entries.append(PaletteEntry(f"Theme: {theme}", lambda theme=theme: self.choose_theme(theme), "kept in the UI state"))
        for line in reversed(self.console_history.lines[-20:]):
            entries.append(PaletteEntry(f"Run: {PROGRAM_NAME} {line}", lambda line=line: self.run_console_line(line), "console"))
        return entries

    def get_system_commands(self, screen: Screen[Any]) -> Iterable[SystemCommand]:
        """
            Textual's own palette commands are replaced by the JCCS ones (quit and theme stay).

            Parameters
            ----------
            screen : Screen[Any]
                Screen of the palette.

            Returns
            ----------
            Iterable[SystemCommand]
                The commands.
        """
        yield SystemCommand("Quit", "Quit jccs ui", self.action_quit)

    def choose_theme(self, theme: str) -> None:
        """
            Switch the theme and keep it as the theme override of `state.json` (ui/01 UIN-08).

            Parameters
            ----------
            theme : str
                Theme name.

            Returns
            ----------
            None
                Nothing.
        """
        self.theme = theme
        self.state.data["theme"] = theme
        self.state.save()

    def run_console_line(self, line: str) -> None:
        """
            Open the console and run a line (palette `Run:` entries).

            Parameters
            ----------
            line : str
                The line.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.console.runner import parse_console_line
        from sources.errors.ui import ConsoleRefused
        from sources.ui.overlays.console import ConsoleDrawer

        drawer: ConsoleDrawer = ConsoleDrawer()

        def start() -> None:
            try:
                drawer.run_command(parse_console_line(line))
            except ConsoleRefused as error:
                self.toast(str(error), "warning")
        self.push_screen(drawer)
        drawer.call_later(start)

    # ------------------------------------------------------------------ actions of the global keys

    def action_goto_tab(self, index: int) -> None:
        """
            `0` to `8`.

            Parameters
            ----------
            index : int
                Tab number.

            Returns
            ----------
            None
                Nothing.
        """
        self.goto_tab(index)

    def _cycle_tab(self, step: int) -> None:
        """
            Next or previous enabled tab.

            Parameters
            ----------
            step : int
                +1 or -1.

            Returns
            ----------
            None
                Nothing.
        """
        ids: list[str] = [tab_id for tab_id, *_ in TAB_INFO]
        disabled: dict[str, str] = self.disabled_tabs()
        index: int = ids.index(self._active)
        for _ in ids:
            index = (index + step) % len(ids)
            if ids[index] not in disabled:
                self.show_tab(ids[index])
                return

    def action_next_tab(self) -> None:
        """
            `Ctrl+Tab`.

            Returns
            ----------
            None
                Nothing.
        """
        self._cycle_tab(1)

    def action_previous_tab(self) -> None:
        """
            `Ctrl+Shift+Tab`.

            Returns
            ----------
            None
                Nothing.
        """
        self._cycle_tab(-1)

    def _cycle_sub_tab(self, step: int) -> None:
        """
            Next or previous sub-tab of the visible tab.

            Parameters
            ----------
            step : int
                +1 or -1.

            Returns
            ----------
            None
                Nothing.
        """
        pane: TabPane = self._panes[self._active]
        ids: list[str] = [sub for sub, _ in pane.SUB_TABS]
        if not ids:
            return
        index: int = ids.index(pane.sub_tab) if pane.sub_tab in ids else 0
        pane.select_sub_tab(ids[(index + step) % len(ids)])

    def action_next_subtab(self) -> None:
        """
            `]`.

            Returns
            ----------
            None
                Nothing.
        """
        self._cycle_sub_tab(1)

    def action_previous_subtab(self) -> None:
        """
            `[`.

            Returns
            ----------
            None
                Nothing.
        """
        self._cycle_sub_tab(-1)

    def action_run(self) -> None:
        """
            `r`, `F5`: run the check with the current run settings; while live mode is on, the live session runs it
            (ui/05 section 5.1: run now, or one run queued after the current one).

            Returns
            ----------
            None
                Nothing.
        """
        live_run: Any = getattr(self._panes.get("live"), "run_now", None)
        if self.session.live and callable(live_run):
            live_run()
            return
        self.run_check()

    def action_run_panel(self) -> None:
        """
            `R`: Run panel (ui/04 section 3).

            Returns
            ----------
            None
                Nothing.
        """
        self._open_overlay("sources.ui.overlays.run_panel", "RunPanel", "The Run panel is not available.")

    def action_toggle_live(self) -> None:
        """
            `w`: toggle live mode (ui/05).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = self._panes["live"]
        toggle: Any = getattr(pane, "toggle_live", None)
        if callable(toggle):
            toggle()
            return
        self.session.live = not self.session.live
        self.refresh_shell()

    def action_console(self) -> None:
        """
            `:`: command console.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.overlays.console import ConsoleDrawer

        self.push_screen(ConsoleDrawer())

    def action_jobs(self) -> None:
        """
            `J`: jobs panel.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.overlays.jobs_panel import JobsPanel

        self.push_screen(JobsPanel())

    def action_notifications(self) -> None:
        """
            `N`: notifications drawer.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.overlays.panels import NotificationsDrawer

        self.push_screen(NotificationsDrawer())

    def action_explain(self, code: str | None = None) -> None:
        """
            `E`: Explain viewer of the selected code, or a code prompt (ui/06 section 10).

            Parameters
            ----------
            code : str | None
                Code (default: the code selected in the visible tab).

            Returns
            ----------
            None
                Nothing.
        """
        if code is None:
            selected: Any = getattr(self._panes[self._active], "selected_code", None)
            code = selected() if callable(selected) else None
        self.open_explain(code)

    def open_explain(self, code: str | None, path: str | None = None) -> None:
        """
            Open the Explain viewer.

            Parameters
            ----------
            code : str | None
                Code, None to ask it.
            path : str | None
                File of the finding (context of "Disable for this file"), None for the visible tab's selection.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            module: Any = import_module("sources.ui.overlays.explain")
        except ModuleNotFoundError:
            self.toast("The Explain viewer is not available.", "warning")
            return
        self.push_screen(module.ExplainViewer(code, path) if path is not None else module.ExplainViewer(code))

    def _open_overlay(self, module_name: str, class_name: str, missing: str) -> None:
        """
            Open an overlay owned by an area plan.

            Parameters
            ----------
            module_name : str
                Module.
            class_name : str
                Screen class.
            missing : str
                Toast when the module does not exist.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            module: Any = import_module(module_name)
        except ModuleNotFoundError as error:
            if error.name != module_name:
                raise
            self.toast(missing, "warning")
            return
        self.push_screen(getattr(module, class_name)())

    def action_help(self) -> None:
        """
            `?`, `F1`: help of the current screen.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.overlays.panels import HelpScreen

        pane: TabPane = self._panes[self._active]
        scopes: list[tuple[str, str]] = [(pane.TAB_ID, pane.TITLE)]
        scopes.extend((f"{pane.TAB_ID}.{sub}", f"{pane.TITLE} > {title}") for sub, title in pane.SUB_TABS)
        self.push_screen(HelpScreen(scopes, self.keymap))

    async def action_back(self) -> None:
        """
            `q`, `Escape`: close the overlay, go back in the tab, or quit on a tab root (ui/01 section 3.1).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = self._panes[self._active]
        back: Any = getattr(pane, "go_back", None)
        if callable(back) and back():
            return
        await self.action_quit()

    async def action_copy_or_quit(self) -> None:
        """
            `Ctrl+C` (a priority binding, so that the copy binding of Textual's screens does not take it): in the
            console it cancels the running command (UIE-08), in a confirmation it is `Cancel` (ui/10 E125); else it
            copies the selection when there is one, or quits.

            Returns
            ----------
            None
                Nothing.
        """
        interrupt: Any = getattr(self.screen, "action_interrupt", None)
        if callable(interrupt):
            interrupt()
            return
        if isinstance(self.screen, ConfirmModal):
            self.screen.dismiss(None)
            return
        selection: Any = self.screen.get_selected_text() if hasattr(self.screen, "get_selected_text") else None
        if selection:
            self.copy(selection, "the selection")
            self.screen.clear_selection()
            return
        await self.action_quit()

    async def action_quit(self) -> None:
        """
            Quit (ui/01 section 13): unsaved changes ask first; a running write finishes first.

            Returns
            ----------
            None
                Nothing.
        """
        counts: dict[str, int] = {tab_id: pane.unsaved_changes() for tab_id, pane in self._panes.items()}
        unsaved: int = sum(counts.values())
        if unsaved:
            if counts.get("fixes", 0) == unsaved:
                title: str = f"Discard {unsaved} accepted fix{'es' if unsaved > 1 else ''} and quit?"
                body: str = "The decisions of the fix session are lost; no file was written."
            else:
                title = f"Discard {unsaved} unsaved change{'s' if unsaved > 1 else ''} and quit?"
                body = "The changes of the editors are lost."
            self.confirm(title, body, "Discard and quit", self._quit_now, destructive=True)
            return
        self._quit_now()

    def _quit_now(self) -> None:
        """
            Quit once no write job runs.

            Returns
            ----------
            None
                Nothing.
        """
        writes: list[Job] = [job for job in self.jobs.running()
                             if job.group in (LockGroup.WRITE, LockGroup.INSTALL) and job.state is JobState.RUNNING]
        if writes:
            installing: bool = any(job.group is LockGroup.INSTALL for job in writes)
            self.notify("Finishing the update..." if installing else "Finishing a write...", timeout=2)
            self.set_timer(0.2, self._quit_now)
            return
        for job in self.jobs.running():
            self.jobs.cancel(job.id)
        self.state.save()
        self.exit(int(ExitCode.OK))

    def action_suspend(self) -> None:
        """
            `Ctrl+Z`: suspend to the shell; `fg` comes back.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            self.action_suspend_process()
        except Exception:
            self.toast("Suspending is not supported in this terminal.", "warning")

    def action_redraw(self) -> None:
        """
            `Ctrl+L`: redraw.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh(layout=True, repaint=True)

    def action_reload(self) -> None:
        """
            `Ctrl+R`: reload the project.

            Returns
            ----------
            None
                Nothing.
        """
        self.reload_project()

    # ------------------------------------------------------------------ size and crashes

    def on_resize(self, event: events.Resize) -> None:
        """
            Follow the terminal size (ui/10 E6).

            Parameters
            ----------
            event : events.Resize
                The resize.

            Returns
            ----------
            None
                Nothing.
        """
        self._check_size((event.size.width, event.size.height))
        self.refresh_shell()

    def _check_size(self, size: tuple[int, int] | None = None) -> None:
        """
            Show or hide the too-small screen.

            Parameters
            ----------
            size : tuple[int, int] | None
                New terminal size (a resize event is handled before `self.size` changes), None for the current one.

            Returns
            ----------
            None
                Nothing.
        """
        width, height = size if size is not None else self.size
        small: bool = width < MINIMUM_SIZE[0] or height < MINIMUM_SIZE[1]
        if small and self._too_small is None:
            self._too_small = TooSmallScreen()
            self.push_screen(self._too_small)
        elif not small and self._too_small is not None:
            screen: TooSmallScreen = self._too_small
            self._too_small = None
            if screen.is_current:
                screen.dismiss(None)

    def _record_crash(self) -> None:
        """
            Keep the traceback of an exception for the crash log (plan 17 section 10).

            Returns
            ----------
            None
                Nothing.
        """
        self.crash = traceback.format_exc()

    def _handle_exception(self, error: Exception) -> None:
        """
            Keep the traceback of an unhandled exception, then let Textual restore the terminal and exit.

            Parameters
            ----------
            error : Exception
                The exception.

            Returns
            ----------
            None
                Nothing.
        """
        self.crash = "".join(traceback.format_exception(error))
        super()._handle_exception(error)

    def _print_error_renderables(self) -> None:
        """
            The traceback goes to the crash log, not to the terminal (plan 17 section 10).

            Returns
            ----------
            None
                Nothing.
        """


def run_app(options: UiOptions, services: Services) -> ExitCode:
    """
        Run the application until it quits (called by `run_ui` only, plan 17 INVARIANT).

        Parameters
        ----------
        options : UiOptions
            Start options.
        services : Services
            Seams of the process.

        Returns
        ----------
        ExitCode
            OK on quit.

        Raises
        ----------
        RuntimeError
            The application crashed (the handler writes the crash log).
    """
    if options.monochrome:
        os.environ["NO_COLOR"] = "1"
    app: JccsApp = JccsApp(options, services)
    app.run(mouse=options.mouse and app.global_info.config.ui.mouse is not False)
    if app.crash is not None:
        raise RuntimeError(app.crash)
    if app.restart_requested:
        os.execv(sys.executable, list(sys.orig_argv))
    return ExitCode.OK
