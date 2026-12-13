import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.configs import rule_settings
from sources.configs.editor import IniEditor, edit_config_file
from sources.constants import BUILTIN_RULES_DIRECTORY
from sources.errors.base import JccsError
from sources.ui.backend import Backend
from sources.ui.backend.rules import ChangeKind, ChangeSet, PendingChange, RulesBackend, RulesModel
from sources.ui.jobs import JobContext, JobResult
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.UI.helpers import (
    CLEAN_SOURCE,
    FakeChildLauncher,
    make_app,
    make_project,
    make_services,
    run_pilot,
    screen_text,
    temporary_global,
    tree_snapshot,
    wait_for,
    wait_idle,
)
from tests.JT.helpers import suite_exit_code


# Settings written in the configuration of the test projects.
PROJECT_SETTINGS: str = "[rule:C-F4]\nmax_lines = 25\n\n[override:tests/**]\ndisable = jccs:epitech/functions/*, C-F4\n"

# Rule ID used by most tests.
NUMBER_OF_LINES: str = "jccs:epitech/functions/number_of_lines"

# Rule of a set that is not selected by default.
GNU_LINE_LENGTH: str = "jccs:gnu/functions/line_length"


def _config(root: Path) -> Path:
    """
        Configuration file of a test project.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        Path
            `.JCCS/jccs.ini`.
    """
    return root / ".JCCS" / "jccs.ini"


def _project(directory: str, settings: str = PROJECT_SETTINGS) -> Path:
    """
        A project with a configuration file holding some settings.

        Parameters
        ----------
        directory : str
            Temporary directory.
        settings : str
            Text of `jccs.ini`.

        Returns
        ----------
        Path
            The root.
    """
    root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
    _config(root).write_text(settings, encoding="utf-8")
    return root


def _backend(env: dict[str, str], root: Path) -> RulesBackend:
    """
        A rules backend over test services.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        root : Path
            Working directory.

        Returns
        ----------
        RulesBackend
            The backend.
    """
    return Backend.engine(make_services(env, root), FakeChildLauncher()).rules


def _run(body: Callable[[JobContext], JobResult], env: dict[str, str], root: Path) -> JobResult:
    """
        Run a job body outside the UI (backend tests).

        Parameters
        ----------
        body : Callable[[JobContext], JobResult]
            The body.
        env : dict[str, str]
            Environment.
        root : Path
            Working directory.

        Returns
        ----------
        JobResult
            Its result.
    """
    from sources.ui.jobs import Job, JobKind, JobSpec, LockGroup

    job: Job = Job(1, JobSpec(JobKind.READ, "test", (), body), LockGroup.FREE)
    return body(JobContext(job, make_services(env, root), lambda job: None))


async def _open_rules(app: Any, pilot: Any) -> Any:
    """
        Show the Rules tab and wait for its model.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.

        Returns
        ----------
        Any
            The Rules pane.
    """
    await wait_idle(app, pilot)
    await pilot.press("3")
    pane: Any = app.pane("rules")
    await wait_for(pilot, lambda: pane.model is not None and not pane._loading)
    await wait_idle(app, pilot)
    return pane


async def _cursor_on(app: Any, pilot: Any, rule_id: str, check_id: str = "") -> None:
    """
        Put the Catalogue cursor on a rule (or one of its checks).

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.
        rule_id : str
            The rule.
        check_id : str
            A check of it.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.catalogue import CatalogueView
    from sources.ui.widgets.rule_tree import NodeRef, RuleTree

    pane: Any = app.pane("rules")
    pane.select_sub_tab("catalogue")
    await pilot.pause()
    view: Any = pane.query_one(CatalogueView)
    tree: RuleTree = view.query_one(RuleTree)
    category: str = rule_id.rpartition("/")[0]
    tree.select_ref(NodeRef("check", category, rule_id, check_id) if check_id else NodeRef("rule", category, rule_id))
    await pilot.pause()
    await pilot.pause()
    tree.focus()
    await pilot.pause()


def _validated(custom: Any) -> bool:
    """
        Whether the validation of the current buffer of the custom rule editor is the one of its current text.

        Parameters
        ----------
        custom : Any
            The CustomView.

        Returns
        ----------
        bool
            True once the last change of the buffer is validated.
    """
    buffer: Any = custom.current_buffer()
    return buffer is not None and buffer.validation is not None and buffer.validated_generation == buffer.generation


# ---------------------------------------------------------------------------
# Code moves (plan 17 UI-08, ui/06 section 15)
# ---------------------------------------------------------------------------

def JT_rules_unset_and_override_selectors() -> None:
    """
        `unset_setting` removes one key (and the empty section); `add_override_selector` creates the section at the
        end and appends to the list; `remove_override_selector` removes the key, then the empty section.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.project import load_config_text
    from sources.rules.catalog import RuleCatalog

    catalog: RuleCatalog = RuleCatalog.load()
    rule: Any = catalog.rules[NUMBER_OF_LINES]
    text: str = "# head\n[rule:C-F4]\nmax_lines = 25\n\n[override:tests/**]\ndisable = jccs:epitech/functions/*\n"
    config: Any = load_config_text(text, "test.ini", Path("."))
    editor: IniEditor = IniEditor(text)
    Assertion(rule_settings.unset_setting(editor, config, rule, "max_lines"), "max_lines not removed")
    Assertion("[rule:C-F4]" not in editor.text(), f"empty section kept: {editor.text()!r}")
    Assertion(editor.text().startswith("# head\n"), "comment lost")
    Assertion(rule_settings.add_override_selector(editor, "tests/**", "disable", "C-F4"), "selector not added")
    Assertion("disable = jccs:epitech/functions/*, C-F4" in editor.text(), f"list: {editor.text()!r}")
    Assertion(not rule_settings.add_override_selector(editor, "tests/**", "disable", "C-F4"), "duplicate added")
    rule_settings.add_override_selector(editor, "src/gen/**", "enable", "C-F4:body_lines")
    Assertion(editor.text().rstrip().endswith("[override:src/gen/**]\nenable = C-F4:body_lines"), f"new section: {editor.text()!r}")
    Assertion(rule_settings.remove_override_selector(editor, "src/gen/**", "enable", "C-F4:body_lines"), "selector not removed")
    Assertion("src/gen" not in editor.text(), "empty override section kept")
    try:
        rule_settings.add_override_selector(editor, "tests/**", "include", "C-F4")
        Assertion(False, "invalid override key accepted")
    except JccsError:
        pass
    load_config_text(editor.text(), "test.ini", Path("."))


