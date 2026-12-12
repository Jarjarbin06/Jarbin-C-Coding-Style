import difflib
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, Checkbox, ContentSwitcher, Input, OptionList, RadioButton, RadioSet, Static
from textual.widgets.option_list import Option

from sources.constants import CONFIG_FILE_NAME, DEFAULT_PRESET, NO_PRESET, NOT_SET_UP_KEY, PROGRAM_NAME, PROJECT_DIRECTORY_NAME, RELOAD_PROJECT, RELOAD_REPORT
from sources.ui.backend.project import (
    CONFIG_ABSENT,
    CONFIG_EDITED,
    CONFIG_UNTOUCHED,
    HookKind,
    InitAction,
    InitAnswers,
    InitApplyResult,
    InitInspection,
    InitPlan,
    PresetRow,
    StepPreview,
    target_width,
)
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.modals.tools import FilePickerModal
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.keys import INIT_KEYS
from sources.ui.tabs.projects.opening import open_directory
from sources.ui.text import home_relative, plural

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Steps of the wizard (ui/08 section 5.2).
STEPS: tuple[str, ...] = ("Directory", "Preset", "Git hook", "Shell", "Git ignore", "Review", "Result")

# Choice of step 2 that keeps the current configuration (`--preset` not given).
KEEP: str = "__keep__"

# Choice of step 2 that opens the preset file picker.
PRESET_FILE: str = "__file__"

# Kinds of action shown in the past form once done (plan 16 section 3.3).
REVIEW_HEADER: str = "Review: {count}, nothing is written until Apply."


@dataclass
class WizardState:
    """
        Answers of the wizard, kept for the session (ui/08 section 5.2: Escape leaves, answers are kept).
        (dataclass)

        Attributes
        ----------
        root : Path | None
            Directory set up.
        inspection : InitInspection | None
            Result of step 1.
        preset : str
            Choice of step 2: a preset name, NO_PRESET, KEEP, or the path of a preset file.
        preset_error : str
            Error of a preset file chosen with `Preset file...`.
        force_config : bool
            `Replace it (--force)` of step 2.
        hooks : HookKind
            Step 3.
        force_hook : bool
            `Replace it (--force)` of step 3.
        completion : bool
            Step 4.
        force_completion : bool
            `Replace it (--force)` of step 4.
        prompt : bool
            Step 4.
        gitignore : bool
            Step 5.
        step : int
            Step shown (1 to 7).
        visited : set[int]
            Steps already shown.
        plan : InitPlan | None
            Dry run of step 6.
        plan_error : str
            Refusal raised while planning.
        plan_step : int
            Step to go to for the refusal.
        changed : bool
            Whether the plan changed since the review (UIP-13).
        result : InitApplyResult | None
            Result of step 7.
        preview : str
            Preview mode of step 2 and of the review (`description`/`actions` or `ini`).
    """

    root: Path | None = None
    inspection: InitInspection | None = None
    preset: str = DEFAULT_PRESET
    preset_error: str = ""
    force_config: bool = False
    hooks: HookKind = HookKind.NONE
    force_hook: bool = False
    completion: bool = False
    force_completion: bool = False
    prompt: bool = False
    gitignore: bool = True
    step: int = 1
    visited: set[int] = field(default_factory=lambda: {1})
    plan: InitPlan | None = None
    plan_error: str = ""
    plan_step: int = 2
    changed: bool = False
    result: InitApplyResult | None = None
    preview: str = "description"

    @property
    def force(self) -> bool:
        """
            `--force`: one flag for every conflict (plan 16).

            Returns
            ----------
            bool
                True when a `Replace it` box is checked.
        """
        return self.force_config or self.force_hook or self.force_completion

    def answers(self) -> InitAnswers | None:
        """
            The answers as flags (UIJ-06), None without a directory.

            Returns
            ----------
            InitAnswers | None
                The answers.
        """
        if self.root is None:
            return None
        return InitAnswers(self.root, None if self.preset == KEEP else self.preset, self.force, self.hooks, self.completion, self.prompt, self.gitignore)


def _preview_text(preview: StepPreview, app: "JccsApp") -> str:
    """
        What a step would do, as planned (create, keep, replace, backup, print).

        Parameters
        ----------
        preview : StepPreview
            The step.
        app : JccsApp
            The app.

        Returns
        ----------
        str
            The lines.
    """
    lines: list[str] = []
    if preview.error and not preview.actions:
        lines.append(f"cannot: {preview.error}")
        if preview.hint:
            lines.append(preview.hint)
        return "\n".join(lines)
    for action in preview.actions:
        lines.append(action.line(False, max(16, len(action.target))))
    if preview.needs_force:
        lines.append(f"needs --force: {preview.error}")
        if preview.existing:
            lines.append("First lines of the existing file:")
            lines.extend(f"  {line}" for line in preview.existing)
    return "\n".join(lines)


