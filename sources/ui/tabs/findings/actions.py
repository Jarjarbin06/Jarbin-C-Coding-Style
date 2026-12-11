import shutil
from importlib import import_module
from pathlib import Path
from typing import Any

from sources.constants import EXTRA_GIT
from sources.ui.backend.check import FindingRow
from sources.ui.run_settings import RunSettings, current, restore
from sources.ui.tabs.findings.model import ViewFilters, save_settings, set_view_filters


# Module of the Fixes tab actions (owned by the Fixes area, ui/04 section 7).
FIXES_ACTIONS: str = "sources.ui.tabs.fixes.actions"

# Toast when the Fixes tab does not provide its actions yet.
FIXES_MISSING: str = "Fixes are not available."


def _fixes() -> Any:
    """
        The Fixes actions module, None while it does not exist.

        Returns
        ----------
        Any
            The module, or None.
    """
    try:
        return import_module(FIXES_ACTIONS)
    except ModuleNotFoundError as error:
        if error.name not in (FIXES_ACTIONS, "sources.ui.tabs.fixes"):
            raise
        return None


def fix_all(app: Any) -> None:
    """
        Overview `f`: fix every safe fix, through the Fixes tab (plan 17 confirmation, ui/04 UIK-18).

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        None
            Nothing.
    """
    module: Any = _fixes()
    if module is None or not hasattr(module, "fix_all"):
        app.toast(FIXES_MISSING, "warning")
        return
    module.fix_all(app)


def preview_file(app: Any, path: str) -> None:
    """
        File screen `f`: fix preview of one file, through the Fixes tab (ui/04 section 6.3).

        Parameters
        ----------
        app : Any
            The JccsApp.
        path : str
            File, relative to the project root.

        Returns
        ----------
        None
            Nothing.
    """
    module: Any = _fixes()
    if module is None or not hasattr(module, "preview_file"):
        app.toast(FIXES_MISSING, "warning")
        return
    module.preview_file(app, path)


def fix_rows(app: Any, rows: list[FindingRow]) -> None:
    """
        Findings `f`: fix preview of the safe fixes of some rows (ui/04 section 5.8). Uses `preview_rows(app,
        indexes)` of the Fixes tab when it exists, else the file preview when every row is in one file.

        Parameters
        ----------
        app : Any
            The JccsApp.
        rows : list[FindingRow]
            Rows with a safe fix.

        Returns
        ----------
        None
            Nothing.
    """
    module: Any = _fixes()
    if module is not None and hasattr(module, "preview_rows"):
        module.preview_rows(app, [row.index for row in rows])
        return
    if module is None:
        app.toast(FIXES_MISSING, "warning")
        return
    if len(rows) == 1 and hasattr(module, "preview_fix"):
        module.preview_fix(app, rows[0].path, rows[0].line, rows[0].rule_code)
        return
    paths: set[str] = {row.path for row in rows}
    if len(paths) == 1:
        preview_file(app, next(iter(paths)))
        return
    app.show_tab("fixes", "session")
    app.toast(f"The rows are in {len(paths)} files: accept their fixes in the fix session.", "information")


def show_filtered(app: Any, filters: ViewFilters, *, since_last: bool | None = None) -> None:
    """
        Show the Findings tab with some view filters (Overview tiles, top rules, summary rows).

        Parameters
        ----------
        app : Any
            The JccsApp.
        filters : ViewFilters
            The filters.
        since_last : bool | None
            New value of the since-last toggle, None to keep it.

        Returns
        ----------
        None
            Nothing.
    """
    set_view_filters(app, filters)
    if since_last is not None and current(app.session).since_last != since_last:
        save_settings(app, current(app.session).changed(since_last=since_last), keep_preset=False)
    pane: Any = app.pane("findings")

    def show() -> None:
        if hasattr(pane, "show_table"):
            pane.show_table()
        if hasattr(pane, "reload_view"):
            pane.reload_view()
        app.show_tab("findings")
    app.when_pane_ready("findings", show)


def open_file(app: Any, path: str, line: int | None = None) -> None:
    """
        Open the File screen of a file (Findings tab).

        Parameters
        ----------
        app : Any
            The JccsApp.
        path : str
            File, relative to the root.
        line : int | None
            Line to show.

        Returns
        ----------
        None
            Nothing.
    """
    pane: Any = app.pane("findings")
    app.show_tab("findings", then=lambda: pane.open_file(path, line) if hasattr(pane, "open_file") else None)


