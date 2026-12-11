from typing import Any, ClassVar

from rich.text import Text
from textual import on
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, Input, Label, OptionList, RadioButton, RadioSet, Select, Static
from textual.widgets.option_list import Option

from sources.constants import NO_SELECTION, RULES_LOADING, SEVERITY_NAMES
from sources.ui.backend.rules import PendingChange, RulesModel, RuleView
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.rules.common import rules_pane, theme_style
from sources.ui.tabs.rules.keys import KEYS


# Value of the `inherit` choice of the selects (the key is removed, UIR-06).
INHERIT: str = "inherit"

# Order rule of the overrides, repeated under the list (ui/06 section 6.3).
OVERRIDE_HELP: str = "Overrides apply in file order; for a file matched by several, the last one wins."


class PendingList(OptionList):
    """
        Pending changes of the Editor; `Delete` reverts the highlighted one (ui/06 section 7.1).
        (OptionList -> PendingList)
    """

    BINDINGS: ClassVar[list[BindingType]] = [Binding("delete", "revert_change", "Revert the change", show=False)]

    def action_revert_change(self) -> None:
        """
            `Delete`: revert the highlighted change.

            Returns
            ----------
            None
                Nothing.
        """
        if self.highlighted is None:
            return
        option: Option = self.get_option_at_index(self.highlighted)
        pane: Any = rules_pane(self)
        changes: list[PendingChange] = list(pane.changes)
        index: int = int(option.id or "-1")
        if 0 <= index < len(changes):
            pane.revert_change(changes[index].identity)


