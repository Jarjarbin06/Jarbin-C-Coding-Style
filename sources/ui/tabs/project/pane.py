import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

from textual import on
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Button, ContentSwitcher, Static

from sources.constants import (
    CONFIG_SCOPE_GLOBAL,
    EVENT_CONFIG,
    EVENT_PROJECT,
    EVENT_REPORT,
    FILE_PROJECT,
    NOT_SET_UP_KEY,
    RELOAD_PROJECT,
    RELOAD_REPORT,
)
from sources.ui.backend.project import ConfigDraft, InitAnswers, PresetRow, key_values, read_disk, text_hash
from sources.ui.shell.tab import PaletteEntry, TabPane
from sources.ui.tabs.project.addons import AddonsView
from sources.ui.tabs.project.configuration import ConfigurationView
from sources.ui.tabs.project.init_wizard import InitView
from sources.ui.tabs.project.maintenance import MaintenanceView
from sources.ui.tabs.project.paths import PathsView
from sources.ui.tabs.project.presets import PresetsView
from sources.ui.text import home_relative


# Seconds between two comparisons of the shown configuration file with its draft (ui/08 UIP-09).
DISK_POLL_SECONDS: float = 2.0

# Seconds between two polls of an invalid configuration (ui/10 E19).
INVALID_POLL_SECONDS: float = 1.0

# Sub-tab ids and titles (ui/08 section 3.1); Addons since 3.0.0 (UIP-19, ui/08 section 9).
PROJECT_SUB_TABS: tuple[tuple[str, str], ...] = (
    ("configuration", "Configuration"), ("init", "Init"), ("presets", "Presets"), ("maintenance", "Maintenance"), ("paths", "Paths"),
    ("addons", "Addons"),
)


