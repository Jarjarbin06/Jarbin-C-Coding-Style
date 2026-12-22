import io
import stat
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import Any

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.application import main
from sources.configs.cleanup import clean_generated, generated_entries
from sources.constants import (
    CONFIG_SCOPE_GLOBAL,
    NOT_SET_UP_KEY,
    OPEN_ERROR,
    OPEN_NESTED,
    OPEN_NOT_SET_UP,
    PROJECT_CONFIG_VERSION,
    ROOT_COMMAND,
)
from sources.enums import HookKind
from sources.errors.base import JccsError
from sources.services import Services
from sources.setup.project_init import InitAnswers, plan_answers
from sources.ui.backend.core import CoreBackend
from sources.ui.backend.project import (
    OPEN_PROJECT,
    SCOPE_PROJECT,
    ConfigDraft,
    ProjectBackend,
)
from sources.ui.controls import missing_controls
from sources.ui.keymap import all_keys, conflicts
from sources.ui.modals.dialogs import ChoiceModal, ConfirmModal, InputModal, TypedConfirmModal
from sources.ui.modals.tools import DiffPreviewModal
from sources.ui.tabs.project.controls import CONTROLS as PROJECT_CONTROLS
from sources.ui.tabs.projects.controls import CONTROLS as PROJECTS_CONTROLS
from sources.ui.tabs.projects.opening import open_directory
from tests.JT.UI.helpers import CLEAN_SOURCE, make_app, make_project, make_services, run_pilot, screen_text, show_tab, temporary_global, tree_snapshot, wait_for, wait_idle
from tests.JT.helpers import suite_exit_code


# An edited project configuration (state `edited` of plan 16).
EDITED_CONFIG: str = "[jccs]\n# Kept comment.\nversion = 3\nfail_on = major\n"

# A global preset of the tests.
TEAM_PRESET: str = "[preset]\nname = team\ndescription = Team rules.\nextends = epitech\n\n[jccs]\nfail_on = major\n"


def _backend(env: dict[str, str], cwd: Path) -> ProjectBackend:
    """
        A project backend over test services.

        Parameters
        ----------
        env : dict[str, str]
            Environment.
        cwd : Path
            Working directory.

        Returns
        ----------
        ProjectBackend
            The backend.
    """
    services: Services = make_services(env, cwd)
    return ProjectBackend(services, CoreBackend(services))


def _run(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
    """
        Run a jccs command line in process.

        Parameters
        ----------
        argv : list[str]
            Arguments.
        env : dict[str, str]
            Environment.
        cwd : Path
            Working directory.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout, stderr.
    """
    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), MappingProxyType(dict(env)), cwd)
    code: int = main(argv, services)
    return code, services.stdout.getvalue(), services.stderr.getvalue()  # type: ignore[attr-defined]


def _relative_tree(root: Path) -> dict[str, str]:
    """
        Digest of every file under a directory, by relative path.

        Parameters
        ----------
        root : Path
            Directory.

        Returns
        ----------
        dict[str, str]
            Digest by relative path.
    """
    return {str(Path(path).relative_to(root)): digest for path, digest in tree_snapshot(root).items()}


# ---------------------------------------------------------------------------
# Moved init logic (UIJ-07) and parity
# ---------------------------------------------------------------------------