def JT_rules_edit_config_file_restores() -> None:
    """
        `edit_config_file` writes atomically, reloads, and restores the original text when the result is invalid
        (plan 17 invariant; the UI save and `jccs rule` both go through it).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / "jccs.ini"
        path.write_text("[jccs]\nfail_on = minor\n", encoding="utf-8")
        try:
            edit_config_file(path, lambda editor: editor.set("jccs", "not_a_key", "1"))
            Assertion(False, "invalid config accepted")
        except JccsError:
            pass
        Assertion.eq(path.read_text(encoding="utf-8"), "[jccs]\nfail_on = minor\n", "file not restored")
        written: str = edit_config_file(path, lambda editor: editor.set("jccs", "fail_on", "major"))
        Assertion.eq(path.read_text(encoding="utf-8"), written, "returned text")
        Assertion("fail_on = major" in written, "value not written")


def JT_rules_change_set() -> None:
    """
        A second change of a key replaces the first (keeping the file `before`); a change back to the file value is
        dropped; an override removal cancels a pending addition; equivalent commands follow ui/06 section 7.2.

        Returns
        ----------
        None
            Nothing.
    """
    changes: ChangeSet = ChangeSet()
    changes.record(PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "max_lines", "25", "30"))
    changes.record(PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "max_lines", "30", "40"))
    Assertion.eq(len(changes), 1, "replace")
    Assertion.eq((list(changes)[0].before, list(changes)[0].after), ("25", "40"), "before kept")
    changes.record(PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "max_lines", "40", "25"))
    Assertion.eq(len(changes), 0, "back to the file value not dropped")
    changes.record(PendingChange(ChangeKind.OVERRIDE_ADD, NUMBER_OF_LINES, "C-F4", "disable", None, None, "tests/**", "C-F4"))
    changes.record(PendingChange(ChangeKind.OVERRIDE_REMOVE, NUMBER_OF_LINES, "C-F4", "disable", None, None, "tests/**", "C-F4"))
    Assertion.eq(len(changes), 0, "override add then remove not cancelled")
    enable: PendingChange = PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "enabled", None, "false")
    Assertion.eq(enable.command(), ("rule", "--disable", NUMBER_OF_LINES), "disable command")
    check: PendingChange = PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "check.body_lines.enabled", None, "false")
    Assertion.eq(check.command(), ("rule", "--set", NUMBER_OF_LINES, "check.body_lines.enabled", "false"), "check command")
    unset: PendingChange = PendingChange(ChangeKind.UNSET, NUMBER_OF_LINES, "C-F4", "severity", "minor", None)
    Assertion(unset.command() is None and "no jccs rule command: removes severity from [rule:C-F4]" in unset.command_text("rule:C-F4"), "unset note")


def JT_rules_model_origins() -> None:
    """
        The model gives every value its origin (ui/06 section 3.2): project argument, overrides naming the rule
        (category entries read-only), sections written with an alias, the template text when `.JCCS` is missing.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, PROJECT_SETTINGS + "\n[rules]\ndisable = C-F8\n")
        model: RulesModel = _backend(env, root).build_model(root, None)
        view: Any = model.rules[NUMBER_OF_LINES]
        Assertion.eq(view.section, "rule:C-F4", "section written with the alias")
        argument: Any = view.arguments[0]
        Assertion.eq((argument.name, argument.value, argument.origin, argument.default), ("max_lines", "25", "project", "20"), "argument origin")
        Assertion.eq([(item.selector, item.editable) for item in view.overrides], [("jccs:epitech/functions/*", False), ("C-F4", True)], "overrides")
        comments: Any = model.rules["jccs:epitech/functions/comments_inside_a_function"]
        Assertion.eq((comments.state, comments.enabled_origin), ("off", "[rules] disable = C-F8"), "[rules] origin")
        Assertion(model.config_error is None and model.read_only_reason is None, "config read-only")
        Assertion.eq(model.categories[0], "files_organization", "category order")
        bare: Path = make_project(Path(directory) / "bare", {"main.c": CLEAN_SOURCE}, jccs=False)
        empty: RulesModel = _backend(env, bare).build_model(bare, None)
        Assertion(not empty.config_exists and "[jccs]" in empty.config_text, "template text of a missing .JCCS")
        Assertion(not (bare / ".JCCS").exists(), "building the model created .JCCS")


def JT_rules_validation_equals_rule_set() -> None:
    """
        A value typed in the Editor is validated by the function of `rule --set` (`validate_setting`), so the reason
        shown is the one the command prints (plan 17 section 5.5).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        backend: RulesBackend = _backend(env, root)
        model: RulesModel = backend.build_model(root, None)
        for key, value in (("max_lines", "0"), ("max_lines", "abc"), ("severity", "huge"), ("check.body_lines.enabled", "maybe")):
            reason: str | None = backend.validate_value(model, NUMBER_OF_LINES, key, value)
            code, _, err = run_main(["rule", "--set", NUMBER_OF_LINES, key, value], root)
            Assertion(reason is not None and code != 0 and reason in err, f"{key}={value}: UI {reason!r}, CLI {err!r}")
        Assertion(backend.validate_value(model, NUMBER_OF_LINES, "max_lines", "30") is None, "valid value refused")
        Assertion(backend.validate_value(model, NUMBER_OF_LINES, "nope", "1") is not None, "unknown key accepted")


def JT_rules_save_parity() -> None:
    """
        A change set whose changes all have a `jccs rule` equivalent gives the same file as running those commands
        in order (ui/06 INVARIANT, parity).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        ui_root: Path = _project(os.path.join(directory, "ui"))
        cli_root: Path = _project(os.path.join(directory, "cli"))
        backend: RulesBackend = _backend(env, ui_root)
        model: RulesModel = backend.build_model(ui_root, None)
        changes: list[PendingChange] = [
            PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "max_lines", "25", "30"),
            PendingChange(ChangeKind.SET, "jccs:epitech/functions/comments_inside_a_function", "C-F8", "enabled", None, "false"),
            PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "check.body_lines.severity", None, "minor"),
            PendingChange(ChangeKind.SET, "jccs:epitech/global_scope/trailing_spaces", "C-G7", "enabled", None, "true"),
        ]
        result: JobResult = _run(backend.save_body(model, changes), env, ui_root)
        Assertion(getattr(result.result, "written", False), f"not written: {result.result}")
        argv: tuple[str, ...] = backend.save_argv(changes)
        commands: list[list[str]] = [[]]
        for part in argv:
            if part == "&&":
                commands.append([])
            else:
                commands[-1].append(part)
        for command in commands:
            code, _, err = run_main(command, cli_root)
            Assertion.eq(code, 0, f"{command}: {err}")
        Assertion.eq(_config(ui_root).read_text(encoding="utf-8"), _config(cli_root).read_text(encoding="utf-8"), "UI save differs from the commands")


