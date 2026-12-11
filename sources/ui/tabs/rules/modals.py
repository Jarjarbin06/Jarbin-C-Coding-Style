from typing import Any

from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, Select, Static

from sources.ui.backend.rules import ImportCheck, RulesModel, Validation
from sources.ui.modals.dialogs import JccsModal
from sources.ui.modals.tools import DiffPreviewModal, Hunk


# Value of the category select that asks a new category name.
NEW_CATEGORY: str = "__new__"

# Value of the Language field of the New custom rule modal when no language is written (a C rule, `--language` not
# given).
NO_LANGUAGE: str = "__none__"

# Label of NO_LANGUAGE.
NO_LANGUAGE_LABEL: str = "Not set (C)"


class SettingsDiffModal(DiffPreviewModal):
    """
        Diff of a configuration or rule file write (ui/06 sections 7.3, 8.6, 8.7): the change list above the diff,
        no per-hunk acceptance (UIR-02); `d` opens it with `Apply` disabled.
        (DiffPreviewModal -> SettingsDiffModal)
    """

    def __init__(self, title: str, hunks: list[Hunk], *, preview_only: bool = False, confirm: str = "Apply", default_cancel: bool = False) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            hunks : list[Hunk]
                The hunks (the first title holds the change list).
            preview_only : bool
                Whether `Apply` is disabled.
            confirm : str
                Label of the apply button.
            default_cancel : bool
                Whether `Cancel` has the focus (destructive writes).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(title, hunks, confirm=confirm, per_hunk=False)
        self.preview_only: bool = preview_only
        self._default_cancel: bool = default_cancel

    def on_mount(self) -> None:
        """
            Draw, then focus the default button.

            Returns
            ----------
            None
                Nothing.
        """
        super().on_mount()
        button: Button = self.query_one("#confirm" if not (self.preview_only or self._default_cancel) else "#cancel", Button)
        button.focus()
        if self.preview_only:
            self.query_one("#cancel", Button).label = "Close"

    def _redraw(self) -> None:
        """
            Draw the hunks; `Apply` stays disabled in preview mode.

            Returns
            ----------
            None
                Nothing.
        """
        super()._redraw()
        self.query_one("#hunk-count", Static).update("Ctrl+S saves these changes" if self.preview_only else "Every change is applied at once.")
        if self.preview_only:
            confirm: Button = self.query_one("#confirm", Button)
            confirm.disabled = True
            confirm.tooltip = "Preview only: press Ctrl+S to save."


class NewRuleModal(JccsModal):
    """
        New custom rule (ui/06 section 8.2): category (existing or new), name, language (`rule --create --language`,
        plan 21 section 8), and the template preview; validation of `rule --create`. Result: (category, name,
        language or None), or None.
        (JccsModal -> NewRuleModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False

    def __init__(self, model: RulesModel, backend: Any) -> None:
        """
            Create the modal.

            Parameters
            ----------
            model : RulesModel
                The model (categories).
            backend : Any
                RulesBackend (validation and preview).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._model: RulesModel = model
        self._backend: Any = backend

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        options: list[tuple[str, str]] = [(category, category) for category in self._model.categories]
        options.append(("New category...", NEW_CATEGORY))
        first: str = next((category for category in self._model.categories if self._model.prefixes.get(f"project:{category}") == "custom"),
                          self._model.categories[0] if self._model.categories else NEW_CATEGORY)
        with Vertical(classes="dialog -wide", id="rules-new-dialog"):
            yield Label("New custom rule", classes="dialog-title")
            yield Label("Category")
            yield Select(options, value=first, allow_blank=False, id="new-category")
            yield Input("", placeholder="new_category (snake_case)", id="new-category-name")
            yield Label("Name")
            yield Input("", placeholder="rule_name (snake_case)", id="new-name")
            yield Label("Language")
            languages: list[tuple[str, str]] = [(NO_LANGUAGE_LABEL, NO_LANGUAGE)] + [(language, language) for language in self._backend.languages()]
            yield Select(languages, value=NO_LANGUAGE, allow_blank=False, id="new-language")
            yield Static("", id="error", classes="field-error")
            yield Label("Preview (the file written, a valid preview rule)", classes="hint")
            with VerticalScroll(id="new-preview-box"):
                yield Static("", id="new-preview", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Create", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the name and validate.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#new-category-name", Input).display = self.query_one("#new-category", Select).value == NEW_CATEGORY
        self.query_one("#new-name", Input).focus()
        self._check()

    def _values(self) -> tuple[str, str, str | None]:
        """
            Category, name and language chosen.

            Returns
            ----------
            tuple[str, str, str | None]
                (category, name, language or None when not set).
        """
        selected: Any = self.query_one("#new-category", Select).value
        category: str = self.query_one("#new-category-name", Input).value.strip() if selected == NEW_CATEGORY else str(selected)
        language: Any = self.query_one("#new-language", Select).value
        return category, self.query_one("#new-name", Input).value.strip(), None if language == NO_LANGUAGE else str(language)

    def _check(self) -> bool:
        """
            Validate and refresh the preview.

            Returns
            ----------
            bool
                Whether the values are valid.
        """
        category, name, language = self._values()
        error: str | None = None
        if not name:
            error = "Give a rule name."
        else:
            error = self._backend.check_new_name(self._model, category, name)
        self.query_one("#error", Static).update(f"{self.app.symbols['fail']} {error}" if error else "")  # type: ignore[attr-defined]
        self.query_one("#confirm", Button).disabled = error is not None
        self.query_one("#new-preview", Static).update(self._backend.skeleton(category, name, language))
        return error is None

    @on(Select.Changed, "#new-category")
    def _category(self, event: Select.Changed) -> None:
        """
            Show the new category field when asked.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#new-category-name", Input).display = event.value == NEW_CATEGORY
        self._check()

    @on(Select.Changed, "#new-language")
    def _language(self, event: Select.Changed) -> None:
        """
            Refresh the preview for the language chosen.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._check()

    @on(Input.Changed)
    def _typed(self, event: Input.Changed) -> None:
        """
            Validate while typing.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._check()

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        """
            `Enter` creates when valid.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        if self._check():
            self.dismiss(self._values())

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Create or cancel.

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
        if event.button.id == "confirm" and self._check():
            self.dismiss(self._values())
        elif event.button.id == "cancel":
            self.dismiss(None)