def JT_project_init_plan_matches_dry_run() -> None:
    """
        `plan_answers` plans the same steps as `jccs init <flags> -y --dry-run` prints (ui/08 section 5.8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        answers: InitAnswers = InitAnswers(root, "epitech", False, HookKind.NONE, False, True, False)
        plan = plan_answers(answers, make_services(env, root))
        code, out, _ = _run(list(answers.argv(dry_run=True)), env, root)
        Assertion.eq(code, 0, "dry run failed")
        from sources.setup.actions import target_width

        width: int = target_width(list(plan.actions))
        expected: str = "jccs init: dry run, nothing is written.\n" + "".join(action.line(False, width) + "\n" for action in plan.actions)
        Assertion.eq(out, expected, "plan differs from the dry run")
        Assertion("--no-gitignore" in answers.argv() and "-y" in answers.argv() and "--hooks" in answers.argv(), f"argv: {answers.argv()}")


def JT_project_init_ui_writes_same_files_as_cli() -> None:
    """
        INVARIANT: the Init job and `jccs init` with the shown command line write the same files (ui/08 section 12).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        ui_root: Path = make_project(Path(directory) / "ui" / "demo", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        cli_root: Path = make_project(Path(directory) / "cli" / "demo", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        backend: ProjectBackend = _backend(env, ui_root)
        answers: InitAnswers = InitAnswers(ui_root, "linux", False, HookKind.PRE_COMMIT, False, False, True)
        plan = backend.plan_init(answers)
        result = backend.apply_init(answers, plan.signature)
        Assertion(not result.changed and not result.error, f"apply: {result}")
        cli_argv: list[str] = [part if part != str(ui_root) else str(cli_root) for part in answers.argv()]
        code, _, err = _run(cli_argv, env, cli_root)
        Assertion.eq(code, 0, f"cli init failed: {err}")
        Assertion.eq(_relative_tree(ui_root), _relative_tree(cli_root), "UI and CLI wrote different files")


def JT_project_init_changed_since_review() -> None:
    """
        Apply re-plans and stops before the first write when the steps differ from the reviewed ones (UIP-13).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        backend: ProjectBackend = _backend(env, root)
        answers: InitAnswers = InitAnswers(root, "epitech", gitignore=False)
        reviewed = backend.plan_init(answers).signature
        (root / ".JCCS").mkdir()
        before: dict[str, str] = _relative_tree(root)
        result = backend.apply_init(answers, reviewed)
        Assertion(result.changed, "a changed plan was applied")
        Assertion.eq(_relative_tree(root), before, "files were written")


def JT_project_init_refusals() -> None:
    """
        Refusals of `init` are raised while planning, before any write: edited configuration without `--force`
        (I1), `--hooks git` outside a work tree (I2), a missing directory.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {".JCCS/jccs.ini": EDITED_CONFIG})
        backend: ProjectBackend = _backend(env, root)
        refused: list[str] = []
        for answers in (InitAnswers(root, "epitech"), InitAnswers(root, None, hooks=HookKind.GIT), InitAnswers(root / "missing")):
            try:
                backend.plan_init(answers)
            except JccsError as error:
                refused.append(type(error).__name__)
        Assertion.eq(len(refused), 3, f"refusals: {refused}")
        forced = backend.plan_init(InitAnswers(root, "epitech", force=True))
        kinds: list[str] = [action.kind.value for action in forced.actions]
        Assertion("backup" in kinds and "replace" in kinds, f"--force plan: {kinds}")
        inspection = backend.inspect(root)
        Assertion.eq(inspection.state, "edited", "state")
        Assertion(inspection.git_hook.error != "", f"git hook outside a work tree not refused: {inspection.git_hook}")
        Assertion(backend.inspect(root / "missing").error != "", "missing directory accepted")


# ---------------------------------------------------------------------------
# Backend: projects, configuration, presets, maintenance, paths
# ---------------------------------------------------------------------------


def JT_project_open_decisions() -> None:
    """
        Decision table of ui/08 section 2.5 (UIP-02).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        base: Path = Path(directory).resolve()
        jccs: Path = make_project(base / "jccs")
        git: Path = make_project(base / "git", jccs=False)
        nested: Path = jccs / "sub"
        nested.mkdir()
        plain: Path = base / "plain"
        plain.mkdir()
        (base / "file").write_text("x", encoding="utf-8")
        backend: ProjectBackend = _backend(env, base)
        Assertion.eq(backend.decide_open(jccs).kind, OPEN_PROJECT, "holds .JCCS")
        Assertion.eq(backend.decide_open(git).kind, OPEN_NOT_SET_UP, "holds .git")
        decision = backend.decide_open(nested)
        Assertion.eq((decision.kind, decision.parent), (OPEN_NESTED, jccs), "inside a project")
        Assertion.eq(backend.decide_open(plain).kind, OPEN_NOT_SET_UP, "plain directory")
        Assertion.eq(backend.decide_open(base / "file").kind, OPEN_ERROR, "file")
        Assertion.eq(backend.decide_open(base / "missing").kind, OPEN_ERROR, "missing")


def JT_project_registry_and_forget() -> None:
    """
        Projects merges the store and the recent list (UIP-01); forget removes the runs and never touches the
        project files (plan 13 section 9.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        checked: Path = make_project(Path(directory) / "checked", {"src/main.c": CLEAN_SOURCE})
        recent: Path = make_project(Path(directory) / "recent")
        _run(["check", "-r", str(checked)], env, checked)
        _run(["check", "-r", str(checked)], env, checked)
        backend: ProjectBackend = _backend(env, checked)
        listing = backend.list_projects(Path(env["JCCS_GLOBAL_DIR"]), [(str(recent), 10.0), (str(checked), 5.0), (str(Path(directory) / "gone"), 1.0)])
        rows: dict[str, Any] = {row.root.name: row for row in listing.rows}
        Assertion.eq(rows["checked"].source, "store+recent", "merged row")
        Assertion.eq((rows["checked"].runs, rows["checked"].result), (2, "PASSED"), "store data")
        Assertion.eq(len(rows["checked"].trend), 2, "trend")
        Assertion.eq(rows["recent"].source, "recent", "recent row")
        Assertion(rows["gone"].missing, "missing row")
        Assertion("2 runs since" in backend.project_detail(rows["checked"]), backend.project_detail(rows["checked"]))
        before: dict[str, str] = tree_snapshot(checked)
        Assertion("forgot 2 runs" in backend.forget(checked), "forget message")
        Assertion.eq(tree_snapshot(checked), before, "project files touched")
        Assertion(not backend.list_projects(Path(env["JCCS_GLOBAL_DIR"]), []).rows, "project still listed")
        Assertion.eq(backend.forget(None), "nothing to forget", "forget all of nothing")


def JT_project_draft_edits() -> None:
    """
        Draft edits change only their lines (IniEditor), place new sections like the template, keep the override
        order, unset writes `key =`, undo and redo (ui/08 section 4.2).

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "# Head comment.\n[jccs]\n# Keep me.\nfail_on = minor\nversion = 3\n\n[override:a/**]\ndisable = functions\n"
    draft: ConfigDraft = ConfigDraft(Path("/x/jccs.ini"), SCOPE_PROJECT, text)
    draft.set_value("jccs", "fail_on", "major")
    Assertion("# Head comment.\n[jccs]\n# Keep me.\nfail_on = major\n" in draft.text, f"comments lost: {draft.text!r}")
    draft.set_value("limits", "minor", "3")
    Assertion(draft.text.index("[limits]") < draft.text.index("[override:a/**]"), "fixed section placed after an override")
    draft.add_section("rule:C-F4")
    Assertion(draft.text.index("[rule:C-F4]") < draft.text.index("[override:a/**]"), "rule section after an override")
    draft.add_section("override:b/**")
    draft.move_section("override:b/**", -1)
    Assertion(draft.text.index("[override:b/**]") < draft.text.index("[override:a/**]"), "override not moved")
    draft.unset("jccs", "fail_on")
    Assertion("fail_on =\n" in draft.text, "unset does not write key =")
    draft.set_value("jccs", "exclude", ["vendor/**", "build/**"])
    Assertion("exclude =\n    vendor/**\n    build/**\n" in draft.text, "list not written one per line")
    count: int = draft.pending
    Assertion.eq(count, 7, "pending count")
    draft.undo()
    Assertion("exclude" not in draft.text and draft.pending == 6, "undo")
    draft.redo()
    Assertion("exclude" in draft.text, "redo")
    while draft.undo():
        pass
    Assertion.eq((draft.text, draft.pending), (text, 0), "undo to the start")
    draft.replace_text(text + "\n[watch]\n", merge=True)
    draft.replace_text(text + "\n[watch]\nclear = true\n", merge=True)
    Assertion.eq(len(draft.changes), 1, "raw keystrokes are one change")


def JT_project_draft_validation() -> None:
    """
        File and binding validation through the loader (UIP-06): invalid value with its line, unknown rule, a
        verdict key in the global file (CFG-14), a valid file, a JCCS 2.x file and a bare 2.x rule ID.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        backend: ProjectBackend = _backend(env, root)
        path: Path = root / ".JCCS" / "jccs.ini"
        bad = backend.validate(path, SCOPE_PROJECT, "[jccs]\nversion = 3\nfail_on = bogus\n", root, 4)
        Assertion(len(bad.problems) == 1 and bad.problems[0].line == 3 and str(path) in bad.problems[0].message, f"{bad.problems}")
        Assertion.eq(bad.generation, 4, "generation")
        unknown = backend.validate(path, SCOPE_PROJECT, "[jccs]\nversion = 3\n\n[rule:Z-Z9]\nenabled = false\n", root, 1)
        Assertion(len(unknown.problems) == 1, f"binding: {unknown.problems}")
        verdict = backend.validate(Path(env["JCCS_GLOBAL_DIR"]) / "config.ini", CONFIG_SCOPE_GLOBAL, "[jccs]\nfail_on = major\n", None, 1)
        Assertion("Project-only key: fail_on" in verdict.problems[0].message, f"{verdict.problems}")
        good = backend.validate(path, SCOPE_PROJECT, "[jccs]\nversion = 3\n", root, 1)
        Assertion.eq(good.problems, (), "valid file refused")
        old = backend.validate(path, SCOPE_PROJECT, "[jccs]\nversion = 2\n", root, 1)
        Assertion(len(old.problems) == 1 and "is from JCCS 2.x" in old.problems[0].message, f"2.x file (E139): {old.problems}")
        bare = backend.validate(path, SCOPE_PROJECT, "[jccs]\nversion = 3\n\n[rules]\ndisable = functions/number_of_lines\n", root, 1)
        Assertion(len(bare.problems) == 1 and "jccs:epitech/functions/number_of_lines" in bare.problems[0].message, f"bare 2.x ID (E139): {bare.problems}")
        Assertion(backend.syntax_error("[jccs\nx") is not None and backend.syntax_error("[jccs]\n") is None, "syntax check")


def JT_project_save_conflict_restore_and_global() -> None:
    """
        Save compares the disk hash first (E107), restores the file on an invalid result (UI-08), creates
        `config.ini` 0600 in a 0700 directory (UIP-11), and creates `.JCCS` like check for an absent file.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {".JCCS/jccs.ini": EDITED_CONFIG})
        backend: ProjectBackend = _backend(env, root)
        path: Path = root / ".JCCS" / "jccs.ini"
        draft: ConfigDraft = backend.open_draft(path, SCOPE_PROJECT)
        draft.set_value("jccs", "max_errors", "3")
        path.write_text(EDITED_CONFIG + "# outside\n", encoding="utf-8")
        result = backend.save_config(path, SCOPE_PROJECT, draft.text, draft.base_hash, root)
        Assertion(result.conflict and path.read_text(encoding="utf-8").endswith("# outside\n"), "conflict not detected")
        draft.restart(path.read_text(encoding="utf-8"))
        try:
            backend.save_config(path, SCOPE_PROJECT, "[jccs]\nversion = 3\nfail_on = bogus\n", draft.base_hash, root)
            Assertion(False, "invalid text saved")
        except JccsError:
            pass
        Assertion(path.read_text(encoding="utf-8").endswith("# outside\n"), "original not restored")
        draft.set_value("jccs", "max_errors", "3")
        saved = backend.save_config(path, SCOPE_PROJECT, draft.text, draft.base_hash, root)
        Assertion(not saved.conflict and "max_errors = 3" in path.read_text(encoding="utf-8") and "# Kept comment." in saved.text, "save")
        global_path: Path = Path(env["JCCS_GLOBAL_DIR"]) / "config.ini"
        global_draft: ConfigDraft = backend.open_draft(global_path, CONFIG_SCOPE_GLOBAL)
        global_draft.set_value("ui", "theme", "jccs-light")
        backend.save_config(global_path, CONFIG_SCOPE_GLOBAL, global_draft.text, global_draft.base_hash, None)
        Assertion.eq((stat.S_IMODE(global_path.stat().st_mode), global_path.read_text(encoding="utf-8")), (0o600, "[ui]\ntheme = jccs-light\n"), "global file")
        bare: Path = make_project(Path(directory) / "bare", jccs=False)
        bare_path: Path = bare / ".JCCS" / "jccs.ini"
        bare_draft: ConfigDraft = backend.open_draft(bare_path, SCOPE_PROJECT)
        Assertion(bare_draft.base_text is None and "[jccs]" in bare_draft.text, "absent file template")
        bare_draft.set_value("jccs", "fail_on", "major")
        backend.save_config(bare_path, SCOPE_PROJECT, bare_draft.text, bare_draft.base_hash, bare)
        Assertion((bare / ".JCCS" / "rules").is_dir() and "fail_on = major" in bare_path.read_text(encoding="utf-8"), ".JCCS not created like check")


def JT_project_maintenance_backend() -> None:
    """
        The listing removes nothing (UIJ-07); clean, back up and remove, backups, restore and delete give the
        messages of the command (ui/08 section 7).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        _run(["check", "-r", str(root), "--no-history"], env, root)
        (root / ".JCCS" / "fix-journal").mkdir(exist_ok=True)
        (root / ".JCCS" / "fix-journal" / "1.json").write_text("{}", encoding="utf-8")
        backend: ProjectBackend = _backend(env, root)
        before: dict[str, str] = tree_snapshot(root)
        listed: list[Path] = generated_entries(root)
        state = backend.maintenance(root)
        Assertion.eq(tree_snapshot(root), before, "listing removed files")
        Assertion(state.journals == 1 and any(entry.shown.startswith(".JCCS/cache") for entry in state.entries), f"{state}")
        Assertion.eq(clean_generated(root), listed, "listing differs from --clean")
        Assertion(backend.clean(root).startswith("nothing to clean"), "second clean")
        message: str = backend.clean_all(root)
        Assertion("saved" in message and "removed" in message and not (root / ".JCCS").exists(), message)
        rows = backend.backups()
        Assertion(len(rows) == 1 and rows[0].latest and "jccs.ini" in rows[0].files, f"{rows}")
        Assertion("restored" in backend.restore(rows[0].key, root) and (root / ".JCCS" / "jccs.ini").is_file(), "restore")
        Assertion("removed 1 backup" in backend.delete_backups(rows[0].key), "delete")
        Assertion.eq(backend.delete_backups("all"), "no backup to remove", "delete all of nothing")


def JT_project_paths_rows() -> None:
    """
        Paths: `project_paths` rows in `--paths` order, then the global rows; an invalid configuration gives the
        loader message and the global rows only (ui/08 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo")
        backend: ProjectBackend = _backend(env, root)
        result = backend.paths(root)
        _, out, _ = _run(["--paths"], env, root)
        Assertion.eq(result.text.strip(), out.strip(), "--paths text")
        Assertion.eq([row.name for row in result.rows if row.group == "project"], [line.split(":")[0] for line in out.strip().splitlines()], "order")
        Assertion("global_directory" in [row.name for row in result.rows], "global rows")
        (root / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = bogus\n", encoding="utf-8")
        broken = backend.paths(root)
        Assertion(broken.error and all(row.group == "global" for row in broken.rows), "invalid configuration")


def JT_project_presets_backend() -> None:
    """
        Presets listing, the editor validation (name rules, built-in name, cycles), save `0600` and delete
        (ui/08 section 6.2, UIP-14).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        backend: ProjectBackend = _backend(env, Path(directory))
        rows = backend.presets()
        names: list[str] = [row.name for row in rows]
        Assertion("epitech" in names and rows[names.index("epitech")].state == "default" and not rows[0].editable, "built-in presets")
        Assertion(backend.validate_preset("epitech", TEAM_PRESET, None, rows)[0], "built-in name accepted")
        Assertion(backend.validate_preset("Bad Name", TEAM_PRESET, None, rows)[0], "invalid name accepted")
        Assertion(backend.validate_preset("team", TEAM_PRESET.replace("epitech", "team"), None, rows)[0], "self extends accepted")
        problems, rendered = backend.validate_preset("team", TEAM_PRESET, None, rows)
        Assertion(not problems and "fail_on = major" in rendered, f"valid preset refused: {problems}")
        broken, _ = backend.validate_preset("team", TEAM_PRESET + "\n[rule:Z-Z9]\nenabled = false\n", None, rows)
        Assertion(broken, "unknown rule accepted")
        path: Path = backend.save_preset("team", TEAM_PRESET, None)
        Assertion.eq(stat.S_IMODE(path.stat().st_mode), 0o600, "preset mode")
        Assertion(any(row.name == "team" and row.editable for row in backend.presets()), "saved preset not listed")
        backend.save_preset("crew", TEAM_PRESET.replace("name = team", "name = crew"), "team")
        Assertion(not path.exists(), "renamed preset kept its old file")
        backend.delete_preset("crew")
        Assertion(not any(row.name == "crew" for row in backend.presets()), "deleted preset listed")


def JT_project_controls_and_keys() -> None:
    """
        Coverage rows of init and every flag, the global maintenance flags and `history --projects` (ui/00 sections
        4.1 and 4.7); no key of the project screens reuses a global key (UIN-02).

        Returns
        ----------
        None
            Nothing.
    """
    covered: set[tuple[str, str | None]] = {(control.command, control.flag) for control in (*PROJECT_CONTROLS, *PROJECTS_CONTROLS)}
    init = next(command for command in ROOT_COMMAND.subcommands if command.name == "init")
    for flag in init.flags:
        if flag.name not in ("help", "usage"):
            Assertion(("init", flag.name) in covered, f"init {flag.name} has no control")
    for name in ("paths", "clean", "clean_all", "restore", "clean_backups"):
        Assertion(("", name) in covered, f"--{name} has no control")
    Assertion(("history", "projects") in covered, "history --projects has no control")
    missing: list[str] = missing_controls(ROOT_COMMAND)
    Assertion(not [item for item in missing if item.startswith("init") or "--paths" in item or "--clean" in item or "--restore" in item], f"{missing}")
    Assertion(not [problem for problem in conflicts(all_keys()) if "project" in problem], "key conflicts")


# ---------------------------------------------------------------------------
# Pilot: Projects tab
# ---------------------------------------------------------------------------


def JT_project_projects_tab_lists_and_opens() -> None:
    """
        Projects lists the recent rows, `Enter` opens the selected project and pushes it on the recent list
        (ui/08 sections 2.2 and 2.5).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, None)
        app.state.data["recent_projects"] = [{"root": str(root), "opened": 1.0}]

        async def scenario(app: Any, pilot: Any) -> tuple[str, Any, str, list[Any]]:
            await wait_idle(app, pilot)
            text: str = "\n".join(screen_text(app))
            app.pane("projects").query_one("#projects-table").focus()
            await pilot.press("enter")
            await wait_for(pilot, lambda: app.session.report is not None)
            await wait_idle(app, pilot)
            return text, app.session.root, app.active_tab, app.state.data["recent_projects"]
        text, opened, tab, recent = run_pilot(app, scenario)
        Assertion("demo" in text and "recent" in text, f"row not shown: {text}")
        Assertion.eq(opened, root, "project not opened")
        Assertion.eq(tab, "overview", "tab after open")
        Assertion.eq(recent[0]["root"], str(root), "recent list")


def JT_project_open_not_set_up_writes_nothing() -> None:
    """
        INVARIANT: opening a directory without `.JCCS` and browsing every Project sub-tab and Init steps 1 to 6
        write nothing in the project (ui/08 section 12, UIP-02); no check runs.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "bare", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        before: dict[str, str] = tree_snapshot(root)
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[bool, list[str], str]:
            await wait_idle(app, pilot)
            open_directory(app, root)
            await wait_idle(app, pilot)
            flag: bool = bool(app.session.extra.get(NOT_SET_UP_KEY))
            for sub_tab in ("configuration", "presets", "maintenance", "paths", "init"):
                await show_tab(app, pilot, "project", sub_tab)
                await wait_idle(app, pilot)
                await pilot.pause(0.4)
                await wait_idle(app, pilot)
            for _ in range(5):
                await pilot.press("alt+n")
                await wait_idle(app, pilot)
            return flag, [job.kind.value for job in app.jobs.jobs], "\n".join(screen_text(app))
        flag, kinds, text = run_pilot(app, scenario)
        Assertion(flag, "not set up flag missing")
        Assertion("check" not in kinds, f"a check ran: {kinds}")
        Assertion("Review" in text and "create" in text, f"review not reached: {text}")
        Assertion.eq(tree_snapshot(root), before, "the project directory was written")


def JT_project_projects_forget_and_recent() -> None:
    """
        `d` on a store row asks a confirmation naming the runs, then runs `history --forget -r <root> -y`; on a
        recent-only row it removes the row from the recent list; `D` needs the typed word `all` (UIN-07).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        checked: Path = make_project(Path(directory) / "checked", {"src/main.c": CLEAN_SOURCE})
        recent: Path = make_project(Path(directory) / "zrecent")
        _run(["check", "-r", str(checked)], env, checked)
        app: Any = make_app(env, None)
        app.state.data["recent_projects"] = [{"root": str(recent), "opened": 1.0}]

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, tuple[str, ...], bool, list[str]]:
            await wait_idle(app, pilot)
            pane: Any = app.pane("projects")
            table: Any = pane.query_one("#projects-table")
            table.focus()
            rows: list[str] = [row.root.name for row in pane._rows]
            table.move_cursor(row=rows.index("checked"))
            await pilot.press("D")
            await pilot.pause()
            typed: str = type(app.screen).__name__
            app.screen.dismiss(None)
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()
            question: str = app.screen._title if isinstance(app.screen, ConfirmModal) else ""
            app.screen.dismiss(True)
            await wait_idle(app, pilot)
            argv: tuple[str, ...] = next((job.argv for job in reversed(app.jobs.jobs) if job.title == "Forget history"), ())
            rows = [row.root.name for row in pane._rows]
            table.move_cursor(row=rows.index("zrecent"))
            await pilot.press("d")
            await wait_idle(app, pilot)
            return typed, question, argv, checked.is_dir(), [entry["root"] for entry in app.state.data.get("recent_projects", [])]
        typed, question, argv, kept, recent_list = run_pilot(app, scenario)
        Assertion.eq(typed, TypedConfirmModal.__name__, "D without a typed confirmation")
        Assertion("Forget 1 run of" in question, f"question: {question}")
        Assertion.eq(argv, ("history", "--forget", "-r", str(checked), "-y"), "argv")
        Assertion(kept, "project directory removed")
        Assertion(str(recent) not in recent_list, "recent row not removed")


def JT_project_missing_row_asks() -> None:
    """
        `Enter` on a missing project offers `Locate...`, `Forget`, `Cancel` (ui/08 section 2.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        app: Any = make_app(env, None)
        app.state.data["recent_projects"] = [{"root": str(Path(directory) / "gone"), "opened": 1.0}]

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await wait_idle(app, pilot)
            app.pane("projects").query_one("#projects-table").focus()
            text: str = "\n".join(screen_text(app))
            await pilot.press("enter")
            await pilot.pause()
            return type(app.screen).__name__, text
        modal, text = run_pilot(app, scenario)
        Assertion.eq(modal, ChoiceModal.__name__, "missing row opened")
        Assertion("missing" in text, "missing word not written")


# ---------------------------------------------------------------------------
# Pilot: Configuration
# ---------------------------------------------------------------------------


async def _configuration(app: Any, pilot: Any) -> Any:
    """
        Show Project > Configuration and wait for its draft.

        Parameters
        ----------
        app : Any
            The app.
        pilot : Any
            The pilot.

        Returns
        ----------
        Any
            The view.
    """
    await wait_idle(app, pilot)
    await show_tab(app, pilot, "project", "configuration")
    view: Any = app.pane("project").configuration
    await wait_for(pilot, lambda: view.draft is not None and view.draft.validated is not None)
    await wait_idle(app, pilot)
    return view


def JT_project_configuration_edit_and_save() -> None:
    """
        Edit `fail_on` with its select, the sub-tab shows `•`, `Ctrl+S` shows the whole-file diff, Save writes
        through a `config-write` job and a check runs (ui/08 sections 4.3 to 4.9).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str, int, int]:
            view: Any = await _configuration(app, pilot)
            view.section = "jccs"
            view.render_all()
            table: Any = view.query_one("#config-fields")
            table.focus()
            table.move_cursor(row=[field.key for field in view._fields].index("fail_on"))
            await pilot.press("enter")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            app.screen.dismiss("major")
            await wait_idle(app, pilot)
            title: str = dict(app.pane("project").SUB_TABS)["configuration"]
            checks: int = sum(1 for job in app.jobs.jobs if job.kind.value == "check")
            await pilot.press("ctrl+s")
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            diff: str = "\n".join(app.screen.hunks[0].lines)
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            await wait_idle(app, pilot)
            return modal, title, diff, checks, sum(1 for job in app.jobs.jobs if job.kind.value == "check")
        modal, title, diff, before, after = run_pilot(app, scenario)
        Assertion.eq(modal, ChoiceModal.__name__, "fail_on editor")
        Assertion(title.endswith(app.symbols["badge"]), f"sub-tab mark: {title}")
        Assertion("+fail_on = major" in diff and "-fail_on = minor" in diff, diff)
        Assertion("fail_on = major" in (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8"), "not saved")
        Assertion(after > before, "no check after the save")


def JT_project_configuration_files_section() -> None:
    """
        `[files]` in the Configuration editor (plan 36, POLISH-13): listed for the project file, `l` asks a glob then
        its value among `none`, the languages and `<language>:<kind>`, the entry becomes a field typed as such a
        choice, and a value the run does not know is invalid.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], str, tuple[str, ...], str, list[tuple[str, str, str]]]:
            view: Any = await _configuration(app, pilot)
            sections: list[str] = [name for name, _ in app.backend.project.sections(view.draft)]
            view.query_one("#config-fields").focus()
            await pilot.press("l")
            await pilot.pause()
            first: str = type(app.screen).__name__
            app.screen.dismiss("*.inc")
            await pilot.pause()
            values: tuple[str, ...] = tuple(value for value, _ in app.screen._choices) if isinstance(app.screen, ChoiceModal) else ()
            app.screen.dismiss("c:header")
            await wait_idle(app, pilot)
            view.draft.set_value("files", "*.tpl", "cobol")
            fields: list[tuple[str, str, str]] = [(field.key, field.spec.type.value, field.origin) for field in app.backend.project.fields(view.draft, "files")]
            return sections, first, values, view.draft.text, fields
        sections, first, values, text, fields = run_pilot(app, scenario)
        Assertion("files" in sections, f"[files] not listed: {sections}")
        Assertion.eq(first, InputModal.__name__, "glob asked first")
        Assertion.eq(values, app.backend.project.files_values(), "value choice")
        Assertion("[files]\n*.inc = c:header\n" in text, f"entry not written: {text!r}")
        Assertion.eq([(key, kind) for key, kind, _ in fields], [("*.inc", "enum"), ("*.tpl", "enum")], "typed fields")
        Assertion(fields[1][2] == "invalid" and fields[0][2] != "invalid", f"origins: {fields}")
        Assertion.eq(app.backend.project.files_values()[:5], ("none", "c", "c:source", "c:header", "make"), "offered values")


def JT_project_configuration_upgrade_hint() -> None:
    """
        The `[jccs]` title of Project > Configuration offers `U upgrade to schema <current>` only when the draft is
        below the current schema: a file at the current schema shows no hint, a draft without `version` shows it (ui/08 section 4.7).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str]:
            view: Any = await _configuration(app, pilot)
            view.section = "jccs"
            view.render_all()
            current: str = str(view.query_one("#config-section-title").render())
            view.draft.unset("jccs", "version")
            view.render_all()
            missing: str = str(view.query_one("#config-section-title").render())
            view.section = "limits"
            view.render_all()
            return current, missing, str(view.query_one("#config-section-title").render())
        current, missing, limits = run_pilot(app, scenario)
        Assertion(f"version = {PROJECT_CONFIG_VERSION}" in (root / ".JCCS" / "jccs.ini").read_text(encoding="utf-8"), "project at the current schema")
        Assertion(current.startswith("[jccs]") and "upgrade" not in current, f"current schema title: {current}")
        Assertion(f"U upgrade to schema {PROJECT_CONFIG_VERSION}" in missing, f"title without version: {missing}")
        Assertion("upgrade" not in limits, f"other section: {limits}")


def JT_project_configuration_external_change() -> None:
    """
        External changes (UIP-09): a clean draft reloads silently; a draft with changes gets the banner and its save
        is refused (E107).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": EDITED_CONFIG})
        path: Path = root / ".JCCS" / "jccs.ini"
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str, str]:
            view: Any = await _configuration(app, pilot)
            path.write_text(EDITED_CONFIG + "max_errors = 1\n", encoding="utf-8")
            view.poll_disk()
            reloaded: str = view.draft.text
            view.draft.set_value("jccs", "max_errors", "2")
            view.changed()
            path.write_text(EDITED_CONFIG + "max_errors = 5\n", encoding="utf-8")
            view.poll_disk()
            banner: str = str(view.query_one("#config-banner").render())
            await wait_idle(app, pilot)
            view.action_save()
            await wait_idle(app, pilot)
            notices: list[str] = [notice.text for notice in app.notifications.notices]
            return reloaded, banner, path.read_text(encoding="utf-8"), type(app.screen).__name__, notices
        reloaded, banner, disk, screen, notices = run_pilot(app, scenario)
        Assertion("max_errors = 1" in reloaded, "clean draft not reloaded")
        Assertion("Changed on disk" in banner, f"banner: {banner}")
        Assertion(disk.endswith("max_errors = 5\n"), "file written")
        Assertion(screen != "DiffPreviewModal", "save not refused: the diff preview opened")
        Assertion(any("The file changed on disk: reload it first" in text for text in notices), f"refusal toast: {notices}")