def JT_rules_save_conflict_and_first_write() -> None:
    """
        The save job compares the SHA-256 read into the model: a file changed on disk is a conflict and nothing is
        written; without `.JCCS` the first save creates it like `jccs rule`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        backend: RulesBackend = _backend(env, root)
        model: RulesModel = backend.build_model(root, None)
        _config(root).write_text(PROJECT_SETTINGS + "# edited elsewhere\n", encoding="utf-8")
        change: PendingChange = PendingChange(ChangeKind.SET, NUMBER_OF_LINES, "C-F4", "max_lines", "25", "30")
        outcome: Any = _run(backend.save_body(model, [change]), env, root).result
        Assertion(outcome.conflict and not outcome.written, "conflict not detected")
        Assertion(_config(root).read_text(encoding="utf-8").endswith("# edited elsewhere\n"), "file written on conflict")
        bare: Path = make_project(Path(directory) / "bare", {"main.c": CLEAN_SOURCE}, jccs=False)
        empty: RulesModel = backend.build_model(bare, None)
        outcome = _run(backend.save_body(empty, [change]), env, bare).result
        Assertion(outcome.written and outcome.created_directory == bare / ".JCCS", f"first save: {outcome}")
        Assertion("[rule:jccs:epitech/functions/number_of_lines]\nmax_lines = 30" in _config(bare).read_text(encoding="utf-8"), "first save content")


# ---------------------------------------------------------------------------
# Catalogue, Editor, save flow (ui/06 sections 4, 6, 7)
# ---------------------------------------------------------------------------

def JT_rules_toggle_diff_then_save() -> None:
    """
        `Space` on a rule records a pending change (nothing written); `d` shows the diff with Apply disabled;
        `Ctrl+S` shows the diff, the file is unchanged until Apply; Apply writes through a `config-write` job whose
        argv is the `jccs rule` command, clears the change set and starts a check.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.modals import SettingsDiffModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        before: str = _config(root).read_text(encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            await pilot.pause()
            facts: dict[str, Any] = {"pending": len(pane.changes), "unsaved": pane.unsaved_changes(), "after_toggle": _config(root).read_text(encoding="utf-8")}
            facts["screen"] = "\n".join(screen_text(app))
            await pilot.press("d")
            await pilot.pause()
            modal: Any = app.screen
            facts["preview"] = isinstance(modal, SettingsDiffModal) and modal.query_one("#confirm").disabled
            facts["preview_text"] = "\n".join(screen_text(app))
            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("ctrl+s")
            await pilot.pause()
            facts["save_modal"] = isinstance(app.screen, SettingsDiffModal) and not app.screen.query_one("#confirm").disabled
            facts["during_modal"] = _config(root).read_text(encoding="utf-8")
            checks_before: int = sum(1 for job in app.jobs.jobs if job.argv[:1] == ("check",))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading)
            facts["after"] = _config(root).read_text(encoding="utf-8")
            facts["pending_after"] = len(pane.changes)
            facts["argv"] = [job.argv for job in app.jobs.jobs if job.kind.value == "config-write"]
            facts["checks"] = sum(1 for job in app.jobs.jobs if job.argv[:1] == ("check",)) - checks_before
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["pending"], 1, "pending change")
        Assertion.eq(facts["unsaved"], 1, "unsaved count")
        Assertion.eq(facts["after_toggle"], before, "toggle wrote the file")
        Assertion("1 unsaved" in facts["screen"], "unsaved count not shown")
        Assertion(facts["preview"], "d did not open a preview with Apply disabled")
        Assertion("+[rule:jccs:epitech/functions/comments_inside_a_function]" in facts["preview_text"] or "+enabled = false" in facts["preview_text"], "diff not shown")
        Assertion(facts["save_modal"], "Ctrl+S did not open the diff")
        Assertion.eq(facts["during_modal"], before, "written before Apply")
        Assertion("[rule:jccs:epitech/functions/comments_inside_a_function]\nenabled = false" in facts["after"], f"not written: {facts['after']!r}")
        Assertion.eq(facts["pending_after"], 0, "change set not cleared")
        Assertion.eq(facts["argv"], [("rule", "--disable", "jccs:epitech/functions/comments_inside_a_function")], "argv")
        Assertion(facts["checks"] >= 1, "no check after the write")


def JT_rules_check_toggle_and_severity() -> None:
    """
        `Space` on a check flips `check.<id>.enabled`; `<` and `>` move the severity; toggling back drops the change.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "[rule:C-F4]\ncheck.body_lines.severity = minor\n")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> list[Any]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, NUMBER_OF_LINES, "body_lines")
            seen: list[Any] = []
            await pilot.press("space")
            await pilot.pause()
            seen.append([(change.key, change.after) for change in pane.changes])
            await pilot.press("space")
            await pilot.pause()
            seen.append(len(pane.changes))
            await pilot.press("less_than_sign")
            await pilot.pause()
            seen.append([(change.key, change.after) for change in pane.changes])
            await pilot.press("greater_than_sign")
            await pilot.pause()
            seen.append(len(pane.changes))
            await _cursor_on(app, pilot, NUMBER_OF_LINES)
            await pilot.press("space")
            await pilot.pause()
            seen.append([(change.key, change.after) for change in pane.changes])
            return seen
        seen: list[Any] = run_pilot(app, scenario)
        Assertion.eq(seen[0], [("check.body_lines.enabled", "false")], "check toggle")
        Assertion.eq(seen[1], 0, "toggle back not dropped")
        Assertion.eq(seen[2], [("check.body_lines.severity", "info")], "severity down")
        Assertion.eq(seen[3], 0, "severity back not dropped")
        Assertion.eq(seen[4], [("enabled", "false")], "rule toggle")


def JT_rules_tree_groups_package_ruleset_category() -> None:
    """
        The Catalogue tree groups package > ruleset > category (ui/06 section 2, plan 22): `jccs` holds its sets,
        the selected ones first and open (the C set, then `jccs:make`, selected with epitech), `project` holds the
        custom rules without a set level; a rule of a set that is not selected is `not selected`, and Space on it
        records `enabled = true` for it alone (SET-09).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.catalogue import CatalogueView
    from sources.ui.widgets.rule_tree import RuleTree

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "")
        run_main(["rule", "--create", "team", "no_todo"], root)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            tree: RuleTree = pane.query_one(CatalogueView).query_one(RuleTree)
            jccs, project = tree.root.children[0], tree.root.children[1]
            gnu: Any = pane.model.rules[GNU_LINE_LENGTH]
            facts: dict[str, Any] = {
                "top": [node.data.category for node in tree.root.children],
                "sets": [(node.data.category, node.is_expanded) for node in jccs.children],
                "project": [node.data.category for node in project.children],
                "labels": [str(node.label) for node in jccs.children],
                "gnu": (pane.rule_state(gnu), gnu.selected, gnu.active),
                "epitech": pane.rule_state(pane.model.rules[NUMBER_OF_LINES]),
            }
            await _cursor_on(app, pilot, GNU_LINE_LENGTH)
            await pilot.press("space")
            await pilot.pause()
            facts["changes"] = [(change.rule_id, change.key, change.after) for change in pane.changes]
            facts["command"] = [change.command() for change in pane.changes]
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["top"], ["jccs", "project"], "packages")
        Assertion.eq(facts["sets"], [("jccs:epitech", True), ("jccs:make", True), ("jccs:gnu", False), ("jccs:linux", False)], "sets: the selected ones first and open")
        Assertion.eq(facts["project"], ["project:team"], "custom rules: no set level")
        labels: list[str] = facts["labels"]
        Assertion("selected" in labels[0] and "not selected" not in labels[0] and "not selected" in labels[2], f"set labels: {labels}")
        from sources.rules.catalog import RuleCatalog
        make_rules: int = sum(1 for rule in RuleCatalog.load().rules.values() if rule.ruleset == "make")
        Assertion(labels[1].split()[1] == "make" and "Makefile" in labels[1] and f"C- ({make_rules})  selected" in labels[1], f"make set label: {labels[1]}")
        Assertion.eq(facts["gnu"], ("not selected", False, False), "rule of a set that is not selected")
        Assertion.eq(facts["epitech"], "on", "rule of the selected set")
        Assertion.eq(facts["changes"], [(GNU_LINE_LENGTH, "enabled", "true")], "Space adds the rule alone")
        Assertion.eq(facts["command"], [("rule", "--enable", GNU_LINE_LENGTH)], "command of the change")


