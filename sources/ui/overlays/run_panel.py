from dataclasses import replace
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import (
    Button,
    Checkbox,
    Collapsible,
    DataTable,
    Input,
    Label,
    OptionList,
    RadioButton,
    RadioSet,
    Select,
    SelectionList,
    Static,
    TextArea,
)
from textual.widgets.option_list import Option

from sources.cli.converters import AUTO_KEYWORD
from sources.constants import (
    ANY_RULE,
    BUILTIN_PRESETS,
    EXTRA_GIT,
    PRESET_STAGED,
    RUN_ANALYSIS_FIELDS,
    RUN_SECTION_FIELDS,
    SEVERITY_NAMES_ASCENDING,
    STAGED_REF,
)
from sources.ui.backend.addons import languages_line
from sources.ui.widgets.check_tile import PlainText
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.dialogs import ChoiceModal, InputModal, JccsModal
from sources.ui.overlays.run_panel_keys import KEYS
from sources.ui.run_settings import (
    ConfigValues,
    RunSettings,
    builtin_preset,
    current,
    is_builtin_preset,
    preset_name_error,
    section_of,
    summary,
)
from sources.ui.shell.tab import MenuEntry, textual_bindings
from sources.ui.tabs.findings.model import applied_preset, current_model, save_settings
from sources.ui.text import plural


# Delay before a typed ref or glob is checked in a `read` job (ui/04 sections 3.1 and 3.2).
CHECK_DELAY: float = 0.3

# Sections of the panel, in order, with their titles.
SECTIONS: tuple[tuple[str, str], ...] = (
    ("scope", "Scope"), ("files", "Files"), ("rules", "Rules"), ("overrides", "Overrides"),
    ("outcome", "Outcome"), ("display", "Display"), ("advanced", "Advanced"),
)

# Reasons of the disabled Advanced controls (ui/04 section 3.7, K31); none since 3.8.0 (the baseline and the changed
# lines have their fields since plan 36, POLISH-03).
DISABLED_FLAGS: tuple[tuple[str, str], ...] = ()

# Key of the user presets of a project in `state.json`.
STATE_PRESETS: str = "run_presets"


class PasteModal(JccsModal):
    """
        Paste a list of paths, one per line (`Paths from a list`, ui/04 section 3.1). Result: the text, or None.
        (JccsModal -> PasteModal)
    """

    def __init__(self, text: str = "") -> None:
        """
            Create the modal.

            Parameters
            ----------
            text : str
                Initial text.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._text: str = text

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -wide"):
            yield Label("Paths from a list", classes="dialog-title")
            yield Label("One path per line, relative to the project root.")
            yield TextArea(self._text, id="paste-text")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Use the list", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the text.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#paste-text", TextArea).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Accept or cancel.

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
        self.dismiss(self.query_one("#paste-text", TextArea).text if event.button.id == "confirm" else None)


class ValueList(Vertical):
    """
        List editor of the run panel (paths, globs): the values, a field to add one, `Remove` for the highlighted one.
        (Vertical -> ValueList)

        Attributes
        ----------
        values : list[str]
            The values.
    """

    class Changed(Message):
        """
            The values changed.
            (Message -> Changed)

            Attributes
            ----------
            editor : ValueList
                The editor.
        """

        def __init__(self, editor: "ValueList") -> None:
            """
                Create the message.

                Parameters
                ----------
                editor : ValueList
                    The editor.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.editor: ValueList = editor

        @property
        def control(self) -> "ValueList":
            """
                The editor (for `on` selectors).

                Returns
                ----------
                ValueList
                    The editor.
            """
            return self.editor

    def __init__(self, values: tuple[str, ...], placeholder: str, *, picker: bool = False, **kwargs: Any) -> None:
        """
            Create the editor.

            Parameters
            ----------
            values : tuple[str, ...]
                Values.
            placeholder : str
                Placeholder of the add field.
            picker : bool
                Whether `Add` opens the file picker instead of reading the field.
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(**kwargs)
        self.values: list[str] = list(values)
        self._placeholder: str = placeholder
        self._picker: bool = picker

    def compose(self) -> Any:
        """
            Build the editor.

            Returns
            ----------
            Any
                The widgets.
        """
        yield OptionList(*(Option(Text(value)) for value in self.values), classes="value-list")
        with Horizontal(classes="value-line"):
            if not self._picker:
                yield Input(placeholder=self._placeholder, classes="value-input")
            yield Button("Add", classes="value-add")
            yield Button("Remove", classes="value-remove")

    def set_values(self, values: tuple[str, ...]) -> None:
        """
            Replace the values (no message).

            Parameters
            ----------
            values : tuple[str, ...]
                Values.

            Returns
            ----------
            None
                Nothing.
        """
        self.values = list(values)
        if self.is_mounted:
            options: OptionList = self.query_one(OptionList)
            options.clear_options()
            options.add_options([Option(Text(value)) for value in self.values])

    def add(self, value: str) -> None:
        """
            Add a value; an empty one is refused.

            Parameters
            ----------
            value : str
                The value.

            Returns
            ----------
            None
                Nothing.
        """
        if not value.strip():
            self.app.toast("An empty entry is refused.", "warning")  # type: ignore[attr-defined]
            return
        if value in self.values:
            return
        self.values.append(value)
        self.set_values(tuple(self.values))
        self.post_message(self.Changed(self))

    @on(Button.Pressed, ".value-add")
    def _add(self, event: Button.Pressed) -> None:
        """
            `Add`: the field value, or the file picker.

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
        if self._picker:
            self.post_message(self.PickRequested(self))
            return
        field: Input = self.query_one(".value-input", Input)
        self.add(field.value)
        field.value = ""

    @on(Input.Submitted, ".value-input")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            `Enter` in the field adds its value.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.add(event.value)
        event.input.value = ""

    @on(Button.Pressed, ".value-remove")
    def _remove(self, event: Button.Pressed) -> None:
        """
            `Remove`: the highlighted value (the last one without a highlight).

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
        if not self.values:
            return
        highlighted: int | None = self.query_one(OptionList).highlighted
        del self.values[highlighted if highlighted is not None and highlighted < len(self.values) else -1]
        self.set_values(tuple(self.values))
        self.post_message(self.Changed(self))

    class PickRequested(Message):
        """
            `Add` of a picker list: the panel opens the file picker.
            (Message -> PickRequested)

            Attributes
            ----------
            editor : ValueList
                The editor.
        """

        def __init__(self, editor: "ValueList") -> None:
            """
                Create the message.

                Parameters
                ----------
                editor : ValueList
                    The editor.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.editor: ValueList = editor

        @property
        def control(self) -> "ValueList":
            """
                The editor (for `on` selectors).

                Returns
                ----------
                ValueList
                    The editor.
            """
            return self.editor


