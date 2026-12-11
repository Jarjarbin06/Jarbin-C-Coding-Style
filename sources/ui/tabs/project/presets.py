import difflib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, DataTable, Input, Label, Static

from sources.constants import NO_PRESET
from sources.ui.backend.project import HookKind, InitAnswers, PresetRow, Problem, key_values, read_disk
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.dialogs import JccsModal
from sources.ui.modals.tools import DiffPreviewModal, Hunk
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.project.keys import PRESETS_KEYS
from sources.ui.text import home_relative, plural
from sources.ui.widgets.ini_editor import IniTextArea

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# View modes of the detail (`t` cycles, ui/08 section 6.1).
VIEW_MODES: tuple[str, ...] = ("file", "rendered", "diff")

# Titles of the view modes.
VIEW_TITLES: dict[str, str] = {"file": "Preset file", "rendered": "Rendered .jccs.ini", "diff": "Diff with current config"}

# Read-only tooltip of built-in presets (ui/08 section 6.1).
READ_ONLY_TEXT: str = "Built-in and addon presets are read-only; duplicate it as a global preset"

# Body of a new preset.
NEW_BODY: str = "[jccs]\nfail_on = major\n"

# Seconds after the last keystroke before the editor validates (ui/08 section 6.2).
EDITOR_DELAY: float = 0.3


def preset_text(name: str, description: str, extends: str, minimum: str, body: str) -> str:
    """
        Text of a preset file from the header form and the overlay body (plan 16 section 2.1).

        Parameters
        ----------
        name : str
            `name`.
        description : str
            `description` (several lines become indented continuation lines).
        extends : str
            `extends` ("" for none).
        minimum : str
            `min_jccs_version` ("" for none).
        body : str
            Overlay sections.

        Returns
        ----------
        str
            The file text.
    """
    lines: list[str] = ["[preset]", f"name = {name}"]
    parts: list[str] = [line.strip() for line in description.splitlines() if line.strip()] or [""]
    lines.append(f"description = {parts[0]}".rstrip())
    lines.extend(f"    {line}" for line in parts[1:])
    if extends:
        lines.append(f"extends = {extends}")
    if minimum:
        lines.append(f"min_jccs_version = {minimum}")
    return "\n".join(lines) + "\n\n" + body.strip("\n") + "\n"


def split_preset(text: str) -> tuple[dict[str, str], str]:
    """
        Header values and overlay body of a preset file text.

        Parameters
        ----------
        text : str
            The file text.

        Returns
        ----------
        tuple[dict[str, str], str]
            `[preset]` values, and the text after the `[preset]` section.
    """
    values: dict[str, str] = {key: value for key, (value, _) in key_values(text).get("preset", {}).items()}
    lines: list[str] = text.splitlines()
    start: int | None = None
    end: int = len(lines)
    for index, line in enumerate(lines):
        stripped: str = line.strip()
        if stripped == "[preset]":
            start = index
        elif start is not None and stripped.startswith("[") and stripped.endswith("]"):
            end = index
            break
    body: list[str] = lines[end:] if start is not None else lines
    return values, "\n".join(body).strip("\n") + "\n"