def JT_project_invalid_configuration_start() -> None:
    """
        UIE-04 (ui/10 E19): an invalid file opens Project > Configuration with the error; a fixed save validates
        the configuration again and runs a check.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": "[jccs]\nversion = 3\nfail_on = bogus\n"})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str | None, bool, str, Any]:
            view: Any = await _configuration(app, pilot)
            start: tuple[str, str | None] = (app.active_tab, app.pane("project").sub_tab)
            raw: bool = view.draft.raw_mode
            banner: str = str(view.query_one("#config-banner").render())
            view.query_one("#config-raw").text = "[jccs]\nversion = 3\nfail_on = major\n"
            await pilot.pause()
            await wait_for(pilot, lambda: view._validated == view.draft.generation)
            view.action_save()
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            await pilot.click("#confirm")
            await wait_for(pilot, lambda: app.session.report is not None, 30)
            return start[0], start[1], raw, banner, app.session.config_error
        tab, sub_tab, raw, banner, error = run_pilot(app, scenario)
        Assertion.eq((tab, sub_tab), ("project", "configuration"), "start tab")
        Assertion(raw, "raw mode not used for the invalid file")
        Assertion("Configuration invalid" in banner, f"banner: {banner}")
        Assertion(error is None, f"still invalid: {error}")


def JT_project_configuration_global_file() -> None:
    """
        `f` switches to the global `config.ini` (UIP-11): only GLOBAL_SECTIONS (with `[addons] disable`, machine-wide),
        saved 0600 on an explicit save.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)
        global_path: Path = Path(env["JCCS_GLOBAL_DIR"]) / "config.ini"

        async def scenario(app: Any, pilot: Any) -> tuple[list[str], bool, list[tuple[str, str]]]:
            view: Any = await _configuration(app, pilot)
            view.query_one("#config-sections").focus()
            await pilot.press("f")
            await wait_for(pilot, lambda: view.draft is not None and view.draft.scope == CONFIG_SCOPE_GLOBAL)
            sections: list[str] = list(view._sections)
            addons: list[tuple[str, str]] = [(field.key, field.note) for field in app.backend.project.fields(view.draft, "addons")]
            existed: bool = global_path.exists()
            view.draft.set_value("ui", "bell", "true")
            view.changed()
            await wait_for(pilot, lambda: view._validated == view.draft.generation)
            view.action_save()
            await wait_for(pilot, lambda: isinstance(app.screen, DiffPreviewModal))
            await pilot.click("#confirm")
            await wait_idle(app, pilot)
            return sections, existed, addons
        sections, existed, addons = run_pilot(app, scenario)
        Assertion.eq(sorted(sections), sorted(["jccs", "history", "watch", "ui", "addons", "update"]), "global sections")
        Assertion.eq(addons, [("disable", "applies to every project on this machine")], "global [addons] fields")
        Assertion(not existed, "config.ini written before the save")
        Assertion.eq(global_path.read_text(encoding="utf-8"), "[ui]\nbell = true\n", "global save")


