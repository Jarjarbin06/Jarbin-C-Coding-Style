import difflib
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, DataTable, OptionList, Static
from textual.widgets.option_list import Option

from sources.constants import (
    CONFIG_SCOPE_GLOBAL,
    DISK_CHANGED,
    DISK_DELETED,
    DISK_SAME,
    DISK_UNREADABLE,
    EPITECH_LIMITS,
    FILE_PROJECT,
    MIGRATION_BANNER,
    NOT_SET_UP_KEY,
    RELOAD_PROJECT,
    RELOAD_REPORT,
)
from sources.ui.backend.core import MIGRATION_GUIDE, from_jccs_2
from sources.ui.backend.project import (
    FILES_SECTION,
    OVERRIDE_SECTION_PREFIX,
    PROJECT_CONFIG_VERSION,
    RULE_SECTION_PREFIX,
    ConfigDraft,
    FieldInfo,
    SaveResult,
    Validation,
    check_value,
    read_disk,
    text_hash,
)
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import ChoiceModal, ConfirmModal, InputModal
from sources.ui.modals.tools import DiffPreviewModal, FilePickerModal, Hunk
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.common import ListEditModal, TextModal, plain, shown_path
from sources.ui.tabs.project.keys import CONFIGURATION_KEYS
from sources.ui.text import plural, seconds
from sources.ui.widgets.ini_editor import IniTextArea

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Seconds after the last change before the file is validated (ui/08 section 4.6).
VALIDATION_DELAY: float = 0.3

# Kinds of the file selector (`f`).
FILE_GLOBAL: str = "global"

# Location prefix of a loader message (`<path>:<line>:`).
LOCATION: re.Pattern[str] = re.compile(r":(\d+):")

# Text of the absent project file (ui/08 section 4.1).
ABSENT_TEXT: str = "No configuration file. Set up the project (Init) or save to create it with these values."

# Text of the absent global file (ui/08 section 4.12).
ABSENT_GLOBAL_TEXT: str = "No config.ini: built-in defaults. The first save creates it (0600) in the global directory (0700)."


def split_items(text: str) -> list[str]:
    """
        Items of a list value as the loader splits them: one per line when it spans several lines, else
        comma-separated.

        Parameters
        ----------
        text : str
            The raw value.

        Returns
        ----------
        list[str]
            The items.
    """
    separator: str = "\n" if "\n" in text else ","
    return [item.strip() for item in text.split(separator) if item.strip()]


def _item_spec(spec: Any) -> Any:
    """
        Type of one item of a list value.

        Parameters
        ----------
        spec : Any
            ArgumentSpec of the list.

        Returns
        ----------
        Any
            ArgumentSpec of an item.
    """
    from dataclasses import replace

    return replace(spec, type=spec.item_type or type(spec.type)("str"), item_type=None, default=None)