def JT_rules_session_ruleset() -> None:
    """
        `jccs ui --ruleset linux` selects the linux set in the Rules tab: its rules are on, the epitech rules
        `not selected`, and the tree shows linux first (SET-13).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.options import UiOptions
    from sources.ui.tabs.rules.catalogue import CatalogueView
    from sources.ui.widgets.rule_tree import RuleTree

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "")
        app: Any = make_app(env, root, options=UiOptions(root=root, rulesets=("linux",)))

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, list[str], dict[str, str]]:
            pane: Any = await _open_rules(app, pilot)
            tree: RuleTree = pane.query_one(CatalogueView).query_one(RuleTree)
            return (pane.rule_state(pane.model.rules["jccs:linux/functions/line_length"]), pane.rule_state(pane.model.rules[NUMBER_OF_LINES]),
                    [node.data.category for node in tree.root.children[0].children], pane.model.selection)
        linux, epitech, sets, selection = run_pilot(app, scenario)
        Assertion.eq((linux, epitech), ("on", "not selected"), "states with --ruleset linux")
        Assertion.eq(sets[0], "jccs:linux", f"selected set first: {sets}")
        Assertion.eq(selection, {"c": "jccs:linux"}, "selection of the model")


def JT_rules_category_toggle_scope() -> None:
    """
        A category toggle acts only on the rules the filters show (UIR-04) and never writes `[rules]`.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.catalogue import CatalogueView
    from sources.ui.widgets.rule_tree import NodeRef, RuleTree

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], str]:
            pane: Any = await _open_rules(app, pilot)
            view: Any = pane.query_one(CatalogueView)
            view.query_one("#rules-search").value = "lines"
            await wait_for(pilot, lambda: view.filters.get("search") == "lines")
            tree: RuleTree = view.query_one(RuleTree)
            tree.select_ref(NodeRef("category", "jccs:epitech/functions"))
            await pilot.pause()
            tree.focus()
            await pilot.press("space")
            await pilot.pause()
            preview: str = pane.jccs.backend.rules.apply_changes(pane.model, list(pane.changes)).text
            return sorted(change.rule_id for change in pane.changes), preview
        changed, preview = run_pilot(app, scenario)
        Assertion(NUMBER_OF_LINES in changed, f"rule shown not toggled: {changed}")
        Assertion("jccs:epitech/functions/comments_inside_a_function" not in changed, f"hidden rule toggled: {changed}")
        Assertion("[rules]" not in preview, "category toggle wrote [rules]")


def JT_rules_editor_validation_blocks_save() -> None:
    """
        An invalid argument shows the `rule --set` reason under the field and blocks Save; a valid one records a
        change; `[default]` goes back to inherit (removes the key, no command).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.editor import EditorView

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        before: str = _config(root).read_text(encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            pane.show_rule(NUMBER_OF_LINES, "editor")
            await wait_idle(app, pilot)
            editor: Any = pane.query_one(EditorView)
            await wait_for(pilot, lambda: "max_lines" in editor._fields.values())
            field_id: str = next(identifier for identifier, key in editor._fields.items() if key == "max_lines" and not identifier.endswith("-default"))
            field: Any = editor.query_one(f"#{field_id}")
            facts: dict[str, Any] = {}
            field.value = "0"
            await pilot.pause()
            facts["invalid"] = dict(pane.invalid_fields)
            facts["error"] = str(editor.query_one(f"#{field_id}-error").render())
            await pilot.press("ctrl+s")
            await pilot.pause()
            facts["modal_on_invalid"] = type(app.screen).__name__
            field.value = "30"
            await pilot.pause()
            facts["changes"] = [(change.kind.value, change.key, change.before, change.after) for change in pane.changes]
            await pilot.click(f"#{field_id}-default")
            await pilot.pause()
            facts["inherit"] = [(change.kind.value, change.key, change.after) for change in pane.changes]
            facts["commands"] = str(editor.query_one("#rules-pending-commands").render())
            facts["file"] = _config(root).read_text(encoding="utf-8")
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion(any("must be >= 1" in reason for reason in facts["invalid"].values()), f"invalid not recorded: {facts['invalid']}")
        Assertion("must be >= 1" in facts["error"], f"reason not under the field: {facts['error']!r}")
        Assertion(facts["modal_on_invalid"] != "SettingsDiffModal", "save allowed with an invalid field")
        Assertion.eq(facts["changes"], [("set", "max_lines", "25", "30")], "valid value not recorded")
        Assertion.eq(facts["inherit"], [("unset", "max_lines", None)], "default did not unset")
        Assertion("no jccs rule command: removes max_lines" in facts["commands"], f"commands: {facts['commands']!r}")
        Assertion.eq(facts["file"], before, "the editor wrote the file")


def JT_rules_invalid_save_restores_file() -> None:
    """
        A save whose result does not load fails, the file is restored byte for byte, the ErrorModal shows the loader
        message and the change set is kept (ui/06 section 7.3).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ErrorModal

    class BreakingRules(RulesBackend):
        """
            Backend whose save also writes an unknown key (the reload then fails).
            (RulesBackend -> BreakingRules)
        """

        def _apply(self, editor: Any, model: Any, changes: Any) -> list[Any]:
            """
                Apply the changes, then break the file.

                Parameters
                ----------
                editor : Any
                    IniEditor.
                model : Any
                    RulesModel.
                changes : Any
                    The changes.

                Returns
                ----------
                list[Any]
                    Refused changes.
            """
            errors: list[Any] = super()._apply(editor, model, changes)
            editor.set("jccs", "not_a_key", "1")
            return errors

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        before: str = _config(root).read_text(encoding="utf-8")
        services: Any = make_services(env, root)
        backend: Backend = Backend.engine(services, FakeChildLauncher())
        backend.rules = BreakingRules(services, backend.core)
        app: Any = make_app(env, root, backend=backend)

        async def scenario(app: Any, pilot: Any) -> tuple[str, int, str]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, ErrorModal))
            return type(app.screen).__name__, len(pane.changes), "\n".join(screen_text(app))
        screen, pending, text = run_pilot(app, scenario)
        Assertion.eq(screen, "ErrorModal", "no error shown")
        Assertion.eq(pending, 1, "change set lost")
        Assertion("not_a_key" in text, f"loader message not shown: {text[-400:]}")
        Assertion.eq(_config(root).read_text(encoding="utf-8"), before, "file not restored")