class RunPanel(JccsModal):
    """
        Run panel (ui/04 section 3, UIK-08): right drawer with every analysis option of a run, presets, reset,
        differences from the configuration and the equivalent command line. Valid changes apply to the session at
        once (analysis fields make the report stale, display fields re-filter); an invalid field keeps the last valid
        value in effect and disables `Run`.
        (JccsModal -> RunPanel)

        Attributes
        ----------
        draft : RunSettings
            Settings of the fields, valid or not.
        errors : dict[str, str]
            Field errors.
    """

    BINDINGS = [*JccsModal.BINDINGS, *textual_bindings(KEYS)]

    def __init__(self) -> None:
        """
            Create the panel.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="run-panel")
        self.draft: RunSettings = RunSettings()
        self.errors: dict[str, str] = {}
        self._loading: bool = True
        self._ref_timer: Timer | None = None
        self._files_timer: Timer | None = None
        self._ref_problem: str | None = None
        self._ref_count: int | None = None
        self._files_line: str = ""
        self._selector_problem: str | None = None
        self._start_key: tuple[Any, ...] = ()
        self._rule_filter: str = ""
        self._listed_values: set[str] = set()

    @property
    def jccs(self) -> Any:
        """
            The JCCS application.

            Returns
            ----------
            Any
                The app.
        """
        return self.app

    # ------------------------------------------------------------------ layout

    def compose(self) -> Any:
        """
            Build the drawer.

            Returns
            ----------
            Any
                The widgets.
        """
        self.draft = current(self.jccs.session)
        config: ConfigValues = self._config()
        git: str | None = self.jccs.session.extra.get(EXTRA_GIT)
        differing: list[str] = self.draft.differing(config)
        open_sections: set[str] = {"scope", "outcome"} | {section_of(name) for name in differing}
        with Vertical(id="run-panel"):
            yield PlainText("", id="run-title")
            yield PlainText("", id="run-preset")
            with VerticalScroll(id="run-sections"):
                with Collapsible(title="Scope", collapsed="scope" not in open_sections, id="section-scope"):
                    with RadioSet(id="run-scope"):
                        yield RadioButton("Whole project", value=self.draft.scope == "whole", id="scope-whole")
                        yield RadioButton("Paths", value=self.draft.scope == "paths", id="scope-paths")
                        changed: RadioButton = RadioButton("Changed since", value=self.draft.scope == "changed", id="scope-changed", disabled=git is not None)
                        if git is not None:
                            changed.tooltip = git
                        yield changed
                        yield RadioButton("Paths from a list", value=self.draft.scope == "list", id="scope-list")
                    with Horizontal(id="changed-line", classes="run-line"):
                        yield Input(self.draft.changed_ref or "", placeholder=":staged, HEAD, a branch...", id="changed-ref")
                        yield Button("Pick", id="changed-pick")
                        yield PlainText("", id="changed-count")
                    with Horizontal(id="list-line", classes="run-line"):
                        yield Button("Paste", id="list-paste")
                        yield Button("Load", id="list-load")
                        yield Checkbox("NUL-separated", self.draft.list_nul, id="list-nul")
                        yield PlainText("", id="list-count")
                    yield PlainText("Paths", id="paths-label")
                    yield ValueList(self.draft.paths, "path", picker=True, id="run-paths")
                    yield Button("Remove missing", id="paths-missing")
                with Collapsible(title="Files", collapsed="files" not in open_sections, id="section-files"):
                    yield PlainText(f"From [jccs] include: {', '.join(config.include) or '(every file)'}", classes="run-note")
                    yield ValueList(self.draft.include, "include glob", id="run-include")
                    yield PlainText(f"From [jccs] exclude: {', '.join(config.exclude) or '(none)'}", classes="run-note")
                    yield ValueList(self.draft.exclude, "exclude glob", id="run-exclude")
                    yield PlainText("", id="files-preview")
                with Collapsible(title="Rules", collapsed="rules" not in open_sections, id="section-rules"):
                    languages: str = languages_line(self.jccs.session.analysed)
                    languages_note: PlainText = PlainText(languages, id="run-languages", classes="run-note")
                    languages_note.display = bool(languages)
                    yield languages_note
                    chosen_sets: dict[str, str] = self._chosen_sets(config)
                    for language, names in config.ruleset_choices.items():
                        with Horizontal(classes="run-line"):
                            yield Label(f"Ruleset {language:<5}")
                            yield Select([(name, name) for name in names], value=chosen_sets.get(language, names[0]), allow_blank=False, id=f"ruleset-{language}")
                            yield PlainText("", id=f"source-ruleset-{language}", classes="run-source")
                            yield Button("reset", id=f"reset-ruleset-{language}", classes="run-reset")
                    yield Checkbox("Only these rules", self.draft.only is not None, id="rules-only")
                    with Horizontal(classes="run-line"):
                        yield Input(placeholder="search code, id, title", id="rules-search")
                        yield Button("+ all", id="rules-all")
                        yield Button("- none", id="rules-none")
                        yield Button("Only rules of the shown findings", id="rules-shown")
                    yield SelectionList[str](id="rules-list")
                    yield PlainText("", id="rules-count")
                with Collapsible(title="Overrides", collapsed="overrides" not in open_sections, id="section-overrides"):
                    yield DataTable(id="overrides-table", cursor_type="row")
                    with Horizontal(classes="run-line"):
                        yield Button("Add", id="overrides-add")
                        yield Button("Delete", id="overrides-delete")
                    yield PlainText("", id="overrides-warning")
                with Collapsible(title="Outcome", collapsed="outcome" not in open_sections, id="section-outcome"):
                    with Horizontal(classes="run-line"):
                        yield Label("Fail on      ")
                        yield Select([(level, level) for level in SEVERITY_NAMES_ASCENDING], value=self.draft.effective_fail_on(config), allow_blank=False, id="fail-on")
                        yield PlainText("", id="source-fail_on", classes="run-source")
                        yield Button("reset", id="reset-fail_on", classes="run-reset")
                    with Horizontal(classes="run-line"):
                        yield Checkbox("Strict", self.draft.effective_strict(config), id="strict")
                        yield PlainText("", id="source-strict", classes="run-source")
                        yield Button("reset", id="reset-strict", classes="run-reset")
                    with Horizontal(classes="run-line"):
                        yield Label("Max errors   ")
                        yield Input(str(self.draft.effective_max_errors(config)), id="max-errors")
                        yield PlainText("", id="source-max_errors", classes="run-source")
                        yield Button("reset", id="reset-max_errors", classes="run-reset")
                    yield PlainText(config.limits or "No limits set: edit them in Project > Configuration (7).", id="limits-line")
                    yield PlainText("", id="outcome-preview")
                with Collapsible(title="Display", collapsed="display" not in open_sections, id="section-display"):
                    with Horizontal(classes="run-line"):
                        yield Label("Min severity ")
                        yield Select([(level, level) for level in SEVERITY_NAMES_ASCENDING], value=self.draft.min_severity, allow_blank=False, id="min-severity")
                    yield Checkbox("Since last", self.draft.since_last, id="since-last")
                    with Horizontal(classes="run-line"):
                        yield Label("Group by     ")
                        yield Select([(mode, mode) for mode in ("flat", "file", "rule", "severity")], value=self.draft.group_by, allow_blank=False, id="group-by")
                        yield Label(" Top ")
                        yield Input(str(self.draft.top) if self.draft.top is not None else "", placeholder="all", id="top")
                    with Horizontal(classes="run-line"):
                        yield Checkbox("Explain in exports", self.draft.effective_explain(config), id="explain")
                        yield PlainText("", id="source-explain", classes="run-source")
                    yield Checkbox("Summary only", self.draft.summary_only, id="summary-only")
                with Collapsible(title="Advanced", collapsed="advanced" not in open_sections, id="section-advanced"):
                    with RadioSet(id="cache"):
                        yield RadioButton("Project cache", value=self.draft.cache == "config", id="cache-config")
                        yield RadioButton("Directory", value=self.draft.cache == "directory", id="cache-directory")
                        yield RadioButton("Off", value=self.draft.cache == "off", id="cache-off")
                    yield Input(self.draft.cache_dir or "", placeholder="cache directory, relative to the root", id="cache-dir")
                    history: Checkbox = Checkbox("Record in history", self.draft.record_history, id="record-history", disabled=not self._history_allowed())
                    history.tooltip = self._history_reason() or "A recorded full run becomes the --since-last reference and the stats snapshot"
                    yield history
                    yield Checkbox("Write a run log", self.draft.run_log, id="run-log")
                    with Horizontal(classes="run-line"):
                        yield Label("Log format   ")
                        yield Select([("JAR-LOG", "jar"), ("JSON", "json")], value=self.draft.log_format, allow_blank=False, id="log-format")
                    yield Checkbox("Open the log after each run", self.draft.show_log, id="show-log")
                    with Horizontal(classes="run-line"):
                        yield Label("Trace        ")
                        yield Select([("Off", "off"), ("Verbose", "verbose"), ("Super verbose", "super")], value=self.draft.trace, allow_blank=False, id="trace")
                    with Horizontal(classes="run-line"):
                        yield Label("Parallel workers ")
                        workers: Input = Input(self._parallel_text(), placeholder="auto", id="parallel")
                        workers.tooltip = "auto (one per usable CPU, serial for a small run) or a number >= 1; 1 runs in one process"
                        yield workers
                    with Horizontal(classes="run-line"):
                        yield Label("Baseline     ")
                        baseline: Input = Input(self.draft.baseline or "", placeholder=config.baseline or "none ([jccs] baseline)", id="baseline")
                        baseline.tooltip = "Baseline file of this run (--baseline), relative to the root; empty follows [jccs] baseline"
                        yield baseline
                        yield Checkbox("No baseline", self.draft.no_baseline, id="no-baseline")
                    with Horizontal(classes="run-line"):
                        yield Label("Changed lines")
                        lines: Input = Input(self.draft.changed_lines or "", placeholder="since a ref: :staged, HEAD, a branch...", id="changed-lines")
                        lines.tooltip = "Only the findings of the lines changed since this ref (--changed-lines); not with Changed since"
                        yield lines
                        yield Button("Pick", id="changed-lines-pick")
                    with Horizontal(classes="run-line"):
                        yield PlainText(f"Configuration file: {config.source}", id="config-source")
                        yield Button("Change...", id="config-change")
                    for title, reason in DISABLED_FLAGS:
                        field: Input = Input(placeholder=title, disabled=True, classes="run-disabled")
                        field.tooltip = reason
                        yield field
                        yield PlainText(f"{title}: {reason}", classes="run-note")
            yield PlainText("", id="run-error", classes="field-error")
            yield PlainText("", id="run-command")
            with Horizontal(id="run-buttons"):
                yield Button("Run F5", id="run-run", variant="primary")
                yield Button("Save preset ^S", id="run-save")
                yield Button("Reset F9", id="run-reset")
                yield Button("Write ^W", id="run-write")

    def on_mount(self) -> None:
        """
            Fill the dynamic parts and focus the first differing section (else Scope).

            Returns
            ----------
            None
                Nothing.
        """
        self._start_key = self.draft.analysis_key()
        table: DataTable[Any] = self.query_one("#overrides-table", DataTable)
        for label in ("Rule", "Argument", "Value", "Config / default"):
            table.add_column(label)
        self._fill_rules()
        self._fill_overrides()
        self._validate()
        self._refresh()
        if self.draft.scope == "changed" and self.draft.changed_ref:
            self._check_ref()
        self._preview_files()
        self.call_after_refresh(self._focus_first)
        self._loading = False

    def _focus_first(self) -> None:
        """
            Focus the first field of the first differing section, else the scope.

            Returns
            ----------
            None
                Nothing.
        """
        differing: list[str] = self.draft.differing(self._config())
        targets: dict[str, str] = {"scope": "#run-scope", "files": "#run-include", "rules": "#rules-only", "overrides": "#overrides-table",
                                   "outcome": "#fail-on", "display": "#min-severity", "advanced": "#cache"}
        section: str = section_of(differing[0]) if differing else "scope"
        try:
            self.query_one(targets[section]).focus()
        except Exception:
            self.query_one("#run-scope").focus()

    # ------------------------------------------------------------------ helpers

    def _config(self) -> ConfigValues:
        """
            Configuration values of the project.

            Returns
            ----------
            ConfigValues
                The values.
        """
        return self.jccs.backend.check.config_values(self.jccs.session.analysed, self._global_history(), self.jccs.session.rulesets)

    def _global_history(self) -> bool:
        """
            Whether the global configuration and directory allow history.

            Returns
            ----------
            bool
                True when allowed.
        """
        info: Any = self.jccs.global_info
        return info.directory is not None and getattr(info.config, "history", True) is not False

    def _history_reason(self) -> str | None:
        """
            Why `Record in history` is disabled.

            Returns
            ----------
            str | None
                The reason, None when it can be checked.
        """
        if self.jccs.session.live:
            return "Live runs are never recorded."
        if self.jccs.global_info.directory is None:
            return "No global directory: history is off."
        if not self._config().history:
            return "[jccs] history = false: this project or the global configuration turns history off."
        return None

    def _history_allowed(self) -> bool:
        """
            Whether `Record in history` can be checked.

            Returns
            ----------
            bool
                True when allowed.
        """
        return self._history_reason() is None

    # ------------------------------------------------------------------ change and validation

    def _change(self, **values: Any) -> None:
        """
            Change the draft: valid settings go to the session at once (UIK-01), invalid ones keep the last valid
            value in effect (section 2.9).

            Parameters
            ----------
            **values : Any
                New values.

            Returns
            ----------
            None
                Nothing.
        """
        if self._loading:
            return
        self.draft = replace(self.draft, **values).normalized(self._config())
        self._validate()
        if not self.errors and self.draft != current(self.jccs.session):
            save_settings(self.jccs, self.draft)
        self._refresh()

    def _validate(self) -> None:
        """
            Field errors of the draft: the static ones of RunSettings, the git ref, the rule selectors (E47), the
            override values.

            Returns
            ----------
            None
                Nothing.
        """
        errors: dict[str, str] = self.draft.errors(self.jccs.session.root)
        if self.draft.scope == "changed" and self._ref_problem and "changed_ref" not in errors:
            errors["changed_ref"] = self._ref_problem
        report: Any = self.jccs.session.analysed
        for rule_id, argument, value in self.draft.overrides:
            problem: str | None = self.jccs.backend.check.override_error(report, rule_id, argument, value)
            if problem:
                errors["overrides"] = problem
                break
        if self._selector_problem:
            errors["only"] = self._selector_problem
        self.errors = errors

    def _refresh(self) -> None:
        """
            Redraw the title, preset, section titles, sources, errors, preview and command line.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted or not self.query("#run-title"):
            # A job callback or a field event can arrive while the panel composes its children or removes them on
            # close: there is nothing to redraw then.
            return
        config: ConfigValues = self._config()
        differing: list[str] = self.draft.differing(config)
        self.query_one("#run-title", Static).update(f"Run settings    {len(differing)} differ from the config")
        name, modified = applied_preset(self.jccs.session)
        self.query_one("#run-preset", Static).update(f"Preset [ {name or 'none'}{' (modified)' if modified else ''} ]   F2 presets")
        for section, title in SECTIONS:
            fields: tuple[str, ...] = RUN_SECTION_FIELDS[section]
            star: str = " *" if any(field in differing for field in fields) else ""
            error: str = " !" if any(section_of(field) == section for field in self.errors) else ""
            self.query_one(f"#section-{section}", Collapsible).title = f"{title}  {summary(self.draft, section, config)}{star}{error}"
        scope: str = self.draft.scope
        self.query_one("#changed-line").display = scope == "changed"
        self.query_one("#list-line").display = scope == "list"
        self.query_one("#paths-label", Static).update("Paths" if scope in ("whole", "paths") else "Limit to paths")
        self.query_one("#run-paths").display = scope != "whole"
        self.query_one("#paths-missing").display = "paths" in self.errors or "list_paths" in self.errors
        count: Static = self.query_one("#changed-count", Static)
        if "changed_ref" in self.errors:
            count.update(self.errors["changed_ref"])
        elif self._ref_count is not None:
            count.update(plural(self._ref_count, "file"))
        else:
            count.update("")
        self.query_one("#list-count", Static).update(plural(len(self.draft.list_paths), "path") + (f" from {self.draft.list_file}" if self.draft.list_file else ""))
        self.query_one("#files-preview", Static).update(self._files_line)
        run_languages: set[str] = {language for language, _ in self.draft.rulesets}
        for language in config.ruleset_choices:
            source_text: str = f"{config.ruleset_sources.get(language, 'default')}: {config.rulesets.get(language, '')}"
            self.query_one(f"#source-ruleset-{language}", Static).update(source_text + ("  *" if language in run_languages else ""))
            self.query_one(f"#reset-ruleset-{language}", Button).disabled = language not in run_languages
        for name in ("fail_on", "strict", "max_errors", "explain"):
            value: Any = getattr(config, name)
            shown: str = str(value).lower() if isinstance(value, bool) else str(value)
            star = "  *" if name in differing else ""
            self.query_one(f"#source-{name}", Static).update(f"{config.source_of(name)}: {shown}{star}")
        strict: bool = self.draft.effective_strict(config)
        fail_on: Select[str] = self.query_one("#fail-on", Select)
        fail_on.disabled = strict
        fail_on.tooltip = "--strict counts every severity" if strict else None
        if strict and fail_on.value != "info":
            self._loading = True
            fail_on.value = "info"
            self._loading = False
        self.query_one("#strict", Checkbox).disabled = config.strict and self.draft.strict is None
        group_mode: bool = self.draft.group_by != "flat"
        summary_only: bool = self.draft.summary_only
        self.query_one("#group-by", Select).disabled = summary_only
        top: Input = self.query_one("#top", Input)
        top.disabled = summary_only or not group_mode
        top.tooltip = "Top needs a group mode" if not group_mode else None
        self.query_one("#explain", Checkbox).disabled = summary_only
        log: bool = self.draft.run_log
        self.query_one("#log-format", Select).disabled = not log
        self.query_one("#show-log", Checkbox).disabled = not log
        self.query_one("#cache-dir", Input).display = self.draft.cache == "directory"
        self.query_one("#baseline", Input).disabled = self.draft.no_baseline
        changed_scope: bool = self.draft.scope in ("changed", "list")
        self.query_one("#changed-lines", Input).disabled = changed_scope
        self.query_one("#changed-lines-pick", Button).disabled = changed_scope
        self._update_preview(config)
        self._update_rules_count()
        self._update_override_warning()
        self.query_one("#run-error", Static).update("\n".join(f"{field}: {message}" for field, message in self.errors.items()))
        self.query_one("#run-run", Button).disabled = bool(self.errors)
        root: Any = self.jccs.session.root
        line: str = self.draft.command_line(None, self.jccs.session.config_file, session_rulesets=self.jccs.session.rulesets,
                                            no_suppressions=self.jccs.session.no_suppressions, max_memory=self.jccs.session.max_memory) if root is not None else ""
        self.query_one("#run-command", Static).update(Text(line + "   y copy", style="bold"))

    def _update_preview(self, config: ConfigValues) -> None:
        """
            `Current report with these settings: FAILED, 5 counted` (UIK-28), hidden when the report is stale for
            another reason (scope, files, rules).

            Parameters
            ----------
            config : ConfigValues
                Configuration values.

            Returns
            ----------
            None
                Nothing.
        """
        preview: Static = self.query_one("#outcome-preview", Static)
        ran: Any = self.jccs.session.extra.get("check.ran")
        outcome_fields: set[str] = {"fail_on", "strict", "max_errors", "record_history", "run_log", "log_format", "show_log", "trace", "cache", "cache_dir"}
        if ran is not None:
            other: list[bool] = [ran[index] != getattr(self.draft, name) for index, name in enumerate(RUN_ANALYSIS_FIELDS) if name not in outcome_fields]
            if any(other):
                preview.update("")
                return
        result: Any = self.jccs.backend.check.outcome_preview(self.jccs.session.analysed, self.draft.effective_fail_on(config),
                                                              self.draft.effective_max_errors(config), self.draft.effective_strict(config))
        if result is None:
            preview.update("")
            return
        passed, counted, _ = result
        preview.update(f"Current report with these settings: {'PASSED' if passed else 'FAILED'}, {counted} counted")

    # ------------------------------------------------------------------ scope

    @on(RadioSet.Changed, "#run-scope")
    def _scope_changed(self, event: RadioSet.Changed) -> None:
        """
            Scope mode.

            Parameters
            ----------
            event : RadioSet.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        scope: str = (event.pressed.id or "scope-whole").removeprefix("scope-")
        self._change(scope=scope)
        if scope == "changed" and self.draft.changed_ref:
            self._check_ref()

    @on(Input.Changed, "#changed-ref")
    def _ref_typed(self, event: Input.Changed) -> None:
        """
            A typed ref is checked 300 ms after the last keystroke, in a `read` job (ui/04 section 3.1).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._ref_problem = None
        self._ref_count = None
        self._change(changed_ref=event.value.strip() or None)
        if self._ref_timer is not None:
            self._ref_timer.stop()
        self._ref_timer = self.set_timer(CHECK_DELAY, self._check_ref)

    def _check_ref(self) -> None:
        """
            Check the ref and count the changed files in a `read` job; an unknown ref is a field error (K15).

            Returns
            ----------
            None
                Nothing.
        """
        root: Any = self.jccs.session.root
        ref: str | None = self.draft.changed_ref
        if root is None or not ref:
            return

        def done(job: Job) -> None:
            if not self.is_mounted or self.draft.changed_ref != ref or not isinstance(job.result, tuple):
                return
            problem, count = job.result
            self._ref_problem = problem
            self._ref_count = count
            self._validate()
            if not self.errors:
                save_settings(self.jccs, self.draft.normalized(self._config()))
            self._refresh()
        self.jccs.submit(JobSpec(JobKind.READ, f"Check git ref {ref}", (), self.jccs.backend.check.ref_body(root, ref), cwd=root, on_done=done))

    def _pick_ref(self, target: str = "changed-ref") -> None:
        """
            `Pick`: the ref list (`:staged`, `HEAD`, branches, tags, remote branches) in a `read` job, then a choice.

            Parameters
            ----------
            target : str
                Id of the Input that receives the ref: `changed-ref` (Changed since) or `changed-lines` (plan 36).

            Returns
            ----------
            None
                Nothing.
        """
        root: Any = self.jccs.session.root
        if root is None:
            return
        title: str = "Changed lines since" if target == "changed-lines" else "Changed since"
        current_ref: str | None = self.draft.changed_lines if target == "changed-lines" else self.draft.changed_ref

        def chosen(value: str | None) -> None:
            if value:
                self.query_one(f"#{target}", Input).value = value

        def done(job: Job) -> None:
            refs: list[tuple[str, str]] = job.result if isinstance(job.result, list) else [(STAGED_REF, "files in the index"), ("HEAD", "uncommitted changes")]
            self.jccs.push_screen(ChoiceModal(title, [(ref, f"{ref}  {kind}") for ref, kind in refs], current_ref), chosen)
        self.jccs.submit(JobSpec(JobKind.READ, "List git refs", (), self.jccs.backend.check.refs_body(root), cwd=root, on_done=done))

    def _paste_list(self) -> None:
        """
            `Paste`: the list as text, one path per line.

            Returns
            ----------
            None
                Nothing.
        """
        def chosen(text: str | None) -> None:
            if text is not None:
                paths: tuple[str, ...] = tuple(dict.fromkeys(line.strip() for line in text.splitlines() if line.strip()))
                self._change(list_paths=paths, list_file=None, list_nul=False)
                self._loading = True
                self.query_one("#list-nul", Checkbox).value = False
                self._loading = False
        self.jccs.push_screen(PasteModal("\n".join(self.draft.list_paths)), chosen)

    def _load_list(self) -> None:
        """
            `Load`: a list file (one path per line, or NUL-separated); an unreadable file is an error of the picker.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.tools import FilePickerModal

        root: Any = self.jccs.session.root
        if root is None:
            return

        def chosen(path: Any) -> None:
            if path is None:
                return
            try:
                raw: bytes = Path(path).read_bytes()
            except OSError as error:
                self.jccs.show_error(f"Cannot read {path}", f"{error.strerror or error}.", "Choose a readable list file.")
                return
            text: str = raw.decode("utf-8", "surrogateescape")
            nul: bool = "\0" in text
            entries: list[str] = text.split("\0") if nul else text.splitlines()
            paths: tuple[str, ...] = tuple(dict.fromkeys(entry.strip() for entry in entries if entry.strip()))
            try:
                shown: str = Path(path).resolve().relative_to(root).as_posix()
            except ValueError:
                shown = str(path)
            self._change(list_paths=paths, list_file=shown, list_nul=nul)
            self._loading = True
            self.query_one("#list-nul", Checkbox).value = nul
            self._loading = False
        self.jccs.push_screen(FilePickerModal("Load a list of paths", root, must_exist=True, confirm="Load"), chosen)

    @on(ValueList.PickRequested, "#run-paths")
    def _pick_path(self, event: ValueList.PickRequested) -> None:
        """
            `Add` of the paths: the file picker rooted at the project (files and directories).

            Parameters
            ----------
            event : ValueList.PickRequested
                The request.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.tools import FilePickerModal

        event.stop()
        root: Any = self.jccs.session.root
        if root is None:
            return

        def chosen(path: Any) -> None:
            if path is None:
                return
            resolved: Path = Path(path).resolve()
            try:
                relative: str = resolved.relative_to(root).as_posix()
            except ValueError:
                self.jccs.toast(f"{path}: outside the project.", "warning")
                return
            event.editor.add(relative or ".")
        self.jccs.push_screen(FilePickerModal("Add a path", root, must_exist=True, confirm="Add"), chosen)

    @on(ValueList.Changed)
    def _list_changed(self, event: ValueList.Changed) -> None:
        """
            Paths, include and exclude lists.

            Parameters
            ----------
            event : ValueList.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        values: tuple[str, ...] = tuple(event.editor.values)
        if event.editor.id == "run-paths":
            self._change(paths=values)
        elif event.editor.id == "run-include":
            self._change(include=values)
            self._preview_files()
        elif event.editor.id == "run-exclude":
            self._change(exclude=values)
            self._preview_files()

    def _remove_missing(self) -> None:
        """
            `Remove missing`: drop the paths that do not exist or are outside the project.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.run_settings import path_problem

        root: Any = self.jccs.session.root
        if root is None:
            return
        paths: tuple[str, ...] = tuple(path for path in self.draft.paths if path_problem(root, path) is None)
        list_paths: tuple[str, ...] = tuple(path for path in self.draft.list_paths if path_problem(root, path) is None)
        self.query_one("#run-paths", ValueList).set_values(paths)
        self._change(paths=paths, list_paths=list_paths)

    def _preview_files(self) -> None:
        """
            `38 of 42 files analysed`: discovery and glob match in a `read` job, 300 ms after the last change.

            Returns
            ----------
            None
                Nothing.
        """
        if self._files_timer is not None:
            self._files_timer.stop()
        self._files_timer = self.set_timer(CHECK_DELAY, self._run_files_preview)

    def _run_files_preview(self) -> None:
        """
            Start the files preview job.

            Returns
            ----------
            None
                Nothing.
        """
        root: Any = self.jccs.session.root
        if root is None:
            return
        include, exclude = self.draft.include, self.draft.exclude

        def done(job: Job) -> None:
            if not self.is_mounted or (self.draft.include, self.draft.exclude) != (include, exclude):
                return
            result: Any = job.result
            self._files_line = f"{result[0]} of {result[1]} files analysed" if isinstance(result, tuple) else (str(result) if result else "")
            self._refresh()
        self.jccs.submit(JobSpec(JobKind.READ, "Preview the analysed files", (), self.jccs.backend.check.files_preview_body(root, self.jccs.session.config_file, include, exclude),
                                 cwd=root, on_done=done))

    # ------------------------------------------------------------------ rules

    def _chosen_sets(self, config: ConfigValues | None = None) -> dict[str, str]:
        """
            Bare set of each language for the draft: its Ruleset fields, else the session and configuration sets.

            Parameters
            ----------
            config : ConfigValues | None
                Configuration values (default: read them).

            Returns
            ----------
            dict[str, str]
                Set per language.
        """
        values: ConfigValues = config or self._config()
        return {**values.rulesets, **dict(self.draft.rulesets)}

    def _qualified_sets(self) -> dict[str, str]:
        """
            Qualified set of each language for the draft (the scope of the rule list).

            Returns
            ----------
            dict[str, str]
                `{"c": "jccs:epitech"}`.
        """
        report: Any = self.jccs.session.analysed
        if report is None:
            return {}
        sets: dict[str, str] = dict(report.plan.rulesets.sets) if report.plan.rulesets is not None else {}
        for language, name in self._chosen_sets().items():
            found: tuple[Any, ...] = report.catalog.rulesets.find(name, language)
            if found:
                sets[language] = found[0].qualified
        return sets

    def _ruleset_chosen(self, language: str, name: str) -> None:
        """
            A Ruleset field changed: the run uses `--ruleset <language>=<set>` unless the set is the session one
            (ui/04 section 3.3); the rule list follows the set.

            Parameters
            ----------
            language : str
                Language of the field.
            name : str
                Set chosen.

            Returns
            ----------
            None
                Nothing.
        """
        pairs: list[tuple[str, str]] = [pair for pair in self.draft.rulesets if pair[0] != language]
        pairs.append((language, name))
        self._change(rulesets=tuple(sorted(pairs)))
        self._loading = True
        self._fill_rules()
        self._loading = False

    def _scoped_entries(self) -> list[Any]:
        """
            Catalog entries the rule list shows: the rules of the chosen sets and the custom rules in scope, plus the
            rules of other sets the selection already names (SET-09).

            Returns
            ----------
            list[Any]
                The entries.
        """
        entries: list[Any] = self.jccs.backend.check.catalog(self.jccs.session.analysed)
        sets: dict[str, str] = self._qualified_sets()
        chosen: set[str] = set(self.draft.only or ())
        return [entry for entry in entries if entry.in_scope(sets) or entry.rule_id in chosen or entry.group in chosen]

    def _fill_rules(self) -> None:
        """
            Rule selector: one entry per group (`-R jccs:epitech/functions/*`) and per rule (`-R <qualified id>`),
            with tags `off`, `preview`, `custom`; `/` filters by code, id and title.

            Returns
            ----------
            None
                Nothing.
        """
        entries: list[Any] = self._scoped_entries()
        selection: SelectionList[str] = self.query_one("#rules-list", SelectionList)
        chosen: set[str] = set(self.draft.only or ())
        selection.clear_options()
        self._listed_values = set()
        needle: str = self._rule_filter.lower()
        groups: list[str] = list(dict.fromkeys(entry.group for entry in entries))
        for group in groups:
            members: list[Any] = [entry for entry in entries if entry.group == group and (not needle or needle in f"{entry.code} {entry.rule_id} {entry.title}".lower())]
            if needle and not members:
                continue
            selection.add_option((Text(f"{group[:-2]} (every rule)"), group, group in chosen))
            self._listed_values.add(group)
            for entry in members:
                tags: str = f"  [{', '.join(entry.tags)}]" if entry.tags else ""
                note: str = "  disabled in the config, runs with --only" if "off" in entry.tags and entry.rule_id in chosen else ""
                selection.add_option((Text(f"  {entry.code:<6} {entry.rule_id}  {entry.title[:40]}{tags}{note}"), entry.rule_id, entry.rule_id in chosen))
                self._listed_values.add(entry.rule_id)
        selection.disabled = self.draft.only is None
        self._update_rules_count()

    def _selected_ids(self, entries: list[Any]) -> set[str]:
        """
            Rule IDs the `-R` selectors of the draft select.

            Parameters
            ----------
            entries : list[Any]
                Catalog entries.

            Returns
            ----------
            set[str]
                The IDs.
        """
        chosen: set[str] = set(self.draft.only or ())
        return {entry.rule_id for entry in entries if entry.rule_id in chosen or entry.group in chosen}

    def _update_rules_count(self) -> None:
        """
            `12 of 87 rules`.

            Returns
            ----------
            None
                Nothing.
        """
        entries: list[Any] = self._scoped_entries()
        total: int = len(entries)
        if self.draft.only is None:
            enabled: int = sum(1 for entry in entries if entry.enabled)
            self.query_one("#rules-count", Static).update(f"every enabled rule ({enabled})")
            return
        self.query_one("#rules-count", Static).update(f"{len(self._selected_ids(entries))} of {total} rules")

    def _selection_to_only(self) -> tuple[str, ...]:
        """
            `-R` selectors of the selected entries (a whole group becomes `<group>/*`, its rules are left out).

            Returns
            ----------
            tuple[str, ...]
                The selectors.
        """
        selection: SelectionList[str] = self.query_one("#rules-list", SelectionList)
        values: list[str] = list(selection.selected)
        selectors: list[str] = sorted(selector for selector in self.draft.only or () if not self._listed(selector))
        groups: set[str] = {value for value in values if value.endswith("/" + ANY_RULE)}
        selectors.extend(sorted(group for group in groups if group not in selectors))
        for value in values:
            if value in groups:
                continue
            if value[:-len(value.rpartition("/")[2])] + ANY_RULE not in groups and value not in selectors:
                selectors.append(value)
        return tuple(selectors)

    def _listed(self, selector: str) -> bool:
        """
            Whether a `-R` selector is an entry of the filtered rule list.

            Parameters
            ----------
            selector : str
                Qualified ID or group.

            Returns
            ----------
            bool
                True when listed.
        """
        return selector in self._listed_values

    @on(SelectionList.SelectedChanged, "#rules-list")
    def _rules_changed(self, event: SelectionList.SelectedChanged) -> None:
        """
            Rule selection (`Space` toggles).

            Parameters
            ----------
            event : SelectionList.SelectedChanged
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self._loading or self.draft.only is None:
            return
        self._change(only=self._selection_to_only())

    @on(Checkbox.Changed, "#rules-only")
    def _only_toggled(self, event: Checkbox.Changed) -> None:
        """
            `Only these rules`: off lets the configuration decide; on starts with no rule (K12 until one is chosen).

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._change(only=() if event.value else None)
        self._loading = True
        self._fill_rules()
        self._loading = False

    @on(Input.Changed, "#rules-search")
    def _rules_search(self, event: Input.Changed) -> None:
        """
            Filter the rule list.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._rule_filter = event.value.strip()
        self._loading = True
        self._fill_rules()
        self._loading = False

    def _select_rules(self, everything: bool) -> None:
        """
            `+` every listed entry, `-` none.

            Parameters
            ----------
            everything : bool
                Select all, or none.

            Returns
            ----------
            None
                Nothing.
        """
        if self.draft.only is None:
            self.query_one("#rules-only", Checkbox).value = True
        selection: SelectionList[str] = self.query_one("#rules-list", SelectionList)
        self._loading = True
        selection.select_all() if everything else selection.deselect_all()
        self._loading = False
        self._change(only=self._selection_to_only())

    def action_all_rules(self) -> None:
        """
            `+`: select every listed rule (opens the Rules section).

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#section-rules", Collapsible).collapsed = False
        self._select_rules(True)

    def action_no_rule(self) -> None:
        """
            `-`: select no rule (K12 until one is chosen).

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#section-rules", Collapsible).collapsed = False
        self._select_rules(False)

    def action_search_rules(self) -> None:
        """
            `/`: search the rules by code, id and title.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#section-rules", Collapsible).collapsed = False
        self.query_one("#rules-search", Input).focus()

    def _rules_of_findings(self) -> None:
        """
            `Only rules of the shown findings`: the rules of the rows the Findings table lists.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = self.jccs.pane("findings")
        rows: list[Any] = list(getattr(pane, "listed", []))
        if not rows:
            model: Any = current_model(self.jccs)
            rows = list(model.shown) if model is not None else []
        pairs: list[str] = []
        for row in rows:
            if row.internal or "/" not in row.rule_id:
                continue
            if row.rule_id not in pairs:
                pairs.append(row.rule_id)
        if not pairs:
            self.jccs.toast("No rule in the shown findings.", "warning")
            return
        self._loading = True
        self.query_one("#rules-only", Checkbox).value = True
        self._loading = False
        self._change(only=tuple(pairs))
        self._loading = True
        self._fill_rules()
        self._loading = False

    # ------------------------------------------------------------------ overrides

    def _fill_overrides(self) -> None:
        """
            Overrides table: rule, argument, value, configuration or default value.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#overrides-table", DataTable)
        table.clear()
        entries: dict[str, Any] = {entry.rule_id: entry for entry in self.jccs.backend.check.catalog(self.jccs.session.analysed)}
        for rule_id, argument, value in self.draft.overrides:
            entry: Any = entries.get(rule_id)
            default: str = entry.arguments.get(argument, "") if entry is not None else ""
            table.add_row(Text(f"{entry.code if entry else ''} {rule_id}".strip()), Text(argument), Text(value), Text(default))

    def _update_override_warning(self) -> None:
        """
            K13: an override of a rule that is not active has no effect (warning under the table).

            Returns
            ----------
            None
                Nothing.
        """
        entries: dict[str, Any] = {entry.rule_id: entry for entry in self.jccs.backend.check.catalog(self.jccs.session.analysed)}
        warnings: list[str] = []
        selected: set[str] | None = None
        if self.draft.only is not None:
            selected = self._selected_ids(list(entries.values()))
        for rule_id, _, _ in self.draft.overrides:
            entry: Any = entries.get(rule_id)
            active: bool = (entry is not None and entry.enabled) if selected is None else rule_id in selected
            if entry is not None and not active:
                warnings.append(f"{entry.code} is disabled: the override has no effect")
        self.query_one("#overrides-warning", Static).update("\n".join(dict.fromkeys(warnings)))

    def _add_override(self) -> None:
        """
            Add an override: rule (from the catalog, E47), argument (select), value (validated with its ArgumentSpec).

            Returns
            ----------
            None
                Nothing.
        """
        report: Any = self.jccs.session.analysed
        if report is None:
            self.jccs.toast("Run the check first: overrides need the rule catalog.", "warning")
            return
        backend: Any = self.jccs.backend.check

        def rule_error(value: str) -> str | None:
            if not value.strip():
                return "Enter a rule code or id."
            problem: str | None = backend.selector_error(report, value.strip())
            if problem:
                return problem
            return None if backend.resolve_rule(report, value.strip()) else "Name one rule, not a category."

        def rule_chosen(value: str | None) -> None:
            if not value:
                return
            rule_id: str | None = backend.resolve_rule(report, value.strip())
            entry: Any = next((item for item in backend.catalog(report) if item.rule_id == rule_id), None)
            if entry is None or not entry.arguments:
                self.jccs.toast(f"{value} has no argument to override.", "warning")
                return

            def argument_chosen(argument: str | None) -> None:
                if not argument:
                    return

                def value_error(raw: str) -> str | None:
                    return backend.override_error(report, entry.rule_id, argument, raw) if raw != "" else "Enter a value."

                def value_chosen(raw: str | None) -> None:
                    if raw is None:
                        return
                    overrides: list[tuple[str, str, str]] = [item for item in self.draft.overrides if item[:2] != (entry.rule_id, argument)]
                    overrides.append((entry.rule_id, argument, raw))
                    self._change(overrides=tuple(overrides))
                    self._fill_overrides()
                self.jccs.push_screen(InputModal(f"{entry.code} {argument}", f"Value (config / default: {entry.arguments[argument]})",
                                                 entry.arguments[argument], validate=value_error, confirm="Add"), value_chosen)
            self.jccs.push_screen(ChoiceModal(f"Argument of {entry.code}", [(name, f"{name}  ({default})") for name, default in entry.arguments.items()]), argument_chosen)
        self.jccs.push_screen(InputModal("Override a rule argument", "Rule (code or id)", "", validate=rule_error, confirm="Next"), rule_chosen)

    def _delete_override(self) -> None:
        """
            Delete the selected override.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#overrides-table", DataTable)
        if not self.draft.overrides:
            return
        index: int = table.cursor_row if 0 <= table.cursor_row < len(self.draft.overrides) else len(self.draft.overrides) - 1
        overrides: list[tuple[str, str, str]] = list(self.draft.overrides)
        del overrides[index]
        self._change(overrides=tuple(overrides))
        self._fill_overrides()

    # ------------------------------------------------------------------ outcome, display, advanced

    @on(Select.Changed)
    def _select_changed(self, event: Select.Changed) -> None:
        """
            Selects: fail on, min severity, group by, log format, trace.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        value: Any = event.value
        if not isinstance(value, str):
            return
        if (event.select.id or "").startswith("ruleset-"):
            self._ruleset_chosen((event.select.id or "")[len("ruleset-"):], value)
            return
        fields: dict[str, str] = {"fail-on": "fail_on", "min-severity": "min_severity", "group-by": "group_by", "log-format": "log_format", "trace": "trace"}
        name: str | None = fields.get(event.select.id or "")
        if name is None:
            return
        if name == "fail_on" and self.draft.effective_strict(self._config()):
            return
        values: dict[str, Any] = {name: value}
        if name == "group_by" and value == "flat":
            values["top"] = None
        self._change(**values)

    @on(Checkbox.Changed)
    def _checkbox_changed(self, event: Checkbox.Changed) -> None:
        """
            Check boxes: strict, since last, explain, summary only, history, run log, show log, NUL-separated.

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        fields: dict[str, str] = {"strict": "strict", "since-last": "since_last", "explain": "explain", "summary-only": "summary_only",
                                  "record-history": "record_history", "run-log": "run_log", "show-log": "show_log", "list-nul": "list_nul",
                                  "no-baseline": "no_baseline"}
        name: str | None = fields.get(event.checkbox.id or "")
        if name is None:
            return
        values: dict[str, Any] = {name: event.value}
        if name == "strict":
            values["strict"] = True if event.value else None
        if name == "run_log" and not event.value:
            values["show_log"] = False
        self._change(**values)

    @on(Input.Changed, "#max-errors")
    def _max_errors(self, event: Input.Changed) -> None:
        """
            Max errors: an integer >= 0 (K10).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        text: str = event.value.strip()
        self._change(max_errors=int(text) if text.isdigit() else (-1 if text else None))

    def _parallel_text(self) -> str:
        """
            Text of the Parallel workers field: the worker count, or `auto`.

            Returns
            ----------
            str
                The text.
        """
        return AUTO_KEYWORD if self.draft.parallel is None else str(self.draft.parallel)

    @on(Input.Changed, "#parallel")
    def _parallel(self, event: Input.Changed) -> None:
        """
            Parallel workers: `auto` (or empty) or an integer >= 1, like `--parallel`; anything else is refused.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        text: str = event.value.strip()
        if not text or text == AUTO_KEYWORD:
            self._change(parallel=None)
        else:
            self._change(parallel=int(text) if text.isdigit() else 0)

    @on(Input.Changed, "#top")
    def _top(self, event: Input.Changed) -> None:
        """
            Top: an integer >= 1, empty for all (K30).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        text: str = event.value.strip()
        self._change(top=int(text) if text.isdigit() else (0 if text else None))

    @on(Input.Changed, "#baseline")
    def _baseline(self, event: Input.Changed) -> None:
        """
            Baseline file of the run (plan 36, POLISH-03); empty follows `[jccs] baseline`.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._change(baseline=event.value.strip() or None)

    @on(Input.Changed, "#changed-lines")
    def _changed_lines(self, event: Input.Changed) -> None:
        """
            Ref of `--changed-lines` (plan 36, POLISH-03); empty for every line.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._change(changed_lines=event.value.strip() or None)

    @on(Input.Changed, "#cache-dir")
    def _cache_dir(self, event: Input.Changed) -> None:
        """
            Cache directory (relative to the project root, the working directory of UI jobs).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._change(cache_dir=event.value.strip() or None)

    @on(RadioSet.Changed, "#cache")
    def _cache(self, event: RadioSet.Changed) -> None:
        """
            Cache: project cache, directory, off (K5).

            Parameters
            ----------
            event : RadioSet.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._change(cache=(event.pressed.id or "cache-config").removeprefix("cache-"))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons of the panel.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        button: str = event.button.id or ""
        handlers: dict[str, Any] = {
            "run-run": self.action_run, "run-save": self.action_save_preset, "run-reset": self.action_reset_all,
            "run-write": self.action_write_config, "changed-pick": self._pick_ref, "changed-lines-pick": lambda: self._pick_ref("changed-lines"), "list-paste": self._paste_list,
            "list-load": self._load_list, "paths-missing": self._remove_missing, "rules-all": lambda: self._select_rules(True),
            "rules-none": lambda: self._select_rules(False), "rules-shown": self._rules_of_findings,
            "overrides-add": self._add_override, "overrides-delete": self._delete_override,
            "config-change": lambda: (self.dismiss(None), self.jccs.show_tab("project", "configuration")),
        }
        if button.startswith("reset-"):
            event.stop()
            self._reset_field(button.removeprefix("reset-"))
            return
        handler: Any = handlers.get(button)
        if handler is not None:
            event.stop()
            handler()

    def on_resize(self) -> None:
        """
            60 columns, the whole width on a narrow terminal (ui/04 section 3).

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#run-panel").styles.width = "100%" if self.app.size.width < 100 else 60

    def on_click(self, event: Any) -> None:
        """
            A click on the command line copies it; a click outside the drawer closes it.

            Parameters
            ----------
            event : Any
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if getattr(event.widget, "id", None) == "run-command":
            self.action_copy_command()
            return
        super().on_click(event)

    # ------------------------------------------------------------------ actions

    def action_run(self) -> None:
        """
            `F5`, `Run`: run with these settings; the panel stays open. Invalid settings run nothing (section 2.6).

            Returns
            ----------
            None
                Nothing.
        """
        if self.errors:
            field: str = next(iter(self.errors))
            self.jccs.toast(f"Run settings invalid: {field}", "warning")
            section: str = section_of(field)
            self.query_one(f"#section-{section}", Collapsible).collapsed = False
            return
        save_settings(self.jccs, self.draft.normalized(self._config()), keep_preset=True)
        self._start_key = self.draft.analysis_key()
        self.jccs.run_check()

    def action_close(self) -> None:
        """
            `Escape`, `R`: close; focus returns to the opener. A pending analysis change is said in a toast.

            Returns
            ----------
            None
                Nothing.
        """
        if current(self.jccs.session).analysis_key() != self._start_key and not self.jccs.session.running:
            self.jccs.toast("Run settings changed: r runs the check with them")
        self.dismiss(None)

    def action_copy_command(self) -> None:
        """
            `y`: copy the equivalent command line (outside text fields).

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.copy(self.draft.command_line(None, self.jccs.session.config_file, session_rulesets=self.jccs.session.rulesets,
                                               no_suppressions=self.jccs.session.no_suppressions, max_memory=self.jccs.session.max_memory), "the command line")

    def _reset_field(self, name: str) -> None:
        """
            `[reset]` of a row, `F8`: the field back to None or the UI default.

            Parameters
            ----------
            name : str
                Field name.

            Returns
            ----------
            None
                Nothing.
        """
        if name.startswith("ruleset-"):
            language: str = name.removeprefix("ruleset-")
            self.draft = replace(self.draft, rulesets=tuple(pair for pair in self.draft.rulesets if pair[0] != language))
        else:
            self.draft = self.draft.reset_field(name)
        self._sync_widgets()
        self._change()

    def action_reset_field(self) -> None:
        """
            `F8`: reset the focused field.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Widget | None = self.focused
        ids: dict[str, str] = {
            "fail-on": "fail_on", "strict": "strict", "max-errors": "max_errors", "min-severity": "min_severity", "since-last": "since_last",
            "group-by": "group_by", "top": "top", "explain": "explain", "summary-only": "summary_only", "cache": "cache", "cache-dir": "cache",
            "record-history": "record_history", "run-log": "run_log", "log-format": "log_format", "show-log": "show_log", "trace": "trace", "parallel": "parallel",
            "baseline": "baseline", "no-baseline": "no_baseline", "changed-lines": "changed_lines",
            "run-scope": "scope", "changed-ref": "scope", "rules-only": "only", "rules-list": "only", "overrides-table": "overrides",
        }
        widget: Any = focused
        while widget is not None and getattr(widget, "id", None) not in ids and widget is not self:
            if str(getattr(widget, "id", None) or "").startswith("ruleset-"):
                self._reset_field(widget.id)
                return
            widget = widget.parent
        if widget is None or widget is self:
            if focused is not None and getattr(focused, "parent", None) is not None:
                parent: Any = focused.parent
                while parent is not None and not isinstance(parent, ValueList):
                    parent = parent.parent
                if isinstance(parent, ValueList):
                    self._reset_field({"run-paths": "scope", "run-include": "include", "run-exclude": "exclude"}.get(parent.id or "", "scope"))
            return
        self._reset_field(ids[widget.id])

    def action_reset_all(self) -> None:
        """
            `F9`, `Reset`: every field back; asks when at least one differs (`Enter` accepts: nothing is lost).

            Returns
            ----------
            None
                Nothing.
        """
        differing: list[str] = self.draft.differing(self._config())

        def reset() -> None:
            self.draft = RunSettings()
            self._ref_problem = None
            self._selector_problem = None
            self._sync_widgets()
            self._change()
        if not differing:
            reset()
            return
        count: int = len(differing)
        self.jccs.confirm(f"Reset {count} run setting{'s' if count > 1 else ''} to the configuration?",
                          "Every field follows the configuration again; the display returns to the UI defaults.", "Reset", reset)

    def _sync_widgets(self) -> None:
        """
            Put the draft values back in the widgets (after a reset or a preset), without change messages.

            Returns
            ----------
            None
                Nothing.
        """
        config: ConfigValues = self._config()
        draft: RunSettings = self.draft
        self._loading = True
        try:
            self.query_one(f"#scope-{draft.scope}", RadioButton).value = True
            self.query_one("#changed-ref", Input).value = draft.changed_ref or ""
            self.query_one("#list-nul", Checkbox).value = draft.list_nul
            self.query_one("#run-paths", ValueList).set_values(draft.paths)
            self.query_one("#run-include", ValueList).set_values(draft.include)
            self.query_one("#run-exclude", ValueList).set_values(draft.exclude)
            self.query_one("#rules-only", Checkbox).value = draft.only is not None
            for language, name in self._chosen_sets(config).items():
                if language in config.ruleset_choices:
                    self.query_one(f"#ruleset-{language}", Select).value = name
            self.query_one("#fail-on", Select).value = draft.effective_fail_on(config)
            self.query_one("#strict", Checkbox).value = draft.effective_strict(config)
            self.query_one("#max-errors", Input).value = str(draft.effective_max_errors(config))
            self.query_one("#min-severity", Select).value = draft.min_severity
            self.query_one("#since-last", Checkbox).value = draft.since_last
            self.query_one("#group-by", Select).value = draft.group_by
            self.query_one("#top", Input).value = str(draft.top) if draft.top is not None else ""
            self.query_one("#explain", Checkbox).value = draft.effective_explain(config)
            self.query_one("#summary-only", Checkbox).value = draft.summary_only
            self.query_one(f"#cache-{draft.cache}", RadioButton).value = True
            self.query_one("#cache-dir", Input).value = draft.cache_dir or ""
            self.query_one("#record-history", Checkbox).value = draft.record_history
            self.query_one("#run-log", Checkbox).value = draft.run_log
            self.query_one("#log-format", Select).value = draft.log_format
            self.query_one("#show-log", Checkbox).value = draft.show_log
            self.query_one("#trace", Select).value = draft.trace
            self.query_one("#parallel", Input).value = self._parallel_text()
            self.query_one("#baseline", Input).value = draft.baseline or ""
            self.query_one("#no-baseline", Checkbox).value = draft.no_baseline
            self.query_one("#changed-lines", Input).value = draft.changed_lines or ""
            self._fill_rules()
            self._fill_overrides()
        finally:
            self.call_after_refresh(self._end_loading)

    def _end_loading(self) -> None:
        """
            Accept change messages again (after the widget updates of `_sync_widgets` are handled).

            Returns
            ----------
            None
                Nothing.
        """
        self._loading = False

    # ------------------------------------------------------------------ presets

    def _user_presets(self) -> dict[str, dict[str, Any]]:
        """
            User presets of the project (`state.json`, UIK-04).

            Returns
            ----------
            dict[str, dict[str, Any]]
                Settings by name.
        """
        root: Any = self.jccs.session.root
        if root is None:
            return {}
        stored: Any = self.jccs.state.project(root).setdefault(STATE_PRESETS, {})
        if not isinstance(stored, dict):
            stored = self.jccs.state.project(root)[STATE_PRESETS] = {}
        return stored

    def apply_preset(self, name: str) -> None:
        """
            Apply a preset: every field replaced, display fields included; no check runs (section 2.5).

            Parameters
            ----------
            name : str
                Preset name.

            Returns
            ----------
            None
                Nothing.
        """
        settings: RunSettings | None = builtin_preset(name)
        if settings is None:
            stored: Any = self._user_presets().get(name)
            if stored is None:
                return
            settings = RunSettings.from_dict(stored)
        self.draft = settings
        self._ref_problem = None
        self._sync_widgets()
        self._validate()
        if not self.errors:
            save_settings(self.jccs, self.draft.normalized(self._config()), preset=name)
        if self.draft.scope == "changed" and self.draft.changed_ref:
            self._check_ref()
        self._refresh()

    def action_presets(self) -> None:
        """
            `F2`: presets menu: Apply each preset, Save as, Rename and Delete the user presets; the applied one is
            checked; `Staged files` is disabled outside git.

            Returns
            ----------
            None
                Nothing.
        """
        applied, _ = applied_preset(self.jccs.session)
        git: str | None = self.jccs.session.extra.get(EXTRA_GIT)
        entries: list[MenuEntry] = []
        for name, _ in BUILTIN_PRESETS:
            mark: str = self.jccs.symbols["checked"] if name == applied else self.jccs.symbols["unchecked"]
            disabled: bool = name == PRESET_STAGED and git is not None
            entries.append(MenuEntry(f"{mark} Apply {name}", None if disabled else (lambda name=name: self.apply_preset(name)), git or "" if disabled else ""))
        for name in sorted(self._user_presets()):
            mark = self.jccs.symbols["checked"] if name == applied else self.jccs.symbols["unchecked"]
            entries.append(MenuEntry(f"{mark} Apply {name}", lambda name=name: self.apply_preset(name)))
            entries.append(MenuEntry(f"    Rename {name}", lambda name=name: self._rename_preset(name)))
            entries.append(MenuEntry(f"    Delete {name}", lambda name=name: self._delete_preset(name)))
        entries.append(MenuEntry("Save as...", self.action_save_preset, key="Ctrl+S"))
        self.jccs.open_menu("Run presets", entries)

    def action_save_preset(self) -> None:
        """
            `Ctrl+S`: save the settings as a user preset (1 to 40 characters); an existing name asks to replace it.

            Returns
            ----------
            None
                Nothing.
        """
        presets: dict[str, dict[str, Any]] = self._user_presets()

        def valid(value: str) -> str | None:
            return preset_name_error(value, list(presets), replacing=True)

        def save(name: str) -> None:
            presets[name] = {key: value for key, value in self.draft.to_dict().items() if key != "record_history"}
            save_settings(self.jccs, self.draft.normalized(self._config()), preset=name)
            self.jccs.toast(f"Preset {name} saved")
            self._refresh()

        def chosen(value: str | None) -> None:
            if not value:
                return
            name: str = value.strip()
            if name in presets:
                self.jccs.confirm(f'Replace preset "{name}"?', "Its settings are replaced by the current ones.", "Replace", lambda: save(name))
                return
            save(name)
        self.jccs.push_screen(InputModal("Save run preset", "Name (1 to 40 characters)", "", validate=valid, confirm="Save"), chosen)

    def _rename_preset(self, name: str) -> None:
        """
            Rename a user preset (built-in presets cannot be renamed).

            Parameters
            ----------
            name : str
                Preset name.

            Returns
            ----------
            None
                Nothing.
        """
        if is_builtin_preset(name):
            return
        presets: dict[str, dict[str, Any]] = self._user_presets()

        def valid(value: str) -> str | None:
            return None if value.strip() == name else preset_name_error(value, list(presets))

        def chosen(value: str | None) -> None:
            if not value or value.strip() == name:
                return
            presets[value.strip()] = presets.pop(name)
            applied, modified = applied_preset(self.jccs.session)
            if applied == name:
                self.jccs.session.run_settings["_preset"] = {"name": value.strip(), "modified": modified}
            self._refresh()
        self.jccs.push_screen(InputModal(f"Rename preset {name}", "New name", name, validate=valid, confirm="Rename"), chosen)

    def _delete_preset(self, name: str) -> None:
        """
            Delete a user preset (destructive confirmation, `Enter` cancels).

            Parameters
            ----------
            name : str
                Preset name.

            Returns
            ----------
            None
                Nothing.
        """
        if is_builtin_preset(name):
            return

        def delete() -> None:
            self._user_presets().pop(name, None)
            applied, _ = applied_preset(self.jccs.session)
            if applied == name:
                self.jccs.session.run_settings.pop("_preset", None)
            self._refresh()
        self.jccs.confirm(f'Delete preset "{name}"?', "The run settings in effect are kept.", "Delete", delete, destructive=True)

    # ------------------------------------------------------------------ write to configuration

    def write_edits(self, fields: list[str]) -> list[tuple[str, ...]]:
        """
            Configuration edits of some fields (ui/04 section 2.8, UIK-06).

            Parameters
            ----------
            fields : list[str]
                Fields to write.

            Returns
            ----------
            list[tuple[str, ...]]
                Edits for the backend.
        """
        config: ConfigValues = self._config()
        draft: RunSettings = self.draft
        edits: list[tuple[str, ...]] = []
        if "include" in fields:
            edits.append(("list", "jccs", "include", *config.include, *draft.include))
        if "exclude" in fields:
            edits.append(("list", "jccs", "exclude", *config.exclude, *draft.exclude))
        if "strict" in fields:
            edits.append(("set", "jccs", "strict_heuristics", "true"))
            edits.append(("set", "jccs", "fail_on", "info"))
        elif "fail_on" in fields and draft.fail_on is not None:
            edits.append(("set", "jccs", "fail_on", draft.fail_on))
        if "max_errors" in fields and draft.max_errors is not None:
            edits.append(("set", "jccs", "max_errors", str(draft.max_errors)))
        if "cache" in fields:
            if draft.cache == "off":
                edits.append(("set", "jccs", "cache", "false"))
            elif draft.cache == "directory" and draft.cache_dir:
                edits.append(("set", "jccs", "cache", "true"))
                edits.append(("set", "jccs", "cache_dir", draft.cache_dir))
        if "explain" in fields and draft.explain is not None:
            edits.append(("set", "jccs", "explain", "true" if draft.explain else "false"))
        if "group_by" in fields and draft.group_by != "flat":
            edits.append(("set", "jccs", "group_by", draft.group_by))
        if "overrides" in fields:
            for rule_id, argument, value in draft.overrides:
                edits.append(("rule", rule_id, argument, value))
        return edits

    def action_write_config(self) -> None:
        """
            `Ctrl+W`: choose the differing writable fields, preview the diff of the configuration file, then write it
            in a `config-write` job; the written fields return to None (UIK-06).

            Returns
            ----------
            None
                Nothing.
        """
        writable: tuple[str, ...] = ("include", "exclude", "fail_on", "strict", "max_errors", "cache", "explain", "group_by", "overrides")
        differing: list[str] = [name for name in self.draft.differing(self._config()) if name in writable]
        if self.errors:
            self.jccs.toast("Fix the invalid fields first.", "warning")
            return
        if not differing:
            self.jccs.toast("No run setting with a configuration key differs from the configuration.")
            return
        self.jccs.push_screen(FieldChoiceModal(differing), self._preview_write)

    def _preview_write(self, fields: list[str] | None) -> None:
        """
            Diff preview of the configuration write, then the job.

            Parameters
            ----------
            fields : list[str] | None
                Fields chosen.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.constants import RELOAD_PROJECT, RELOAD_REPORT
        from sources.ui.modals.tools import DiffPreviewModal, Hunk

        if not fields:
            return
        session: Any = self.jccs.session
        report: Any = session.analysed
        if session.root is None or report is None:
            self.jccs.toast("Run the check first.", "warning")
            return
        backend: Any = self.jccs.backend.check
        path: Path = backend.config_file(session.root, session.config_file, report)
        edits: list[tuple[str, ...]] = self.write_edits(fields)
        lines, problem = backend.config_preview(path, report, edits)
        if problem:
            self.jccs.show_error(f"Cannot write {path.name}", problem)
            return

        def written(job: Job) -> None:
            if job.result is not None:
                self.jccs.show_error(f"Cannot write {path.name}", str(job.result), "The file was left unchanged.")
                return
            reset: RunSettings = self.draft
            for name in fields:
                reset = reset.reset_field(name)
            self.draft = reset
            save_settings(self.jccs, reset)
            if self.is_mounted:
                self._sync_widgets()
                self._refresh()
            self.jccs.toast(f"{plural(len(fields), 'run setting')} written to {path.name}")

        def apply(accepted: list[int] | None) -> None:
            if accepted is None:
                return
            self.jccs.submit(JobSpec(JobKind.CONFIG_WRITE, f"Write run settings to {path.name}", (), backend.config_write_body(path, report, edits),
                                     cwd=session.root, on_done=written, reloads=frozenset({RELOAD_PROJECT, RELOAD_REPORT})))
        self.jccs.push_screen(DiffPreviewModal(f"Preview of {path}", [Hunk(str(path), tuple(lines))], confirm="Apply", per_hunk=False), apply)


class FieldChoiceModal(JccsModal):
    """
        Fields written to the configuration, all checked first (ui/04 section 2.8). Result: the chosen fields, or
        None.
        (JccsModal -> FieldChoiceModal)
    """

    def __init__(self, fields: list[str]) -> None:
        """
            Create the modal.

            Parameters
            ----------
            fields : list[str]
                Differing writable fields.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._fields: list[str] = fields

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label("Write to the configuration", classes="dialog-title")
            yield SelectionList[str](*((name, name, True) for name in self._fields), id="write-fields")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Preview", id="confirm", variant="primary")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Accept or cancel.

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
            self.dismiss(list(self.query_one("#write-fields", SelectionList).selected))
        else:
            self.dismiss(None)