# ---------------------------------------------------------------------------
# Pilot: Init, Presets, Maintenance, Paths
# ---------------------------------------------------------------------------


def JT_project_init_wizard_applies() -> None:
    """
        The wizard on a new directory: steps with `Alt+N`, the review lists the actions, `Ctrl+S` asks then runs a
        `config-write` job whose argv is the shown command line with `-y` (UIJ-06); Result lists the next steps.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "fresh", {"src/main.c": CLEAN_SOURCE}, jccs=False)
        app: Any = make_app(env, None)

        async def scenario(app: Any, pilot: Any) -> tuple[str, tuple[str, ...], int, str]:
            await wait_idle(app, pilot)
            pane: Any = app.pane("project")
            app.when_pane_ready("project", lambda: pane.start_init(root))
            await show_tab(app, pilot, "project", "init")
            view: Any = pane.init_view
            await wait_for(pilot, lambda: view.state.inspection is not None and bool(view.presets))
            for _ in range(5):
                await pilot.press("alt+n")
                await wait_idle(app, pilot)
            await wait_for(pilot, lambda: view.state.plan is not None)
            command: str = view.command_line()
            await pilot.press("ctrl+s")
            await pilot.pause()
            app.screen.dismiss(True)
            await wait_idle(app, pilot)
            job: Any = [job for job in app.jobs.jobs if job.title == "Init"][-1]
            return command, job.argv, view.state.step, "\n".join(screen_text(app))
        command, argv, step, text = run_pilot(app, scenario)
        Assertion.eq(command, "jccs init -r " + str(root) + " --preset epitech --hooks none --gitignore -y", "command line")
        Assertion.eq(argv, tuple(command.split()[1:]), "job argv")
        Assertion.eq(step, 7, "result step")
        Assertion((root / ".JCCS" / "jccs.ini").is_file(), "nothing written")
        Assertion("Next steps" in text, f"result: {text}")


def JT_project_init_wizard_force_gate() -> None:
    """
        An edited configuration keeps `Keep the current configuration` by default; choosing a preset blocks Next
        until `Replace it (--force)` is checked (I1 as a form state, ui/08 section 5.4).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE, ".JCCS/jccs.ini": EDITED_CONFIG})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str | None, str | None, str]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "init")
            view: Any = app.pane("project").init_view
            await wait_for(pilot, lambda: view.state.inspection is not None)
            default: str = view.state.preset
            view.state.preset = "epitech"
            blocked: str | None = view.blocked(2)
            view.state.force_config = True
            free: str | None = view.blocked(2)
            return default, blocked, free, view.command_line()
        default, blocked, free, command = run_pilot(app, scenario)
        Assertion.eq(default, "__keep__", "default choice of an edited file")
        Assertion(blocked is not None and "--force" in blocked, f"not blocked: {blocked}")
        Assertion(free is None and "--force" in command, f"force: {free} {command}")