class ImportModal(JccsModal):
    """
        Result of the checks of an import (ui/06 section 8.8): ID, title, category, problems, fixtures, target, and
        the buttons of the case. Result: `import`, `as`, `replace`, `edit`, or None.
        (JccsModal -> ImportModal)
    """

    def __init__(self, check: ImportCheck) -> None:
        """
            Create the modal.

            Parameters
            ----------
            check : ImportCheck
                The checks.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._check: ImportCheck = check

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        check: ImportCheck = self._check
        lines: list[str] = [f"File      {check.source}", f"Rule      {check.rule_id or '(no valid id)'}  {check.title}".rstrip()]
        if check.target is not None:
            lines.append(f"Target    {check.target}" + ("  (exists)" if check.exists else ""))
        for fixture, found in check.fixtures:
            lines.append(f"Fixture   {fixture}  {'found' if found else 'missing'}")
        validation: Validation | None = check.validation
        if validation is not None:
            if validation.examples_run:
                lines.append(f"Examples  {validation.examples_passed} of {validation.examples_total} passed")
            lines.extend(f"Problem   {line}" for line in validation.lines())
            lines.extend(f"Note      {line[len('note: '):]}" for line in validation.note_lines())
        if check.refusal:
            lines.append("")
            lines.append(f"Refused: {check.refusal}")
        elif check.exists:
            lines.append("")
            lines.append("A custom rule with this id exists: import it under another name, or replace it.")
        with Vertical(classes="dialog -wide"):
            yield Label(f"Import {check.source.name}", classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static("\n".join(lines), markup=False, id="import-summary")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                if check.text:
                    yield Button("Edit before import", id="edit")
                if check.refusal is None and check.exists:
                    yield Button("Import as...", id="as")
                    yield Button("Replace", id="replace", variant="error")
                elif check.refusal is None:
                    yield Button("Import", id="import", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the main button.

            Returns
            ----------
            None
                Nothing.
        """
        for button_id in ("#import", "#as", "#edit", "#cancel"):
            found: list[Any] = list(self.query(button_id))
            if found:
                found[0].focus()
                return

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Close with the choice.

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
        self.dismiss(None if event.button.id == "cancel" else event.button.id)


class ValidationModal(JccsModal):
    """
        Result of `rule --validate <path>` (`Validate a file...`, ui/06 section 8.5); `c` copies the JSON.
        (JccsModal -> ValidationModal)
    """

    BINDINGS = [Binding("escape", "close", "Close", show=False), Binding("c", "copy_json", "Copy JSON")]

    def __init__(self, validation: Validation) -> None:
        """
            Create the modal.

            Parameters
            ----------
            validation : Validation
                The result.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._validation: Validation = validation

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        validation: Validation = self._validation
        text: str = f"{validation.path}: valid" if validation.valid else "\n".join(f"{validation.path}:{line}" for line in validation.lines())
        if validation.notes:
            text += "\n" + "\n".join(f"{validation.path}: {line}" for line in validation.note_lines())
        if validation.examples_run:
            text += f"\n\nExamples: {validation.examples_passed} of {validation.examples_total} passed"
        with Vertical(classes="dialog -wide"):
            yield Label(f"Validate {validation.path.name}: {'valid' if validation.valid else 'invalid'}", classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static(text, markup=False, id="validation-text")
            yield Static("c copy rule --validate --json", classes="hint")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Copy JSON", id="copy")
                yield Button("Close", id="cancel", variant="primary")

    def on_mount(self) -> None:
        """
            Focus Close.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#cancel", Button).focus()

    def action_copy_json(self) -> None:
        """
            `c`: copy `rule --validate --json`.

            Returns
            ----------
            None
                Nothing.
        """
        self.app.copy(self._validation.json, "rule --validate --json")  # type: ignore[attr-defined]

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Copy or close.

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
        if event.button.id == "copy":
            self.action_copy_json()
        else:
            self.dismiss(None)
