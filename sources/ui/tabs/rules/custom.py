from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from rich.text import Text
from textual import on
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, Label, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from sources.constants import PROJECT_PACKAGE, RULE_FILE_KEY_LINE, RULES_LOADING
from sources.ui.backend.rules import CustomFile, FileOutcome, RulesModel, Validation, project_path, unified_diff
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.modals.tools import Hunk
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.rules.common import rules_pane, theme_style
from sources.ui.tabs.rules.keys import KEYS
from sources.ui.tabs.rules.modals import SettingsDiffModal
from sources.ui.widgets.rule_file_area import RuleFileArea


# Seconds after the last keystroke before the rule loads (ui/06 section 8.5, UIR-10).
LOAD_DELAY: float = 0.3

# Seconds after the last keystroke before the examples run.
EXAMPLES_DELAY: float = 0.8

# Examples slower than this stop running live for the file (F9 and save still run them).
SLOW_EXAMPLES: float = 2.0

# Empty state of the sub-tab (ui/06 section 11).
NO_CUSTOM_RULE: str = "No custom rule yet. n creates one, I imports a file, D duplicates a rule."

# Banner of a built-in rule file (ui/06 section 8.1).
BUILTIN_BANNER: str = "Built-in rule file, read-only. D duplicates it as a custom rule."


@dataclass
class Buffer:
    """
        One rule file open in the editor (ui/06 section 8.4).
        (dataclass)

        Attributes
        ----------
        path : Path
            The file.
        text : str
            Buffer text.
        disk_text : str
            Text on disk when read (or the last save).
        disk_digest : str | None
            SHA-256 of that text, None for a file not written yet.
        read_only : bool
            Built-in rule file.
        validation : Validation | None
            Last validation.
        validated_at : float
            Clock time of that validation.
        validating : bool
            Whether a validation job runs.
        slow : bool
            Whether the examples are too slow to run live.
        generation : int
            Edit number (stale results are dropped, plan 17 UI-05).
        changed_on_disk : str | None
            Text found on disk while the buffer was modified (banner Load disk version / Keep mine).
        validated_generation : int
            Edit number of the last validation shown.
    """

    path: Path
    text: str
    disk_text: str
    disk_digest: str | None
    read_only: bool = False
    validation: Validation | None = None
    validated_at: float = 0.0
    validating: bool = False
    slow: bool = False
    generation: int = 0
    changed_on_disk: str | None = None
    validated_generation: int = -1

    @property
    def modified(self) -> bool:
        """
            Whether the buffer differs from the disk.

            Returns
            ----------
            bool
                True when modified.
        """
        return not self.read_only and (self.text != self.disk_text or self.disk_digest is None)