class Pane(TabPane):
    """
        Tab 7, Project (ui/08 sections 3 to 9): Configuration, Init, Presets, Maintenance, Paths and Addons, with the
        context line, the configuration drafts of the session (UIP-04) and the external change polls (UIP-09).
        (TabPane -> Pane)

        Attributes
        ----------
        drafts : dict[Path, ConfigDraft]
            One draft per configuration file for the session, shared with the Rules tab (`draft_for`).
        return_tab : str | None
            Tab to show when the Init wizard is left with Escape.
    """

    LAZY: ClassVar[bool] = True

    SUB_TABS: ClassVar[tuple[tuple[str, str], ...]] = PROJECT_SUB_TABS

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
        self.drafts: dict[Path, ConfigDraft] = {}
        self.return_tab: str | None = None
        self._invalid_hash: str | None = None

    def compose(self) -> Any:
        """
            Build the pane: the context line and the sub-tab views.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="project-context-bar"):
            yield Static("", markup=False, id="project-context")
            yield Button("Go to the problem", id="project-invalid", compact=True)
        with ContentSwitcher(id="project-switcher", initial="project-configuration"):
            yield ConfigurationView(self.drafts)
            yield InitView()
            yield PresetsView()
            yield MaintenanceView()
            yield PathsView()
            yield AddonsView()

    def on_mount(self) -> None:
        """
            Start the polls and draw the context line.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_interval(DISK_POLL_SECONDS, self.poll_disk)
        self.set_interval(INVALID_POLL_SECONDS, self.poll_invalid)
        self.refresh_context()

    # ------------------------------------------------------------------ views

    @property
    def configuration(self) -> ConfigurationView:
        """
            The Configuration view.

            Returns
            ----------
            ConfigurationView
                The view.
        """
        return self.query_one(ConfigurationView)

    @property
    def init_view(self) -> InitView:
        """
            The Init view.

            Returns
            ----------
            InitView
                The view.
        """
        return self.query_one(InitView)

    @property
    def presets_view(self) -> PresetsView:
        """
            The Presets view.

            Returns
            ----------
            PresetsView
                The view.
        """
        return self.query_one(PresetsView)

    @property
    def maintenance_view(self) -> MaintenanceView:
        """
            The Maintenance view.

            Returns
            ----------
            MaintenanceView
                The view.
        """
        return self.query_one(MaintenanceView)

    @property
    def paths_view(self) -> PathsView:
        """
            The Paths view.

            Returns
            ----------
            PathsView
                The view.
        """
        return self.query_one(PathsView)

    @property
    def addons_view(self) -> AddonsView:
        """
            The Addons view.

            Returns
            ----------
            AddonsView
                The view.
        """
        return self.query_one(AddonsView)

    def view(self, sub_tab: str | None) -> Any:
        """
            View of a sub-tab.

            Parameters
            ----------
            sub_tab : str | None
                Sub-tab id.

            Returns
            ----------
            Any
                The view.
        """
        return {
            "configuration": self.configuration, "init": self.init_view, "presets": self.presets_view,
            "maintenance": self.maintenance_view, "paths": self.paths_view, "addons": self.addons_view,
        }.get(sub_tab or "configuration", self.configuration)

    def load(self, sub_tab: str | None) -> None:
        """
            Read the data of a sub-tab (each one reads in its own `read` jobs).

            Parameters
            ----------
            sub_tab : str | None
                Sub-tab id.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        if sub_tab == "init":
            self.init_view.ensure_root()
        else:
            self.view(sub_tab).load()

    def select_sub_tab(self, sub_tab: str) -> None:
        """
            Show a sub-tab and read its data.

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
        self.query_one("#project-switcher", ContentSwitcher).current = f"project-{sub_tab}"
        self.load(sub_tab)
        target: Widget | None = self.view(sub_tab).default_focus()
        if target is not None and self.jccs.active_tab == "project":
            self.call_later(target.focus)

    def on_tab_shown(self) -> None:
        """
            Read the shown sub-tab (and compare the configuration with the disk, UIP-09).

            Returns
            ----------
            None
                Nothing.
        """
        if self.sub_tab is not None:
            self.query_one("#project-switcher", ContentSwitcher).current = f"project-{self.sub_tab}"
        self.refresh_context()
        self.load(self.sub_tab)

    def default_focus(self) -> Widget | None:
        """
            Default widget of the shown sub-tab.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.view(self.sub_tab).default_focus()

    def on_session_event(self, event: str) -> None:
        """
            A new project resets the views; a configuration change reloads the shown sub-tab; the first check of a
            `not set up` project (it creates `.JCCS/`, SETUP-02) leaves that state.

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        set_up: bool = event == EVENT_REPORT and bool(app.session.extra.get(NOT_SET_UP_KEY)) and app.session.root is not None \
            and (app.session.root / ".JCCS").is_dir()
        if set_up:
            app.session.extra.pop(NOT_SET_UP_KEY, None)
        if event == EVENT_PROJECT:
            self._invalid_hash = None
            self.restore_config_file()
        if not self.is_mounted:
            return
        if event == EVENT_PROJECT:
            self.configuration.file_kind = FILE_PROJECT
            self.configuration.section = None
            self.configuration.draft = None
        if set_up:
            self.refresh_context()
        if event in (EVENT_PROJECT, EVENT_CONFIG):
            self.refresh_context()
            if app.active_tab == "project":
                self.load(self.sub_tab)

    def restore_config_file(self) -> None:
        """
            The `-c` file chosen for this project in an earlier session (UIP-10, kept in `state.json`).

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        root: Path | None = app.session.root
        if root is None or app.session.config_file is not None:
            return
        saved: Any = app.state.project(root).get("config_file")
        if isinstance(saved, str) and Path(saved).is_file():
            app.session.config_file = Path(saved)
            app.toast(f"Configuration: {home_relative(Path(saved), app.services.env)} (-c, chosen in an earlier session)")
            app.call_later(lambda: app.reload({RELOAD_PROJECT, RELOAD_REPORT}))

    # ------------------------------------------------------------------ context line and marks

    def refresh_context(self) -> None:
        """
            Context line of every sub-tab (ui/08 section 3.2).

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        app: Any = self.jccs
        env: Any = app.services.env
        session: Any = app.session
        parts: list[str] = []
        invalid: bool = False
        if session.root is not None:
            parts.append(f"project {home_relative(session.root, env)}" + ("  (not set up)" if session.extra.get(NOT_SET_UP_KEY) else ""))
            path, _ = app.backend.project.config_path(session.root, session.config_file)
            if path is not None:
                text: str | None = read_disk(path)[1]
                version: str = key_values(text).get("jccs", {}).get("version", ("", 0))[0] if text else ""
                shown: str = str(path.relative_to(session.root)) if path.is_relative_to(session.root) else home_relative(path, env)
                config: str = f"config {shown}" + (f" (schema {version})" if version else (" (absent)" if text is None else ""))
                if session.config_file is not None:
                    config += " (-c, project file not read)"
                line: int | None = self.configuration.error_line()
                if session.config_error is not None:
                    invalid = True
                    config += f" (invalid: line {line})" if line is not None else " (invalid)"
                parts.append(config)
                if text:
                    preset: re.Match[str] | None = re.search(r"^# Preset: ([a-z0-9][a-z0-9_-]*) ", text, re.M)
                    if preset is not None:
                        parts.append(f"preset {preset.group(1)}")
        else:
            parts.append("no project")
        global_path: Path | None = app.backend.project.global_config_path()
        if global_path is not None:
            parts.append(f"global {home_relative(global_path, env)}" + ("" if global_path.exists() else " (absent)"))
        else:
            parts.append("no global directory")
        self.query_one("#project-context", Static).update("   ".join(parts))
        self.query_one("#project-invalid", Button).display = invalid

    def refresh_marks(self) -> None:
        """
            `•` on Configuration while a draft holds unsaved changes (ui/08 section 3.1).

            Returns
            ----------
            None
                Nothing.
        """
        pending: bool = any(draft.pending for draft in self.drafts.values())
        badge: str = self.jccs.symbols["badge"]
        sub_tabs: tuple[tuple[str, str], ...] = tuple((name, f"{title}{badge}" if name == "configuration" and pending else title) for name, title in PROJECT_SUB_TABS)
        if sub_tabs != self.SUB_TABS:
            self.SUB_TABS = sub_tabs  # type: ignore[misc]
            if self.jccs.active_tab == "project":
                self.jccs.refresh_sub_tabs()

    def unsaved_changes(self) -> int:
        """
            Unsaved changes of every draft (quit guard, ui/01 section 13).

            Returns
            ----------
            int
                The count.
        """
        return sum(draft.pending for draft in self.drafts.values())

    @on(Button.Pressed, "#project-invalid")
    def _invalid(self, event: Button.Pressed) -> None:
        """
            Click on `(invalid: line N)`: Configuration at that line.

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
        self.jccs.show_tab("project", "configuration")
        self.configuration.go_to_problem(self.configuration.error_line())

    # ------------------------------------------------------------------ polls

    def poll_disk(self) -> None:
        """
            Every 2 s while Configuration is shown: compare its file with the draft (UIP-09).

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.active_tab == "project" and self.sub_tab == "configuration":
            self.configuration.poll_disk()

    def poll_invalid(self) -> None:
        """
            While the configuration is invalid, poll the file every second; when it changes, validate again and run a
            check once it is valid (ui/10 E19).

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        session: Any = app.session
        if session.root is None or session.config_error is None:
            self._invalid_hash = None
            return
        path: Path | None = app.backend.project.config_path(session.root, session.config_file)[0]
        if path is None:
            return
        digest: str = text_hash(read_disk(path)[1])
        if self._invalid_hash is None:
            self._invalid_hash = digest
            return
        if digest != self._invalid_hash:
            self._invalid_hash = digest
            app.reload_project()
            if session.config_error is None:
                app.toast("Configuration valid again: checking the project.")

    # ------------------------------------------------------------------ shared with other tabs

    def draft_for(self, path: Path, scope: str = "project") -> ConfigDraft:
        """
            The session draft of a configuration file, created from the disk when missing (UIP-04): the Rules tab
            edits `[rule:<id>]` through it, so that one save writes both.

            Parameters
            ----------
            path : Path
                The file.
            scope : str
                `project`, `-c` or `global`.

            Returns
            ----------
            ConfigDraft
                The draft.
        """
        draft: ConfigDraft | None = self.drafts.get(path)
        if draft is None:
            draft = self.jccs.backend.project.open_draft(path, scope)
            self.drafts[path] = draft
        return draft

    def pending_for(self, path: Path | None) -> int:
        """
            Unsaved changes of the draft of a file.

            Parameters
            ----------
            path : Path | None
                The file.

            Returns
            ----------
            int
                The count (0 without a draft).
        """
        draft: ConfigDraft | None = self.drafts.get(path) if path is not None else None
        return draft.pending if draft is not None else 0

    def start_init(self, root: Path) -> None:
        """
            Start the Init wizard on a directory (Projects `n`, `i`, nested project).

            Parameters
            ----------
            root : Path
                Directory.

            Returns
            ----------
            None
                Nothing.
        """
        self.return_tab = self.jccs.active_tab if self.jccs.active_tab != "project" else self.return_tab
        self.init_view.start(root)

    def open_review(self, answers: InitAnswers) -> None:
        """
            Presets `A`: the Init wizard on the Review step (UIP-15).

            Parameters
            ----------
            answers : InitAnswers
                Answers.

            Returns
            ----------
            None
                Nothing.
        """
        self.return_tab = "project"
        self.init_view.open_review(answers)
        self.jccs.show_tab("project", "init")

    def after_init(self, root: Path) -> None:
        """
            After an init job: the configuration of that root changed on disk; presets and paths read again.

            Parameters
            ----------
            root : Path
                Directory set up.

            Returns
            ----------
            None
                Nothing.
        """
        self.configuration.poll_disk()
        self.refresh_context()

    def presets_changed(self, rows: list[PresetRow]) -> None:
        """
            Presets were read again: the Init preset step shows the same list.

            Parameters
            ----------
            rows : list[PresetRow]
                Presets.

            Returns
            ----------
            None
                Nothing.
        """
        self.init_view.presets = rows
        self.init_view.render_all()

    def go_back(self) -> bool:
        """
            `Escape`: leave the Init wizard (answers kept), or move from the fields back to the section list.

            Returns
            ----------
            bool
                True when handled.
        """
        app: Any = self.jccs
        if self.sub_tab == "init":
            target: str = self.return_tab if self.return_tab not in (None, "project") else "projects"
            self.return_tab = None
            if target == "projects" or not app.show_tab(target):
                self.select_sub_tab("configuration")
            return True
        if self.sub_tab == "configuration":
            focused: Any = app.focused
            fields: Any = self.configuration.query_one("#config-fields")
            raw: Any = self.configuration.query_one("#config-raw")
            if focused is fields or focused is raw:
                self.configuration.query_one("#config-sections").focus()
                return True
        return False

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette entries of the project screens.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        app: Any = self.jccs

        def show(sub_tab: str, then: Callable[[], Any] | None = None) -> None:
            app.show_tab("project", sub_tab, then=then)
        entries: list[PaletteEntry] = [
            PaletteEntry("Project: save the configuration", lambda: show("configuration", lambda: self.configuration.action_save()), "key ctrl+s"),
            PaletteEntry("Project: edit the global config.ini", lambda: show("configuration", lambda: self.edit_global()), "key f"),
            PaletteEntry("Project: set up with jccs init", lambda: show("init"), "Init wizard"),
            PaletteEntry("Project: new global preset", lambda: show("presets", lambda: self.presets_view.action_new_preset()), "key n"),
            PaletteEntry("Project: save configuration as preset", lambda: show("presets", lambda: self.save_as_preset()), "Presets editor"),
            PaletteEntry("Project: clean the generated state (--clean)", lambda: show("maintenance", lambda: self.maintenance_view.action_clean()), "key c"),
            PaletteEntry("Project: paths (--paths)", lambda: show("paths"), ""),
            PaletteEntry("Project: addons (jccs addons)", lambda: show("addons"), ""),
            PaletteEntry("Project: check the addons (addons --check)", lambda: show("addons", lambda: self.addons_view.action_check_all()), "key C"),
            PaletteEntry("Project: enable the selected addon ([addons] enable)", lambda: show("addons", lambda: self.addons_view.action_enable()), "key e"),
            PaletteEntry("Project: disable the selected addon", lambda: show("addons", lambda: self.addons_view.action_disable()), "key d"),
            PaletteEntry("Project: settings of the selected addon ([addon:<name>])", lambda: show("addons", lambda: self.addons_view.action_settings()), "key o"),
        ]
        return entries

    def edit_global(self) -> None:
        """
            Show the global file in Configuration.

            Returns
            ----------
            None
                Nothing.
        """
        if self.configuration.file_kind == FILE_PROJECT:
            self.configuration.action_switch_file()

    def save_as_preset(self) -> None:
        """
            `Save configuration as preset`: the preset editor with the sections of the project draft.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.configuration.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            self.jccs.toast("Open the project configuration first.", "warning")
            return
        self.presets_view.save_configuration_as_preset(draft.text)