class EditorView(Horizontal):
    """
        Editor sub-tab (ui/06 section 6): the `[rule:<id>]` settings and the overrides of the selected rule as a form;
        every field records a pending change, validated like `rule --set`; the pending pane lists the change set
        with its equivalent commands.
        (Horizontal -> EditorView)

        Attributes
        ----------
        stale : bool
            Whether the form must be rebuilt.
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules.editor"
                                                                    and binding.action != "rules.editor.revert_change"))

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
        self.stale: bool = True
        self._fields: dict[str, str] = {}
        self._built_for: tuple[str | None, str] | None = None
        self._serial: int = 0
        self._form_rule: str | None = None
        self.pending_forced: bool | None = None

    def compose(self) -> Any:
        """
            Build the view: form on the left, pending pane on the right, help line at the bottom.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(id="rules-editor-main"):
            yield Static("", id="rules-editor-title")
            yield VerticalScroll(id="rules-editor-form")
            yield Static("", id="rules-editor-help")
        with Vertical(id="rules-editor-pending"):
            yield Label("Pending changes", id="rules-pending-title")
            yield PendingList(id="rules-pending-list")
            yield Label("Equivalent commands", classes="rules-pane-title")
            yield Static("", id="rules-pending-commands")
            yield Label("Validation", classes="rules-pane-title")
            yield Static("", id="rules-pending-validation")
            with Horizontal(id="rules-pending-buttons"):
                yield Button("Save Ctrl+S", id="rules-save", variant="primary", compact=True)
                yield Button("Diff d", id="rules-diff", compact=True)
                yield Button("Revert u", id="rules-revert", compact=True)

    def default_focus(self) -> Widget | None:
        """
            The first field.

            Returns
            ----------
            Widget | None
                The widget.
        """
        for widget in self.query_one("#rules-editor-form").query("*"):
            if widget.focusable:
                return widget
        return self.query_one("#rules-pending-list")

    # ------------------------------------------------------------------ build

    def refresh_view(self) -> None:
        """
            Rebuild the form when the rule or the model changed, then the pending pane.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        narrow: bool = self.app.size.width < 120
        pending_shown: bool = self.pending_forced if self.pending_forced is not None else not narrow
        self.query_one("#rules-editor-pending").display = pending_shown
        self.query_one("#rules-editor-main").styles.width = "62%" if pending_shown else "1fr"
        key: tuple[str | None, str] = (pane.selected, model.config_digest if model is not None else "")
        if self.stale or key != self._built_for:
            self.stale = False
            self._built_for = key
            self._build(model, model.rule(pane.selected) if model is not None else None)
        self.changes_changed()

    def _build(self, model: RulesModel | None, view: RuleView | None) -> None:
        """
            Mount the fields of a rule.

            Parameters
            ----------
            model : RulesModel | None
                The model.
            view : RuleView | None
                The rule.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        form: VerticalScroll = self.query_one("#rules-editor-form", VerticalScroll)
        form.remove_children()
        self._fields = {}
        self._serial += 1
        self._form_rule = view.rule_id if view is not None else None
        title: Static = self.query_one("#rules-editor-title", Static)
        if model is None or view is None:
            title.update(RULES_LOADING if model is None else NO_SELECTION)
            return
        disabled: bool = pane.write_refusal() is not None and not pane.saving
        reason: str = pane.write_refusal() or ""
        title.update(Text.assemble((f"{view.code}  {view.title}", "bold"), f"   writes {model.config_label} [{view.section}]",
                                   (f"   read-only: {reason}" if disabled else "", "bold")))
        widgets: list[Widget] = []
        muted: Any = theme_style(self, "jccs-text-muted")
        widgets.append(Static(Text("Rule", style="bold"), classes="rules-group"))
        enabled: str | None = pane.current_value(view.rule_id, "enabled")
        inherited: str = "on" if view.status != "preview" else "off"
        radio: RadioSet = RadioSet(
            RadioButton(f"inherit (default: {inherited}; now {'on' if view.active else 'off'})", value=enabled is None, id=self._field_id("enabled", "inherit")),
            RadioButton("on", value=enabled == "true", id=self._field_id("enabled", "on")),
            RadioButton("off", value=enabled == "false", id=self._field_id("enabled", "off")),
            id=self._field_id("enabled"), disabled=disabled,
        )
        radio.border_title = "Enabled"
        widgets.append(radio)
        widgets.append(Static(Text(view.enabled_origin, style=muted), classes="rules-field-note"))
        severity: str | None = pane.current_value(view.rule_id, "severity")
        widgets.append(self._select_row("Severity", "severity", [(f"inherit (rule file: {view.file_severity})", INHERIT), *((level, level) for level in SEVERITY_NAMES)],
                                        severity or INHERIT, disabled))
        widgets.append(Static(Text("Files of this rule", style="bold"), classes="rules-group"))
        for key, label in (("include", "Include"), ("exclude", "Exclude")):
            widgets.extend(self._input_row(label, key, pane.current_value(view.rule_id, key) or "",
                                           "(none: every file)" if key == "include" else "(none)", "globs, comma-separated", disabled))
        widgets.append(Static(Text("Checks          Enabled            Severity", style="bold"), classes="rules-group"))
        for check in view.checks:
            check_enabled: str | None = pane.current_value(view.rule_id, f"check.{check.id}.enabled")
            check_severity: str | None = pane.current_value(view.rule_id, f"check.{check.id}.severity")
            row: Horizontal = Horizontal(
                Label(check.id, classes="rules-field-label"),
                Select([(f"inherit ({'on' if check.enabled else 'off'})", INHERIT), ("on", "true"), ("off", "false")],
                       value=check_enabled or INHERIT, allow_blank=False, id=self._field_id(f"check.{check.id}.enabled"), disabled=disabled, compact=True),
                Select([(f"inherit ({check.file_severity})", INHERIT), *((level, level) for level in SEVERITY_NAMES)], value=check_severity or INHERIT,
                       allow_blank=False, id=self._field_id(f"check.{check.id}.severity"), disabled=disabled, compact=True),
                Label(f"{check.severity}  {check.detection}" + ("  safe fix" if check.safe_fix else ""), classes="rules-field-note"),
                classes="rules-field-row",
            )
            widgets.append(row)
        if view.arguments:
            widgets.append(Static(Text("Arguments", style="bold"), classes="rules-group"))
        for argument in view.arguments:
            current: str | None = pane.current_value(view.rule_id, argument.name)
            constraint: str = f"{argument.type}" + (f", {argument.constraint}" if argument.constraint else "")
            if argument.type == "bool":
                widgets.append(self._select_row(f"{argument.name} ({constraint})", argument.name,
                                                [(f"inherit ({argument.default})", INHERIT), ("true", "true"), ("false", "false")], current or INHERIT, disabled))
            elif argument.type == "enum" and argument.choices:
                widgets.append(self._select_row(f"{argument.name} ({constraint})", argument.name,
                                                [(f"inherit ({argument.default})", INHERIT), *((choice, choice) for choice in argument.choices)],
                                                current if current in argument.choices else INHERIT, disabled))
            else:
                widgets.extend(self._input_row(f"{argument.name}", argument.name, current or "", f"default {argument.default or '(empty)'}", constraint, disabled))
            note: str = f"{argument.origin}" + (f"; default {argument.default}" if argument.origin != "default" else "")
            if argument.run_override is not None:
                note += f"; run override: {argument.name} = {argument.run_override} (Run panel, not saved)"
            if argument.description:
                note += f"; {argument.description}"
            widgets.append(Static(Text(note, style=muted), classes="rules-field-note"))
        widgets.append(Static(Text("Per-file overrides (applied in file order, last wins)", style="bold"), classes="rules-group rules-overrides-title"))
        widgets.extend(self._override_rows(model, view, disabled))
        widgets.append(Horizontal(
            Button(f"+ disable {view.code} for a glob", id=f"rules-override-add-disable-{self._serial}", disabled=disabled, compact=True),
            Button("+ enable for a glob", id=f"rules-override-add-enable-{self._serial}", disabled=disabled, compact=True),
            classes="rules-field-row",
        ))
        widgets.append(Static(Text(OVERRIDE_HELP, style=muted), classes="rules-field-note"))
        form.mount_all(widgets)
        self.query_one("#rules-editor-help", Static).update(
            Text("Tab next field  Enter accepts  Escape restores the field  Ctrl+Backspace or the default button: back to inherit  "
                 "Ctrl+S save  d diff  u revert"))

    def _field_id(self, key: str, suffix: str = "") -> str:
        """
            Widget ID of a field (keys hold dots, IDs cannot); the key is remembered by ID.

            Parameters
            ----------
            key : str
                Setting key.
            suffix : str
                Part of a field (radio buttons).

            Returns
            ----------
            str
                The ID.
        """
        identifier: str = f"rules-field-{self._serial}-{len(self._fields)}"
        if suffix:
            identifier += f"-{suffix}"
        self._fields[identifier] = key
        return identifier

    def _select_row(self, label: str, key: str, options: list[tuple[str, str]], value: str, disabled: bool) -> Horizontal:
        """
            A labelled select.

            Parameters
            ----------
            label : str
                Label.
            key : str
                Setting key.
            options : list[tuple[str, str]]
                (label, value) options.
            value : str
                Current value.
            disabled : bool
                Whether it is disabled.

            Returns
            ----------
            Horizontal
                The row.
        """
        return Horizontal(Label(label, classes="rules-field-label"),
                          Select(options, value=value, allow_blank=False, id=self._field_id(key), disabled=disabled, compact=True),
                          classes="rules-field-row")

    def _input_row(self, label: str, key: str, value: str, placeholder: str, constraint: str, disabled: bool) -> list[Widget]:
        """
            A labelled input with its `[default]` button and its error line.

            Parameters
            ----------
            label : str
                Label.
            key : str
                Setting key.
            value : str
                Current value ("" for inherit).
            placeholder : str
                Placeholder (the default).
            constraint : str
                Type and bounds.
            disabled : bool
                Whether it is disabled.

            Returns
            ----------
            list[Widget]
                The row and its error line.
        """
        identifier: str = self._field_id(key)
        field: Input = Input(value, placeholder=placeholder, id=identifier, disabled=disabled, compact=True)
        field.tooltip = constraint
        error: Static = Static("", id=f"{identifier}-error", classes="field-error")
        error.display = False
        return [Horizontal(Label(label, classes="rules-field-label"), field,
                           Button("default", id=f"{identifier}-default", disabled=disabled, compact=True), classes="rules-field-row"), error]

    def _override_rows(self, model: RulesModel, view: RuleView, disabled: bool) -> list[Widget]:
        """
            One row per override entry naming the rule, with the pending additions and removals.

            Parameters
            ----------
            model : RulesModel
                The model.
            view : RuleView
                The rule.
            disabled : bool
                Whether writes are disabled.

            Returns
            ----------
            list[Widget]
                The rows.
        """
        pane: Any = rules_pane(self)
        rows: list[Widget] = []
        removed: set[tuple[str, str, str]] = {(change.glob, change.key, change.selector) for change in pane.changes
                                              if change.kind.value == "override-remove"}
        for index, override in enumerate(view.overrides):
            gone: bool = (override.glob, override.key, override.selector) in removed
            text: str = f"[override:{override.glob}]  {override.key} = {override.selector}   {override.effect}" + ("   (removed, unsaved)" if gone else "")
            if override.editable and not gone:
                rows.append(Horizontal(Label(text, classes="rules-override-text"),
                                       Button("remove", id=f"rules-override-remove-{self._serial}-{index}", disabled=disabled, compact=True),
                                       classes="rules-field-row"))
            else:
                rows.append(Static(text + ("" if override.editable else "   (Project > Configuration edits it)"), classes="rules-override-text"))
        for change in pane.changes:
            if change.kind.value == "override-add" and change.rule_id == view.rule_id:
                rows.append(Static(f"[override:{change.glob}]  {change.key} += {change.selector}   (added, unsaved)", classes="rules-override-text"))
        if not rows:
            rows.append(Static("No override names this rule.", classes="rules-field-note"))
        return rows

    # ------------------------------------------------------------------ pending pane

    def changes_changed(self) -> None:
        """
            Redraw the pending pane (changes, commands, validation).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        changes: list[PendingChange] = list(pane.changes)
        listing: PendingList = self.query_one("#rules-pending-list", PendingList)
        highlighted: int | None = listing.highlighted
        listing.clear_options()
        for index, change in enumerate(changes):
            note: str = pane.disk_notes.get(change.identity, "")
            listing.add_option(Option(f"{index + 1} {change.describe()}" + (f"  ({note})" if note else ""), id=str(index)))
        if changes:
            listing.highlighted = min(highlighted or 0, len(changes) - 1)
        self.query_one("#rules-pending-title", Label).update(f"Pending changes ({len(changes)})" + ("  Delete reverts one" if changes else ""))
        commands: list[str] = []
        for change in changes:
            section: str = model.rules[change.rule_id].section if model is not None and change.rule_id in model.rules else ""
            commands.append(change.command_text(section))
        if model is not None and model.session_config and changes:
            commands.append(f"jccs rule writes .JCCS/.jccs.ini; this session writes {model.config_label}")
        self.query_one("#rules-pending-commands", Static).update("\n".join(commands) or "-")
        validation: str = "all fields valid" if not pane.invalid_fields else "\n".join(f"{name}: {reason}" for name, reason in pane.invalid_fields.items())
        self.query_one("#rules-pending-validation", Static).update(validation)
        refusal: str | None = pane.write_refusal()
        save: Button = self.query_one("#rules-save", Button)
        save.disabled = not changes or bool(pane.invalid_fields) or refusal is not None
        save.tooltip = refusal or ("Fix the invalid fields first." if pane.invalid_fields else None)
        self.query_one("#rules-diff", Button).disabled = not changes
        self.query_one("#rules-revert", Button).disabled = not changes

    # ------------------------------------------------------------------ field events

    def _record(self, key: str, value: str | None) -> None:
        """
            Record the value of a field when it differs from the current one.

            Parameters
            ----------
            key : str
                Setting key.
            value : str | None
                New value, None for inherit.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        rule_id: str | None = self._form_rule
        if rule_id is None or pane.model is None or rule_id not in pane.model.rules:
            return
        if pane.current_value(rule_id, key) == value:
            return
        if not pane.can_write():
            self.stale = True
            self.refresh_view()
            return
        pane.record(rule_id, key, value, "editor")

    @on(RadioSet.Changed)
    def _radio(self, event: RadioSet.Changed) -> None:
        """
            Enabled radio: inherit, on, off.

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
        identifier: str = event.pressed.id or ""
        if identifier not in self._fields:
            return
        choice: str = identifier.rsplit("-", 1)[-1]
        self._record("enabled", None if choice == "inherit" else "true" if choice == "on" else "false")

    @on(Select.Changed)
    def _select(self, event: Select.Changed) -> None:
        """
            A select field changed.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        key: str | None = self._fields.get(event.select.id or "")
        if key is None or event.value is Select.NULL:
            return
        event.stop()
        self._record(key, None if event.value == INHERIT else str(event.value))

    @on(Input.Changed)
    def _typed(self, event: Input.Changed) -> None:
        """
            Validate a typed value like `rule --set`, on every keystroke; a valid value records a change, an invalid
            one shows its reason under the field and blocks Save (ui/06 section 6.2).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        identifier: str = event.input.id or ""
        key: str | None = self._fields.get(identifier)
        pane: Any = rules_pane(self)
        rule_id: str | None = self._form_rule
        if key is None or rule_id is None or pane.model is None or rule_id not in pane.model.rules:
            return
        event.stop()
        value: str = event.value.strip()
        error_line: Static = self.query_one(f"#{identifier}-error", Static)
        reason: str | None = None if not value else self.app.backend.rules.validate_value(pane.model, rule_id, key, value)  # type: ignore[attr-defined]
        label: str = f"{pane.model.rules[rule_id].code} {key}"
        event.input.set_class(reason is not None, "-invalid")
        if reason is not None:
            symbols: Any = getattr(self.app, "symbols", {})
            error_line.update(f"{symbols.get('fail', 'x')} {reason}")
            error_line.display = True
            pane.invalid_fields[label] = reason
            pane.changes_changed()
            return
        error_line.display = False
        if pane.invalid_fields.pop(label, None) is not None:
            pane.changes_changed()
        self._record(key, ", ".join(part.strip() for part in value.split(",") if part.strip()) if key in ("include", "exclude") else (value or None))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            `[default]`, override buttons, Save, Diff and Revert.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        identifier: str = event.button.id or ""
        pane: Any = rules_pane(self)
        event.stop()
        if identifier == "rules-save":
            pane.action_save()
        elif identifier == "rules-diff":
            pane.action_diff()
        elif identifier == "rules-revert":
            pane.action_revert()
        elif identifier.endswith("-default"):
            field: Input = self.query_one(f"#{identifier.removesuffix('-default')}", Input)
            field.value = ""
        elif identifier.startswith("rules-override-remove-"):
            view: RuleView | None = pane.model.rule(pane.selected) if pane.model is not None else None
            index: int = int(identifier.rsplit("-", 1)[-1])
            if view is not None and index < len(view.overrides) and pane.can_write():
                override: Any = view.overrides[index]
                pane.record_override(view.rule_id, override.glob, override.key, override.selector, False, "editor")
                self.stale = True
                self.refresh_view()
        elif identifier.startswith("rules-override-add-"):
            self.add_override("disable" if identifier.startswith("rules-override-add-disable") else "enable")

    def add_override(self, key: str) -> None:
        """
            `+ disable for a glob` / `+ enable for a glob`: ask the glob (with suggestions), then the rule or one of its
            checks (ui/06 section 6.3).

            Parameters
            ----------
            key : str
                `enable` or `disable`.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        view: RuleView | None = pane.model.rule(pane.selected) if pane.model is not None else None
        if view is None or not pane.can_write():
            return
        suggestions: list[str] = self._glob_suggestions(view)

        def with_glob(glob: Any) -> None:
            if not glob:
                return

            def with_selector(selector: Any) -> None:
                if selector:
                    pane.record_override(view.rule_id, str(glob).strip(), key, str(selector), True, "editor")
                    self.stale = True
                    self.refresh_view()
            if len(view.checks) > 1:
                choices: list[tuple[str, str]] = [(view.code, f"the whole rule ({view.code})")]
                choices.extend((f"{view.code}:{check.id}", f"check {check.id}") for check in view.checks)
                self.app.push_screen(ChoiceModal(f"{key.capitalize()} what for {glob}?", choices, view.code), with_selector)
            else:
                with_selector(view.code)
        self.app.push_screen(InputModal(f"{key.capitalize()} {view.code} for a glob", "Glob (suggestions: " + ", ".join(suggestions) + ")",
                                        suggestions[0] if suggestions else "tests/**", validate=self.app.backend.rules.validate_glob,  # type: ignore[attr-defined]
                                        confirm=key.capitalize()), with_glob)

    def _glob_suggestions(self, view: RuleView) -> list[str]:
        """
            Glob suggestions: `tests/**`, the paths of the current findings of the rule, the top directories.

            Parameters
            ----------
            view : RuleView
                The rule.

            Returns
            ----------
            list[str]
                Up to 6 suggestions.
        """
        suggestions: list[str] = ["tests/**"]
        report: Any = self.app.session.report  # type: ignore[attr-defined]
        if report is not None:
            for diagnostic in report.result.diagnostics:
                if diagnostic.rule_id == view.rule_id and diagnostic.location.path not in suggestions:
                    suggestions.append(diagnostic.location.path)
        model: RulesModel | None = rules_pane(self).model
        if model is not None:
            for path in sorted(report.result.files_analyzed if report is not None else ()):
                top: str = path.split("/", 1)[0]
                if "/" in path and f"{top}/**" not in suggestions:
                    suggestions.append(f"{top}/**")
        return suggestions[:6]

    # ------------------------------------------------------------------ actions

    def action_inherit(self) -> None:
        """
            `Ctrl+Backspace`: the focused field back to inherit.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Any = self.app.focused
        if isinstance(focused, Input) and focused.id in self._fields:
            focused.value = ""
        elif isinstance(focused, Select) and focused.id in self._fields:
            focused.value = INHERIT
        elif isinstance(focused, (RadioSet, RadioButton)):
            self._record("enabled", None)
            self.stale = True
            self.refresh_view()

    def action_toggle_pending(self) -> None:
        """
            `p`: show or hide the pending pane (narrow layout).

            Returns
            ----------
            None
                Nothing.
        """
        shown: bool = bool(self.query_one("#rules-editor-pending").display)
        self.pending_forced = not shown
        self.refresh_view()

    def cancel_field(self) -> bool:
        """
            `Escape` in a field: restore the current value (the pending one, else the file one).

            Returns
            ----------
            bool
                True when a field was restored.
        """
        focused: Any = self.app.focused
        pane: Any = rules_pane(self)
        if isinstance(focused, Input) and focused.id in self._fields and self._form_rule is not None:
            key: str = self._fields[focused.id]
            focused.value = pane.current_value(self._form_rule, key) or ""
            self.query_one("#rules-editor-form").focus()
            return True
        return False

    def focus_overrides(self) -> None:
        """
            Scroll to the overrides of the rule (Detail `Already disabled by` entries).

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_view()
        titles: list[Any] = list(self.query(".rules-overrides-title"))
        if titles:
            self.call_after_refresh(titles[0].scroll_visible)
