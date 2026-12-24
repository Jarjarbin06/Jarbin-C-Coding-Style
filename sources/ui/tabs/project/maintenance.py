from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, Checkbox, DataTable, Static

from sources.constants import EVENT_CONFIG, NOT_SET_UP_KEY, RELOAD_PROJECT, RELOAD_REPORT
from sources.fixers.diff import unified_diff
from sources.ui.backend.project import BackupRow, MaintenanceState
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import InputModal, TypedConfirmModal
from sources.ui.modals.tools import DiffPreviewModal, Hunk
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.findings.model import current_model
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.project.keys import MAINTENANCE_KEYS
from sources.ui.text import home_relative, plural, size

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Reload tag of the fix journals and logs after a clean (ui/08 section 7.2): the project tabs reload their data, no
# check runs.
CLEAN_RELOADS: frozenset[str] = frozenset({RELOAD_PROJECT})

# Reload tags of a baseline write: the next check reads the new file (plan 36, POLISH-03).
BASELINE_RELOADS: frozenset[str] = frozenset({RELOAD_PROJECT})

# Reload tags of a format: the files changed, so the report is checked again (plan 34, EDIT-05).
FORMAT_RELOADS: frozenset[str] = frozenset({RELOAD_REPORT})


class MaintenanceView(Vertical):
    """
        Project > Maintenance (ui/08 section 7): `--clean`, `--clean-all`, the backups, `--restore` and
        `--clean-backups`, each after a confirmation that names what it removes (UIN-07).
        (Vertical -> MaintenanceView)

        Attributes
        ----------
        state : MaintenanceState | None
            Generated state of the project.
        backups : list[BackupRow]
            Backups of the global directory.
    """

    BINDINGS = textual_bindings(MAINTENANCE_KEYS)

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
        super().__init__(id="project-maintenance", **kwargs)
        self.state: MaintenanceState | None = None
        self.backups: list[BackupRow] = []
        self._shown: list[BackupRow] = []
        self.loading: bool = False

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
            Build the view (ui/08 section 7.1).

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(classes="maintenance-bar"):
            yield Static("", markup=False, id="maintenance-title")
            yield Button("Clean (c)", id="maintenance-clean", compact=True)
            yield Button("Baseline (B)", id="maintenance-baseline", compact=True)
            yield Button("Back up and remove (C)", id="maintenance-clean-all", compact=True, variant="error")
        yield Static("", markup=False, id="maintenance-entries")
        with Horizontal(classes="maintenance-bar"):
            yield Static("Layout: the safe layout fixes until none applies", markup=False, id="maintenance-format-title")
            yield Button("Format (f)", id="maintenance-format", compact=True)
        with Horizontal(classes="maintenance-bar"):
            yield Static("", markup=False, id="maintenance-backups-title")
            yield Checkbox("this project only", True, id="maintenance-only", compact=True)
            yield Button("Restore (b)", id="maintenance-restore", compact=True)
            yield Button("Delete these (d)", id="maintenance-delete", compact=True, variant="error")
            yield Button("Delete all (D)", id="maintenance-delete-all", compact=True, variant="error")
        yield DataTable(id="maintenance-backups", cursor_type="row", zebra_stripes=True)
        yield Static("", markup=False, id="maintenance-files")

    def on_mount(self) -> None:
        """
            Prepare the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#maintenance-backups", DataTable)
        for title in ("Key", "Backup", "Origin", "Files", "Size", ""):
            table.add_column(title)

    def default_focus(self) -> Widget:
        """
            The backup table.

            Returns
            ----------
            Widget
                The table.
        """
        return self.query_one("#maintenance-backups", DataTable)

    def load(self) -> None:
        """
            Read the generated state and the backups in a `read` job (nothing is removed, UIJ-07).

            Returns
            ----------
            None
                Nothing.
        """
        if self.loading:
            return
        self.loading = True
        backend: Any = self.jccs.backend.project
        root: Path | None = self.jccs.session.root

        def work(context: Any) -> tuple[MaintenanceState, list[BackupRow]]:
            return backend.maintenance(root), backend.backups()

        def done(job: Job) -> None:
            self.loading = False
            if isinstance(job.result, tuple):
                self.state, self.backups = job.result
            self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Maintenance state", (), backend.body(work), cwd=root, on_done=done))

    def render_all(self) -> None:
        """
            Draw both parts.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        env: Any = self.jccs.services.env
        state: MaintenanceState | None = self.state
        title: Static = self.query_one("#maintenance-title", Static)
        entries: Static = self.query_one("#maintenance-entries", Static)
        clean: Button = self.query_one("#maintenance-clean", Button)
        clean_all: Button = self.query_one("#maintenance-clean-all", Button)
        if state is None or state.root is None:
            title.update("No project: clean and restore need an open project. Backups of every project are listed below.")
            entries.update("")
            clean.disabled = clean_all.disabled = True
        elif not state.has_directory:
            title.update(f"{home_relative(state.root, env)} has no .JCCS directory (not set up).")
            entries.update("")
            clean.disabled = clean_all.disabled = True
        else:
            title.update(f"Generated state of {home_relative(state.root / '.JCCS', env)}")
            lines: list[str] = [f"  {entry.shown:<18} {entry.amount:<12} {entry.description}" for entry in state.entries]
            if not state.entries:
                lines.append("  nothing to clean")
            lines.append(f"  kept: {', '.join(state.kept) or 'nothing'}")
            entries.update("\n".join(lines))
            clean.disabled = not state.entries
            clean.tooltip = "nothing to clean" if not state.entries else None
            clean_all.disabled = self.jccs.global_info.directory is None
            clean_all.tooltip = "No global directory: the backup cannot be written" if clean_all.disabled else None
        directory: Path | None = self.jccs.backend.project.global_directory()
        where: str = home_relative(directory / "backups", env) if directory is not None else "no global directory"
        self.query_one("#maintenance-backups-title", Static).update(f"Backups  {where}")
        only: bool = self.query_one("#maintenance-only", Checkbox).value and state is not None and state.root is not None
        rows: list[BackupRow] = self.backups
        if only and state is not None and state.root is not None:
            name: str = state.root.name
            rows = [row for row in rows if row.origin == str(state.root) or row.key == state.key or row.key.rsplit("-", 1)[0] == name]
        self._shown = rows
        table: DataTable[Any] = self.query_one("#maintenance-backups", DataTable)
        cursor: int = table.cursor_row
        table.clear()
        for row in rows:
            table.add_row(*plain(row.key, row.stamp, home_relative(Path(row.origin), env) if row.origin else "-", str(len(row.files)), size(row.size),
                          "latest  [Restore (b)]" if row.latest else "older: open the folder"))
        if rows:
            table.move_cursor(row=min(max(cursor, 0), len(rows) - 1))
        self.render_files()

    def selected(self) -> BackupRow | None:
        """
            Backup under the cursor.

            Returns
            ----------
            BackupRow | None
                The backup.
        """
        index: int = self.query_one("#maintenance-backups", DataTable).cursor_row
        return self._shown[index] if 0 <= index < len(self._shown) else None

    def render_files(self) -> None:
        """
            Files of the selected backup.

            Returns
            ----------
            None
                Nothing.
        """
        row: BackupRow | None = self.selected()
        files: Static = self.query_one("#maintenance-files", Static)
        if row is None:
            files.update("No backup yet: Back up and remove (C) makes one." if not self._shown else "")
            return
        text: str = f"Selected backup: {', '.join(row.files) or 'empty'}"
        if not row.latest:
            text += f"\nOlder backups cannot be restored by jccs; open the folder: {row.path}"
        files.update(text)
        self.query_one("#maintenance-restore", Button).disabled = not row.latest or self.jccs.session.root is None

    @on(DataTable.RowHighlighted, "#maintenance-backups")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Show the files of the highlighted backup.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.render_files()

    @on(Checkbox.Changed, "#maintenance-only")
    def _only(self, event: Checkbox.Changed) -> None:
        """
            `this project only` toggled.

            Parameters
            ----------
            event : Checkbox.Changed
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.render_all()

    @on(Button.Pressed)
    def _button(self, event: Button.Pressed) -> None:
        """
            Buttons of the view.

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
        actions: dict[str, Any] = {
            "maintenance-clean": self.action_clean, "maintenance-clean-all": self.action_clean_all, "maintenance-baseline": self.action_write_baseline,
            "maintenance-format": self.action_format,
            "maintenance-restore": self.action_restore, "maintenance-delete": self.action_delete_backups,
            "maintenance-delete-all": self.action_delete_all_backups,
        }
        action: Any = actions.get(event.button.id or "")
        if action is not None:
            action()

    # ------------------------------------------------------------------ actions

    def _job(self, title: str, argv: tuple[str, ...], work: Any, reloads: frozenset[str], after: Any = None) -> None:
        """
            Submit a `maintenance` job (write group), toast its message, reload the view.

            Parameters
            ----------
            title : str
                Title.
            argv : tuple[str, ...]
                Equivalent command line.
            work : Any
                Backend call.
            reloads : frozenset[str]
                Reload tags.
            after : Any
                Called after a success.

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project
        root: Path | None = self.jccs.session.root

        def done(job: Job) -> None:
            if job.state is JobState.DONE and isinstance(job.result, str):
                self.jccs.toast(job.result)
                if after is not None:
                    after()
            else:
                message: str = job.output.text("stderr").strip() or str(job.error or "failed")
                self.jccs.show_error(f"{title} failed", message.replace("jccs: error: ", ""), log=True)
            self.load()
        self.jccs.submit(JobSpec(JobKind.MAINTENANCE, title, argv, backend.body(lambda context: work()), cwd=root, on_done=done, reloads=reloads))

    def action_write_baseline(self) -> None:
        """
            `B`: `check --baseline-write` to `[jccs] baseline` (or a path asked), after a confirmation that says what
            the file will hold (plan 36, POLISH-03).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            self.jccs.toast("Open a project first.", "warning")
            return
        report: Any = self.jccs.session.analysed
        configured: str = str(report.config.baseline or "") if report is not None else ""
        backend: Any = self.jccs.backend.project
        model: Any = current_model(self.jccs)
        shown: str = f"the current report shows {len(model.rows) + len(model.known)} finding(s)" if model is not None else "no report yet"

        def write(target: str | None) -> None:
            if not target:
                return
            body: str = (f"A full check of the project, without baseline, then every finding it gives (except the internal ones) written to "
                         f"{target} ({shown}). An existing file is replaced.")
            self.jccs.confirm(f"Write the baseline {target}?", body, "Write",
                              lambda: self._job("Write baseline", ("check", "--baseline-write", target), lambda: backend.write_baseline(root, target), BASELINE_RELOADS))
        if configured:
            write(configured)
            return
        self.jccs.push_screen(InputModal("Write baseline", "Baseline file, relative to the project root", ".JCCS/baseline.json",
                                         validate=lambda text: None if text.strip() else "Enter a path."), lambda value: write(value.strip() if value else None))

    def action_format(self) -> None:
        """
            `f`: `format` of the project (plan 34, EDIT-05): the layout fixes are computed first (`format --diff`), then
            their diff is shown; `Format` writes the files with a fix journal, and the report is checked again.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            self.jccs.toast("Open a project first.", "warning")
            return
        backend: Any = self.jccs.backend.project

        def preview(job: Job) -> None:
            if job.state is not JobState.DONE or job.result is None or isinstance(job.result, Exception):
                message: str = job.output.text("stderr").strip() or str(job.error or "failed")
                self.jccs.show_error("Format failed", message.replace("jccs: error: ", ""), log=True)
                return
            run: Any = job.result
            left: str = f"; {plural(run.left, 'layout finding')} left (no safe fix)" if run.left else ""
            if not run.changed:
                self.jccs.toast(f"nothing to format{left}")
                return
            hunks: list[Hunk] = [Hunk(file.path, tuple(line for line in unified_diff(file.path, file.original, file.fixed).splitlines() if not line.startswith(("--- a/", "+++ b/"))))
                                 for file in run.changed]

            def answer(accepted: Any) -> None:
                if accepted is not None:
                    self._job("Format", ("format",), lambda: backend.format_write(run), FORMAT_RELOADS)
            self.jccs.push_screen(DiffPreviewModal(f"Format {plural(len(run.changed), 'file')}?{left}", hunks, confirm="Format", per_hunk=False), answer)
        self.jccs.submit(JobSpec(JobKind.FIX, "Format (preview)", ("format", "--diff"), backend.body(lambda context: backend.format_preview(root)),
                                 group=LockGroup.ANALYSIS, cwd=root, key=f"format-preview:{root}", on_done=preview))

    def action_clean(self) -> None:
        """
            `c`: `--clean` after a confirmation naming every entry and the fix journal warning (ui/08 section 7.2).

            Returns
            ----------
            None
                Nothing.
        """
        state: MaintenanceState | None = self.state
        if state is None or state.root is None or not state.has_directory:
            self.jccs.toast("Open a project with a .JCCS directory first.", "warning")
            return
        if not state.entries:
            self.jccs.toast(f"nothing to clean in {state.root}")
            return
        root: Path = state.root
        body: list[str] = [f"Removed: {', '.join(entry.shown for entry in state.entries)}."]
        if state.journals:
            body.append(f"{plural(state.journals, 'fix journal')}: check --rollback cannot undo those fixes once removed.")
        body.append(f"Kept: {', '.join(state.kept)}.")
        backend: Any = self.jccs.backend.project
        self.jccs.confirm(f"Clean {home_relative(root, self.jccs.services.env)}?", "\n".join(body), "Clean",
                          lambda: self._job("Clean", ("--clean",), lambda: backend.clean(root), CLEAN_RELOADS), destructive=True)

    def action_clean_all(self) -> None:
        """
            `C`: `--clean-all` after a typed confirmation (UIN-07): back up, then remove `.JCCS`; the project is then
            `not set up` and no check runs (ui/08 section 7.3).

            Returns
            ----------
            None
                Nothing.
        """
        state: MaintenanceState | None = self.state
        if state is None or state.root is None or not state.has_directory:
            self.jccs.toast("Open a project with a .JCCS directory first.", "warning")
            return
        directory: Path | None = self.jccs.backend.project.global_directory()
        if directory is None or self.jccs.global_info.directory is None:
            self.jccs.toast("No global directory: the backup cannot be written.", "warning")
            return
        root: Path = state.root
        note: str = self.jccs.backend.project.retention_note(state.key, self.backups)
        body: list[str] = [f"Saved first: {', '.join(state.kept) or 'nothing to save'}.",
                           f"Backup folder: {home_relative(directory / 'backups' / state.key, self.jccs.services.env)}/<UTC time>/",
                           f"Then {home_relative(root / '.JCCS', self.jccs.services.env)} is removed, generated files included."]
        if note:
            body.append(note)
        backend: Any = self.jccs.backend.project

        def after() -> None:
            self.jccs.session.extra[NOT_SET_UP_KEY] = True
            self.jccs.session.report = None
            self.jccs.session.analysed = None
            self.jccs.broadcast(EVENT_CONFIG)

        def answer(confirmed: bool | None) -> None:
            if confirmed:
                self._job("Back up and remove", ("--clean-all",), lambda: backend.clean_all(root), frozenset(), after)
        self.jccs.push_screen(TypedConfirmModal(f"Back up and remove {home_relative(root / '.JCCS', self.jccs.services.env)}?", "\n".join(body),
                                                "Back up and remove", root.name), answer)

    def action_restore(self) -> None:
        """
            `b`: restore the latest backup of the key (UIP-16), after a confirmation that lists the replaced files.

            Returns
            ----------
            None
                Nothing.
        """
        row: BackupRow | None = self.selected()
        root: Path | None = self.jccs.session.root
        if row is None:
            return
        if root is None:
            self.jccs.toast("Open the project to restore into first.", "warning")
            return
        if not row.latest:
            self.jccs.toast("Older backups cannot be restored by jccs; open the folder.", "warning")
            return
        replaced: list[str] = [name for name in row.files if (root / ".JCCS" / name).exists()]
        body: list[str] = [f"Restored into {home_relative(root / '.JCCS', self.jccs.services.env)}: {', '.join(row.files) or 'nothing'}."]
        if replaced:
            body.append(f"Replaced: {', '.join(replaced)}.")
        if row.origin and Path(row.origin) != root:
            body.append(f"note: the backup was made from {row.origin}.")
        backend: Any = self.jccs.backend.project
        key: str = row.key

        def after() -> None:
            self.jccs.session.extra.pop(NOT_SET_UP_KEY, None)
        self.jccs.confirm(f"Restore {key} ({row.stamp})?", "\n".join(body), "Restore",
                          lambda: self._job("Restore", ("--restore", key), lambda: backend.restore(key, root), frozenset({RELOAD_PROJECT, RELOAD_REPORT}), after),
                          destructive=bool(replaced))

    def action_delete_backups(self) -> None:
        """
            `d`: delete every backup of the selected key (`--clean-backups <key>`), `Enter` cancels.

            Returns
            ----------
            None
                Nothing.
        """
        row: BackupRow | None = self.selected()
        if row is None:
            return
        count: int = sum(1 for other in self.backups if other.key == row.key)
        backend: Any = self.jccs.backend.project
        key: str = row.key
        self.jccs.confirm(f"Delete {plural(count, 'backup')} of {key}?", "This cannot be undone.", f"Delete {plural(count, 'backup')}",
                          lambda: self._job("Delete backups", ("--clean-backups", key), lambda: backend.delete_backups(key), frozenset()), destructive=True)

    def action_delete_all_backups(self) -> None:
        """
            `D`: delete every backup (`--clean-backups all`) after a typed confirmation with the totals.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.backups:
            self.jccs.toast("no backup to remove")
            return
        keys: int = len({row.key for row in self.backups})
        backend: Any = self.jccs.backend.project

        def answer(confirmed: bool | None) -> None:
            if confirmed:
                self._job("Delete backups", ("--clean-backups", "all"), lambda: backend.delete_backups("all"), frozenset())
        self.jccs.push_screen(TypedConfirmModal(f"Delete {plural(len(self.backups), 'backup')} of {plural(keys, 'project')}?",
                                                "Every --clean-all backup of the global directory is removed. This cannot be undone.",
                                                "Delete all backups", "all"), answer)

    def action_toggle_scope(self) -> None:
        """
            `p`: this project only, or every backup.

            Returns
            ----------
            None
                Nothing.
        """
        box: Checkbox = self.query_one("#maintenance-only", Checkbox)
        box.value = not box.value