def JT_rules_hash_conflict_cancels_save() -> None:
    """
        A file changed on disk after the model was read cancels the save (nothing written) and asks Reapply, Discard
        or Cancel; Cancel keeps the changes; Reapply replays them on the new file with a new diff (UIR-08).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ChoiceModal
    from sources.ui.tabs.rules.modals import SettingsDiffModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        external: str = PROJECT_SETTINGS + "\n[rule:C-G7]\nseverity = major\n"
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            pane._watch_timer.stop()
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            await pilot.press("ctrl+s")
            await pilot.pause()
            _config(root).write_text(external, encoding="utf-8")
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, ChoiceModal))
            facts: dict[str, Any] = {"choice": type(app.screen).__name__, "file": _config(root).read_text(encoding="utf-8")}
            app.screen.dismiss("cancel")
            await pilot.pause()
            facts["kept"] = len(pane.changes)
            await pilot.press("ctrl+s")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, ChoiceModal))
            app.screen.dismiss("reapply")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, SettingsDiffModal))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading)
            facts["final"] = _config(root).read_text(encoding="utf-8")
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["choice"], "ChoiceModal", "conflict not asked")
        Assertion.eq(facts["file"], external, "written despite the conflict")
        Assertion.eq(facts["kept"], 1, "Cancel dropped the changes")
        Assertion("severity = major" in facts["final"] and "comments_inside_a_function]\nenabled = false" in facts["final"], f"reapply: {facts['final']!r}")


def JT_rules_quit_guard_and_revert() -> None:
    """
        Pending changes make quitting ask first; `u` asks, then reverts every change.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ConfirmModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, int]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            await app.action_quit()
            await pilot.pause()
            quit_screen: str = type(app.screen).__name__
            app.screen.dismiss(False)
            await pilot.pause()
            await pilot.press("u")
            await pilot.pause()
            revert_screen: str = type(app.screen).__name__
            app.screen.dismiss(True)
            await pilot.pause()
            return quit_screen, revert_screen, len(pane.changes)
        quit_screen, revert_screen, pending = run_pilot(app, scenario)
        Assertion.eq(quit_screen, ConfirmModal.__name__, "quit did not ask")
        Assertion.eq(revert_screen, ConfirmModal.__name__, "revert did not ask")
        Assertion.eq(pending, 0, "revert kept changes")


def JT_rules_read_only_and_invalid_config() -> None:
    """
        A configuration that is not writable disables the toggles with the reason; an invalid configuration shows
        the built-in values, a banner, and is read-only (ui/06 section 3.3).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _config(root).chmod(0o444)
        try:
            model: RulesModel = _backend(env, root).build_model(root, None)
        finally:
            _config(root).chmod(0o644)
        Assertion(os.geteuid() == 0 or model.read_only_reason is not None, "read-only file not detected")
        _config(root).write_text("[jccs]\nnot_a_key = 1\n", encoding="utf-8")
        invalid: RulesModel = _backend(env, root).build_model(root, None)
        Assertion(invalid.config_error is not None and invalid.read_only_reason is not None, "invalid config writable")
        Assertion.eq(invalid.rules[NUMBER_OF_LINES].arguments[0].origin, "default", "invalid config values used")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[int, str]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            await pilot.pause()
            return len(pane.changes), "\n".join(screen_text(app))
        pending, text = run_pilot(app, scenario)
        Assertion.eq(pending, 0, "toggle recorded on an invalid configuration")
        Assertion("Configuration invalid" in text, "banner missing")


def JT_rules_watcher_reload_and_banner() -> None:
    """
        A change on disk without pending changes reloads the model with a toast; with pending changes a banner asks
        `Reload and reapply` or `Discard mine` (ui/06 section 3.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, bool, str]:
            pane: Any = await _open_rules(app, pilot)
            _config(root).write_text(PROJECT_SETTINGS + "\n[rule:C-G7]\nseverity = major\n", encoding="utf-8")
            pane.watch_files()
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading)
            severity: str = pane.model.rules["jccs:epitech/global_scope/trailing_spaces"].severity
            await _cursor_on(app, pilot, "jccs:epitech/functions/comments_inside_a_function")
            await pilot.press("space")
            _config(root).write_text(PROJECT_SETTINGS + "\n[rule:C-G7]\nseverity = fatal\n", encoding="utf-8")
            pane.watch_files()
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading)
            banner: bool = bool(pane.query_one("#rules-disk-banner").display)
            await pilot.click("#rules-disk-reapply")
            await pilot.pause()
            return severity, banner, pane.model.rules["jccs:epitech/global_scope/trailing_spaces"].severity + f" {len(pane.changes)}"
        severity, banner, after = run_pilot(app, scenario)
        Assertion.eq(severity, "major", "model not reloaded")
        Assertion(banner, "no banner with pending changes")
        Assertion.eq(after, "fatal 1", "reapply")


# ---------------------------------------------------------------------------
# Custom rules (ui/06 section 8)
# ---------------------------------------------------------------------------

def JT_rules_new_rule_language() -> None:
    """
        The Language field of the New custom rule modal (`rule --create --language`, plan 21 section 8): not set by
        default (a C rule), every language offered, the preview follows the choice, and Create runs
        `rule --create <category> <name> --language make` and writes a Make rule.

        Returns
        ----------
        None
            Nothing.
    """
    from textual.widgets import Select, Static

    from sources.ui.tabs.rules.modals import NO_LANGUAGE, NewRuleModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        target: Path = root / ".JCCS" / "rules" / "build" / "no_todo.ini"
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            facts: dict[str, Any] = {}
            await pilot.press("n")
            await pilot.pause()
            modal: Any = app.screen
            facts["modal"] = isinstance(modal, NewRuleModal)
            language: Select = modal.query_one("#new-language", Select)
            facts["default"] = language.value
            facts["options"] = [str(value) for _, value in language._options]
            facts["c_preview"] = str(modal.query_one("#new-preview", Static).render())
            modal.query_one("#new-category").value = "__new__"
            await pilot.pause()
            modal.query_one("#new-category-name").value = "build"
            modal.query_one("#new-name").value = "no_todo"
            language.value = "make"
            await pilot.pause()
            facts["make_preview"] = str(modal.query_one("#new-preview", Static).render())
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading and "project:build/no_todo" in pane.model.rules)
            facts["argv"] = [tuple(job.argv) for job in app.jobs.jobs if job.kind.value == "config-write"]
            facts["language"] = pane.model.rules["project:build/no_todo"].language
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion(facts["modal"], "n did not open the New modal")
        Assertion.eq(facts["default"], NO_LANGUAGE, "a language is set by default")
        Assertion.eq(facts["options"][1:], ["c", "make"], "languages offered")
        Assertion("language =\n" in facts["c_preview"] and "applies_to = c, h" in facts["c_preview"], "default preview")
        Assertion("language = make\n" in facts["make_preview"] and "applies_to = make" in facts["make_preview"], "preview does not follow the language")
        Assertion(any(argv[-2:] == ("--language", "make") and "--create" in argv for argv in facts["argv"]), f"command: {facts['argv']}")
        Assertion("\nlanguage = make\n" in target.read_text(encoding="utf-8") and facts["language"] == "make", "Make rule not written")