def JT_project_presets_apply_opens_review() -> None:
    """
        `A` on a preset opens the Init Review with `--preset <name> --force --no-gitignore --hooks none` (UIP-15).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, int, str | None]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "presets")
            view: Any = app.pane("project").presets_view
            await wait_for(pilot, lambda: bool(view.rows))
            view.query_one("#presets-table").focus()
            view.query_one("#presets-table").move_cursor(row=[row.name for row in view.rows].index("gnu"))
            await pilot.press("A")
            await wait_idle(app, pilot)
            init: Any = app.pane("project").init_view
            return init.command_line(), init.state.step, app.pane("project").sub_tab
        command, step, sub_tab = run_pilot(app, scenario)
        Assertion(" --preset gnu --hooks none --no-gitignore --force -y" in command, command)
        Assertion.eq((step, sub_tab), (6, "init"), "review step")


def JT_project_maintenance_clean_all_and_restore() -> None:
    """
        `C` needs the project name typed (UIN-07), runs `--clean-all` and leaves the project `not set up`; `b`
        restores the latest backup with `--restore <key>`; `d` deletes with `--clean-backups <key>`.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, list[tuple[str, ...]], bool, bool, bool]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "maintenance")
            view: Any = app.pane("project").maintenance_view
            await wait_for(pilot, lambda: view.state is not None)
            view.query_one("#maintenance-backups").focus()
            await pilot.press("C")
            await pilot.pause()
            modal: str = type(app.screen).__name__
            expected: str = app.screen._expected
            app.screen.dismiss(True)
            await wait_idle(app, pilot)
            await wait_for(pilot, lambda: bool(view.backups))
            removed: bool = not (root / ".JCCS").exists()
            not_set_up: bool = bool(app.session.extra.get(NOT_SET_UP_KEY))
            await pilot.press("b")
            await pilot.pause()
            app.screen.dismiss(True)
            await wait_idle(app, pilot)
            restored: bool = (root / ".JCCS" / "jccs.ini").is_file()
            await wait_for(pilot, lambda: bool(view._shown))
            await pilot.press("d")
            await pilot.pause()
            app.screen.dismiss(True)
            await wait_idle(app, pilot)
            argvs: list[tuple[str, ...]] = [job.argv for job in app.jobs.jobs if job.kind.value == "maintenance"]
            return f"{modal}:{expected}", argvs, removed, not_set_up, restored
        modal, argvs, removed, not_set_up, restored = run_pilot(app, scenario)
        Assertion.eq(modal, f"{TypedConfirmModal.__name__}:demo", "typed confirmation")
        Assertion(removed and not_set_up and restored, f"{removed} {not_set_up} {restored}")
        Assertion.eq(argvs[0], ("--clean-all",), "clean-all argv")
        Assertion(argvs[1][0] == "--restore" and argvs[2][0] == "--clean-backups" and argvs[2][1].startswith("demo-"), f"{argvs}")