class CustomView(Horizontal):
    """
        Custom sub-tab (ui/06 section 8): the custom rule files of the project and the rule file editor with live
        validation; built-in files open read-only.
        (Horizontal -> CustomView)
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules.custom"))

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
        super().__init__(**kwargs)
        self.buffers: dict[str, Buffer] = {}
        self.current: str | None = None
        self.list_forced: bool | None = None
        self._validation_timers: list[Any] = []
        self._vocabulary: dict[str, tuple[str, ...]] | None = None
        self._key_help: dict[str, str] | None = None

    def compose(self) -> Any:
        """
            Build the view: file list on the left, editor on the right.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(id="rules-custom-list"):
            yield Label("Custom rules", id="rules-custom-count")
            yield Static("", id="rules-custom-directory")
            yield OptionList(id="rules-custom-files")
            with Horizontal(id="rules-custom-buttons"):
                yield Button("+ New", id="rules-custom-new", compact=True)
                yield Button("Import", id="rules-custom-import", compact=True)
                yield Button("Validate a file...", id="rules-custom-validate", compact=True)
            yield Static("Built-in (read-only)\n  Duplicate one with D\n  from the Catalogue.", id="rules-custom-builtin-help")
        with Vertical(id="rules-custom-editor"):
            yield Static("", id="rules-custom-header")
            with Horizontal(id="rules-custom-disk", classes="banner -warning"):
                yield Static("", id="rules-custom-disk-text")
                yield Button("Load disk version", id="rules-custom-load-disk", compact=True)
                yield Button("Keep mine", id="rules-custom-keep", compact=True)
            yield RuleFileArea("", id="rules-custom-area", read_only=True)
            yield Static("", id="rules-custom-empty", classes="empty-state")
            yield Static("", id="rules-custom-validation")
            yield Static("Ctrl+S save (validates)  F9 validate now  Ctrl+Z undo  Ctrl+F find  Ctrl+Space complete  Escape file list",
                         id="rules-custom-help")

    def on_mount(self) -> None:
        """
            Hide the disk banner.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#rules-custom-disk").display = False

    def default_focus(self) -> Widget | None:
        """
            The file list.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.query_one("#rules-custom-files")

    @property
    def area(self) -> RuleFileArea:
        """
            The editor widget.

            Returns
            ----------
            RuleFileArea
                The editor.
        """
        return self.query_one("#rules-custom-area", RuleFileArea)

    # ------------------------------------------------------------------ state

    def modified_count(self) -> int:
        """
            Number of modified buffers.

            Returns
            ----------
            int
                The count.
        """
        return sum(1 for buffer in self.buffers.values() if buffer.modified)

    def current_buffer(self) -> Buffer | None:
        """
            Buffer shown.

            Returns
            ----------
            Buffer | None
                The buffer.
        """
        return self.buffers.get(self.current) if self.current is not None else None

    def current_rule_id(self) -> str | None:
        """
            Rule of the buffer shown, else of the highlighted file.

            Returns
            ----------
            str | None
                `project:<category>/<name>`.
        """
        buffer: Buffer | None = self.current_buffer()
        if buffer is not None:
            return f"{PROJECT_PACKAGE}:{buffer.path.parent.name}/{buffer.path.stem}"
        files: OptionList = self.query_one("#rules-custom-files", OptionList)
        if files.highlighted is not None:
            option: Option = files.get_option_at_index(files.highlighted)
            if option.id and not option.id.startswith("category:"):
                path: Path = Path(option.id)
                return f"{PROJECT_PACKAGE}:{path.parent.name}/{path.stem}"
        return None

    def forget_buffers(self) -> None:
        """
            Drop every buffer (another project).

            Returns
            ----------
            None
                Nothing.
        """
        self.buffers.clear()
        self.current = None

    def forget(self, path: Path | None) -> None:
        """
            Drop the buffer of a file (deleted or reset).

            Parameters
            ----------
            path : Path | None
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        if path is None:
            return
        self.buffers.pop(str(path), None)
        if self.current == str(path):
            self.current = None

    # ------------------------------------------------------------------ drawing

    def refresh_view(self) -> None:
        """
            Redraw the file list and the editor.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        narrow: bool = self.app.size.width < 120
        self.query_one("#rules-custom-list").display = self.list_forced if self.list_forced is not None else (not narrow or self.current is None)
        files: OptionList = self.query_one("#rules-custom-files", OptionList)
        highlighted: int | None = files.highlighted
        files.clear_options()
        if model is None:
            self.query_one("#rules-custom-count", Label).update(RULES_LOADING)
            return
        self.query_one("#rules-custom-count", Label).update(f"Custom rules ({len(model.custom_files)})")
        self.query_one("#rules-custom-directory", Static).update(project_path(model, model.rules_directory) + "/")
        by_category: dict[str, list[CustomFile]] = {}
        for item in model.custom_files:
            by_category.setdefault(item.category, []).append(item)
        new_paths: list[str] = [path for path, buffer in self.buffers.items() if buffer.disk_digest is None and not buffer.read_only
                                and path not in {str(item.path) for item in model.custom_files}]
        for category in sorted(by_category):
            files.add_option(Option(Text(category, style="bold"), id=f"category:{category}", disabled=True))
            for item in by_category[category]:
                files.add_option(Option(f"  {item.name}  {self._file_state(item)}", id=str(item.path)))
        for path in new_paths:
            files.add_option(Option(f"  {Path(path).stem}  new, unsaved", id=path))
        if highlighted is not None and highlighted < files.option_count:
            files.highlighted = highlighted
        reason: str | None = pane._custom_refusal()
        for identifier in ("#rules-custom-new", "#rules-custom-import"):
            button: Button = self.query_one(identifier, Button)
            button.disabled = reason is not None
            button.tooltip = reason
        self._show_current()

    def _file_state(self, item: CustomFile) -> str:
        """
            State of a file in the list: `modified`, `invalid`, `failing examples`, `valid`.

            Parameters
            ----------
            item : CustomFile
                The file.

            Returns
            ----------
            str
                The state.
        """
        buffer: Buffer | None = self.buffers.get(str(item.path))
        if buffer is not None and buffer.modified:
            return "modified"
        if item.error is not None:
            return "invalid"
        if buffer is not None and buffer.validation is not None and buffer.validation.loads and not buffer.validation.valid:
            return "failing examples"
        return "valid"

    def _show_current(self) -> None:
        """
            Show the current buffer in the editor (or the empty state).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        buffer: Buffer | None = self.current_buffer()
        area: RuleFileArea = self.area
        empty: Static = self.query_one("#rules-custom-empty", Static)
        header: Static = self.query_one("#rules-custom-header", Static)
        if buffer is None:
            area.display = False
            empty.display = True
            empty.update(NO_CUSTOM_RULE if model is not None and not model.custom_files else "Select a file (Enter), or press n for a new rule.")
            header.update("")
            self.query_one("#rules-custom-validation", Static).update("")
            self.query_one("#rules-custom-disk").display = False
            return
        empty.display = False
        area.display = True
        if self._vocabulary is None:
            self._vocabulary = self.app.backend.rules.rule_file_vocabulary()  # type: ignore[attr-defined]
            area.vocabulary = self._vocabulary
        if area.text != buffer.text:
            with area.prevent(TextArea.Changed):
                area.load_text(buffer.text)
        area.read_only = buffer.read_only
        state: str = "read-only" if buffer.read_only else ("modified" if buffer.modified else "saved")
        label: str = project_path(model, buffer.path) if model is not None else str(buffer.path)
        header.update(Text.assemble((f"{buffer.path.parent.name}/{buffer.path.stem}", "bold"), f"  {label}  {state}"))
        disk: Horizontal = self.query_one("#rules-custom-disk", Horizontal)
        if buffer.read_only:
            disk.display = True
            self.query_one("#rules-custom-disk-text", Static).update(BUILTIN_BANNER)
            self.query_one("#rules-custom-load-disk").display = False
            self.query_one("#rules-custom-keep").display = False
        elif buffer.changed_on_disk is not None:
            disk.display = True
            self.query_one("#rules-custom-disk-text", Static).update(f"{buffer.path.name} changed on disk.")
            self.query_one("#rules-custom-load-disk").display = True
            self.query_one("#rules-custom-keep").display = True
        else:
            disk.display = False
        self._show_validation()

    def _show_validation(self) -> None:
        """
            Validation pane: title with the age, problems as `<line>: <message> (<hint>)`, underlines in the editor.

            Returns
            ----------
            None
                Nothing.
        """
        buffer: Buffer | None = self.current_buffer()
        target: Static = self.query_one("#rules-custom-validation", Static)
        if buffer is None or buffer.read_only:
            target.update("")
            return
        validation: Validation | None = buffer.validation
        clock: Any = getattr(self.app, "clock", None)
        age: str = f"{max(0.0, clock() - buffer.validated_at):.1f} s ago" if clock is not None and buffer.validated_at else ""
        spinner: str = "  validating..." if buffer.validating else ""
        if validation is None:
            target.update(f"Validation: not run yet (F9){spinner}")
            self.area.show_problems(set())
            return
        problems: int = len(validation.problems)
        title: str = f"Validation (live, {age}): "
        if validation.valid:
            title += f"Valid, {validation.examples_total} example{'s' if validation.examples_total != 1 else ''} passed" if validation.examples_run else "Valid (examples not run yet)"
        else:
            title += f"{problems} problem{'s' if problems != 1 else ''}"
            if validation.examples_run:
                title += f", examples {validation.examples_passed} of {validation.examples_total} passed"
        if buffer.slow:
            title += "  (examples run on F9 and on save (slow))"
        text: Text = Text(title + spinner + "\n", style="bold")
        for line in validation.lines():
            text.append(f" {line}\n")
        for line in validation.note_lines():
            text.append(f" {line}\n", style=theme_style(self, "jccs-text-muted"))
        help_line: str = self._key_help_line()
        if help_line:
            text.append(help_line, style=theme_style(self, "jccs-text-muted"))
        target.update(text)
        self.area.show_problems({line for line, _, _ in validation.problems if line})

    def _key_help_line(self) -> str:
        """
            Comment of the template for the key of the cursor line (hover help of ui/06 section 8.4).

            Returns
            ----------
            str
                `key: comment`, or "".
        """
        if self._key_help is None:
            self._key_help = self.app.backend.rules.key_help()  # type: ignore[attr-defined]
        area: RuleFileArea = self.area
        try:
            line: str = area.document.get_line(area.cursor_location[0])
        except Exception:
            return ""
        match: Any = RULE_FILE_KEY_LINE.match(line)
        if match is None:
            return ""
        key: str = match.group(2)
        return f"{key}: {self._key_help.get(key, '')}" if key in self._key_help else ""

    # ------------------------------------------------------------------ opening

    def model_changed(self) -> None:
        """
            A new model: buffers whose file changed on disk follow it (unmodified) or show the banner (modified).

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        if model is None:
            return
        files: dict[str, CustomFile] = {str(item.path): item for item in model.custom_files}
        for path, buffer in list(self.buffers.items()):
            if buffer.read_only:
                continue
            item: CustomFile | None = files.get(path)
            if item is None:
                if buffer.disk_digest is not None and not buffer.modified:
                    del self.buffers[path]
                    if self.current == path:
                        self.current = None
                continue
            if buffer.disk_digest == item.digest:
                continue
            if not buffer.modified:
                buffer.text = buffer.disk_text = item.text
                buffer.disk_digest = item.digest
                buffer.validation = None
                self._schedule(buffer, immediate=True)
            elif item.text != buffer.disk_text:
                buffer.changed_on_disk = item.text

    def files_changed(self, stats: dict[str, tuple[int, int]]) -> None:
        """
            The watcher saw a change (the model rebuild that follows updates the buffers).

            Parameters
            ----------
            stats : dict[str, tuple[int, int]]
                Size and mtime by path.

            Returns
            ----------
            None
                Nothing.
        """

    def open_path(self, path: Path, cursor_key: str | None = None) -> None:
        """
            Open a custom rule file of the model in the editor.

            Parameters
            ----------
            path : Path
                The file.
            cursor_key : str | None
                Key whose line gets the cursor (`title` for a new rule).

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        if model is None:
            return
        item: CustomFile | None = next((file for file in model.custom_files if file.path == path), None)
        if str(path) not in self.buffers:
            if item is None:
                return
            self.buffers[str(path)] = Buffer(path, item.text, item.text, item.digest)
            self._schedule(self.buffers[str(path)], immediate=True)
        self.current = str(path)
        self.refresh_view()
        area: RuleFileArea = self.area
        if cursor_key is not None:
            for index, line in enumerate(area.text.split("\n")):
                if line.startswith(f"{cursor_key} ="):
                    area.move_cursor((index, len(line)))
                    break
        self.call_after_refresh(area.focus)

    def open_rule(self, rule_id: str) -> None:
        """
            Open the file of a rule: a custom file in the editor, a built-in file read-only.

            Parameters
            ----------
            rule_id : str
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        if model is None or rule_id not in model.rules:
            return
        view: Any = model.rules[rule_id]
        if not view.builtin:
            self.open_path(Path(view.source))
            return
        path: Path = Path(view.source)
        if str(path) in self.buffers:
            self.current = str(path)
            self.refresh_view()
            return

        def loaded(job: Job) -> None:
            if isinstance(job.result, str):
                self.buffers[str(path)] = Buffer(path, job.result, job.result, "builtin", read_only=True)
                self.current = str(path)
                self.refresh_view()
        self.app.submit(JobSpec(JobKind.READ, f"Read {path.name}", ("rule", "--show", view.rule_id),  # type: ignore[attr-defined]
                                self.app.backend.rules.read_file_body(path), cwd=model.root, on_done=loaded))  # type: ignore[attr-defined]

    def open_buffer(self, path: Path, text: str, new: bool) -> None:
        """
            Open a text in a new buffer at a path (`Edit before import`); nothing is written until it is saved.

            Parameters
            ----------
            path : Path
                Where it will be written.
            text : str
                The text.
            new : bool
                Whether the file does not exist yet.

            Returns
            ----------
            None
                Nothing.
        """
        model: RulesModel | None = rules_pane(self).model
        existing: CustomFile | None = next((file for file in model.custom_files if file.path == path), None) if model is not None else None
        disk: str = existing.text if existing is not None else ""
        self.buffers[str(path)] = Buffer(path, text, disk, existing.digest if existing is not None and not new else None)
        self.current = str(path)
        self._schedule(self.buffers[str(path)], immediate=True)
        self.refresh_view()
        self.call_after_refresh(self.area.focus)

    def leave_editor(self) -> bool:
        """
            `Escape` in the editor: focus goes to the file list; the buffer is kept.

            Returns
            ----------
            bool
                True when the editor had the focus.
        """
        if self.app.focused is self.area:
            self.query_one("#rules-custom-list").display = True
            self.query_one("#rules-custom-files").focus()
            return True
        return False

    # ------------------------------------------------------------------ validation (ui/06 section 8.5)

    def _schedule(self, buffer: Buffer, immediate: bool = False) -> None:
        """
            Live validation of a buffer: load after 300 ms, examples after 800 ms (unless slow); a newer edit drops
            older results.

            Parameters
            ----------
            buffer : Buffer
                The buffer.
            immediate : bool
                Whether both steps run now (F9, opening).

            Returns
            ----------
            None
                Nothing.
        """
        if buffer.read_only:
            return
        buffer.generation += 1
        generation: int = buffer.generation
        for timer in self._validation_timers:
            timer.stop()
        self._validation_timers = []
        if immediate:
            self._validate(buffer, generation, examples=True)
            return
        self._validation_timers.append(self.set_timer(LOAD_DELAY, lambda: self._validate(buffer, generation, examples=False)))
        if not buffer.slow:
            self._validation_timers.append(self.set_timer(EXAMPLES_DELAY, lambda: self._validate(buffer, generation, examples=True)))

    def _validate(self, buffer: Buffer, generation: int, examples: bool) -> None:
        """
            Start a validation job of the buffer.

            Parameters
            ----------
            buffer : Buffer
                The buffer.
            generation : int
                Edit number it validates.
            examples : bool
                Whether the examples run.

            Returns
            ----------
            None
                Nothing.
        """
        if generation != buffer.generation:
            return
        clock: Any = getattr(self.app, "clock", None)
        started: float = clock() if clock is not None else 0.0
        buffer.validating = True
        text: str = buffer.text

        def done(job: Job) -> None:
            buffer.validating = False
            if generation != buffer.generation or not isinstance(job.result, Validation):
                if self.current_buffer() is buffer:
                    self._show_validation()
                return
            if examples and job.result.loads and clock is not None and clock() - started > SLOW_EXAMPLES:
                buffer.slow = True
            if not examples and buffer.validated_generation == generation and buffer.validation is not None and buffer.validation.examples_run:
                return
            buffer.validation = job.result
            buffer.validated_generation = generation
            buffer.validated_at = clock() if clock is not None else 0.0
            if self.current_buffer() is buffer:
                self._show_validation()
                self.refresh_view()
        argv: tuple[str, ...] = ("rule", "--validate", str(buffer.path))
        self.app.submit(JobSpec(JobKind.READ, f"Validate {buffer.path.name}", argv,  # type: ignore[attr-defined]
                                self.app.backend.rules.validate_text_body(text, buffer.path, examples), cwd=self.app.session.root,  # type: ignore[attr-defined]
                                on_done=done))
        if self.current_buffer() is buffer:
            self._show_validation()

    # ------------------------------------------------------------------ save (ui/06 section 8.6)

    def save_buffer(self) -> bool:
        """
            `Ctrl+S` on the Custom sub-tab: validate (load and examples), refuse a file that does not load, ask for
            failing examples, show the diff of disk against buffer, then write.

            Returns
            ----------
            bool
                True when a buffer is shown (the save is handled here).
        """
        buffer: Buffer | None = self.current_buffer()
        pane: Any = rules_pane(self)
        if buffer is None:
            return False
        if buffer.read_only:
            self.app.toast(BUILTIN_BANNER, "warning")  # type: ignore[attr-defined]
            return True
        if not buffer.modified:
            self.app.toast("No change to save in this file.")  # type: ignore[attr-defined]
            return True
        if not pane._custom_ok():
            return True
        text: str = buffer.text

        def validated(job: Job) -> None:
            if not isinstance(job.result, Validation):
                pane._failed(job, "Cannot validate the file")
                return
            validation: Validation = job.result
            buffer.validation = validation
            buffer.validated_at = getattr(self.app, "clock", lambda: 0.0)()
            self._show_validation()
            if not validation.loads:
                line, message, hint = validation.problems[0]
                self.app.toast(f"Cannot save: {f'line {line}: ' if line else ''}{message}" + (f" ({hint})" if hint else ""), "error")  # type: ignore[attr-defined]
                return
            if not validation.id_matches:
                self.app.toast(f"The id must stay {buffer.path.parent.name}/{buffer.path.stem}; use D to copy under a new name.", "error")  # type: ignore[attr-defined]
                return
            failing: int = validation.examples_total - validation.examples_passed
            if failing or not validation.valid:
                count: int = failing or len(validation.problems)
                self.app.confirm(f"Save with {count} failing example{'s' if count != 1 else ''}?", "jccs test will report it.",  # type: ignore[attr-defined]
                                 "Save", lambda: self._diff_and_write(buffer, text))
                return
            self._diff_and_write(buffer, text)
        self.app.submit(JobSpec(JobKind.READ, f"Validate {buffer.path.name}", ("rule", "--validate", str(buffer.path)),  # type: ignore[attr-defined]
                                self.app.backend.rules.validate_text_body(text, buffer.path, True), cwd=self.app.session.root,  # type: ignore[attr-defined]
                                on_done=validated))
        return True

    def _diff_and_write(self, buffer: Buffer, text: str) -> None:
        """
            Diff of disk against buffer, then the write job.

            Parameters
            ----------
            buffer : Buffer
                The buffer.
            text : str
                Text validated.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        if model is None:
            return
        label: str = project_path(model, buffer.path)
        diff: list[str] = unified_diff(buffer.disk_text, text, label)

        def answer(accepted: Any) -> None:
            if accepted is None:
                return
            pane._submit_write(f"Save {buffer.path.name}", ("#", f"(no jccs rule command: writes {label})"),
                               self.app.backend.rules.save_rule_file_body(model, buffer.path, text, buffer.disk_digest),  # type: ignore[attr-defined]
                               lambda job: self._written(job, buffer, text))
        self.app.push_screen(SettingsDiffModal(f"Save {label}", [Hunk(label, tuple(diff) or ("(no textual change)",))]), answer)

    def _written(self, job: Job, buffer: Buffer, text: str) -> None:
        """
            End of a rule file write.

            Parameters
            ----------
            job : Job
                The job.
            buffer : Buffer
                The buffer.
            text : str
                Text written.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        if pane._failed(job, f"Cannot save {buffer.path.name}"):
            return
        outcome: FileOutcome = job.result  # type: ignore[assignment]
        if outcome.conflict:
            buffer.changed_on_disk = outcome.message
            self.app.toast(f"{buffer.path.name} changed on disk: nothing written. Load the disk version or keep yours.", "warning")  # type: ignore[attr-defined]
            self.refresh_view()
            return
        from hashlib import sha256

        buffer.disk_text = text
        buffer.disk_digest = sha256(text.encode("utf-8")).hexdigest()
        buffer.changed_on_disk = None
        self.app.toast(outcome.message)  # type: ignore[attr-defined]
        pane.refresh_status()
        self.refresh_view()

    # ------------------------------------------------------------------ events

    @on(OptionList.OptionSelected, "#rules-custom-files")
    def _file_selected(self, event: OptionList.OptionSelected) -> None:
        """
            Open the selected file.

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
        identifier: str = event.option.id or ""
        if identifier.startswith("category:"):
            return
        path: Path = Path(identifier)
        rules_pane(self).select_rule(f"{path.parent.name}/{path.stem}")
        if identifier in self.buffers:
            self.current = identifier
            self.refresh_view()
            self.call_after_refresh(self.area.focus)
        else:
            self.open_path(path)

    @on(TextArea.Changed, "#rules-custom-area")
    def _edited(self, event: TextArea.Changed) -> None:
        """
            The buffer changed: keep it and validate it live.

            Parameters
            ----------
            event : TextArea.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        buffer: Buffer | None = self.current_buffer()
        if buffer is None or buffer.read_only or buffer.text == event.text_area.text:
            return
        was_modified: bool = buffer.modified
        buffer.text = event.text_area.text
        self._schedule(buffer)
        if buffer.modified != was_modified:
            rules_pane(self).refresh_status()
            self.refresh_view()

    @on(TextArea.SelectionChanged, "#rules-custom-area")
    def _moved(self, event: TextArea.SelectionChanged) -> None:
        """
            The cursor moved: the key help follows.

            Parameters
            ----------
            event : TextArea.SelectionChanged
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        self._show_validation()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons of the list and of the disk banner.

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
        pane: Any = rules_pane(self)
        identifier: str = event.button.id or ""
        buffer: Buffer | None = self.current_buffer()
        if identifier == "rules-custom-new":
            pane.action_new_rule()
        elif identifier == "rules-custom-import":
            pane.action_import_rule()
        elif identifier == "rules-custom-validate":
            pane.validate_file_flow()
        elif identifier == "rules-custom-load-disk" and buffer is not None and buffer.changed_on_disk is not None:
            from hashlib import sha256

            buffer.text = buffer.disk_text = buffer.changed_on_disk
            buffer.disk_digest = sha256(buffer.text.encode("utf-8")).hexdigest()
            buffer.changed_on_disk = None
            self._schedule(buffer, immediate=True)
            pane.refresh_status()
            self.refresh_view()
        elif identifier == "rules-custom-keep" and buffer is not None and buffer.changed_on_disk is not None:
            from hashlib import sha256

            buffer.disk_text = buffer.changed_on_disk
            buffer.disk_digest = sha256(buffer.disk_text.encode("utf-8")).hexdigest()
            buffer.changed_on_disk = None
            self.app.toast("Your buffer is kept: the next save shows the diff of the disk version against it.")  # type: ignore[attr-defined]
            self.refresh_view()

    # ------------------------------------------------------------------ actions

    def action_validate_now(self) -> None:
        """
            `F9`: validate the buffer now (load and examples).

            Returns
            ----------
            None
                Nothing.
        """
        buffer: Buffer | None = self.current_buffer()
        if buffer is not None:
            self._schedule(buffer, immediate=True)

    def action_toggle_list(self) -> None:
        """
            `l`: show or hide the file list.

            Returns
            ----------
            None
                Nothing.
        """
        shown: bool = bool(self.query_one("#rules-custom-list").display)
        self.list_forced = not shown
        self.query_one("#rules-custom-list").display = not shown

    def action_find(self) -> None:
        """
            `Ctrl+F`: find a text in the buffer.

            Returns
            ----------
            None
                Nothing.
        """
        if self.current_buffer() is None:
            return

        def found(needle: Any) -> None:
            if needle and not self.area.find_next(str(needle)):
                self.app.toast(f"'{needle}' not found.", "warning")  # type: ignore[attr-defined]
            self.area.focus()
        self.app.push_screen(InputModal("Find", "Text", self.area.selected_text or ""), found)

    def action_complete(self) -> None:
        """
            `Ctrl+Space`: complete the word at the cursor (sections, keys, enum values, arguments).

            Returns
            ----------
            None
                Nothing.
        """
        buffer: Buffer | None = self.current_buffer()
        if buffer is None or buffer.read_only:
            return
        area: RuleFileArea = self.area
        typed: str = area.current_word().lstrip("[@")
        candidates: list[str] = [word for word in area.completions() if word.lstrip("[@").startswith(typed)]
        if not candidates:
            self.app.toast("No completion here.")  # type: ignore[attr-defined]
            return
        if len(candidates) == 1:
            area.complete(candidates[0])
            return

        def chosen(word: Any) -> None:
            if word:
                area.complete(str(word))
            area.focus()
        self.app.push_screen(ChoiceModal("Complete", [(word, word) for word in candidates]), chosen)

    def action_validate_file(self) -> None:
        """
            `V`: `Validate a file...`.

            Returns
            ----------
            None
                Nothing.
        """
        rules_pane(self).validate_file_flow()

    def action_open_file(self) -> None:
        """
            `Enter` on the list: edit the highlighted file.

            Returns
            ----------
            None
                Nothing.
        """
        files: OptionList = self.query_one("#rules-custom-files", OptionList)
        if files.highlighted is not None:
            files.action_select()