class InitView(Vertical):
    """
        Project > Init (ui/08 section 5, UIP-12): a multi-step form for `jccs init`; the answers become flags with
        `-y`, the plan is the dry run of the command, Apply re-plans and stops when the plan changed (UIP-13).
        (Vertical -> InitView)

        Attributes
        ----------
        state : WizardState
            Answers.
        presets : list[PresetRow]
            Presets of step 2.
    """

    BINDINGS = textual_bindings(INIT_KEYS)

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
        super().__init__(id="project-init", **kwargs)
        self.state: WizardState = WizardState()
        self.presets: list[PresetRow] = []
        self._file_row: PresetRow | None = None
        self._syncing: bool = False
        self._plan_number: int = 0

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
            Build the wizard (ui/08 sections 5.3 to 5.9).

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="init-body"):
            yield OptionList(id="init-steps")
            with ContentSwitcher(id="init-forms", initial="init-step-1"):
                with VerticalScroll(id="init-step-1"):
                    yield Static("Directory to set up (-r). It must exist: jccs never creates it.", markup=False, classes="init-help")
                    with Horizontal(classes="init-row"):
                        yield Input(placeholder="/path/to/project", id="init-root")
                        yield Button("Browse...", id="init-browse", compact=True)
                    yield Static("", markup=False, id="init-inspection")
                with Horizontal(id="init-step-2"):
                    with Vertical(id="init-preset-left"):
                        yield OptionList(id="init-presets")
                        yield Checkbox("Replace it (--force)", id="init-force-config", compact=True)
                        yield Static("", markup=False, id="init-config-state")
                    with VerticalScroll(id="init-preset-right"):
                        yield Static("", markup=False, id="init-preset-preview")
                with VerticalScroll(id="init-step-3"):
                    with RadioSet(id="init-hooks"):
                        yield RadioButton("none", id="init-hook-none", value=True)
                        yield RadioButton("git (.git/hooks/pre-commit)", id="init-hook-git")
                        yield RadioButton("pre-commit (.pre-commit-config.yaml)", id="init-hook-pre-commit")
                    yield Static("", markup=False, id="init-hook-detail")
                    yield Checkbox("Replace it (--force)", id="init-force-hook", compact=True)
                with VerticalScroll(id="init-step-4"):
                    yield Static("JCCS never edits your shell files: the lines to add are printed as next steps.", markup=False, classes="init-help")
                    yield Checkbox("Install the completion (--install-completion)", id="init-completion", compact=True)
                    yield Static("", markup=False, id="init-completion-detail")
                    yield Checkbox("Replace it (--force)", id="init-force-completion", compact=True)
                    yield Checkbox("Show the prompt instructions (--install-prompt)", id="init-prompt", compact=True)
                    yield Static("", markup=False, id="init-prompt-detail")
                with VerticalScroll(id="init-step-5"):
                    yield Checkbox("Add the local state to the root .gitignore", True, id="init-gitignore", compact=True)
                    yield Static("", markup=False, id="init-gitignore-detail")
                with Vertical(id="init-step-6"):
                    with Horizontal(classes="init-row"):
                        yield Static("", markup=False, id="init-review-header")
                        yield Button("Actions", id="init-review-actions", compact=True)
                        yield Button("jccs.ini", id="init-review-ini", compact=True)
                        yield Button("Copy", id="init-review-copy", compact=True)
                    with Horizontal(id="init-refusal-bar"):
                        yield Static("", markup=False, id="init-review-refusal")
                        yield Button("Go to step", id="init-goto", compact=True)
                    with VerticalScroll(id="init-review-scroll"):
                        yield Static("", markup=False, id="init-review")
                with VerticalScroll(id="init-step-7"):
                    yield Static("", markup=False, id="init-result")
                    with Horizontal(classes="init-row"):
                        yield Button("Open project", id="init-open", compact=True)
                        yield Button("Check now", id="init-check", compact=True)
                        yield Button("Copy next steps", id="init-copy-next", compact=True)
        with Horizontal(id="init-footer"):
            yield Static("", markup=False, id="init-command")
            yield Button("Back (alt+b)", id="init-back", compact=True)
            yield Button("Next (alt+n)", id="init-next", compact=True, variant="primary")
            yield Button("Apply (ctrl+s)", id="init-apply", compact=True, variant="primary")

    def on_mount(self) -> None:
        """
            First drawing.

            Returns
            ----------
            None
                Nothing.
        """
        self.render_all()

    def default_focus(self) -> Widget:
        """
            The field of the current step.

            Returns
            ----------
            Widget
                The widget.
        """
        return self.query_one("#init-root", Input) if self.state.step == 1 else self.query_one("#init-steps", OptionList)

    # ------------------------------------------------------------------ data

    def start(self, root: Path) -> None:
        """
            Start the wizard on a directory (Projects `n` and `i`, Open `Set up a nested project here`).

            Parameters
            ----------
            root : Path
                Directory.

            Returns
            ----------
            None
                Nothing.
        """
        self.state = WizardState(root=root.resolve())
        self.query_one("#init-root", Input).value = str(self.state.root)
        self.inspect()
        self.render_all()

    def ensure_root(self) -> None:
        """
            Fill step 1 with the open project when nothing was chosen yet.

            Returns
            ----------
            None
                Nothing.
        """
        if self.state.root is None and self.jccs.session.root is not None:
            self.start(self.jccs.session.root)
        if not self.presets:
            self.load_presets()

    def inspect(self) -> None:
        """
            Step 1: `inspect_init` in a `read` job (ui/08 section 5.3).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.state.root
        if root is None:
            return
        backend: Any = self.jccs.backend.project
        self.state.inspection = None
        self.query_one("#init-inspection", Static).update(f"{self.jccs.symbols['spinner'][0]} inspecting {home_relative(root, self.jccs.services.env)}...")

        def done(job: Job) -> None:
            if isinstance(job.result, InitInspection) and self.state.root == root:
                self.state.inspection = job.result
                self.defaults(job.result)
                self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Inspect for init", (), backend.body(lambda context: backend.inspect(root)), on_done=done))
        if not self.presets:
            self.load_presets()

    def load_presets(self) -> None:
        """
            Presets of step 2 (`available_presets`, the data of `--list-presets`).

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project

        def done(job: Job) -> None:
            if isinstance(job.result, list):
                self.presets = job.result
                self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Presets", ("init", "--list-presets"), backend.body(lambda context: backend.presets()), on_done=done))

    def defaults(self, inspection: InitInspection) -> None:
        """
            Answers from the current state of the directory (ui/08 section 5.2): current preset kept, hook found,
            completion state.

            Parameters
            ----------
            inspection : InitInspection
                Step 1.

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        if inspection.state == CONFIG_EDITED:
            state.preset = KEEP
        elif inspection.state == CONFIG_UNTOUCHED:
            state.preset = inspection.current_preset or NO_PRESET
        else:
            state.preset = DEFAULT_PRESET
        if any(action.kind is InitAction.KEEP for action in inspection.git_hook.actions):
            state.hooks = HookKind.GIT
        elif any(action.kind is InitAction.KEEP for action in inspection.pre_commit.actions[:1]):
            state.hooks = HookKind.PRE_COMMIT
        else:
            state.hooks = HookKind.NONE
        state.completion = inspection.completion_loaded or any(action.kind is InitAction.KEEP for action in inspection.completion.actions)
        state.prompt = False
        state.gitignore = True
        state.force_config = state.force_hook = state.force_completion = False

    # ------------------------------------------------------------------ step rules

    def blocked(self, step: int) -> str | None:
        """
            Why Next is disabled on a step (I1, I2, I3, I9 become form states, never exit codes).

            Parameters
            ----------
            step : int
                Step.

            Returns
            ----------
            str | None
                The reason, None when the step can be left.
        """
        state: WizardState = self.state
        inspection: InitInspection | None = state.inspection
        if step == 1:
            if state.root is None:
                return "Choose a directory."
            if inspection is None:
                return "Inspecting the directory..."
            return inspection.error or None
        if inspection is None:
            return "Inspect a directory first (step 1)."
        if step == 2:
            if state.preset_error:
                return state.preset_error
            if inspection.state == CONFIG_EDITED and state.preset != KEEP and not state.force:
                return f"The configuration was edited. Replacing it needs --force; a backup is kept: {self.backup_name()}. Check Replace it, or keep it."
            return None
        if step == 3:
            if state.hooks is HookKind.GIT:
                if inspection.top is None:
                    return "Not a git work tree: run git init first, or use pre-commit."
                if inspection.git_hook.error and not inspection.git_hook.actions:
                    return inspection.git_hook.error
                if inspection.git_hook.needs_force and not state.force:
                    return "A pre-commit hook jccs did not write exists: check Replace it (--force); a backup is kept."
            if state.hooks is HookKind.PRE_COMMIT and inspection.pre_commit.error:
                return f"{inspection.pre_commit.error} Paste the block of the hint by hand, or choose none."
            return None
        if step == 4 and state.completion:
            if inspection.completion.error and not inspection.completion.actions:
                return inspection.completion.error
            if inspection.completion.needs_force and not state.force:
                return "The completion file exists and was not written by jccs: check Replace it (--force); a backup is kept."
        if step == 6:
            if state.plan is None and not state.plan_error:
                return "Planning..."
            return state.plan_error or None
        return None

    def backup_name(self) -> str:
        """
            Name of the backup `--force` keeps of the configuration.

            Returns
            ----------
            str
                `.JCCS/jccs.ini.bak` or `.bak.<n>`.
        """
        root: Path | None = self.state.root
        if root is None:
            return f"{PROJECT_DIRECTORY_NAME}/{CONFIG_FILE_NAME}.bak"
        base: Path = root / PROJECT_DIRECTORY_NAME / f"{CONFIG_FILE_NAME}.bak"
        index: int = 0
        candidate: Path = base
        while candidate.exists():
            index += 1
            candidate = base.with_name(f"{CONFIG_FILE_NAME}.bak.{index}")
        return str(candidate.relative_to(root))

    def step_state(self, step: int) -> str:
        """
            State of a step in the list: `done`, `needs attention`, `skipped` or "".

            Parameters
            ----------
            step : int
                Step.

            Returns
            ----------
            str
                The state.
        """
        state: WizardState = self.state
        inspection: InitInspection | None = state.inspection
        if step == 5 and inspection is not None and inspection.top is None:
            return "skipped"
        if step == 7:
            return "done" if state.result is not None and not state.result.error and not state.result.changed else ""
        if step not in state.visited:
            return ""
        if self.blocked(step) is not None and step != state.step:
            return "needs attention"
        return "done" if step < state.step or (step == 6 and state.plan is not None and not state.plan_error) else ""

    # ------------------------------------------------------------------ display

    def command_line(self) -> str:
        """
            Equivalent command line, shown at the bottom of every step and copied with `y` (UIP-12).

            Returns
            ----------
            str
                `jccs init -r <root> ... -y`.
        """
        answers: InitAnswers | None = self.state.answers()
        if answers is None:
            return f"{PROGRAM_NAME} init -r <directory> -y"
        return f"{PROGRAM_NAME} {shlex.join(answers.argv())}"

    def render_all(self) -> None:
        """
            Redraw the step list, the form of the step and the footer.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        self._syncing = True
        try:
            state: WizardState = self.state
            steps: OptionList = self.query_one("#init-steps", OptionList)
            steps.clear_options()
            for index, title in enumerate(STEPS, start=1):
                mark: str = self.step_state(index)
                steps.add_option(Option(Text(f"{index} {title:<11} {mark}"), id=f"step-{index}"))
            steps.highlighted = state.step - 1
            self.query_one("#init-forms", ContentSwitcher).current = f"init-step-{state.step}"
            self.render_directory()
            self.render_preset()
            self.render_hook()
            self.render_shell()
            self.render_gitignore()
            self.render_review()
            self.render_result()
            self.query_one("#init-command", Static).update(self.command_line())
            reason: str | None = self.blocked(state.step)
            next_button: Button = self.query_one("#init-next", Button)
            next_button.disabled = state.step >= 6 or reason is not None
            next_button.tooltip = reason
            self.query_one("#init-back", Button).disabled = state.step == 1
            apply: Button = self.query_one("#init-apply", Button)
            apply.display = state.step == 6
            apply.disabled = reason is not None or state.plan is None
            pane: Any = self.jccs.pane("project")
            if hasattr(pane, "refresh_marks"):
                pane.refresh_marks()
        finally:
            self._syncing = False

    def render_directory(self) -> None:
        """
            Step 1 (ui/08 section 5.3).

            Returns
            ----------
            None
                Nothing.
        """
        inspection: InitInspection | None = self.state.inspection
        text: Static = self.query_one("#init-inspection", Static)
        if inspection is None:
            if self.state.root is None:
                text.update("Type a directory and press Enter, or Browse.")
            return
        if inspection.error:
            text.update(f"error: {inspection.error}")
            return
        env: Any = self.jccs.services.env
        lines: list[str] = []
        if inspection.parent is not None and not inspection.has_directory:
            lines.append(f"warning: A parent directory is already a JCCS project: {home_relative(inspection.parent, env)}; this creates a nested project")
        lines.append(f"inside a git work tree ({home_relative(inspection.top, env)})" if inspection.top is not None else "not a git work tree")
        states: dict[str, str] = {CONFIG_ABSENT: "absent", CONFIG_UNTOUCHED: "untouched", CONFIG_EDITED: "edited"}
        config: str = states.get(inspection.state, inspection.state)
        if inspection.state == CONFIG_UNTOUCHED:
            config += f" (preset {inspection.current_preset})" if inspection.current_preset else " (built-in defaults)"
        if inspection.has_directory and inspection.state == CONFIG_ABSENT:
            config = ".JCCS without jccs.ini"
        lines.append(f"configuration: {config}")
        kept: list[str] = []
        if inspection.custom_rules:
            kept.append(plural(inspection.custom_rules, "custom rule"))
        if inspection.journals:
            kept.append(plural(inspection.journals, "fix journal"))
        if inspection.logs:
            kept.append(plural(inspection.logs, "log"))
        if kept:
            lines.append(f"{', '.join(kept)}: never touched by init")
        text.update("\n".join(lines))

    def preset_rows(self) -> list[tuple[str, str, bool]]:
        """
            Choices of step 2: keep, presets (invalid ones not selectable), none, a preset file.

            Returns
            ----------
            list[tuple[str, str, bool]]
                (value, label, disabled).
        """
        inspection: InitInspection | None = self.state.inspection
        rows: list[tuple[str, str, bool]] = []
        if inspection is not None and inspection.state in (CONFIG_EDITED, CONFIG_UNTOUCHED):
            rows.append((KEEP, "Keep the current configuration", False))
        width: int = max([len(row.name) for row in self.presets] + [4])
        for row in self.presets:
            label: str = f"{row.name:<{width}}  {row.source:<8}  {row.summary if row.valid else 'invalid: ' + row.error}"
            if row.valid and len(row.chain) > 1:
                label += f"  (built on: {', '.join(row.chain[:-1])})"
            rows.append((row.name, label, not row.valid))
        rows.append((NO_PRESET, f"{NO_PRESET:<{width}}  {'-':<8}  The built-in defaults", False))
        file_label: str = "Preset file..." if self._file_row is None else f"Preset file: {self._file_row.path}"
        rows.append((PRESET_FILE, file_label, False))
        return rows

    def render_preset(self) -> None:
        """
            Step 2 (ui/08 section 5.4).

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        options: OptionList = self.query_one("#init-presets", OptionList)
        rows: list[tuple[str, str, bool]] = self.preset_rows()
        options.clear_options()
        selected: str = PRESET_FILE if self._file_row is not None and state.preset == str(self._file_row.path) else state.preset
        symbols: Any = self.jccs.symbols
        for value, label, disabled in rows:
            mark: str = symbols["radio_on"] if value == selected else symbols["radio_off"]
            options.add_option(Option(Text(f"{mark} {label}"), id=value, disabled=disabled))
        values: list[str] = [value for value, _, _ in rows]
        if selected in values:
            options.highlighted = values.index(selected)
        inspection: InitInspection | None = state.inspection
        force: Checkbox = self.query_one("#init-force-config", Checkbox)
        edited: bool = inspection is not None and inspection.state == CONFIG_EDITED
        force.display = edited and state.preset != KEEP
        force.value = state.force_config
        line: Static = self.query_one("#init-config-state", Static)
        if inspection is None:
            line.update("")
        elif inspection.state == CONFIG_ABSENT:
            line.update("Current configuration: absent. It will be created.")
        elif edited and state.preset != KEEP:
            line.update(f"The configuration was edited. Replacing it needs --force; a backup is kept: {self.backup_name()}")
        elif edited:
            line.update("Current configuration: edited. It is kept.")
        else:
            line.update("Current configuration: untouched (generated, never edited).")
        if state.preset_error:
            line.update(f"error: {state.preset_error}")
        self.query_one("#init-preset-preview", Static).update(self.preset_preview())

    def chosen_row(self) -> PresetRow | None:
        """
            Preset chosen in step 2.

            Returns
            ----------
            PresetRow | None
                The preset, None for keep and none.
        """
        if self._file_row is not None and self.state.preset == str(self._file_row.path):
            return self._file_row
        return next((row for row in self.presets if row.name == self.state.preset), None)

    def preset_preview(self) -> str:
        """
            Preview of step 2: description and keys, or (`t`) the rendered `jccs.ini` and its diff with the file.

            Returns
            ----------
            str
                The text.
        """
        state: WizardState = self.state
        if state.preset == KEEP:
            return "Keep the current configuration: jccs.ini is not written (--preset is not passed)."
        if state.preset == NO_PRESET:
            return "none: the built-in defaults (every stable rule, fail_on = minor, no limits)."
        row: PresetRow | None = self.chosen_row()
        if row is None:
            return ""
        if state.preview == "ini":
            text: str = row.rendered
            current: Path | None = state.root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME if state.root is not None else None
            if current is not None and current.is_file():
                try:
                    before: str = current.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    before = ""
                diff: list[str] = list(difflib.unified_diff(before.splitlines(True), text.splitlines(True), "current jccs.ini", f"preset {row.name}"))
                return "".join(diff) or "Same as the current jccs.ini."
            return text
        lines: list[str] = [f"{row.name}  {row.source}", "", row.description, ""]
        if len(row.chain) > 1:
            lines.append(f"Built on: {', '.join(row.chain[:-1])}")
        lines.extend(row.keys)
        lines.append("")
        lines.append("t: rendered jccs.ini")
        return "\n".join(lines)

    def render_hook(self) -> None:
        """
            Step 3 (ui/08 section 5.5).

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        inspection: InitInspection | None = state.inspection
        ids: dict[HookKind, str] = {HookKind.NONE: "#init-hook-none", HookKind.GIT: "#init-hook-git", HookKind.PRE_COMMIT: "#init-hook-pre-commit"}
        for kind, name in ids.items():
            self.query_one(name, RadioButton).value = kind is state.hooks
        git: RadioButton = self.query_one("#init-hook-git", RadioButton)
        git.disabled = inspection is not None and inspection.top is None
        git.tooltip = "Run git init first, or use pre-commit" if git.disabled else None
        detail: str = ""
        preview: StepPreview | None = None
        if inspection is not None and state.hooks is HookKind.GIT:
            preview = inspection.git_hook
        elif inspection is not None and state.hooks is HookKind.PRE_COMMIT:
            preview = inspection.pre_commit
            if inspection.top is None:
                detail = "warning: not inside a git work tree: the pre-commit entry is written but runs only in a repository\n"
        if preview is not None:
            detail += _preview_text(preview, self.jccs)
        self.query_one("#init-hook-detail", Static).update(detail or "No hook: commits are not checked.")
        force: Checkbox = self.query_one("#init-force-hook", Checkbox)
        force.display = preview is not None and preview.needs_force
        force.value = state.force_hook

    def render_shell(self) -> None:
        """
            Step 4 (ui/08 section 5.6).

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        inspection: InitInspection | None = state.inspection
        completion: Checkbox = self.query_one("#init-completion", Checkbox)
        completion.value = state.completion
        prompt: Checkbox = self.query_one("#init-prompt", Checkbox)
        prompt.value = state.prompt
        force: Checkbox = self.query_one("#init-force-completion", Checkbox)
        if inspection is None:
            return
        shell: str = inspection.shell or "unsupported shell"
        completion.disabled = bool(inspection.completion.error and not inspection.completion.actions)
        completion.label = f"Install the {shell} completion (--install-completion)"
        self.query_one("#init-completion-detail", Static).update(_preview_text(inspection.completion, self.jccs) if state.completion or completion.disabled else
                                                               f"shell {shell}" + ("  (already loaded)" if inspection.completion_loaded else ""))
        force.display = state.completion and inspection.completion.needs_force
        force.value = state.force_completion
        prompt_text: str = _preview_text(inspection.prompt, self.jccs)
        if inspection.prompt_loaded:
            prompt_text = "already loaded: keep\n" + prompt_text
        self.query_one("#init-prompt-detail", Static).update(prompt_text if state.prompt or inspection.prompt_loaded else "Instructions only: nothing is written.")

    def render_gitignore(self) -> None:
        """
            Step 5 (ui/08 section 5.7).

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        inspection: InitInspection | None = state.inspection
        box: Checkbox = self.query_one("#init-gitignore", Checkbox)
        box.value = state.gitignore
        detail: Static = self.query_one("#init-gitignore-detail", Static)
        if inspection is None:
            detail.update("")
        elif inspection.top is None and not (inspection.root / ".gitignore").exists():
            detail.update("not a git work tree: nothing to add")
        else:
            detail.update(_preview_text(inspection.gitignore, self.jccs) + "\n(lines that git already ignores are skipped)")

    def render_review(self) -> None:
        """
            Step 6 (ui/08 section 5.8): the dry run of the command, its refusals, the force note.

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        header: Static = self.query_one("#init-review-header", Static)
        body: Static = self.query_one("#init-review", Static)
        refusal: Static = self.query_one("#init-review-refusal", Static)
        bar: Horizontal = self.query_one("#init-refusal-bar", Horizontal)
        plan: InitPlan | None = state.plan
        bar.display = bool(state.plan_error) or state.changed
        if state.plan_error:
            refusal.update(f"Refused: {state.plan_error}")
            self.query_one("#init-goto", Button).label = f"Go to step {state.plan_step}"
            self.query_one("#init-goto", Button).display = True
        elif state.changed:
            refusal.update("Changed since review: the files changed meanwhile. Check the new list, then apply again.")
            self.query_one("#init-goto", Button).display = False
        if plan is None:
            header.update("Review: planning..." if not state.plan_error else "Review: refused, nothing can be written.")
            body.update("")
            return
        actions: list[Any] = [action for action in plan.actions if action.kind is not InitAction.PRINT]
        header.update(REVIEW_HEADER.format(count=plural(len(plan.actions), "action")))
        if state.preview == "ini":
            body.update(plan.text or "The configuration is kept: jccs.ini is not written.")
            return
        width: int = target_width(list(plan.actions))
        lines: list[str] = [action.line(False, width) for action in plan.actions]
        backups: int = sum(1 for action in actions if action.kind is InitAction.BACKUP)
        if state.force and backups:
            lines.extend(["", f"--force applies to every file jccs did not write: {plural(backups, 'backup')} listed above."])
        body.update("\n".join(lines))

    def render_result(self) -> None:
        """
            Step 7 (ui/08 section 5.9).

            Returns
            ----------
            None
                Nothing.
        """
        result: InitApplyResult | None = self.state.result
        text: Static = self.query_one("#init-result", Static)
        if result is None or result.changed:
            text.update("Nothing applied yet.")
            for name in ("#init-open", "#init-check", "#init-copy-next"):
                self.query_one(name, Button).display = False
            return
        plan: InitPlan = result.plan
        width: int = target_width(list(plan.actions))
        lines: list[str] = [f"{PROGRAM_NAME} init: {plan.answers.root}"]
        lines.extend(action.line(True, width) for action in result.done if action.kind is not InitAction.PRINT)
        if result.error:
            lines.append(result.error if result.failed is None else f"failed    {result.failed.target}  {result.error}")
            remaining: list[Any] = [action for action in plan.actions[len(result.done) + 1:] if action.kind is not InitAction.PRINT]
            lines.extend(f"not run   {action.target}" for action in remaining)
        else:
            lines.extend(["", "Next steps:", *plan.next_steps])
        text.update("\n".join(lines))
        root: Path = plan.answers.root
        self.query_one("#init-open", Button).display = root != self.jccs.session.root
        self.query_one("#init-check", Button).display = not result.error
        self.query_one("#init-copy-next", Button).display = not result.error

    # ------------------------------------------------------------------ navigation

    def go(self, step: int) -> None:
        """
            Show a step: forward only when every step before can be left; entering Review plans the dry run.

            Parameters
            ----------
            step : int
                Step.

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        step = max(1, min(step, len(STEPS)))
        if step == 7 and state.result is None:
            return
        for before in range(1, min(step, 7)):
            reason: str | None = self.blocked(before)
            if before < 6 and reason is not None and step > state.step:
                self.jccs.toast(f"Step {before}: {reason}", "warning")
                state.step = before
                state.visited.add(before)
                self.render_all()
                return
        state.step = step
        state.visited.add(step)
        if step == 6:
            self.plan()
        self.render_all()

    def plan(self) -> None:
        """
            The dry run in a `read` job (ui/08 section 5.8): the same steps as `jccs init --dry-run`.

            Returns
            ----------
            None
                Nothing.
        """
        answers: InitAnswers | None = self.state.answers()
        if answers is None:
            return
        self.state.plan = None
        self.state.plan_error = ""
        self._plan_number += 1
        number: int = self._plan_number
        backend: Any = self.jccs.backend.project

        def done(job: Job) -> None:
            if number != self._plan_number:
                return
            if isinstance(job.result, InitPlan):
                self.state.plan = job.result
            else:
                message: str = job.output.text("stderr").strip().replace("jccs: error: ", "").replace("\nhint: ", " ")
                self.state.plan_error = message or str(job.error or "The plan failed.")
                self.state.plan_step = 3 if ("hook" in message or "pre-commit" in message) else (4 if "completion" in message else 2)
            self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Init (dry run)", answers.argv(dry_run=True), backend.body(lambda context: backend.plan_init(answers, context.services)),
                                 cwd=answers.root, on_done=done))

    def action_next_step(self) -> None:
        """
            `Alt+N`: next step.

            Returns
            ----------
            None
                Nothing.
        """
        reason: str | None = self.blocked(self.state.step)
        if self.state.step >= 6:
            return
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return
        self.go(self.state.step + 1)

    def action_previous_step(self) -> None:
        """
            `Alt+B`: previous step.

            Returns
            ----------
            None
                Nothing.
        """
        if self.state.step > 1:
            self.go(self.state.step - 1)

    def _step(self, step: int) -> None:
        """
            `Alt+<n>`: reopen a step.

            Parameters
            ----------
            step : int
                Step.

            Returns
            ----------
            None
                Nothing.
        """
        self.go(step)

    def action_step_1(self) -> None:
        """
            `Alt+1`: step 1.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(1)

    def action_step_2(self) -> None:
        """
            `Alt+2`: step 2.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(2)

    def action_step_3(self) -> None:
        """
            `Alt+3`: step 3.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(3)

    def action_step_4(self) -> None:
        """
            `Alt+4`: step 4.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(4)

    def action_step_5(self) -> None:
        """
            `Alt+5`: step 5.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(5)

    def action_step_6(self) -> None:
        """
            `Alt+6`: step 6.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(6)

    def action_step_7(self) -> None:
        """
            `Alt+7`: step 7.

            Returns
            ----------
            None
                Nothing.
        """
        self._step(7)

    def action_copy_command(self) -> None:
        """
            `y`: copy the command line.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.copy(self.command_line(), "the command line")

    def action_preview_mode(self) -> None:
        """
            `t`: description or rendered `jccs.ini` (step 2), actions or `jccs.ini` (step 6).

            Returns
            ----------
            None
                Nothing.
        """
        self.state.preview = "ini" if self.state.preview == "description" else "description"
        self.render_all()

    def action_apply(self) -> None:
        """
            `Ctrl+S` on Review: `ConfirmModal`, then a `config-write` job that plans again and stops when the plan
            changed (UIP-13).

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = self.state
        if state.step != 6:
            self.jccs.toast("Apply is on the Review step (alt+6).", "warning")
            return
        plan: InitPlan | None = state.plan
        if plan is None or state.plan_error:
            self.jccs.toast(state.plan_error or "The review is not ready.", "warning")
            return
        root: Path = plan.answers.root
        count: int = len(plan.actions)
        self.jccs.confirm(f"Write {plural(count, 'action')} in {home_relative(root, self.jccs.services.env)}?",
                          f"{self.command_line()}\nThe job cannot be cancelled once started.", "Apply", lambda: self._apply(plan))

    def _apply(self, plan: InitPlan) -> None:
        """
            Submit the init job.

            Parameters
            ----------
            plan : InitPlan
                Reviewed plan.

            Returns
            ----------
            None
                Nothing.
        """
        answers: InitAnswers = plan.answers
        backend: Any = self.jccs.backend.project
        session: Any = self.jccs.session
        existed: bool = self.state.inspection is not None and self.state.inspection.has_directory
        reloads: set[str] = set()
        if session.root == answers.root:
            reloads.add(RELOAD_PROJECT)
            if existed and not session.extra.get(NOT_SET_UP_KEY):
                reloads.add(RELOAD_REPORT)
        signature: tuple[tuple[str, str, str], ...] = plan.signature

        def done(job: Job) -> None:
            result: Any = job.result
            if not isinstance(result, InitApplyResult):
                self.state.plan_error = job.output.text("stderr").strip() or str(job.error or "init failed")
                self.render_all()
                return
            if result.changed:
                self.state.plan = result.plan
                self.state.changed = True
                self.state.step = 6
                self.render_all()
                return
            self.state.result = result
            self.state.changed = False
            self.state.step = 7
            self.state.visited.add(7)
            if session.root == answers.root and (answers.root / ".JCCS").is_dir():
                session.extra.pop(NOT_SET_UP_KEY, None)
            pane: Any = self.jccs.pane("project")
            if hasattr(pane, "after_init"):
                pane.after_init(answers.root)
            self.render_all()
            if result.error:
                self.jccs.toast(f"init stopped: {result.error}", "error")
            else:
                self.jccs.toast(f"{home_relative(answers.root, self.jccs.services.env)} set up ({plural(len(result.done), 'action')})")
        self.jccs.submit(JobSpec(JobKind.CONFIG_WRITE, "Init", answers.argv(), backend.body(lambda context: backend.apply_init(answers, signature, context.services)),
                                 cwd=answers.root, on_done=done, reloads=frozenset(reloads)))

    # ------------------------------------------------------------------ events

    @on(Input.Submitted, "#init-root")
    def _root_typed(self, event: Input.Submitted) -> None:
        """
            Directory typed in step 1.

            Parameters
            ----------
            event : Input.Submitted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        value: str = event.value.strip()
        if value:
            path: Path = Path(value).expanduser()
            if not path.is_absolute():
                path = self.jccs.services.cwd / path
            self.state = WizardState(root=path.resolve())
            self.inspect()
            self.render_all()

    @on(OptionList.OptionSelected, "#init-steps")
    def _step_selected(self, event: OptionList.OptionSelected) -> None:
        """
            Click or `Enter` on a step.

            Parameters
            ----------
            event : OptionList.OptionSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if not self._syncing and event.option.id is not None:
            self.go(int(event.option.id.split("-")[1]))

    @on(OptionList.OptionSelected, "#init-presets")
    def _preset_selected(self, event: OptionList.OptionSelected) -> None:
        """
            `Space`, `Enter` or a click on a preset.

            Parameters
            ----------
            event : OptionList.OptionSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        value: str | None = event.option.id
        if self._syncing or value is None:
            return
        if value == PRESET_FILE:
            self.choose_preset_file()
            return
        self.state.preset = value
        self.state.preset_error = ""
        self.render_all()

    def choose_preset_file(self) -> None:
        """
            `Preset file...`: a `.ini` file, validated at once (exit 3 messages shown under the choice).

            Returns
            ----------
            None
                Nothing.
        """
        start: Path = self.state.root or self.jccs.services.cwd

        def answer(path: Path | None) -> None:
            if path is None:
                return
            row: PresetRow = self.jccs.backend.project.load_preset_path(path)
            self._file_row = row
            self.state.preset = str(path.resolve())
            self.state.preset_error = row.error
            self.render_all()
        self.jccs.push_screen(FilePickerModal("Preset file", start, must_exist=True, confirm="Choose"), answer)

    @on(Checkbox.Changed)
    def _checkbox(self, event: Checkbox.Changed) -> None:
        """
            Check boxes of steps 2 to 5.

            Parameters
            ----------
            event : Checkbox.Changed
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if self._syncing:
            return
        names: dict[str, str] = {
            "init-force-config": "force_config", "init-force-hook": "force_hook", "init-force-completion": "force_completion",
            "init-completion": "completion", "init-prompt": "prompt", "init-gitignore": "gitignore",
        }
        name: str | None = names.get(event.checkbox.id or "")
        if name is not None:
            setattr(self.state, name, event.value)
            self.state.plan = None
            self.render_all()

    @on(RadioSet.Changed, "#init-hooks")
    def _hook(self, event: RadioSet.Changed) -> None:
        """
            Hook of step 3.

            Parameters
            ----------
            event : RadioSet.Changed
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if self._syncing:
            return
        kinds: dict[str, HookKind] = {"init-hook-none": HookKind.NONE, "init-hook-git": HookKind.GIT, "init-hook-pre-commit": HookKind.PRE_COMMIT}
        self.state.hooks = kinds.get(event.pressed.id or "", HookKind.NONE)
        self.render_all()

    @on(Button.Pressed)
    def _button(self, event: Button.Pressed) -> None:
        """
            Buttons of the wizard.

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
        name: str = event.button.id or ""
        if name == "init-browse":
            start: Path = self.state.root or Path(self.jccs.services.env.get("HOME") or self.jccs.services.cwd)

            def answer(path: Path | None) -> None:
                if path is not None:
                    self.start(path)
            self.jccs.push_screen(FilePickerModal("Directory to set up", start, directory=True, must_exist=True), answer)
        elif name == "init-next":
            self.action_next_step()
        elif name == "init-back":
            self.action_previous_step()
        elif name == "init-apply":
            self.action_apply()
        elif name == "init-review-actions":
            self.state.preview = "description"
            self.render_all()
        elif name == "init-review-ini":
            self.state.preview = "ini"
            self.render_all()
        elif name == "init-review-copy" and self.state.plan is not None:
            width: int = target_width(list(self.state.plan.actions))
            self.jccs.copy("jccs init: dry run, nothing is written.\n" + "".join(action.line(False, width) + "\n" for action in self.state.plan.actions), "the dry run")
        elif name == "init-goto":
            self.go(self.state.plan_step)
        elif name == "init-open" and self.state.result is not None:
            open_directory(self.jccs, self.state.result.plan.answers.root)
        elif name == "init-check":
            self.check_now()
        elif name == "init-copy-next" and self.state.result is not None:
            self.jccs.copy("\n".join(line.strip() for line in self.state.result.plan.next_steps), "the next steps")

    def check_now(self) -> None:
        """
            `Check now`: the first check of the project set up (opens it first when it is not the open one).

            Returns
            ----------
            None
                Nothing.
        """
        result: InitApplyResult | None = self.state.result
        if result is None:
            return
        root: Path = result.plan.answers.root
        if self.jccs.session.root != root:
            open_directory(self.jccs, root)
            return
        self.jccs.session.extra.pop(NOT_SET_UP_KEY, None)
        self.jccs.reload({RELOAD_PROJECT})
        self.jccs.run_check(reason="manual")
        self.jccs.show_tab("overview")

    def open_review(self, answers: InitAnswers) -> None:
        """
            Open the wizard on the Review step with given answers (Presets `A`, UIP-15).

            Parameters
            ----------
            answers : InitAnswers
                Answers.

            Returns
            ----------
            None
                Nothing.
        """
        state: WizardState = WizardState(root=answers.root, preset=answers.preset or KEEP, force_config=answers.force, hooks=answers.hooks,
                                         completion=answers.completion, prompt=answers.prompt, gitignore=answers.gitignore, step=6,
                                         visited={1, 2, 3, 4, 5, 6})
        self.state = state
        self.query_one("#init-root", Input).value = str(answers.root)
        backend: Any = self.jccs.backend.project
        root: Path = answers.root

        def inspected(job: Job) -> None:
            if isinstance(job.result, InitInspection) and self.state is state:
                state.inspection = job.result
                self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Inspect for init", (), backend.body(lambda context: backend.inspect(root)), on_done=inspected))
        self.plan()
        self.render_all()