class ConfigurationView(Vertical):
    """
        Project > Configuration (ui/08 section 4): structured and raw editor of the project file (or the `-c` file)
        and of the global `config.ini`, through one draft per file (UIP-04), validated by the loader (UIP-06) and
        saved after a whole-file diff (UIP-08).
        (Vertical -> ConfigurationView)

        Attributes
        ----------
        file_kind : str
            FILE_PROJECT or FILE_GLOBAL.
        draft : ConfigDraft | None
            Draft shown.
        section : str | None
            Section selected.
        disk : str
            Disk state of the draft file (DISK_SAME when nothing changed outside).
        saving : bool
            Whether a save job is queued or running.
    """

    BINDINGS = textual_bindings(CONFIGURATION_KEYS)

    def __init__(self, drafts: dict[Path, ConfigDraft], **kwargs: Any) -> None:
        """
            Create the view.

            Parameters
            ----------
            drafts : dict[Path, ConfigDraft]
                Drafts of the session, shared with the Rules tab (UIP-04).
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id="project-configuration", **kwargs)
        self.drafts: dict[Path, ConfigDraft] = drafts
        self.file_kind: str = FILE_PROJECT
        self.draft: ConfigDraft | None = None
        self.section: str | None = None
        self.disk: str = DISK_SAME
        self.saving: bool = False
        self.keep_editing: bool = False
        self._fields: list[FieldInfo] = []
        self._sections: list[str] = []
        self._timer: Timer | None = None
        self._validated: int = -1
        self._loading: Path | None = None
        self._save_after_validation: bool = False
        self._raw_sync: bool = False
        self._last_error_line: int | None = None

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
            Build the view (ui/08 section 4.3).

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="config-banner-bar"):
            yield Banner("", id="config-banner")
            yield Button("Compare", id="config-compare", compact=True)
            yield Button("Reload and discard", id="config-reload", compact=True)
            yield Button("Keep editing", id="config-keep", compact=True)
            yield Button("Open the migration guide", id="config-migration", compact=True)
        with Horizontal(id="config-toolbar"):
            yield Static("", markup=False, id="config-file")
            yield Button("Raw (t)", id="config-raw-button", compact=True)
            yield Button("-c file... (c)", id="config-c-button", compact=True)
            yield Static("", markup=False, id="config-pending")
            yield Button("Diff (v)", id="config-diff-button", compact=True)
            yield Button("Save (ctrl+s)", id="config-save-button", compact=True, variant="primary")
        yield Static("", markup=False, id="config-absent")
        with Horizontal(id="config-body"):
            with Vertical(id="config-left"):
                yield OptionList(id="config-sections")
                yield Button("+ Rule section (a)", id="config-add-rule", compact=True)
                yield Button("+ Override (o)", id="config-add-override", compact=True)
            with Vertical(id="config-right"):
                yield Static("", markup=False, id="config-section-title")
                yield DataTable(id="config-fields", cursor_type="row", zebra_stripes=True)
                yield Static("", markup=False, id="config-description")
            yield IniTextArea("", id="config-raw")
        yield Static("Problems: none", markup=False, id="config-problems")

    def on_mount(self) -> None:
        """
            Prepare the table and hide the raw editor.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#config-fields", DataTable)
        table.add_column("Key", key="key")
        table.add_column("Value", key="value")
        table.add_column("Default", key="default")
        table.add_column("Origin", key="origin")
        self.query_one("#config-raw", IniTextArea).display = False
        self.show_banner(None)

    def default_focus(self) -> Widget:
        """
            The section list (ui/08 section 4.3).

            Returns
            ----------
            Widget
                The list.
        """
        return self.query_one("#config-sections", OptionList)

    # ------------------------------------------------------------------ files

    def target(self) -> tuple[Path | None, str]:
        """
            File and scope the editor shows: the global file, else the `-c` file, else the project file. Without a
            project, the global file only (ui/08 section 3.1).

            Returns
            ----------
            tuple[Path | None, str]
                The file (None when none is available) and its scope.
        """
        backend: Any = self.jccs.backend.project
        session: Any = self.jccs.session
        if self.file_kind == FILE_PROJECT and (session.root is not None or session.config_file is not None):
            return backend.config_path(session.root, session.config_file)
        return backend.global_config_path(), CONFIG_SCOPE_GLOBAL

    def load(self) -> None:
        """
            Show the draft of the current file, starting it in a `read` job when it does not exist yet.

            Returns
            ----------
            None
                Nothing.
        """
        path, scope = self.target()
        if path is None:
            self.draft = None
            self.render_all()
            return
        draft: ConfigDraft | None = self.drafts.get(path)
        if draft is not None:
            self.draft = draft
            self.poll_disk()
            self.render_all()
            if draft.validated is None:
                self.schedule_validation(0.0)
            return
        if self._loading == path:
            return
        self._loading = path
        backend: Any = self.jccs.backend.project

        def done(job: Job) -> None:
            self._loading = None
            if isinstance(job.result, ConfigDraft):
                self.drafts.setdefault(path, job.result)
                if self.target()[0] == path:
                    self.draft = self.drafts[path]
                    self.disk = DISK_SAME
                    if self.jccs.session.config_error is not None and scope != CONFIG_SCOPE_GLOBAL:
                        self.draft.raw_mode = True
                    self.render_all()
                    self.schedule_validation(0.0)
        self.jccs.submit(JobSpec(JobKind.READ, f"Read {path.name}", (), backend.body(lambda context: backend.open_draft(path, scope)), on_done=done))

    # ------------------------------------------------------------------ display

    def render_all(self) -> None:
        """
            Redraw every part of the view.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        self.render_toolbar()
        self.render_sections()
        self.render_fields()
        self.render_raw()
        self.render_problems()
        self.render_banner()
        pane: Any = self.parent_pane()
        if pane is not None:
            pane.refresh_marks()

    def parent_pane(self) -> Any:
        """
            The Project pane holding the view.

            Returns
            ----------
            Any
                The pane, None before mounting.
        """
        try:
            return self.jccs.pane("project")
        except KeyError:
            return None

    def render_toolbar(self) -> None:
        """
            File selector, pending count and buttons.

            Returns
            ----------
            None
                Nothing.
        """
        symbols: Any = self.jccs.symbols
        session: Any = self.jccs.session
        project_label: str = "-c file" if session.config_file is not None else "Project"
        on, off = symbols["radio_on"], symbols["radio_off"]
        selector: str = f"File: {on if self.file_kind == FILE_PROJECT else off} {project_label}  {on if self.file_kind == FILE_GLOBAL else off} Global (f)"
        if self.jccs.global_info.directory is None:
            selector += "  (no global directory)"
        self.query_one("#config-file", Static).update(selector)
        draft: ConfigDraft | None = self.draft
        pending: int = draft.pending if draft is not None else 0
        text: str = plural(pending, "unsaved change") if pending else "no unsaved change"
        if self.saving:
            running: list[Job] = [job for job in self.jccs.jobs.running() if job.group is LockGroup.WRITE and job.state is JobState.RUNNING and job.title != "Save configuration"]
            text = f"Waiting for {running[0].title}" if running else "saving"
        self.query_one("#config-pending", Static).update(text)
        self.query_one("#config-raw-button", Button).label = "Structured (t)" if draft is not None and draft.raw_mode else "Raw (t)"
        save: Button = self.query_one("#config-save-button", Button)
        save.disabled = draft is None or bool(draft.problems) or self.read_only() is not None or self.saving
        absent: Static = self.query_one("#config-absent", Static)
        if draft is not None and draft.base_text is None:
            absent.update(ABSENT_GLOBAL_TEXT if draft.scope == CONFIG_SCOPE_GLOBAL else ABSENT_TEXT)
            absent.display = True
        elif draft is None:
            absent.update("No configuration file to edit: open a project, or set HOME or JCCS_GLOBAL_DIR for the global file.")
            absent.display = True
        else:
            absent.display = False

    def render_sections(self) -> None:
        """
            Section list: file order, then the fixed sections absent from the file (`not in the file`).

            Returns
            ----------
            None
                Nothing.
        """
        options: OptionList = self.query_one("#config-sections", OptionList)
        draft: ConfigDraft | None = self.draft
        options.clear_options()
        self._sections = []
        if draft is None:
            return
        override: int = 0
        for name, present in self.jccs.backend.project.sections(draft):
            label: str = f"[{name}]"
            if name.startswith(OVERRIDE_SECTION_PREFIX):
                override += 1
                label = f"{override}. {label}"
            if not present:
                label += "  not in the file"
            if draft.section_pending(name):
                label += "  *"
            options.add_option(Option(Text(label), id=name))
            self._sections.append(name)
        if self.section not in self._sections:
            self.section = self._sections[0] if self._sections else None
        if self.section is not None:
            options.highlighted = self._sections.index(self.section)

    def render_fields(self) -> None:
        """
            Fields of the selected section (ui/08 sections 4.4 and 4.5).

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#config-fields", DataTable)
        cursor: int = table.cursor_row
        table.clear()
        self._fields = []
        title: Static = self.query_one("#config-section-title", Static)
        draft: ConfigDraft | None = self.draft
        if draft is None or self.section is None:
            title.update("")
            return
        global_text: str | None = None
        if draft.scope != CONFIG_SCOPE_GLOBAL:
            global_path: Path | None = self.jccs.backend.project.global_config_path()
            global_draft: ConfigDraft | None = self.drafts.get(global_path) if global_path is not None else None
            global_text = global_draft.start_text if global_draft is not None else self._global_text(global_path)
        self._fields = self.jccs.backend.project.fields(draft, self.section, global_text)
        actions: list[str] = []
        if self.section.startswith(RULE_SECTION_PREFIX):
            actions = ["delete remove section"]
        elif self.section.startswith(OVERRIDE_SECTION_PREFIX):
            actions = ["alt+up/down move", "T test glob", "delete remove"]
        elif self.section == "limits":
            actions = ["L Epitech TA values"]
        elif self.section == "jccs" and draft.scope != CONFIG_SCOPE_GLOBAL and self._schema_below_current():
            actions = [f"U upgrade to schema {PROJECT_CONFIG_VERSION}"]
        title.update(f"[{self.section}]" + (f"   {'   '.join(actions)}" if actions else ""))
        for field in self._fields:
            marker: str = "*" if field.origin == "pending" else " "
            table.add_row(*plain(f"{marker}{field.key}", field.shown + ("  (read-only)" if field.read_only else ""), field.default or "not set", field.origin))
        if self._fields:
            table.move_cursor(row=min(max(cursor, 0), len(self._fields) - 1))
        self.render_description()

    def _schema_below_current(self) -> bool:
        """
            Whether the `[jccs] version` of the draft is below the current schema (an absent or unreadable value is).

            Returns
            ----------
            bool
                True when `U upgrade` applies.
        """
        for field in self._fields:
            if field.section == "jccs" and field.key == "version":
                raw: str = (field.raw or "").strip()
                return not (raw.isdigit() and int(raw) >= PROJECT_CONFIG_VERSION)
        return True

    def _global_text(self, path: Path | None) -> str | None:
        """
            Text of the global file (origin of personal keys), read once per draft render.

            Parameters
            ----------
            path : Path | None
                The file.

            Returns
            ----------
            str | None
                The text, None when absent.
        """
        if path is None:
            return None
        return read_disk(path)[1]

    def render_description(self) -> None:
        """
            Description of the highlighted field: the generic comment of the key, its error, its note.

            Returns
            ----------
            None
                Nothing.
        """
        description: Static = self.query_one("#config-description", Static)
        field: FieldInfo | None = self.selected_field()
        if field is None:
            description.update("")
            return
        lines: list[str] = [f"{field.key}: {field.description}"]
        if field.spec is not None and field.spec.choices:
            lines.append("One of: " + ", ".join(field.spec.choices) + ".")
        if field.error:
            lines.append(f"invalid: {field.error}")
        if field.note:
            lines.append(field.note)
        description.update("\n".join(lines))

    def render_raw(self) -> None:
        """
            Show the raw editor or the structured one.

            Returns
            ----------
            None
                Nothing.
        """
        raw: IniTextArea = self.query_one("#config-raw", IniTextArea)
        draft: ConfigDraft | None = self.draft
        on: bool = draft is not None and draft.raw_mode
        raw.display = on
        self.query_one("#config-left", Vertical).display = not on
        self.query_one("#config-right", Vertical).display = not on
        if on and draft is not None and raw.text != draft.text:
            self._raw_sync = True
            raw.load_text(draft.text)
            self._raw_sync = False

    def render_problems(self) -> None:
        """
            Problems strip (ui/08 section 4.6).

            Returns
            ----------
            None
                Nothing.
        """
        strip: Static = self.query_one("#config-problems", Static)
        draft: ConfigDraft | None = self.draft
        if draft is None:
            strip.update("")
            return
        if draft.problems:
            lines: list[str] = [f"Problem: {problem.message}" + (f"  (line {problem.line})" if problem.line else "") for problem in draft.problems]
            lines.append("First problem only: fix it to see the next. Save is disabled until it is fixed.")
            strip.update("\n".join(lines))
            strip.add_class("-problem")
        else:
            age: str = f" Binding checked {seconds(max(0.0, self.jccs.wall_clock() - draft.validated))} ago." if draft.validated is not None else ""
            strip.update(f"Problems: none. File valid.{age}" if draft.validated is not None else "Problems: checking...")
            strip.remove_class("-problem")
        raw: IniTextArea = self.query_one("#config-raw", IniTextArea)
        line: int | None = draft.problems[0].line if draft.problems else None
        if line != raw.problem_line:
            raw.mark_problem(line)

    def render_banner(self) -> None:
        """
            Banner of the lasting states (ui/08 sections 4.10, 4.12, 4.13, ui/10 E19).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        session: Any = self.jccs.session
        compare: bool = False
        if draft is None:
            self.show_banner(None)
            return
        if self.disk == DISK_CHANGED and not self.keep_editing:
            self.show_banner("Changed on disk since you started editing. Save is refused until you reload.", "warning", True)
            return
        if self.disk == DISK_CHANGED:
            self.show_banner("Changed on disk: save is refused until you reload.", "warning", True)
            return
        if self.disk == DISK_DELETED:
            self.show_banner(f"Deleted on disk: {shown_path(self.jccs, draft.path)}. Save recreates it after a confirmation.", "warning", compare)
            return
        if self.disk == DISK_UNREADABLE:
            self.show_banner(f"Cannot read {draft.path}: permission denied. Save is refused.", "error")
            return
        read_only: str | None = self.read_only()
        if read_only is not None:
            self.show_banner(read_only, "error")
            return
        if draft.scope != CONFIG_SCOPE_GLOBAL and from_jccs_2(session.config_error):
            self.show_banner(f"{MIGRATION_BANNER} {session.config_error}", "error", migration=True)
            return
        if draft.scope != CONFIG_SCOPE_GLOBAL and session.config_error is not None:
            self.show_banner(f"Configuration invalid: {session.config_error}. Fix it here or in your editor; jccs ui checks again on save.", "error")
            return
        if draft.scope == CONFIG_SCOPE_GLOBAL and self.jccs.global_info.config_problem:
            self.show_banner(f"Ignored by every command: {self.jccs.global_info.config_problem}", "error")
            return
        self.show_banner(None)

    def show_banner(self, text: str | None, severity: str = "warning", actions: bool = False, *, migration: bool = False) -> None:
        """
            Show or hide the banner and its buttons.

            Parameters
            ----------
            text : str | None
                Text, None to hide.
            severity : str
                Severity.
            actions : bool
                Whether Compare, Reload and Keep editing are shown.
            migration : bool
                Whether `Open the migration guide` is shown (ui/10 E139).

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#config-banner", Banner).show_text(text, severity)
        for name in ("#config-compare", "#config-reload", "#config-keep"):
            self.query_one(name, Button).display = actions
        self.query_one("#config-migration", Button).display = migration
        self.query_one("#config-banner-bar", Horizontal).display = bool(text)

    def open_migration_guide(self) -> None:
        """
            `Open the migration guide` of a JCCS 2.x configuration (ui/10 E139): the file is never rewritten.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.open_url(MIGRATION_GUIDE)
        self.jccs.toast(f"Opened {MIGRATION_GUIDE}")

    def read_only(self) -> str | None:
        """
            Why the file cannot be written (ui/08 section 4.13), None when it can.

            Returns
            ----------
            str | None
                The banner text.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return None
        path: Path = draft.path
        target: Path = path if path.exists() else next((parent for parent in path.parents if parent.exists()), path.parent)
        if not os.access(target, os.W_OK):
            return f"Read-only: {target} (permission denied)"
        return None

    def selected_field(self) -> FieldInfo | None:
        """
            Field under the cursor.

            Returns
            ----------
            FieldInfo | None
                The field.
        """
        table: DataTable[Any] = self.query_one("#config-fields", DataTable)
        index: int = table.cursor_row
        return self._fields[index] if 0 <= index < len(self._fields) else None

    # ------------------------------------------------------------------ events

    @on(OptionList.OptionHighlighted, "#config-sections")
    def _section_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        """
            Show the fields of the highlighted section.

            Parameters
            ----------
            event : OptionList.OptionHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if event.option.id is not None and event.option.id != self.section:
            self.section = event.option.id
            self.render_fields()

    @on(OptionList.OptionSelected, "#config-sections")
    def _section_selected(self, event: OptionList.OptionSelected) -> None:
        """
            `Enter` on a section: move to its fields.

            Parameters
            ----------
            event : OptionList.OptionSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.section = event.option.id
        self.render_fields()
        self.query_one("#config-fields", DataTable).focus()

    @on(DataTable.RowHighlighted, "#config-fields")
    def _field_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Describe the highlighted field.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.render_description()

    @on(DataTable.RowSelected, "#config-fields")
    def _field_selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` on a field: edit it.

            Parameters
            ----------
            event : DataTable.RowSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_edit_field()

    @on(IniTextArea.Changed, "#config-raw")
    def _raw_changed(self, event: IniTextArea.Changed) -> None:
        """
            Raw edits replace the draft text as one change (ui/08 section 4.8).

            Parameters
            ----------
            event : IniTextArea.Changed
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if self._raw_sync or draft is None or not draft.raw_mode:
            return
        if draft.replace_text(event.text_area.text, merge=True):
            self.changed(redraw=False)

    @on(Button.Pressed)
    def _button(self, event: Button.Pressed) -> None:
        """
            Buttons of the toolbar, the section list and the banner.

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
        actions: dict[str, Any] = {
            "config-raw-button": self.action_toggle_raw, "config-c-button": self.action_choose_file,
            "config-diff-button": self.action_diff, "config-save-button": self.action_save,
            "config-add-rule": self.action_add_rule, "config-add-override": self.action_add_override,
            "config-compare": self.compare_disk, "config-reload": self.reload_discard, "config-keep": self.keep,
            "config-migration": self.open_migration_guide,
        }
        action: Any = actions.get(event.button.id or "")
        if action is not None:
            action()

    # ------------------------------------------------------------------ changes and validation

    def changed(self, redraw: bool = True) -> None:
        """
            After a change of the draft: redraw, mark the sub-tab and validate after VALIDATION_DELAY.

            Parameters
            ----------
            redraw : bool
                Whether the whole view is redrawn (raw keystrokes only update the counters).

            Returns
            ----------
            None
                Nothing.
        """
        if redraw:
            self.render_all()
        else:
            self.render_toolbar()
            pane: Any = self.parent_pane()
            if pane is not None:
                pane.refresh_marks()
        self.schedule_validation()

    def schedule_validation(self, delay: float = VALIDATION_DELAY) -> None:
        """
            Validate the draft after a delay (debounce of ui/08 section 4.6).

            Parameters
            ----------
            delay : float
                Seconds.

            Returns
            ----------
            None
                Nothing.
        """
        self.call_later(self._start_timer, delay)

    def _start_timer(self, delay: float) -> None:
        """
            Start the validation timer from the message loop of the view (job callbacks run outside it).

            Parameters
            ----------
            delay : float
                Seconds.

            Returns
            ----------
            None
                Nothing.
        """
        if self._timer is not None:
            self._timer.stop()
        self._timer = self.set_timer(max(delay, 0.01), self.validate)

    def validate(self) -> None:
        """
            File and binding validation in a `read` job; a stale result is dropped (UI-05).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        backend: Any = self.jccs.backend.project
        generation: int = draft.generation
        path, scope, text, root = draft.path, draft.scope, draft.text, self.jccs.session.root

        def done(job: Job) -> None:
            result: Any = job.result
            if not isinstance(result, Validation) or result.generation != draft.generation:
                return
            draft.problems = result.problems
            draft.validated = result.finished
            self._validated = result.generation
            if draft is self.draft:
                self.render_problems()
                self.render_toolbar()
                if self._save_after_validation:
                    self._save_after_validation = False
                    self.action_save()
        self.jccs.submit(JobSpec(JobKind.READ, "Validate configuration", (), backend.body(lambda context: backend.validate(path, scope, text, root, generation)), on_done=done))

    # ------------------------------------------------------------------ external changes

    def poll_disk(self) -> None:
        """
            Compare the file with the hash the draft started from (ui/08 section 4.10, UIP-09): on focus, every 2 s
            while shown, before each save.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        state, text = read_disk(draft.path)
        before: str = self.disk
        if state == DISK_UNREADABLE:
            self.disk = DISK_UNREADABLE
        elif text_hash(text) == draft.base_hash:
            self.disk = DISK_SAME
            self.keep_editing = False
        elif draft.pending == 0:
            draft.restart(text)
            self.disk = DISK_SAME
            if text is not None:
                self.jccs.toast(f"Reloaded {shown_path(self.jccs, draft.path)} (changed on disk)")
            self.render_all()
            self.schedule_validation(0.0)
            return
        else:
            self.disk = DISK_DELETED if state == DISK_DELETED else DISK_CHANGED
        if before != self.disk:
            if self.disk == DISK_UNREADABLE:
                self.jccs.show_error("Cannot read the configuration", f"Cannot read {draft.path}: permission denied.", "Give jccs read access to the file.")
            self.render_banner()
            self.render_toolbar()

    def compare_disk(self) -> None:
        """
            `Compare`: diff of the disk text against the text the draft started from.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        text: str | None = read_disk(draft.path)[1]
        lines: list[str] = list(difflib.unified_diff(draft.start_text.splitlines(True), (text or "").splitlines(True), "started from", "on disk"))
        self.jccs.push_screen(TextModal(f"{shown_path(self.jccs, draft.path)}: changes made on disk", "".join(lines) or "No difference."))

    def reload_discard(self) -> None:
        """
            `Reload and discard`: after a confirmation, the draft restarts from the disk text.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return

        def reload() -> None:
            draft.restart(read_disk(draft.path)[1])
            self.disk = DISK_SAME
            self.keep_editing = False
            self.render_all()
            self.schedule_validation(0.0)
        self.jccs.confirm(f"Discard {plural(draft.pending, 'unsaved change')} and reload?", "The file on disk replaces your changes.", "Reload and discard", reload, destructive=True)

    def keep(self) -> None:
        """
            `Keep editing`: hide the actions; save stays refused until a reload.

            Returns
            ----------
            None
                Nothing.
        """
        self.keep_editing = True
        self.render_banner()

    # ------------------------------------------------------------------ actions

    def action_save(self) -> None:
        """
            `Ctrl+S`: clean validation, then the whole-file diff, then a `config-write` job (ui/08 section 4.9).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        self.poll_disk()
        if draft.pending == 0 and draft.base_text is not None:
            self.jccs.toast("Nothing to save.")
            return
        reason: str | None = self.read_only()
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return
        if self.disk in (DISK_CHANGED, DISK_UNREADABLE):
            self.jccs.toast("The file changed on disk: reload it first (Reload and discard).", "warning")
            return
        if self._validated != draft.generation:
            self._save_after_validation = True
            self.validate()
            return
        if draft.problems:
            self.jccs.toast(f"Fix the problem first: {draft.problems[0].message}", "warning")
            return
        if self.disk == DISK_DELETED:
            self.jccs.confirm(f"Recreate {shown_path(self.jccs, draft.path)}?", "The file was deleted on disk; saving writes it again with the draft.", "Recreate", self._recreate)
            return
        self._preview_and_save()

    def _recreate(self) -> None:
        """
            Save a draft whose file was deleted on disk.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        changes: list[tuple[str, str]] = list(draft.changes)
        text: str = draft.text
        draft.base_text = None
        draft.changes = changes or [("recreate", draft.template)]
        draft.text = text
        self.disk = DISK_SAME
        self._preview_and_save()

    def _preview_and_save(self) -> None:
        """
            Whole-file diff (UIP-08), then the save job.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        lines: list[str] = draft.diff() if draft.base_text is not None else [f"+{line}" for line in draft.text.splitlines()]

        def answer(accepted: set[int] | None) -> None:
            if accepted is not None:
                self._save_job(draft)
        self.jccs.push_screen(DiffPreviewModal(f"Save {shown_path(self.jccs, draft.path)} ({plural(len(draft.changes), 'change')})",
                                               [Hunk(shown_path(self.jccs, draft.path), tuple(lines))], confirm="Save", per_hunk=False), answer)

    def _save_job(self, draft: ConfigDraft, after: Callable[[], None] | None = None) -> None:
        """
            Submit the `config-write` job of a draft.

            Parameters
            ----------
            draft : ConfigDraft
                The draft.
            after : Callable[[], None] | None
                Called once the file is written.

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project
        path, scope, text, base_hash, root = draft.path, draft.scope, draft.text, draft.base_hash, self.jccs.session.root
        count: int = len(draft.changes)
        reloads: frozenset[str] = frozenset({RELOAD_PROJECT}) if scope == CONFIG_SCOPE_GLOBAL else frozenset({RELOAD_PROJECT, RELOAD_REPORT})
        self.saving = True
        self.render_toolbar()

        def done(job: Job) -> None:
            self.saving = False
            result: Any = job.result
            if isinstance(result, SaveResult) and result.conflict:
                def answer(reload: bool | None) -> None:
                    if reload:
                        draft.restart(read_disk(draft.path)[1])
                        self.disk = DISK_SAME
                        self.render_all()
                        self.schedule_validation(0.0)
                self.jccs.push_screen(ConfirmModal("The configuration changed on disk: reload it and apply your changes again?",
                                                   "Nothing was written. Reload replaces your changes with the file on disk.", "Reload"), answer)
                self.render_all()
                return
            if not isinstance(result, SaveResult):
                message: str = job.output.text("stderr").strip() or (str(job.error) if job.error is not None else "The file was not written.")
                self.jccs.show_error(f"Cannot save {shown_path(self.jccs, path)}", message, "The file was restored; your changes are kept in the editor.", log=True)
                self.render_all()
                return
            draft.restart(result.text)
            self.disk = DISK_SAME
            if scope == CONFIG_SCOPE_GLOBAL:
                self.jccs.global_info = self.jccs.backend.core.global_info()
            elif self.jccs.session.extra.get(NOT_SET_UP_KEY):
                self.jccs.session.extra.pop(NOT_SET_UP_KEY, None)
            self.jccs.toast(f"{shown_path(self.jccs, path)} saved ({plural(count, 'change')})")
            self.render_all()
            self.schedule_validation(0.0)
            if after is not None:
                after()
        self.jccs.submit(JobSpec(JobKind.CONFIG_WRITE, "Save configuration", (), backend.body(lambda context: backend.save_config(path, scope, text, base_hash, root)),
                                 cwd=root, on_done=done, reloads=reloads))

    def propose_change(self, path: Path, scope: str, description: str, change: Callable[[ConfigDraft], bool], *,
                       title: str = "", after: Callable[[], None] | None = None) -> bool:
        """
            A configuration change made from another view (Project > Addons, Rules > Catalogue): recorded as a pending
            change of the session draft of the file (UIP-04), validated by the loader of the command line (with the
            enabled addons bound), then shown as the whole-file diff (UIP-08) and written by the save path of this
            view. An invalid change is undone; Cancel keeps it pending in Configuration (Ctrl+S saves it, Revert drops
            it). Other unsaved changes of the same draft are in the diff and saved with it.

            Parameters
            ----------
            path : Path
                Configuration file.
            scope : str
                SCOPE_PROJECT, SCOPE_CONFIG_ARGUMENT or CONFIG_SCOPE_GLOBAL.
            description : str
                What changes (undo history, diff title).
            change : Callable[[ConfigDraft], bool]
                Applies the change to the draft; False when it changes nothing.
            title : str
                Title of the diff preview (default: `description`).
            after : Callable[[], None] | None
                Called once the file is written.

            Returns
            ----------
            bool
                Whether a change was recorded.
        """
        draft: ConfigDraft | None = self.drafts.get(path)
        if draft is None:
            draft = self.jccs.backend.project.open_draft(path, scope)
            self.drafts[path] = draft
        state, text = read_disk(path)
        if draft.pending == 0 and state != DISK_UNREADABLE and text != draft.base_text:
            draft.restart(text)
        target: Path = path if path.exists() else next((parent for parent in path.parents if parent.exists()), path.parent)
        if not os.access(target, os.W_OK):
            self.jccs.toast(f"Read-only: {target} (permission denied)", "warning")
            return False
        others: int = draft.pending
        if not change(draft):
            self.jccs.toast(f"{description}: nothing to change.")
            return False
        if draft is self.draft:
            self.render_all()
        pane: Any = self.parent_pane()
        if pane is not None:
            pane.refresh_marks()
        backend: Any = self.jccs.backend.project
        generation: int = draft.generation
        text, root = draft.text, self.jccs.session.root
        shown: str = shown_path(self.jccs, path)

        def validated(job: Job) -> None:
            result: Any = job.result
            if not isinstance(result, Validation) or result.generation != draft.generation or generation != draft.generation:
                return
            draft.problems = result.problems
            draft.validated = result.finished
            if result.problems:
                draft.undo()
                draft.problems = ()
                if draft is self.draft:
                    self.render_all()
                if pane is not None:
                    pane.refresh_marks()
                self.jccs.show_error(f"{description}: refused", result.problems[0].message, f"{shown} was not changed.")
                return
            lines: list[str] = draft.diff() if draft.base_text is not None else [f"+{line}" for line in draft.text.splitlines()]
            heading: str = title or description
            if others:
                heading += f" (+{plural(others, 'other unsaved change')})"

            def answer(accepted: set[int] | None) -> None:
                if accepted is not None:
                    self._save_job(draft, after)
                else:
                    self.jccs.toast(f"{description}: kept as an unsaved change of Project > Configuration (Ctrl+S saves it, u reverts it).")
                    if draft is self.draft:
                        self.render_all()
            self.jccs.push_screen(DiffPreviewModal(f"{heading}: {shown}", [Hunk(shown, tuple(lines))], confirm="Save", per_hunk=False), answer)
        self.jccs.submit(JobSpec(JobKind.READ, "Validate configuration", (), backend.body(lambda context: backend.validate(path, scope, text, root, generation)),
                                 on_done=validated))
        return True

    def action_revert(self) -> None:
        """
            `u`: discard the unsaved changes after a confirmation (`Enter` cancels, UIN-07).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.pending == 0:
            self.jccs.toast("No unsaved change.")
            return

        def revert() -> None:
            draft.restart(read_disk(draft.path)[1])
            self.disk = DISK_SAME
            self.render_all()
            self.schedule_validation(0.0)
        self.jccs.confirm(f"Discard {plural(draft.pending, 'unsaved change')}?", "The editor goes back to the file on disk.", "Discard", revert, destructive=True)

    def action_toggle_raw(self) -> None:
        """
            `t`: raw or structured editor; a syntax error keeps raw mode (UIP-07).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        if draft.raw_mode:
            error: str | None = self.jccs.backend.project.syntax_error(draft.text)
            if error is not None:
                self.jccs.toast(f"Fix the syntax error to use the structured editor: {error}", "warning")
                return
            draft.raw_mode = False
            self.render_all()
            self.query_one("#config-sections", OptionList).focus()
            return
        draft.raw_mode = True
        self.render_all()
        raw: IniTextArea = self.query_one("#config-raw", IniTextArea)
        raw.focus()
        if draft.problems and draft.problems[0].line:
            raw.go_to_line(draft.problems[0].line)

    def action_diff(self) -> None:
        """
            `v`: diff of the whole file; `Save` in the modal saves.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        if draft.pending == 0:
            self.jccs.toast("No unsaved change.")
            return
        self.action_save()

    def action_switch_file(self) -> None:
        """
            `f`: project or global file (UIP-11).

            Returns
            ----------
            None
                Nothing.
        """
        if self.file_kind == FILE_PROJECT:
            if self.jccs.global_info.directory is None:
                self.jccs.toast("No global directory: set HOME or JCCS_GLOBAL_DIR to edit config.ini.", "warning")
                return
            self.file_kind = FILE_GLOBAL
        else:
            if self.jccs.session.root is None and self.jccs.session.config_file is None:
                self.jccs.toast("Open a project to edit its configuration.", "warning")
                return
            self.file_kind = FILE_PROJECT
        self.section = None
        self.load()

    def action_choose_file(self) -> None:
        """
            `c`: another configuration file for the session, as `jccs ui -c` (ui/08 section 4.11, UIP-10).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            self.jccs.toast("Open a project first: -c applies to the checks of a project.", "warning")
            return

        def answer(value: Path | None) -> None:
            if value is None:
                return
            try:
                path: Path = self.jccs.backend.project.resolve_config_file(value)
            except Exception as error:
                self.jccs.show_error("Cannot use this configuration", str(error), "Choose a .ini file, or a directory holding jccs.ini or .JCCS/jccs.ini.")
                return
            self.use_config_file(path.resolve())
        self.jccs.push_screen(FilePickerModal("Configuration file (-c)", root, must_exist=True, confirm="Use"), answer)

    def use_config_file(self, path: Path | None) -> None:
        """
            Use a `-c` file (None: the project file again) for the session; kept per project in `state.json`.

            Parameters
            ----------
            path : Path | None
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        app: Any = self.jccs
        app.session.config_file = path
        if app.session.root is not None:
            saved: dict[str, Any] = app.state.project(app.session.root)
            if path is None:
                saved.pop("config_file", None)
            else:
                saved["config_file"] = str(path)
            app.state.save()
        self.file_kind = FILE_PROJECT
        self.section = None
        app.toast(f"Configuration: {shown_path(app, path)} (-c, project file not read)" if path is not None else "Configuration: the project file")
        app.reload({RELOAD_PROJECT, RELOAD_REPORT})
        self.load()

    def action_project_file(self) -> None:
        """
            `C`: `Use the project file` (back to discovery).

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.session.config_file is None:
            self.jccs.toast("The project file is already used.")
            return
        self.use_config_file(None)

    def action_undo(self) -> None:
        """
            `Alt+Z`: undo the last change of the draft.

            Returns
            ----------
            None
                Nothing.
        """
        if self.draft is not None and self.draft.undo():
            self.changed()

    def action_redo(self) -> None:
        """
            `Alt+Shift+Z`: redo.

            Returns
            ----------
            None
                Nothing.
        """
        if self.draft is not None and self.draft.redo():
            self.changed()

    def action_edit_field(self) -> None:
        """
            `Enter` on a field: the editor of its type (select, switch, list, number, text).

            Returns
            ----------
            None
                Nothing.
        """
        field: FieldInfo | None = self.selected_field()
        draft: ConfigDraft | None = self.draft
        if field is None or draft is None:
            return
        if field.read_only:
            self.jccs.toast(f"Press U to upgrade the schema ({field.note})." if field.note else "The version changes with U (upgrade).", "warning")
            return
        spec: Any = field.spec
        current: str = field.raw or ""

        def apply(value: Any) -> None:
            if value is None:
                return
            if value == "" or value == []:
                changed: bool = draft.unset(field.section, field.key)
            else:
                changed = draft.set_value(field.section, field.key, value)
            if changed:
                self.changed()
        kind: str = spec.type.value if spec is not None else "text"
        if kind in ("enum", "bool"):
            values: list[str] = list(spec.choices) if kind == "enum" else ["true", "false"]
            self.jccs.push_screen(ChoiceModal(f"[{field.section}] {field.key}", [(value, value) for value in values] + [("", "not set")], current or None), apply)
        elif kind == "list":
            item: Any = _item_spec(spec)
            self.jccs.push_screen(ListEditModal(f"[{field.section}] {field.key}", split_items(current), lambda value: check_value(item, value), spec.description), apply)
        else:
            validate: Any = (lambda value: check_value(spec, value) or None) if spec is not None else None
            self.jccs.push_screen(InputModal(f"[{field.section}] {field.key}", field.description, current, validate=validate,
                                             placeholder=f"not set: {field.default or 'empty'}", confirm="Set"), apply)

    def action_unset_field(self) -> None:
        """
            `Delete`: unset the field (writes `key =`, CFG-10), or remove the selected section from the section list.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None:
            return
        if self.jccs.focused is self.query_one("#config-sections", OptionList):
            self.remove_section()
            return
        field: FieldInfo | None = self.selected_field()
        if field is None or field.read_only:
            return
        if draft.unset(field.section, field.key):
            self.changed()

    def remove_section(self) -> None:
        """
            Remove a rule or override section after a confirmation.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        section: str | None = self.section
        if draft is None or section is None:
            return
        if not section.startswith((RULE_SECTION_PREFIX, OVERRIDE_SECTION_PREFIX)):
            self.jccs.toast("Fixed sections stay: unset their keys instead.", "warning")
            return

        def remove() -> None:
            if draft.remove_section(section):
                self.section = None
                self.changed()
        self.jccs.confirm(f"Remove [{section}]?", "Its keys and comments are removed from the draft (nothing is written before Save).", "Remove section", remove, destructive=True)

    def action_add_rule(self) -> None:
        """
            `+ Rule section`: a rule of the catalogue; a rule that has a section selects it (ui/08 section 4.4).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            self.jccs.toast("Rule sections belong to the project file.", "warning")
            return
        backend: Any = self.jccs.backend.project

        def validate(value: str) -> str | None:
            return None if backend.rule(value.strip()) is not None else f"Unknown rule '{value.strip()}': give a rule id, code or alias (jccs rule --list)."

        def answer(value: str | None) -> None:
            if not value:
                return
            rule: Any = backend.rule(value.strip())
            names: set[str] = {rule.id, rule.code, *rule.aliases}
            existing: str | None = next((name for name in self._sections if name.startswith(RULE_SECTION_PREFIX) and name[len(RULE_SECTION_PREFIX):] in names), None)
            if existing is not None:
                self.section = existing
                self.render_all()
                return
            section: str = f"{RULE_SECTION_PREFIX}{rule.id}"
            draft.add_section(section)
            self.section = section
            self.changed()
        self.jccs.push_screen(InputModal("Rule section", "Rule (id, code or alias)", validate=validate, placeholder="C-F4", confirm="Add"), answer)

    def action_add_override(self) -> None:
        """
            `+ Override`: a glob, appended last because the last matching override wins (plan 05 section 4.5).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            self.jccs.toast("Overrides belong to the project file.", "warning")
            return

        def validate(value: str) -> str | None:
            value = value.strip()
            if not value:
                return "Give a glob, for example tests/**."
            if "[" in value or "]" in value:
                return "A section name cannot hold [ or ]."
            if f"{OVERRIDE_SECTION_PREFIX}{value}" in self._sections:
                return "This override exists already."
            return None

        def answer(value: str | None) -> None:
            if not value:
                return
            section: str = f"{OVERRIDE_SECTION_PREFIX}{value.strip()}"
            draft.add_section(section)
            self.section = section
            self.changed()
        self.jccs.push_screen(InputModal("Override", "Glob of the files (see docs/reference/configuration-file.md)", validate=validate, placeholder="tests/**", confirm="Add"), answer)

    def action_add_files(self) -> None:
        """
            `l`: a `[files]` entry, a glob then its language or kind from the values the run knows (plan 36,
            POLISH-13); an existing glob gets its new value.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            self.jccs.toast("[files] belongs to the project file.", "warning")
            return
        backend: Any = self.jccs.backend.project

        def validate(value: str) -> str | None:
            value = value.strip()
            if not value:
                return "Give a glob, for example *.inc."
            if any(character in value for character in "=:[];#"):
                return "A [files] glob cannot hold = : [ ] ; or #."
            return None

        def choose(glob: str | None) -> None:
            if not glob:
                return
            glob = glob.strip()

            def apply(value: str | None) -> None:
                if not value:
                    return
                if draft.set_value(FILES_SECTION, glob, value):
                    self.section = FILES_SECTION
                    self.changed()
            values: list[tuple[str, str]] = [(value, value) for value in backend.files_values()]
            self.jccs.push_screen(ChoiceModal(f"[{FILES_SECTION}] {glob}", values, None), apply)
        self.jccs.push_screen(InputModal("[files] glob", "Files whose language JCCS cannot tell, or should not check", validate=validate,
                                         placeholder="*.inc", confirm="Next"), choose)

    def _move(self, step: int) -> None:
        """
            Move the selected override.

            Parameters
            ----------
            step : int
                -1 or 1.

            Returns
            ----------
            None
                Nothing.
        """
        if self.draft is not None and self.section is not None and self.section.startswith(OVERRIDE_SECTION_PREFIX):
            if self.draft.move_section(self.section, step):
                self.changed()

    def action_move_up(self) -> None:
        """
            `Alt+Up`: move the override up.

            Returns
            ----------
            None
                Nothing.
        """
        self._move(-1)

    def action_move_down(self) -> None:
        """
            `Alt+Down`: move the override down.

            Returns
            ----------
            None
                Nothing.
        """
        self._move(1)

    def action_test_glob(self) -> None:
        """
            `T`: files of the last check that the override glob matches (LIMIT: no new walk).

            Returns
            ----------
            None
                Nothing.
        """
        section: str | None = self.section
        if section is None or not section.startswith(OVERRIDE_SECTION_PREFIX):
            self.jccs.toast("Select an override section first.", "warning")
            return
        report: Any = self.jccs.session.analysed or self.jccs.session.report
        if report is None:
            self.jccs.toast("Run a check first: Test glob uses the files of the last check.", "warning")
            return
        pattern: str = section[len(OVERRIDE_SECTION_PREFIX):]
        files: list[str] = self.jccs.backend.project.test_glob(pattern, sorted(report.project.files))
        if not files:
            self.jccs.toast(f"0 files match {pattern}.", "warning")
            return
        self.jccs.push_screen(TextModal(f"{plural(len(files), 'file')} match {pattern}", "\n".join(files)))

    def action_limits_values(self) -> None:
        """
            `L`: `Epitech TA values` in `[limits]` (Epitech TA, 0, 0, 3).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            return
        if draft.set_many("limits", list(EPITECH_LIMITS), "[limits] Epitech TA values"):
            self.section = "limits"
            self.changed()

    def action_upgrade(self) -> None:
        """
            `U`: `Upgrade to <n>` as a pending change of `[jccs] version` (ui/08 section 4.7).

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        if draft is None or draft.scope == CONFIG_SCOPE_GLOBAL:
            return
        if draft.set_value("jccs", "version", str(PROJECT_CONFIG_VERSION)):
            self.jccs.toast(f"Version {PROJECT_CONFIG_VERSION} pending: JCCS older than 3.0.0 refuses a schema {PROJECT_CONFIG_VERSION} file.")
            self.changed()
        else:
            self.jccs.toast(f"The file already uses schema {PROJECT_CONFIG_VERSION}.")

    def action_open_editor(self) -> None:
        """
            `e`: open the file in `$VISUAL` or `$EDITOR` (UI-16); the external change detection reloads it.

            Returns
            ----------
            None
                Nothing.
        """
        draft: ConfigDraft | None = self.draft
        env: Any = self.jccs.services.env
        editor: str = env.get("VISUAL") or env.get("EDITOR") or ""
        if draft is None or not draft.path.exists():
            self.jccs.toast("The file does not exist yet: save it first.", "warning")
            return
        if not editor:
            self.jccs.toast("Set $VISUAL or $EDITOR to open files in your editor.", "warning")
            return
        with self.jccs.suspend():
            subprocess.run([*editor.split(), str(draft.path)], check=False)
        self.poll_disk()
        if self.jccs.session.config_error is not None:
            self.jccs.reload_project()

    def go_to_problem(self, line: int | None) -> None:
        """
            Raw mode at a line (invalid configuration, `Go to line`).

            Parameters
            ----------
            line : int | None
                1-based line.

            Returns
            ----------
            None
                Nothing.
        """
        if self.draft is None:
            return
        self.draft.raw_mode = True
        self.render_all()
        if line is not None:
            self.query_one("#config-raw", IniTextArea).go_to_line(line)

    def error_line(self) -> int | None:
        """
            Line of the configuration error of the session.

            Returns
            ----------
            int | None
                The line.
        """
        error: str | None = self.jccs.session.config_error
        match: re.Match[str] | None = LOCATION.search(error or "")
        return int(match.group(1)) if match is not None else None