def JT_rules_custom_create_duplicate_delete_reset() -> None:
    """
        New (`rule --create`, a set rule name may be reused), Duplicate (`rule --duplicate <id>`: a confirmation,
        no name, the copy is `project:<category>/<name>` with the code `PRJ-<code>` and the original code as alias,
        SET-14), Reset with the diff against the template and Delete with a confirmation (`Enter` cancels) write the
        same files as the commands.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ConfirmModal, InputModal
    from sources.ui.tabs.rules.modals import NewRuleModal, SettingsDiffModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        rules: Path = root / ".JCCS" / "rules"
        builtin_before: dict[str, str] = tree_snapshot(BUILTIN_RULES_DIRECTORY)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            facts: dict[str, Any] = {}
            await pilot.press("n")
            await pilot.pause()
            facts["new_modal"] = isinstance(app.screen, NewRuleModal)
            app.screen.query_one("#new-category").value = "__new__"
            await pilot.pause()
            app.screen.query_one("#new-category-name").value = "team"
            app.screen.query_one("#new-name").value = "number_of_lines"
            await pilot.pause()
            facts["set_name_refused"] = app.screen.query_one("#confirm").disabled
            app.screen.query_one("#new-name").value = "no_todo"
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading and "project:team/no_todo" in pane.model.rules)
            await wait_idle(app, pilot)
            facts["created"] = (rules / "team" / "no_todo.ini").is_file()
            facts["sub_tab"] = pane.sub_tab
            pane.select_rule(NUMBER_OF_LINES)
            pane.select_sub_tab("detail")
            await pilot.press("D")
            await pilot.pause()
            facts["duplicate_modal"] = isinstance(app.screen, ConfirmModal) and not isinstance(app.screen, InputModal)
            facts["duplicate_text"] = "\n".join(screen_text(app))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading and "project:functions/number_of_lines" in pane.model.rules)
            copy: Any = pane.model.rules.get("project:functions/number_of_lines")
            facts["duplicated"] = (rules / "functions" / "number_of_lines.ini").is_file()
            facts["copy"] = (copy.code, copy.aliases, copy.origin) if copy is not None else None
            pane.duplicate_flow(NUMBER_OF_LINES)
            await pilot.pause()
            await pilot.pause()
            facts["second_duplicate"] = type(app.screen).__name__
            facts["toasts"] = [notice.text for notice in app.notifications.notices]
            (rules / "team" / "no_todo.ini").write_text((rules / "team" / "no_todo.ini").read_text(encoding="utf-8").replace("title =", "title = Edited"),
                                                        encoding="utf-8")
            pane.load_model()
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: not pane._loading)
            pane.select_rule("project:team/no_todo")
            pane.select_sub_tab("detail")
            await pilot.press("U")
            await pilot.pause()
            facts["reset_modal"] = isinstance(app.screen, SettingsDiffModal) and "Reset replaces the whole file" in "\n".join(screen_text(app))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            facts["reset"] = "title = Edited" not in (rules / "team" / "no_todo.ini").read_text(encoding="utf-8")
            await wait_for(pilot, lambda: not pane._loading)
            pane.select_rule("project:team/no_todo")
            await pilot.press("delete")
            await pilot.pause()
            facts["delete_modal"] = isinstance(app.screen, ConfirmModal)
            await pilot.press("enter")
            await wait_idle(app, pilot)
            facts["enter_cancels"] = ((rules / "team" / "no_todo.ini").is_file() and not isinstance(app.screen, ConfirmModal)
                                      and not any(job.argv[:2] == ("rule", "--delete") for job in app.jobs.jobs))
            await pilot.press("delete")
            await pilot.pause()
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            facts["deleted"] = not (rules / "team" / "no_todo.ini").exists()
            pane.select_rule(NUMBER_OF_LINES)
            await pilot.press("delete")
            await pilot.pause()
            facts["builtin_delete"] = type(app.screen).__name__
            facts["argv"] = [job.argv[:2] for job in app.jobs.jobs if job.kind.value == "config-write"]
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion(facts["new_modal"], "n did not open the New modal")
        Assertion(not facts["set_name_refused"], "a custom rule may reuse the name of a set rule (plan 22)")
        Assertion(facts["created"], "rule not created")
        Assertion.eq(facts["sub_tab"], "custom", "new file not opened in the editor")
        Assertion(facts["duplicate_modal"] and facts["duplicated"], "duplicate")
        Assertion("project:functions/number_of_lines" in facts["duplicate_text"] and "PRJ-C-F4" in facts["duplicate_text"], "confirmation names the copy")
        Assertion.eq(facts["copy"], ("PRJ-C-F4", ("PRJ-C-F4", "C-F4"), "custom"), "SET-14 code and alias")
        Assertion(facts["second_duplicate"] != "ConfirmModal" and any("already in the project" in text for text in facts["toasts"]), "second copy offered")
        Assertion(facts["reset_modal"] and facts["reset"], "reset with diff")
        Assertion(facts["delete_modal"] and facts["enter_cancels"], "Enter did not cancel the delete")
        Assertion(facts["deleted"], "custom rule not deleted")
        Assertion(facts["builtin_delete"] != "ConfirmModal", "built-in delete offered")
        Assertion.eq(facts["argv"], [("rule", "--create"), ("rule", "--duplicate"), ("rule", "--reset"), ("rule", "--delete")], "argv")
        Assertion.eq(tree_snapshot(BUILTIN_RULES_DIRECTORY), builtin_before, "a built-in rule file was written")


def JT_rules_custom_editor_validation_and_save() -> None:
    """
        The editor validates the buffer live; a buffer that does not load is never written (save refused); a valid
        buffer is written after the diff of disk against buffer; a built-in file opens read-only.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.custom import CustomView
    from sources.ui.tabs.rules.modals import SettingsDiffModal

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        run_main(["rule", "--create", "team", "no_todo"], root)
        path: Path = root / ".JCCS" / "rules" / "team" / "no_todo.ini"
        original: str = path.read_text(encoding="utf-8")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            pane.select_sub_tab("custom")
            custom: Any = pane.query_one(CustomView)
            custom.open_path(path)
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: _validated(custom))
            facts: dict[str, Any] = {"valid": custom.current_buffer().validation is not None and custom.current_buffer().validation.loads}
            custom.area.load_text(original.replace("[rule]", "[rul"))
            await wait_for(pilot, lambda: custom.current_buffer().modified and _validated(custom))
            await wait_idle(app, pilot)
            facts["problems"] = custom.current_buffer().validation.lines() if custom.current_buffer().validation else []
            facts["unsaved"] = pane.unsaved_changes()
            await pilot.press("ctrl+s")
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["refused_screen"] = type(app.screen).__name__
            facts["file_after_refusal"] = path.read_text(encoding="utf-8")
            custom.area.load_text(original.replace("title =", "title = No TODO left"))
            await wait_for(pilot, lambda: "No TODO left" in custom.current_buffer().text and _validated(custom))
            await wait_idle(app, pilot)
            await pilot.press("ctrl+s")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: isinstance(app.screen, SettingsDiffModal))
            facts["diff"] = "+title = No TODO left" in "\n".join(screen_text(app))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            facts["written"] = path.read_text(encoding="utf-8")
            facts["unsaved_after"] = custom.modified_count()
            pane.select_rule(NUMBER_OF_LINES)
            custom.open_rule(NUMBER_OF_LINES)
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["builtin_read_only"] = custom.current_buffer().read_only and custom.area.read_only
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion(facts["valid"], "fresh skeleton not valid")
        Assertion(facts["problems"], "no problem for a broken buffer")
        Assertion.eq(facts["unsaved"], 1, "modified buffer not counted")
        Assertion(facts["refused_screen"] != "SettingsDiffModal", "save of a broken buffer offered")
        Assertion.eq(facts["file_after_refusal"], original, "broken buffer written")
        Assertion(facts["diff"], "diff of disk against buffer not shown")
        Assertion("title = No TODO left" in facts["written"], "buffer not written")
        Assertion.eq(facts["unsaved_after"], 0, "buffer still modified")
        Assertion(facts["builtin_read_only"], "built-in file editable")


