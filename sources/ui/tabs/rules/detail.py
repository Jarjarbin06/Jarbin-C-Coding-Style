from typing import Any, ClassVar

from rich.text import Text
from textual import on
from textual.binding import BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, Static

from sources.ui.backend.rules import ExplainResult, RulesModel, RuleView
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.rules.common import LOADING, NO_SELECTION, box, rules_pane, theme_style
from sources.ui.tabs.rules.keys import KEYS


# Example modes cycled by `v` (ui/06 section 10.3): first pair, all (`--examples`), hidden (`--no-examples`).
EXAMPLE_MODES: tuple[str, ...] = ("first", "all", "none")

# Title of each example mode.
EXAMPLE_MODE_TITLES: dict[str, str] = {"first": "first pair", "all": "all", "none": "hidden"}

# Prefix of the `Already disabled by` lines of `explain`.
DISABLED_BY: str = "Already disabled by: "


class DetailView(Horizontal):
    """
        Detail sub-tab (ui/06 section 5): the union of `rule --show` and `explain <code>` for the project, read-only.
        (Horizontal -> DetailView)

        Attributes
        ----------
        stale : bool
            Whether it must be redrawn when shown.
    """

    BINDINGS: ClassVar[list[BindingType]] = textual_bindings(tuple(binding for binding in KEYS if binding.scope == "rules.detail"))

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
        self._explained: tuple[str, str, str] | None = None
        self._result: ExplainResult | None = None
        self._job_key: tuple[str, str, str] | None = None
        self._buttons: int = 0

    def compose(self) -> Any:
        """
            Build the view: facts on the left, the explanation on the right.

            Returns
            ----------
            Any
                The widgets.
        """
        with VerticalScroll(id="rules-detail-left", can_focus=True):
            yield Static("", id="rules-detail-facts")
            yield Button("Findings in the current report", id="rules-detail-findings", compact=True)
        with VerticalScroll(id="rules-detail-right", can_focus=True):
            yield Static("", id="rules-detail-explain")
            yield Vertical(id="rules-detail-disabled-by")

    def default_focus(self) -> Widget | None:
        """
            The first block.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.query_one("#rules-detail-left")

    def refresh_view(self) -> None:
        """
            Draw the selected rule; the explanation comes from an explain job (cached per rule, mode and file).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        facts: Static = self.query_one("#rules-detail-facts", Static)
        explain: Static = self.query_one("#rules-detail-explain", Static)
        findings: Button = self.query_one("#rules-detail-findings", Button)
        self.set_class(self.app.size.width < 120, "-narrow")
        if model is None:
            facts.update(LOADING)
            explain.update("")
            findings.display = False
            return
        view: RuleView | None = model.rule(pane.selected)
        if view is None:
            facts.update(NO_SELECTION)
            explain.update("")
            findings.display = False
            self._clear_disabled_by()
            return
        self.stale = False
        facts.update(self._facts(model, view))
        findings.display = view.hits is not None
        findings.label = f"Findings in the current report: {view.hits} (Enter on this line, h)" if view.hits is not None else ""
        key: tuple[str, str, str] = (view.rule_id, pane.example_mode, model.config_digest)
        if self._explained == key and self._result is not None:
            self._show_explanation(self._result)
            return
        explain.update(Text("Loading the explanation...", style=theme_style(self, "jccs-text-muted")))
        if self._job_key == key:
            return
        self._job_key = key
        session: Any = self.app.session  # type: ignore[attr-defined]
        backend: Any = self.app.backend.rules  # type: ignore[attr-defined]
        spec: JobSpec = JobSpec(JobKind.READ, f"Explain {view.code}", backend.explain_argv(view.rule_id, session.root, session.config_file, pane.example_mode),
                                backend.explain_body(view.rule_id, session.root, session.config_file, pane.example_mode),
                                cwd=session.root, on_done=lambda job: self._explained_done(job, key))
        self.app.submit(spec)  # type: ignore[attr-defined]

    def _explained_done(self, job: Job, key: tuple[str, str, str]) -> None:
        """
            End of the explain job of the Detail.

            Parameters
            ----------
            job : Job
                The job.
            key : tuple[str, str, str]
                (rule, mode, digest) it was asked for.

            Returns
            ----------
            None
                Nothing.
        """
        if self._job_key == key:
            self._job_key = None
        if not isinstance(job.result, ExplainResult):
            return
        self._explained = key
        self._result = job.result
        pane: Any = rules_pane(self)
        model: RulesModel | None = pane.model
        if model is not None and pane.selected == key[0] and pane.example_mode == key[1]:
            self._show_explanation(job.result)

    def _show_explanation(self, result: ExplainResult) -> None:
        """
            Draw the Why, Rule, Fix, Examples, Turn off and See blocks of `explain`.

            Parameters
            ----------
            result : ExplainResult
                The explanation.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        lines: list[str] = result.text.splitlines()
        start: int = next((index for index, line in enumerate(lines) if line == "Why"), 0)
        text: Text = Text()
        for line in lines[start:]:
            if line in ("Why", "Rule", "Arguments", "Checks", "Fix", "Example", "Examples", "Turn off"):
                title: str = line
                if line in ("Example", "Examples"):
                    title += f"  ({pane.example_mode_title()}; v cycles)"
                text.append(title + "\n", style="bold")
            else:
                text.append(line + "\n")
        if pane.example_mode == "none":
            text.append("Examples  (hidden; v cycles)\n", style="bold")
        self.query_one("#rules-detail-explain", Static).update(text)
        self._clear_disabled_by()
        entries: list[str] = [line.strip()[len(DISABLED_BY):] for line in lines if line.strip().startswith(DISABLED_BY)]
        container: Vertical = self.query_one("#rules-detail-disabled-by", Vertical)
        self._buttons += 1
        for index, entry in enumerate(entries):
            container.mount(Button(f"Already disabled by {entry} (open the Editor)", id=f"rules-disabled-by-{self._buttons}-{index}", compact=True))

    def _clear_disabled_by(self) -> None:
        """
            Remove the `Already disabled by` buttons.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#rules-detail-disabled-by", Vertical).remove_children()

    def _facts(self, model: RulesModel, view: RuleView) -> Text:
        """
            Identity, state, metadata, Epitech, arguments and checks blocks (ui/06 section 5).

            Parameters
            ----------
            model : RulesModel
                The model.
            view : RuleView
                The rule.

            Returns
            ----------
            Text
                The text.
        """
        pane: Any = rules_pane(self)
        muted: Any = theme_style(self, "jccs-text-muted")
        text: Text = Text()
        text.append(f"{view.code}  {view.title}\n", style="bold")
        text.append(f"{view.rule_id}\n\n")
        source: str = view.source
        marker: str = "/sources/rules/sets/"
        if view.builtin and marker in source:
            source = "sources/rules/sets/" + source.split(marker, 1)[1]
        elif source.startswith(str(model.root) + "/"):
            source = source[len(str(model.root)) + 1:]
        text.append(f"Origin       {view.origin}" + (f"      Ruleset  {view.ruleset}" if view.ruleset else "") + "\n")
        text.append(f"File         {source}" + (" (read-only)" if view.builtin else "") + "\n")
        text.append(f"Status       {view.status}      Detection  {view.detection}\n")
        severity: str = pane.current_value(view.rule_id, "severity") or view.file_severity
        text.append(f"Severity     {severity}       Rule file  {view.file_severity}\n")
        state: str = pane.rule_state(view)
        off: list[str] = [check.id for check in view.checks if not pane.check_is_on(view, check.id)]
        text.append(f"Enabled      {state}" + (f": {', '.join(off)} off" if state == "partly" else "") + "\n")
        text.append(f"             rule: {view.enabled_origin}\n", style=muted)
        for override in view.overrides:
            text.append(f"             [override:{override.glob}] {override.key} = {override.selector}: {override.effect}\n", style=muted)
        text.append(f"Applies to   {', '.join(view.applies_to)}      Suppressible  {'yes' if view.suppressible else 'no'}\n")
        text.append(f"Aliases      {', '.join(view.aliases) or '-'}      Tags  {', '.join(view.tags) or '-'}\n")
        for key, value in view.lifecycle.items():
            text.append(f"{key.replace('_', ' ').capitalize():<13}{value}\n")
        if view.epitech.get("ref"):
            text.append("\n")
            text.append(f"Epitech      {view.epitech['ref']}  document v{view.epitech.get('version') or '-'}  Banana: {view.epitech.get('banana') or '-'}\n")
            text.append(f"Manual part  {view.epitech.get('manual_part') or '-'}\n")
        if view.arguments:
            text.append("\nArguments\n", style="bold")
            text.append(f"  {'Name':<16}{'Type':<6}{'Value':<10}{'Origin':<10}Default\n", style=muted)
            for argument in view.arguments:
                pending, value = pane.changes.value(view.rule_id, argument.name)
                shown: str = (value if value is not None else argument.default) if pending else argument.value
                text.append(f"  {argument.name:<16}{argument.type:<6}{(shown or '(empty)'):<10}{argument.origin:<10}{argument.default}\n")
                note: str = "; ".join(part for part in (argument.constraint, argument.description) if part)
                if note:
                    text.append(f"    {note}\n", style=muted)
        text.append("\nChecks\n", style="bold")
        for check in view.checks:
            on: bool = pane.check_is_on(view, check.id)
            references: str = " ".join("@" + name for name in check.arguments)
            text.append(f"  {box(self, 'on' if on else 'off')} {check.id:<22}{check.severity:<7}{check.detection:<11}"
                        f"{'safe fix  ' if check.safe_fix else ''}{references}")
            text.append(f"  {check.severity_origin}" + (f"  hits {check.hits}" if check.hits is not None else "") + "\n", style=muted)
        pending: list[Any] = pane.changes.of_rule(view.rule_id)
        if pending:
            text.append("\nPending (not saved)\n", style="bold")
            for change in pending:
                text.append(f"  {change.describe()}\n")
        text.append("\nEnter edit  e explain  o open link  F rule file  c copy rule --show --json  C copy explain --json  D duplicate",
                    style=muted)
        return text

    # ------------------------------------------------------------------ events and actions

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            The Findings line, or an `Already disabled by` entry (opens the Editor at the overrides).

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
        if event.button.id == "rules-detail-findings":
            pane.show_findings()
        else:
            pane.select_sub_tab("editor")
            from sources.ui.tabs.rules.editor import EditorView

            pane.query_one(EditorView).focus_overrides()

    def action_open_editor(self) -> None:
        """
            `Enter`: the Editor of the rule.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Any = self.app.focused
        if isinstance(focused, Button):
            focused.press()
            return
        pane: Any = rules_pane(self)
        if pane.selected is not None:
            pane.select_sub_tab("editor")

    def action_open_link(self) -> None:
        """
            `o`: the documentation link in the browser.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        view: RuleView | None = pane.model.rule(pane.selected) if pane.model is not None else None
        if view is not None and view.doc:
            self.app.open_url(view.doc)
            self.app.toast(f"Opened {view.doc}")  # type: ignore[attr-defined]

    def action_open_file(self) -> None:
        """
            `F`: the rule file, read-only for built-in rules (with `D` offered), in the Custom editor otherwise.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        if pane.selected is not None:
            pane.show_rule(pane.selected, "custom")

    def action_copy_explain_json(self) -> None:
        """
            `C`: copy `explain <code> --json`.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        if self._result is not None and self._explained is not None and self._explained[0] == pane.selected:
            pane.copy_payload(self._result.json, f"explain {self._result.query} --json", "explain.json")
        else:
            self.app.toast("The explanation is loading.", "warning")  # type: ignore[attr-defined]

    def action_examples_mode(self) -> None:
        """
            `v`: cycle the example mode (kept for the session).

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = rules_pane(self)
        pane.example_mode = EXAMPLE_MODES[(EXAMPLE_MODES.index(pane.example_mode) + 1) % len(EXAMPLE_MODES)]
        self.refresh_view()

    def action_show_findings(self) -> None:
        """
            `h`: Findings filtered on the rule.

            Returns
            ----------
            None
                Nothing.
        """
        rules_pane(self).show_findings()