class PresetEditorModal(JccsModal):
    """
        Global preset editor (ui/08 section 6.2, UIP-14): the header form, the overlay sections in the raw INI editor,
        the problems of `load_preset_file` and `build_plan`, and the rendered `.jccs.ini`. Result: (name, text), or
        None when cancelled.
        (JccsModal -> PresetEditorModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [Binding("escape", "close", "Cancel", show=False), Binding("ctrl+s", "accept", "Save", show=False)]

    def __init__(self, title: str, values: dict[str, str], body: str, original: str | None, existing: list[PresetRow]) -> None:
        """
            Create the editor.

            Parameters
            ----------
            title : str
                Title.
            values : dict[str, str]
                Header values (name, description, extends, min_jccs_version).
            body : str
                Overlay sections.
            original : str | None
                Name of the edited preset, None for a new one.
            existing : list[PresetRow]
                Known presets (name checks, `extends` choices).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._values: dict[str, str] = values
        self._body: str = body
        self.original: str | None = original
        self.existing: list[PresetRow] = existing
        self.problems: list[Problem] = []
        self.rendered: str = ""
        self.validated: str | None = None
        self._timer: Timer | None = None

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
            Build the editor.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide", id="preset-editor"):
            yield Label(self._title, classes="dialog-title")
            with Horizontal(classes="preset-form"):
                yield Label("name", classes="preset-label")
                yield Input(self._values.get("name", ""), placeholder="my-preset", id="preset-name")
                yield Label("extends", classes="preset-label")
                yield Input(self._values.get("extends", ""), placeholder="epitech (optional)", id="preset-extends")
                yield Label("min version", classes="preset-label")
                yield Input(self._values.get("min_jccs_version", ""), placeholder="3.0.0 (optional)", id="preset-minimum")
            with Horizontal(classes="preset-form"):
                yield Label("description", classes="preset-label")
                yield Input(self._values.get("description", "").replace("\n", " "), placeholder="What the preset is for", id="preset-description")
            with Horizontal(id="preset-panes"):
                yield IniTextArea(self._body, id="preset-body")
                with VerticalScroll(id="preset-preview-scroll"):
                    yield Static("", markup=False, id="preset-preview")
            yield Static("", markup=False, id="preset-problems", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save preset (ctrl+s)", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the name and validate.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#preset-name", Input).focus()
        self.schedule()

    def text(self) -> str:
        """
            Text of the preset file.

            Returns
            ----------
            str
                The text.
        """
        return preset_text(self.query_one("#preset-name", Input).value.strip(), self.query_one("#preset-description", Input).value,
                           self.query_one("#preset-extends", Input).value.strip(), self.query_one("#preset-minimum", Input).value.strip(),
                           self.query_one("#preset-body", IniTextArea).text)

    def schedule(self) -> None:
        """
            Validate after EDITOR_DELAY.

            Returns
            ----------
            None
                Nothing.
        """
        if self._timer is not None:
            self._timer.stop()
        self._timer = self.set_timer(EDITOR_DELAY, self.validate)

    def validate(self) -> None:
        """
            Validation in a `read` job: name rules, `load_preset_file`, `build_plan` of the rendering.

            Returns
            ----------
            None
                Nothing.
        """
        name: str = self.query_one("#preset-name", Input).value.strip()
        text: str = self.text()
        backend: Any = self.jccs.backend.project
        original: str | None = self.original
        existing: list[PresetRow] = self.existing

        def done(job: Job) -> None:
            if not isinstance(job.result, tuple) or text != self.text():
                return
            self.problems, self.rendered = job.result
            self.validated = text
            problems: Static = self.query_one("#preset-problems", Static)
            problems.update("\n".join(problem.message for problem in self.problems) if self.problems else "Problems: none.")
            self.query_one("#preset-preview", Static).update(self.rendered or "No preview while the preset is invalid.")
            self.query_one("#confirm", Button).disabled = bool(self.problems)
            line: int | None = self.problems[0].line if self.problems else None
            header_lines: int = text.split("\n\n", 1)[0].count("\n") + 1
            body_line: int | None = line - header_lines - 1 if line is not None and line > header_lines + 1 else None
            self.query_one("#preset-body", IniTextArea).mark_problem(body_line)
        self.jccs.submit(JobSpec(JobKind.READ, "Validate preset", (), backend.body(lambda context: backend.validate_preset(name, text, original, existing)), on_done=done))

    @on(Input.Changed)
    @on(IniTextArea.Changed)
    def _changed(self, event: Any) -> None:
        """
            A field changed: validate again.

            Parameters
            ----------
            event : Any
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#confirm", Button).disabled = True
        self.schedule()

    def action_accept(self) -> None:
        """
            Save once the current text is validated without problem.

            Returns
            ----------
            None
                Nothing.
        """
        text: str = self.text()
        if self.validated != text or self.problems:
            self.jccs.notify("Fix the problems first.", severity="warning")
            return
        self.dismiss((self.query_one("#preset-name", Input).value.strip(), text))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Save or cancel.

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
        if event.button.id == "confirm":
            self.action_accept()
        else:
            self.dismiss(None)


class PresetsView(Vertical):
    """
        Project > Presets (ui/08 section 6): built-in and global presets with their file, rendering and diff; the
        global preset editor; applying a preset through the Init Review step (UIP-15).
        (Vertical -> PresetsView)

        Attributes
        ----------
        rows : list[PresetRow]
            Presets.
        mode : str
            View mode of the detail.
    """

    BINDINGS = textual_bindings(PRESETS_KEYS)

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
        super().__init__(id="project-presets", **kwargs)
        self.rows: list[PresetRow] = []
        self.mode: str = VIEW_MODES[0]
        self.loading: bool = False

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
            Build the view (ui/08 section 6.1).

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="presets-body"):
            with Vertical(id="presets-left"):
                yield DataTable(id="presets-table", cursor_type="row", zebra_stripes=True)
                yield Static("", markup=False, id="presets-where")
                yield Button("+ New preset (n)", id="presets-new", compact=True)
            with Vertical(id="presets-right"):
                yield Static("", markup=False, id="presets-header")
                yield Static("", markup=False, id="presets-mode")
                with VerticalScroll(id="presets-detail-scroll"):
                    yield Static("", markup=False, id="presets-detail")

    def on_mount(self) -> None:
        """
            Prepare the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#presets-table", DataTable)
        for title in ("Name", "Source", "Built on", "State"):
            table.add_column(title, key=title.lower())

    def default_focus(self) -> Widget:
        """
            The list.

            Returns
            ----------
            Widget
                The table.
        """
        return self.query_one("#presets-table", DataTable)

    def load(self) -> None:
        """
            Read the presets in a `read` job (`init --list-presets`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.loading:
            return
        self.loading = True
        backend: Any = self.jccs.backend.project

        def done(job: Job) -> None:
            self.loading = False
            if isinstance(job.result, list):
                self.rows = job.result
                self.render_all()
                pane: Any = self.jccs.pane("project")
                if hasattr(pane, "presets_changed"):
                    pane.presets_changed(self.rows)
        self.jccs.submit(JobSpec(JobKind.READ, "Presets", ("init", "--list-presets"), backend.body(lambda context: backend.presets()), on_done=done))

    def render_all(self) -> None:
        """
            Fill the table and the detail.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        table: DataTable[Any] = self.query_one("#presets-table", DataTable)
        cursor: int = table.cursor_row
        table.clear()
        for row in self.rows:
            table.add_row(*plain(row.name, row.source, ", ".join(row.chain[:-1]) or "-", row.state))
        if self.rows:
            table.move_cursor(row=min(max(cursor, 0), len(self.rows) - 1))
        directory: Path | None = self.jccs.backend.project.global_directory()
        where: str = home_relative(directory / "presets" / "<name>.ini", self.jccs.services.env) if directory is not None else "<global directory>/presets/<name>.ini"
        self.query_one("#presets-where", Static).update(f"Write your own presets in {where}. {NO_PRESET}: the built-in defaults.")
        self.render_detail()

    def selected(self) -> PresetRow | None:
        """
            Preset under the cursor.

            Returns
            ----------
            PresetRow | None
                The preset.
        """
        index: int = self.query_one("#presets-table", DataTable).cursor_row
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def render_detail(self) -> None:
        """
            Header and view of the selected preset.

            Returns
            ----------
            None
                Nothing.
        """
        row: PresetRow | None = self.selected()
        header: Static = self.query_one("#presets-header", Static)
        detail: Static = self.query_one("#presets-detail", Static)
        mode: Static = self.query_one("#presets-mode", Static)
        if row is None:
            header.update("")
            detail.update("")
            mode.update("")
            return
        lines: list[str] = [f"{row.name}  {row.source}  {home_relative(row.path, self.jccs.services.env)}"]
        lines.append(row.description or row.summary)
        if len(row.chain) > 1:
            lines.append(f"Built on: {', '.join(row.chain[:-1])}")
        if row.error:
            lines.append(f"invalid: {row.error}")
        if not row.editable:
            lines.append(READ_ONLY_TEXT + ".")
        header.update("\n".join(lines))
        symbols: Any = self.jccs.symbols
        mode.update("   ".join(f"{symbols['radio_on'] if name == self.mode else symbols['radio_off']} {VIEW_TITLES[name]}" for name in VIEW_MODES) + "   (t)")
        if self.mode == "file":
            detail.update(row.text)
        elif self.mode == "rendered":
            detail.update(row.rendered or "No rendering: the preset is invalid.")
        else:
            current: Path | None = self.current_config()
            if current is None:
                detail.update("Open a project to compare with its configuration.")
                return
            before: str = read_disk(current)[1] or ""
            diff: list[str] = list(difflib.unified_diff(before.splitlines(True), row.rendered.splitlines(True), "current .jccs.ini", f"preset {row.name}"))
            detail.update("".join(diff) or "Same as the current configuration.")

    def current_config(self) -> Path | None:
        """
            Configuration file of the open project.

            Returns
            ----------
            Path | None
                The file, None without a project.
        """
        session: Any = self.jccs.session
        return self.jccs.backend.project.config_path(session.root, session.config_file)[0] if session.root is not None else None

    @on(DataTable.RowHighlighted, "#presets-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Describe the highlighted preset.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.render_detail()

    @on(DataTable.RowSelected, "#presets-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter`: view the preset (focus the detail).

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
        self.action_view()

    @on(Button.Pressed, "#presets-new")
    def _new(self, event: Button.Pressed) -> None:
        """
            `+ New preset`.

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
        self.action_new_preset()

    def action_view(self) -> None:
        """
            `Enter`: scroll to the detail.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#presets-detail-scroll", VerticalScroll).focus()

    def action_view_mode(self) -> None:
        """
            `t`: preset file, rendered `.jccs.ini`, diff with the current configuration.

            Returns
            ----------
            None
                Nothing.
        """
        self.mode = VIEW_MODES[(VIEW_MODES.index(self.mode) + 1) % len(VIEW_MODES)]
        if self.mode == "diff" and self.jccs.session.root is None:
            self.mode = VIEW_MODES[0]
        self.render_detail()

    def _editor(self, title: str, values: dict[str, str], body: str, original: str | None) -> None:
        """
            Open the preset editor, then save after a diff (`config-write` job).

            Parameters
            ----------
            title : str
                Title.
            values : dict[str, str]
                Header values.
            body : str
                Overlay sections.
            original : str | None
                Edited preset (None for a new one).

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.backend.project.global_directory() is None:
            self.jccs.toast("No global directory: presets cannot be written. Set HOME or JCCS_GLOBAL_DIR.", "warning")
            return
        before: PresetRow | None = next((row for row in self.rows if row.name == original), None) if original is not None else None

        def answer(result: tuple[str, str] | None) -> None:
            if result is None:
                return
            name, text = result
            old_text: str = before.text if before is not None else ""
            lines: list[str] = [line.rstrip("\n") for line in difflib.unified_diff(old_text.splitlines(True), text.splitlines(True), f"a/{name}.ini", f"b/{name}.ini")]

            def write(accepted: set[int] | None) -> None:
                if accepted is None:
                    return
                if original is not None and name != original:
                    dependents: list[str] = [row.name for row in self.rows if original in row.chain[:-1]]
                    body_text: str = f"{name}.ini is written, then {original}.ini is removed."
                    if dependents:
                        body_text += "\n" + "\n".join(f"{dependent} extends {original} by name: it becomes invalid." for dependent in dependents)
                    self.jccs.confirm(f"Rename {original} to {name}?", body_text, "Rename", lambda: self._save(name, text, original), destructive=True)
                    return
                self._save(name, text, None)
            self.jccs.push_screen(DiffPreviewModal(f"Save the preset {name}", [Hunk(f"presets/{name}.ini", tuple(lines))], confirm="Save", per_hunk=False), write)
        self.jccs.push_screen(PresetEditorModal(title, values, body, original, self.rows), answer)

    def _save(self, name: str, text: str, old_name: str | None) -> None:
        """
            Write `<global>/presets/<name>.ini` in a `config-write` job.

            Parameters
            ----------
            name : str
                Name.
            text : str
                Text.
            old_name : str | None
                Previous name of a renamed preset.

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project

        def done(job: Job) -> None:
            if isinstance(job.result, Path):
                self.jccs.toast(f"Saved {home_relative(job.result, self.jccs.services.env)}")
            else:
                self.jccs.show_error("Cannot save the preset", job.output.text("stderr").strip() or str(job.error), log=True)
            self.load()
        self.jccs.submit(JobSpec(JobKind.CONFIG_WRITE, "Save preset", (), backend.body(lambda context: backend.save_preset(name, text, old_name)), on_done=done))

    def action_new_preset(self) -> None:
        """
            `n`: a new global preset.

            Returns
            ----------
            None
                Nothing.
        """
        self._editor("New global preset", {"name": "", "description": ""}, NEW_BODY, None)

    def action_duplicate(self) -> None:
        """
            `c`: duplicate the selected preset as a global preset.

            Returns
            ----------
            None
                Nothing.
        """
        row: PresetRow | None = self.selected()
        if row is None:
            return
        values, body = split_preset(row.text)
        values["name"] = f"{row.name}-copy"
        self._editor(f"Duplicate {row.name}", values, body, None)

    def action_edit(self) -> None:
        """
            `e`: edit a global preset (built-in presets are read-only).

            Returns
            ----------
            None
                Nothing.
        """
        row: PresetRow | None = self.selected()
        if row is None:
            return
        if not row.editable:
            self.jccs.toast(READ_ONLY_TEXT + " (c).", "warning")
            return
        values, body = split_preset(row.text)
        self._editor(f"Edit {row.name}", values, body, row.name)

    def save_configuration_as_preset(self, text: str) -> None:
        """
            `Save configuration as preset` (Configuration menu): the editor with the sections of the project file.

            Parameters
            ----------
            text : str
                Text of the configuration.

            Returns
            ----------
            None
                Nothing.
        """
        self._editor("Save configuration as preset", {"name": "", "description": ""}, text, None)

    def action_delete(self) -> None:
        """
            `d`: delete a global preset after a confirmation naming the presets built on it.

            Returns
            ----------
            None
                Nothing.
        """
        row: PresetRow | None = self.selected()
        if row is None:
            return
        if not row.editable:
            self.jccs.toast(READ_ONLY_TEXT + ".", "warning")
            return
        dependents: list[str] = [other.name for other in self.rows if row.name in other.chain[:-1]]
        body: str = (f"Presets built on it ({', '.join(dependents)}) become invalid. " if dependents else "") + \
            "Projects that used it are not changed (the preset was rendered into their file)."
        backend: Any = self.jccs.backend.project
        name: str = row.name

        def delete() -> None:
            def done(job: Job) -> None:
                if isinstance(job.result, Path):
                    self.jccs.toast(f"Deleted {home_relative(job.result, self.jccs.services.env)}")
                else:
                    self.jccs.show_error("Cannot delete the preset", job.output.text("stderr").strip() or str(job.error), log=True)
                self.load()
            self.jccs.submit(JobSpec(JobKind.CONFIG_WRITE, "Delete preset", (), backend.body(lambda context: backend.delete_preset(name)), on_done=done))
        self.jccs.confirm(f"Delete {home_relative(row.path, self.jccs.services.env)}?", body, "Delete preset", delete, destructive=True)

    def action_apply(self) -> None:
        """
            `A`: apply the preset to the open project through the Init Review step (UIP-15):
            `init -r <root> --preset <name> --force --no-gitignore --hooks none -y`.

            Returns
            ----------
            None
                Nothing.
        """
        row: PresetRow | None = self.selected()
        root: Path | None = self.jccs.session.root
        if row is None:
            return
        if root is None:
            self.jccs.toast("Open a project to apply a preset to it.", "warning")
            return
        if not row.valid:
            self.jccs.toast(f"{row.name} is invalid: {row.error}", "warning")
            return
        pane: Any = self.jccs.pane("project")
        pending: int = pane.pending_for(self.current_config()) if hasattr(pane, "pending_for") else 0
        if pending:
            self.jccs.toast(f"Save or revert the {plural(pending, 'unsaved change')} first.", "warning")
            return
        answers: InitAnswers = InitAnswers(root, row.name, True, HookKind.NONE, False, False, False)
        if hasattr(pane, "open_review"):
            pane.open_review(answers)