def JT_project_paths_tab() -> None:
    """
        Paths shows the `--paths` rows then `-- global`; `P` copies the `--paths` text (ui/08 section 8).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        app: Any = make_app(env, root)
        copied: list[str] = []
        app.copy_to_clipboard = lambda text: copied.append(text)  # type: ignore[method-assign]

        async def scenario(app: Any, pilot: Any) -> str:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "project", "paths")
            view: Any = app.pane("project").paths_view
            await wait_for(pilot, lambda: view.result is not None)
            view.query_one("#paths-table").focus()
            await pilot.press("P")
            await pilot.pause()
            return "\n".join(screen_text(app))
        text: str = run_pilot(app, scenario)
        Assertion("-- global" in text and "jccs_directory" in text, text)
        Assertion(copied and copied[0].startswith("root: "), f"copied: {copied}")


def JT_project_degraded_no_global_directory() -> None:
    """
        Without HOME and JCCS_GLOBAL_DIR, Projects shows the degraded banner and the Global file is disabled
        (ui/08 sections 2.7 and 4.12).

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": CLEAN_SOURCE})
        bare: dict[str, str] = {key: value for key, value in env.items() if key not in ("HOME", "JCCS_GLOBAL_DIR")}
        app: Any = make_app(bare, root, cwd=root)

        async def scenario(app: Any, pilot: Any) -> tuple[str, str]:
            await wait_idle(app, pilot)
            await show_tab(app, pilot, "projects")
            await wait_idle(app, pilot)
            banner: str = str(app.pane("projects").query_one("#projects-banner").render())
            view: Any = await _configuration(app, pilot)
            view.action_switch_file()
            return banner, view.file_kind
        banner, kind = run_pilot(app, scenario)
        Assertion("No global directory" in banner, f"banner: {banner}")
        Assertion.eq(kind, "project", "global file chosen without a global directory")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the Projects and Project tabs of jccs ui (ui/08, ui/11 Project).
JTT_JCCS_UI_Project: JarTest = JarTest()
JTT_JCCS_UI_Project.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Project.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Project))