def JT_rules_import_export_validate() -> None:
    """
        Export writes the rule with its effective values (`rule --export`) and refuses an existing destination; the
        import checks give the case of ui/06 section 8.8; `Validate a file` gives the result of `rule --validate`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        backend: RulesBackend = _backend(env, root)
        model: RulesModel = backend.build_model(root, None)
        target: Path = root / "number_of_lines.ini"
        _run(backend.export_body(model, NUMBER_OF_LINES, target), env, root)
        cli_target: Path = root / "cli.ini"
        run_main(["rule", "--export", NUMBER_OF_LINES, str(cli_target)], root)
        Assertion.eq(target.read_text(encoding="utf-8"), cli_target.read_text(encoding="utf-8"), "export differs from rule --export")
        try:
            _run(backend.export_body(model, NUMBER_OF_LINES, target), env, root)
            Assertion(False, "existing destination overwritten")
        except JccsError as error:
            Assertion("already exists" in str(error), f"message: {error}")
        builtin_check: Any = backend.check_import(model, target)
        Assertion(builtin_check.refusal is not None and "PRJ-" in builtin_check.refusal, f"set code kept by an import: {builtin_check.refusal}")
        external: Path = Path(directory) / "ext" / "team" / "no_todo.ini"
        external.parent.mkdir(parents=True)
        run_main(["rule", "--create", "team", "no_todo"], root)
        created: Path = root / ".JCCS" / "rules" / "team" / "no_todo.ini"
        external.write_text(created.read_text(encoding="utf-8"), encoding="utf-8")
        created.unlink()
        model = backend.build_model(root, None)
        check: Any = backend.check_import(model, external)
        Assertion(check.refusal is None and not check.exists and check.rule_id == "project:team/no_todo", f"valid import: {check.refusal}")
        outcome: Any = _run(backend.import_body(model, check, "import"), env, root).result
        Assertion(outcome.path == created and created.is_file(), "import not installed")
        model = backend.build_model(root, None)
        again: Any = backend.check_import(model, external)
        Assertion(again.exists and again.refusal is None, "existing id not offered Import as / Replace")
        _run(backend.import_body(model, again, "as", "no_todo_two"), env, root)
        Assertion("id = team/no_todo_two" in (created.parent / "no_todo_two.ini").read_text(encoding="utf-8"), "import as")
        validation: Any = _run(backend.validate_file_body(external), env, root)
        code, _, _ = run_main(["rule", "--validate", str(external)], root)
        Assertion.eq(int(validation.exit_code), code, "validate exit code")
        broken: Path = Path(directory) / "broken.ini"
        broken.write_text("[rule]\nid = team/broken\n", encoding="utf-8")
        validation = _run(backend.validate_file_body(broken), env, root)
        code, out, _ = run_main(["rule", "--validate", str(broken), "--json"], root)
        Assertion.eq(int(validation.exit_code), code, "validate exit code of a broken file")
        import json

        Assertion.eq(json.loads(validation.result.json), json.loads(out), "validate --json")


def JT_rules_json_copies_equal_cli() -> None:
    """
        `c` copies `rule --show --json` of the rule, and `rule --list --json` of the rules shown on a category node
        (ui/06 section 8.9); the payloads equal the command output (`--search` lists every set, the node one set).

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.catalogue import CatalogueView
    from sources.ui.widgets.rule_tree import NodeRef, RuleTree

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)
        copies: list[str] = []
        app.copy = lambda text, what="": copies.append(text)

        async def scenario(app: Any, pilot: Any) -> None:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, NUMBER_OF_LINES)
            await pilot.press("c")
            view: Any = pane.query_one(CatalogueView)
            view.query_one("#rules-search").value = "lines"
            await wait_for(pilot, lambda: view.filters.get("search") == "lines")
            tree: RuleTree = view.query_one(RuleTree)
            tree.select_ref(NodeRef("category", "jccs:epitech/functions"))
            await pilot.pause()
            tree.focus()
            await pilot.press("c")
            await pilot.pause()
        run_pilot(app, scenario)
        _, show, _ = run_main(["rule", "--show", NUMBER_OF_LINES, "--json"], root)
        _, search, _ = run_main(["rule", "--search", "lines", "--category", "functions", "--json"], root)
        Assertion.eq(copies[0], show, "rule --show --json")
        listed: dict[str, Any] = json.loads(search)
        listed["rules"] = [rule for rule in listed["rules"] if rule["id"].startswith("jccs:epitech/functions/")]
        Assertion.eq(json.loads(copies[1]), listed, "rule --list --json of the rules shown (the node keeps its set)")


