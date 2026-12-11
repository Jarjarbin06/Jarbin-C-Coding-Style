from typing import TYPE_CHECKING, Any, ClassVar

from rich.text import Text
from textual import on
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from sources.constants import EXAMPLE_MODES, EXAMPLE_MODE_TITLES
from sources.ui.backend.rules import ExplainResult
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.dialogs import InputModal, JccsModal
from sources.ui.overlays.explain_keys import KEYS
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Section titles of `explain` drawn bold.
SECTIONS: frozenset[str] = frozenset({"Why", "Rule", "Arguments", "Checks", "Fix", "Example", "Examples", "Turn off"})

# Separator line between several explanations (sources/constants.py EXPLAIN_SEPARATOR is a run of dashes).
SEPARATOR_CHARACTER: str = "-"

# Most suggestions listed under the code prompt.
MAX_SUGGESTIONS: int = 12


class ExplainViewer(JccsModal):
    """
        Explain viewer (ui/06 section 10): `jccs explain <code>` with the session project and configuration, as widgets
        over the same texts, with the example modes, copies and the disable actions. Without a code it asks one.
        (JccsModal -> ExplainViewer)

        Attributes
        ----------
        code : str | None
            Identifier explained.
        path : str | None
            Project-relative path of the file the viewer was opened from (file context).
        result : ExplainResult | None
            Last result.
        index : int
            Explanation shown when several rules match.
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(KEYS)
    CLOSE_ON_OUTSIDE_CLICK: bool = True

    def __init__(self, code: str | None, path: str | None = None) -> None:
        """
            Create the viewer.

            Parameters
            ----------
            code : str | None
                Identifier, None to ask it.
            path : str | None
                File context (a finding's path), None to ask the visible tab (`selected_path()`).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="explain-screen")
        self.code: str | None = code
        self.path: str | None = path
        self.result: ExplainResult | None = None
        self.index: int = 0
        self._starts: list[int] = []
        self._candidates: list[str] | None = None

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
            Build the viewer.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog", id="explain-dialog"):
            yield Label("Explain", classes="dialog-title", id="explain-title")
            yield Banner("", "warning", id="explain-banner")
            yield Static("", id="explain-jump")
            with Vertical(id="explain-prompt"):
                yield Label("Explain code:")
                yield Input("", placeholder="C-F4, functions/number_of_lines, C-L1:space_after_comma, jccs/encoding", id="explain-input")
                yield Static("", id="explain-error", classes="field-error")
                yield OptionList(id="explain-suggestions")
            with VerticalScroll(id="explain-body"):
                yield Static("", id="explain-text")
            yield Static("", id="explain-notes")
            with Horizontal(id="explain-actions"):
                yield Button("Open rule editor", id="explain-editor", compact=True)
                yield Button("Disable in this project", id="explain-disable-project", compact=True)
                yield Button("Disable for this file", id="explain-disable-file", compact=True)
                yield Button("Disable for a glob...", id="explain-disable-glob", compact=True)
                yield Button("Fix them", id="explain-fix", compact=True)
                yield Button("Open source", id="explain-source", compact=True)
            yield Static("Enter open rule editor  v examples  c copy JSON  Y copy text  y copy code  o open link  D duplicate  Escape close",
                         id="explain-keys")

    def on_mount(self) -> None:
        """
            Explain the code, or ask one.

            Returns
            ----------
            None
                Nothing.
        """
        if self.path is None:
            selected: Any = getattr(self.jccs.pane(self.jccs.active_tab), "selected_path", None)
            value: Any = selected() if callable(selected) else None
            self.path = str(value) if value else None
        self.query_one("#explain-dialog").set_class(self.jccs.size.width < 100, "-narrow")
        if self.code:
            self._run(self.code)
        else:
            self._ask()

    # ------------------------------------------------------------------ state

    @property
    def mode(self) -> str:
        """
            Example mode, kept for the session in the Rules pane (shared with the Detail sub-tab).

            Returns
            ----------
            str
                `first`, `all` or `none`.
        """
        pane: Any = self._rules_pane()
        return str(getattr(pane, "example_mode", "first")) if pane is not None else "first"

    def _rules_pane(self) -> Any:
        """
            The Rules pane (change set, model, actions), None when it is a placeholder.

            Returns
            ----------
            Any
                The pane.
        """
        try:
            pane: Any = self.jccs.pane("rules")
        except KeyError:
            return None
        return pane if hasattr(pane, "disable_from_viewer") else None

    def current(self) -> dict[str, Any] | None:
        """
            Summary of the explanation shown.

            Returns
            ----------
            dict[str, Any] | None
                The summary, None before a result.
        """
        if self.result is None or not self.result.entries:
            return None
        return self.result.entries[min(self.index, len(self.result.entries) - 1)]

    # ------------------------------------------------------------------ prompt

    def _ask(self, error: str | None = None, hint: str | None = None, suggestions: tuple[str, ...] = ()) -> None:
        """
            Show the code prompt, with the CLI error and its clickable suggestions.

            Parameters
            ----------
            error : str | None
                Error of the last code.
            hint : str | None
                Its hint.
            suggestions : tuple[str, ...]
                Close identifiers.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#explain-prompt").display = True
        for identifier in ("#explain-body", "#explain-actions", "#explain-notes", "#explain-jump"):
            self.query_one(identifier).display = False
        self.query_one("#explain-title", Label).update("Explain a code")
        field: Input = self.query_one("#explain-input", Input)
        if self.code:
            field.value = self.code
        symbols: Any = self.jccs.symbols
        self.query_one("#explain-error", Static).update(f"{symbols['fail']} {error}" + (f" {hint}" if hint else "") if error else "")
        self._suggest(field.value, suggestions)
        field.focus()

    def _suggest(self, typed: str, suggestions: tuple[str, ...] = ()) -> None:
        """
            Fill the suggestions: the close identifiers of an error, else the identifiers starting with the text.

            Parameters
            ----------
            typed : str
                Text typed.
            suggestions : tuple[str, ...]
                Close identifiers of the last error.

            Returns
            ----------
            None
                Nothing.
        """
        listing: OptionList = self.query_one("#explain-suggestions", OptionList)
        listing.clear_options()
        words: list[str] = list(suggestions)
        if not words and typed.strip():
            if self._candidates is None:
                pane: Any = self._rules_pane()
                self._candidates = self.jccs.backend.rules.explain_candidates(pane.model if pane is not None else None)
            needle: str = typed.strip().lower()
            words = [word for word in self._candidates if word.lower().startswith(needle)][:MAX_SUGGESTIONS]
        for word in words:
            listing.add_option(Option(word, id=word))
        listing.display = bool(words)

    @on(Input.Changed, "#explain-input")
    def _typed(self, event: Input.Changed) -> None:
        """
            Completion while typing.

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
        self._suggest(event.value)

    @on(Input.Submitted, "#explain-input")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Explain the code typed.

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
        if event.value.strip():
            self._run(event.value.strip())

    @on(OptionList.OptionSelected, "#explain-suggestions")
    def _suggestion(self, event: OptionList.OptionSelected) -> None:
        """
            A click on a suggestion explains it.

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
        if event.option.id:
            self._run(event.option.id)

    # ------------------------------------------------------------------ explanation

    def _run(self, code: str) -> None:
        """
            Start the explain job of a code with the session project, configuration and example mode (UIR-15).

            Parameters
            ----------
            code : str
                The identifier.

            Returns
            ----------
            None
                Nothing.
        """
        self.code = code
        session: Any = self.jccs.session
        backend: Any = self.jccs.backend.rules
        mode: str = self.mode
        self.query_one("#explain-title", Label).update(f"Explain {code}")
        self.query_one("#explain-text", Static).update("Loading...")
        spec: JobSpec = JobSpec(JobKind.READ, f"Explain {code}", backend.explain_argv(code, session.root, session.config_file, mode),
                                backend.explain_body(code, session.root, session.config_file, mode), cwd=session.root,
                                on_done=lambda job: self._done(job, code, mode))
        self.jccs.submit(spec)

    def _done(self, job: Job, code: str, mode: str) -> None:
        """
            End of the explain job.

            Parameters
            ----------
            job : Job
                The job.
            code : str
                Identifier asked.
            mode : str
                Example mode asked.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_attached or code != self.code:
            return
        result: Any = job.result
        if not isinstance(result, ExplainResult):
            self._ask(str(job.error or "The explanation failed."))
            return
        if result.error is not None:
            self._ask(result.error, result.hint, result.suggestions)
            return
        self.result = result
        self.index = min(self.index, max(len(result.entries) - 1, 0))
        self._show()

    def _show(self) -> None:
        """
            Draw the explanation (texts of `explain`, section titles bold) and the actions.

            Returns
            ----------
            None
                Nothing.
        """
        result: ExplainResult | None = self.result
        if result is None:
            return
        self.query_one("#explain-prompt").display = False
        self.query_one("#explain-body").display = True
        mode: str = self.mode
        text: Text = Text()
        self._starts = [0]
        for number, line in enumerate(result.text.rstrip("\n").split("\n")):
            if line and set(line) == {SEPARATOR_CHARACTER} and len(line) > 10:
                self._starts.append(number + 1)
                text.append(line + "\n", style="dim")
            elif line in SECTIONS:
                title: str = line + (f"  ({EXAMPLE_MODE_TITLES[mode]})   v: all / hidden" if line in ("Example", "Examples") else "")
                text.append(title + "\n", style="bold")
            elif number in self._starts:
                text.append(line + "\n", style="bold")
            else:
                text.append(line + "\n")
        entry: dict[str, Any] | None = self.current()
        if mode == "none" and entry is not None and not entry["internal"]:
            text.append("\nExamples  (hidden)   v: first pair\n", style="bold")
        self.query_one("#explain-text", Static).update(text)
        jump: Static = self.query_one("#explain-jump", Static)
        if len(result.entries) > 1:
            jump.update(f"{len(result.entries)} rules match {result.query}: " + ", ".join(str(item["rule_id"]) for item in result.entries) + "   n / N jump")
            jump.display = True
        else:
            jump.display = False
        banner: Banner = self.query_one("#explain-banner", Banner)
        if result.warning:
            banner.show_text(f"warning: {result.warning}")
        elif self.jccs.session.root is None and entry is not None and not entry["internal"]:
            banner.show_text("No project: built-in values.", "information")
        else:
            banner.show_text(None)
        self.query_one("#explain-title", Label).update(f"Explain {entry['code'] if entry else result.query}")
        self._notes(entry)
        self._actions(entry)

    def _notes(self, entry: dict[str, Any] | None) -> None:
        """
            Lines kept out of the copies: run overrides of the Run panel and unsaved changes (ui/06 section 10.4).

            Parameters
            ----------
            entry : dict[str, Any] | None
                The explanation shown.

            Returns
            ----------
            None
                Nothing.
        """
        notes: list[str] = []
        if entry is not None and entry["rule_id"]:
            try:
                from sources.ui import run_settings

                for rule_id, argument, value in run_settings.current(self.jccs.session).overrides:
                    if rule_id == entry["rule_id"]:
                        notes.append(f"run override: {argument} = {value} (Run panel, not saved)")
            except Exception:
                pass
            pane: Any = self._rules_pane()
            if pane is not None:
                count: int = len(pane.changes.of_rule(entry["rule_id"]))
                if count:
                    notes.append(f"{count} unsaved change{'s' if count != 1 else ''} in the Rules editor {'are' if count != 1 else 'is'} not shown here")
        widget: Static = self.query_one("#explain-notes", Static)
        widget.update("\n".join(notes))
        widget.display = bool(notes)

    def _actions(self, entry: dict[str, Any] | None) -> None:
        """
            Buttons of the explanation: hidden for internal codes, disabled with the reason when nothing can be
            written (ui/06 section 10.5).

            Parameters
            ----------
            entry : dict[str, Any] | None
                The explanation shown.

            Returns
            ----------
            None
                Nothing.
        """
        actions: Horizontal = self.query_one("#explain-actions", Horizontal)
        internal: bool = entry is None or bool(entry["internal"])
        actions.display = not internal
        if internal or entry is None:
            return
        pane: Any = self._rules_pane()
        reason: str | None = None
        if self.jccs.session.root is None:
            reason = "Open a project first."
        elif pane is None:
            reason = "The Rules tab is not available."
        elif pane.model is not None:
            reason = pane.write_refusal()
        elif self.jccs.session.config_error is not None:
            reason = "The configuration is invalid."
        file_button: Button = self.query_one("#explain-disable-file", Button)
        file_button.display = bool(self.path)
        if self.path:
            file_button.label = f"Disable for {self.path}"
        for identifier in ("#explain-disable-project", "#explain-disable-file", "#explain-disable-glob"):
            button: Button = self.query_one(identifier, Button)
            button.disabled = reason is not None
            button.tooltip = reason
        editor: Button = self.query_one("#explain-editor", Button)
        editor.disabled = self.jccs.session.root is None or pane is None
        source: Button = self.query_one("#explain-source", Button)
        source.display = not entry["builtin"]
        source.label = f"Source: {entry['source']}" if entry["source"] else "Open source"
        fix: Button = self.query_one("#explain-fix", Button)
        report: Any = self.jccs.session.report
        fixable: bool = report is not None and "Safe fix:" in (self.result.text if self.result else "") and any(
            diagnostic.rule_id == entry["rule_id"] for diagnostic in report.result.diagnostics)
        fix.display = fixable

    # ------------------------------------------------------------------ buttons

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Actions of the explanation.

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
        entry: dict[str, Any] | None = self.current()
        if entry is None or not entry["rule_id"]:
            return
        identifier: str = event.button.id or ""
        pane: Any = self._rules_pane()
        rule_id: str = str(entry["rule_id"])
        check: str | None = entry["selected_check"]
        if identifier == "explain-editor":
            self.action_open_editor()
        elif identifier == "explain-disable-project" and pane is not None:
            self.dismiss(None)
            self.jccs.when_pane_ready("rules", lambda: pane.disable_from_viewer(rule_id, check, None))
        elif identifier == "explain-disable-file" and pane is not None and self.path:
            self.dismiss(None)
            path: str = self.path
            self.jccs.when_pane_ready("rules", lambda: pane.disable_from_viewer(rule_id, check, path))
        elif identifier == "explain-disable-glob" and pane is not None:
            def with_glob(glob: Any) -> None:
                if glob:
                    self.dismiss(None)
                    self.jccs.when_pane_ready("rules", lambda: pane.disable_from_viewer(rule_id, check, str(glob).strip()))
            suggestions: list[str] = [item for item in (self.path, "tests/**") if item]
            self.jccs.push_screen(InputModal(f"Disable {entry['code']} for a glob", "Glob (suggestions: " + ", ".join(suggestions) + ")",
                                             suggestions[0], validate=self.jccs.backend.rules.validate_glob, confirm="Disable"), with_glob)
        elif identifier == "explain-source" and pane is not None:
            self.dismiss(None)
            pane.show_rule(rule_id, "custom")
        elif identifier == "explain-fix":
            self.dismiss(None)
            self.jccs.session.extra["fixes_rule"] = rule_id
            self.jccs.show_tab("fixes")

    # ------------------------------------------------------------------ actions

    def action_open_editor(self) -> None:
        """
            `Enter`: close, Rules tab, Editor sub-tab on the rule.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Any = self.focused
        if isinstance(focused, Button) and focused.id != "explain-editor":
            focused.press()
            return
        entry: dict[str, Any] | None = self.current()
        pane: Any = self._rules_pane()
        if entry is None or not entry["rule_id"] or pane is None or self.jccs.session.root is None:
            return
        self.dismiss(None)
        pane.show_rule(str(entry["rule_id"]), "editor", entry["selected_check"])

    def action_examples_mode(self) -> None:
        """
            `v`: first pair, all, hidden (kept for the session); the explanation is computed again.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = self._rules_pane()
        if pane is None or self.code is None:
            return
        pane.example_mode = EXAMPLE_MODES[(EXAMPLE_MODES.index(pane.example_mode) + 1) % len(EXAMPLE_MODES)]
        self._run(self.code)

    def action_copy_json(self) -> None:
        """
            `c`: copy `explain <code> --json` of the current example mode.

            Returns
            ----------
            None
                Nothing.
        """
        if self.result is not None:
            self.jccs.copy(self.result.json, f"explain {self.result.query} --json")

    def action_copy_text(self) -> None:
        """
            `Y`: copy the `explain <code>` text without styling.

            Returns
            ----------
            None
                Nothing.
        """
        if self.result is not None:
            self.jccs.copy(self.result.text, f"explain {self.result.query}")

    def action_copy_code(self) -> None:
        """
            `y`: copy the code.

            Returns
            ----------
            None
                Nothing.
        """
        entry: dict[str, Any] | None = self.current()
        if entry is not None:
            self.jccs.copy(str(entry["code"]), str(entry["code"]))

    def action_open_link(self) -> None:
        """
            `o`: the documentation link in the browser.

            Returns
            ----------
            None
                Nothing.
        """
        entry: dict[str, Any] | None = self.current()
        if entry is not None and entry["doc"]:
            self.jccs.open_url(str(entry["doc"]))
            self.jccs.toast(f"Opened {entry['doc']}")

    def action_duplicate_rule(self) -> None:
        """
            `D`: duplicate the rule as a custom rule.

            Returns
            ----------
            None
                Nothing.
        """
        entry: dict[str, Any] | None = self.current()
        pane: Any = self._rules_pane()
        if entry is None or not entry["rule_id"] or pane is None or self.jccs.session.root is None:
            return
        self.dismiss(None)
        rule_id: str = str(entry["rule_id"])
        self.jccs.when_pane_ready("rules", lambda: pane.duplicate_flow(rule_id))

    def _jump(self, step: int) -> None:
        """
            Move to another matching rule.

            Parameters
            ----------
            step : int
                +1 or -1.

            Returns
            ----------
            None
                Nothing.
        """
        if self.result is None or len(self.result.entries) < 2:
            return
        self.index = (self.index + step) % len(self.result.entries)
        line: int = self._starts[self.index] if self.index < len(self._starts) else 0
        self.query_one("#explain-body", VerticalScroll).scroll_to(y=line, animate=False)
        self._show()

    def action_next_match(self) -> None:
        """
            `n`: next matching rule.

            Returns
            ----------
            None
                Nothing.
        """
        self._jump(1)

    def action_previous_match(self) -> None:
        """
            `N`: previous matching rule.

            Returns
            ----------
            None
                Nothing.
        """
        self._jump(-1)