def open_export(app: Any, *, rows: str = "report") -> None:
    """
        Open the export dialog (`X` on Overview and Findings, palette `Export report`).

        Parameters
        ----------
        app : Any
            The JccsApp.
        rows : str
            Rows selected first: `report`, `shown` or `marked`.

        Returns
        ----------
        None
            Nothing.
    """
    if app.session.analysed is None:
        app.toast("No report to export yet: press r to run the check.", "warning")
        return
    pane: Any = app.pane("findings")
    shown: list[int] = pane.shown_indexes() if hasattr(pane, "shown_indexes") else []
    marked: list[int] = pane.marked_indexes() if hasattr(pane, "marked_indexes") else []
    from sources.ui.tabs.findings.export import ExportModal

    app.push_screen(ExportModal(shown, marked, rows))


def git_state(root: Path) -> str | None:
    """
        Why git scopes are disabled (ui/10 E11, E12): None inside a git work tree with git installed.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        str | None
            `git is not installed.` or `Not a git work tree: <root>.`, None when git works.
    """
    if shutil.which("git") is None:
        return "git is not installed."
    for directory in (root, *root.parents):
        if (directory / ".git").exists():
            return None
    return f"Not a git work tree: {root}."


def restore_settings(app: Any) -> list[str]:
    """
        On project open: run settings of the project from `state.json`, without the values that no longer apply
        (ui/04 section 2.4); `record_history` is never restored.

        Parameters
        ----------
        app : Any
            The JccsApp.

        Returns
        ----------
        list[str]
            One line per dropped value.
    """
    root: Path | None = app.session.root
    if root is None:
        return []
    git: str | None = git_state(root)
    app.session.extra[EXTRA_GIT] = git
    entry: dict[str, Any] = app.state.project(root)
    stored: Any = entry.get("run_settings")
    settings, dropped = restore(stored if isinstance(stored, dict) else None, root, git=git is None)
    preset: Any = entry.get("run_preset")
    app.session.run_settings = settings.to_dict()
    if isinstance(preset, dict):
        app.session.run_settings["_preset"] = preset
    entry["run_settings"] = {key: value for key, value in settings.to_dict().items() if key != "record_history"}
    return dropped


def restore_banner(app: Any, settings: RunSettings, dropped: list[str]) -> str | None:
    """
        Banner of restored run settings (ui/04 section 2.4).

        Parameters
        ----------
        app : Any
            The JccsApp.
        settings : RunSettings
            Restored settings.
        dropped : list[str]
            Dropped values.

        Returns
        ----------
        str | None
            The banner text, None when nothing differs nor was dropped.
    """
    differing: int = len(settings.differing())
    lines: list[str] = []
    if differing:
        lines.append(f"Run settings restored from the last session: {differing} differ from the configuration. R shows them, F9 resets them.")
    for item in dropped:
        lines.append(f"Dropped: {item}.")
    return "\n".join(lines) or None


def disable_rules_for_files(app: Any, rows: list[FindingRow]) -> None:
    """
        `Disable these rules for these files` (ui/04 section 5.8, UIK-26): `[override:<path>] disable = <rules>` per
        file, previewed with DiffPreviewModal, then written by a `config-write` job; a check follows.

        Parameters
        ----------
        app : Any
            The JccsApp.
        rows : list[FindingRow]
            Rows whose rules are disabled for their files.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.constants import RELOAD_PROJECT, RELOAD_REPORT
    from sources.ui.jobs import Job, JobKind, JobSpec
    from sources.ui.modals.tools import DiffPreviewModal, Hunk

    session: Any = app.session
    report: Any = session.analysed
    if session.root is None or report is None:
        app.toast("Run the check first.", "warning")
        return
    edits: list[tuple[str, ...]] = []
    for row in rows:
        if row.internal:
            continue
        edit: tuple[str, ...] = ("disable", row.path, row.rule_id)
        if edit not in edits:
            edits.append(edit)
    if not edits:
        app.toast("Internal codes cannot be disabled.", "warning")
        return
    backend: Any = app.backend.check
    path: Path = backend.config_file(session.root, session.config_file, report)
    lines, problem = backend.config_preview(path, report, edits)
    if problem:
        app.show_error(f"Cannot write {path.name}", problem)
        return

    def written(job: Job) -> None:
        if job.result is not None:
            app.show_error(f"Cannot write {path.name}", str(job.result), "The file was left unchanged.")
            return
        files: int = len({edit[1] for edit in edits})
        app.toast(f"{len(edits)} rule{'s' if len(edits) > 1 else ''} disabled for {files} file{'s' if files > 1 else ''} in {path.name}")

    def apply(accepted: list[int] | None) -> None:
        if accepted is None:
            return
        app.submit(JobSpec(JobKind.CONFIG_WRITE, f"Disable rules for files in {path.name}", (), backend.config_write_body(path, report, edits),
                           cwd=session.root, on_done=written, reloads=frozenset({RELOAD_PROJECT, RELOAD_REPORT})))
    app.push_screen(DiffPreviewModal(f"Preview of {path}", [Hunk(str(path), tuple(lines))], confirm="Apply", per_hunk=False), apply)