def JT_rules_selected_code_and_explain_key() -> None:
    """
        `selected_code()` gives the rule under the Catalogue cursor (with its check); `e` and `E` open the viewer on it.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "[rule:C-F4]\ncheck.body_lines.severity = minor\n")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str | None, str | None, str, str | None, str, str | None]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, NUMBER_OF_LINES, "body_lines")
            with_check: str | None = pane.selected_code()
            await _cursor_on(app, pilot, NUMBER_OF_LINES)
            code: str | None = pane.selected_code()
            await pilot.press("e")
            await wait_idle(app, pilot)
            viewer: tuple[str, str | None] = (type(app.screen).__name__, getattr(app.screen, "code", None))
            await pilot.press("escape")
            await wait_for(pilot, lambda: type(app.screen).__name__ != "ExplainViewer")
            await _cursor_on(app, pilot, NUMBER_OF_LINES)
            await pilot.press("E")
            await wait_idle(app, pilot)
            return with_check, code, *viewer, type(app.screen).__name__, getattr(app.screen, "code", None)
        with_check, code, screen, viewer_code, global_screen, global_code = run_pilot(app, scenario)
        Assertion.eq(with_check, "C-F4:body_lines", "check selector")
        Assertion.eq(code, "C-F4", "rule code")
        Assertion.eq(screen, "ExplainViewer", "e did not open the viewer")
        Assertion.eq(viewer_code, "C-F4", "viewer code")
        Assertion.eq(global_screen, "ExplainViewer", "E did not open the viewer")
        Assertion.eq(global_code, "C-F4", "viewer code of E")


def JT_rules_context_menu_and_narrow_layout() -> None:
    """
        `.` opens the context menu of a rule (Show, Explain, Enable, Disable, ... Show findings); at 80x24 the filters
        collapse to one line and `f` opens them in a modal; the Detail and Editor stack in one pane.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.tools import ContextMenu

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            await _cursor_on(app, pilot, NUMBER_OF_LINES)
            await pilot.press("full_stop")
            await pilot.pause()
            facts: dict[str, Any] = {"menu": isinstance(app.screen, ContextMenu), "menu_text": "\n".join(screen_text(app))}
            await pilot.press("escape")
            await pilot.pause()
            facts["narrow_text"] = "\n".join(screen_text(app))
            await pilot.press("f")
            await pilot.pause()
            facts["filters"] = type(app.screen).__name__
            await pilot.press("escape")
            pane.select_sub_tab("editor")
            await wait_idle(app, pilot)
            await pilot.pause()
            facts["pending_hidden"] = not pane.query_one("#rules-editor-pending").display
            facts["main_width"] = str(pane.query_one("#rules-editor-main").styles.width)
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario, size=(80, 24))
        Assertion(facts["menu"], "no context menu")
        for label in ("Show", "Explain", "Duplicate as custom", "Copy as JSON", "Disable for a glob", "Show findings"):
            Assertion(label in facts["menu_text"], f"menu entry {label} missing")
        Assertion("filters: 0 active (f)" in facts["narrow_text"], "narrow filter line")
        Assertion.eq(facts["filters"], "ChoiceModal", "f did not open the filters")
        Assertion(facts["pending_hidden"], "pending pane shown at 80 columns")
        Assertion.eq(facts["main_width"], "1fr", "the editor does not take the whole pane at 80 columns")


def JT_rules_ruleset_action() -> None:
    """
        The Ruleset action of the Catalogue (ui/06 section 2, plan 22 SET-13): on a ruleset node, `L` asks the set of
        its language, then the diff of `[rulesets] c = linux` and the Configuration save path write it (the model
        reloads with linux selected); the default set writes an empty value; a node without a language and pending
        rule changes are refused. `node_languages` gives the languages of a package node.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.modals.dialogs import ChoiceModal
    from sources.ui.modals.tools import DiffPreviewModal
    from sources.ui.tabs.rules.catalogue import CatalogueView, node_languages, ruleset_choices, ruleset_value
    from sources.ui.widgets.rule_tree import NodeRef, RuleTree

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, "[jccs]\nversion = 3\n")
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> dict[str, Any]:
            pane: Any = await _open_rules(app, pilot)
            model: Any = pane.model
            facts: dict[str, Any] = {
                "languages": (node_languages(model, "jccs"), node_languages(model, "jccs:linux"), node_languages(model, "jccs:epitech/functions")),
                "choices": [qualified for qualified, _ in ruleset_choices(model, "c")],
                "values": (ruleset_value(model, "c", "jccs:linux"), ruleset_value(model, "c", "jccs:epitech")),
            }
            catalogue: Any = pane.query_one(CatalogueView)
            tree: RuleTree = catalogue.query_one(RuleTree)
            tree.select_ref(NodeRef("category", "jccs:linux"))
            tree.focus()
            await pilot.pause()
            await pilot.press("L")
            await wait_for(pilot, lambda: isinstance(app.screen, ChoiceModal))
            facts["preferred"] = app.screen._current
            app.screen.dismiss("jccs:linux")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            facts["diff"] = list(app.screen.hunks[0].lines)
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: pane.model is not None and not pane._loading and pane.model.rulesets["jccs:linux"].selected)
            facts["selected"] = [qualified for qualified, info in pane.model.rulesets.items() if info.selected]
            facts["file"] = _config(root).read_text(encoding="utf-8")
            catalogue.write_ruleset("c", "jccs:epitech")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            facts["default"] = _config(root).read_text(encoding="utf-8")
            await wait_for(pilot, lambda: pane.model is not None and not pane._loading)
            tree.select_ref(NodeRef("category", "jccs:epitech/functions"))
            await pilot.pause()
            catalogue.action_ruleset()
            await pilot.pause()
            pane.set_rule_on(pane.model.rules[NUMBER_OF_LINES], False, "catalogue")
            facts["refusal"] = catalogue.ruleset_refusal()
            facts["toasts"] = [notice.text for notice in app.notifications.notices]
            return facts
        facts: dict[str, Any] = run_pilot(app, scenario)
        Assertion.eq(facts["languages"], (("c", "make"), ("c",), ()), "languages of the nodes")
        Assertion.eq(sorted(facts["choices"]), ["jccs:epitech", "jccs:gnu", "jccs:linux"], "sets of c")
        Assertion.eq(facts["values"], ("linux", ""), "written values")
        Assertion.eq(facts["preferred"], "jccs:linux", "the set of the node is highlighted")
        Assertion("+c = linux" in facts["diff"], f"diff: {facts['diff']}")
        Assertion("jccs:linux" in facts["selected"] and "jccs:epitech" not in facts["selected"], f"selected: {facts['selected']}")
        Assertion("[rulesets]\nc = linux" in facts["file"], f"file: {facts['file']}")
        Assertion("c =\n" in facts["default"] or facts["default"].rstrip().endswith("c ="), f"default set: {facts['default']}")
        Assertion(any("package or a ruleset" in text for text in facts["toasts"]), f"toasts: {facts['toasts']}")
        Assertion("pending rule changes" in (facts["refusal"] or ""), f"refusal: {facts['refusal']}")



def JT_rules_catalogue_drawn_once_when_shown_again() -> None:
    """
        Showing Rules again at the same size builds the Catalogue tree once (no second build from the resize of a
        tab shown again); a new terminal size still redraws it.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.ui.tabs.rules.catalogue import CatalogueView

    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        app: Any = make_app(env, root)
        builds: list[int] = []

        async def scenario(app: Any, pilot: Any) -> tuple[int, int]:
            await _open_rules(app, pilot)
            view: Any = app.pane("rules").query_one(CatalogueView)
            original: Any = view._rebuild_tree
            view._rebuild_tree = lambda: (builds.append(1), original())[1]
            await pilot.press("1")
            await wait_idle(app, pilot)
            await pilot.press("3")
            await wait_idle(app, pilot)
            shown_again: int = len(builds)
            await pilot.resize_terminal(140, 45)
            await wait_idle(app, pilot)
            return shown_again, len(builds) - shown_again
        shown_again, resized = run_pilot(app, scenario)
        Assertion.eq(shown_again, 1, "builds when the tab is shown again")
        Assertion(resized >= 1, "a new size did not redraw the tree")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Rules tab of jccs ui (ui/06, ui/11 Rules).
JTT_JCCS_UI_Rules: JarTest = JarTest()
JTT_JCCS_UI_Rules.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Rules.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Rules))
