import os
import subprocess
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, Checkbox, DataTable, Input, Static

from sources.configs.legacy import current_config_path
from sources.constants import CONFIG_FILE_NAME, EVENT_HISTORY, EVENT_PROJECT, PROJECT_DIRECTORY_NAME, RELOAD_HISTORY
from sources.errors.base import JccsError
from sources.ui.backend.project import ProjectListing, ProjectRow
from sources.ui.jobs import Job, JobKind, JobSpec, JobState
from sources.ui.modals.dialogs import ChoiceModal, TypedConfirmModal
from sources.ui.modals.tools import FilePickerModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.projects.keys import KEYS
from sources.ui.tabs.projects.opening import open_directory, open_init, push_recent, recent_entries, remove_recent
from sources.ui.text import date_time, home_relative, plural


# Columns of the table, in order, with the width below which each is dropped (ui/08 section 2.2: Source, Trend, Runs,
# Name, Counted go first).
COLUMNS: tuple[tuple[str, str, int], ...] = (
    ("path", "Path", 0), ("name", "Name", 92), ("last_run", "Last run", 0), ("result", "Result", 0),
    ("counted", "Counted", 86), ("score", "Score", 0), ("runs", "Runs", 100), ("trend", "Trend", 108),
    ("source", "Source", 118),
)

# Sort keys of `s` (ui/08 section 2.2), the first one is the default.
SORT_KEYS: tuple[str, ...] = ("last_run", "path", "name", "runs", "score")

# Seconds between two checks that the open project still exists (ui/08 section 2.4).
ROOT_POLL_SECONDS: float = 2.0


class Pane(TabPane):
    """
        Tab 0, Projects (ui/08 section 2): the registry of the history store merged with the recent list of the UI,
        opening a directory, creating and setting up a project, forgetting histories.
        (TabPane -> Pane)

        Attributes
        ----------
        listing : ProjectListing | None
            Last listing read.
        loading : bool
            Whether the read job runs.
        sort_key : str
            Column of the sort.
        reverse : bool
            Whether the sort is reversed.
    """

    BINDINGS = textual_bindings(KEYS)

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the pane.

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
        self.listing: ProjectListing | None = None
        self.loading: bool = False
        self.sort_key: str = SORT_KEYS[0]
        self.reverse: bool = False
        self._rows: list[ProjectRow] = []
        self._columns: tuple[str, ...] = ()

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="projects-banner-bar"):
            yield Banner("", id="projects-banner")
            yield Button("Retry", id="projects-retry", compact=True)
            yield Button("Run doctor", id="projects-doctor", compact=True)
        with Horizontal(id="projects-bar"):
            yield Static("Projects", markup=False, id="projects-count")
            yield Input(placeholder="filter: path or name", id="projects-filter")
            yield Checkbox("missing only", id="projects-missing", compact=True)
            yield Checkbox("recent", True, id="projects-recent", compact=True)
        table: DataTable[Any] = DataTable(id="projects-table", cursor_type="row", zebra_stripes=True)
        yield table
        with Vertical(id="projects-empty"):
            yield Static("No project yet. a opens a directory, n creates a project.", markup=False, id="projects-empty-text")
            with Horizontal(id="projects-empty-buttons"):
                yield Button("Open a directory (a)", id="projects-empty-open")
                yield Button("New project (n)", id="projects-empty-new")
        yield Static("", markup=False, id="projects-detail")

    def on_mount(self) -> None:
        """
            Watch the open root; read the list when the tab is the first one shown.

            Returns
            ----------
            None
                Nothing.

        """
        self.query_one("#projects-retry", Button).display = False
        self.query_one("#projects-doctor", Button).display = False
        self.query_one("#projects-empty", Vertical).display = False
        self.set_interval(ROOT_POLL_SECONDS, self.check_open_root)
        if self.jccs.active_tab == "projects":
            self.reload()

    def default_focus(self) -> Widget | None:
        """
            The table (ui/08 section 2.2).

            Returns
            ----------
            Widget | None
                The table.
        """
        return self.query_one("#projects-table", DataTable)

    # ------------------------------------------------------------------ data

    def on_session_event(self, event: str) -> None:
        """
            Push an opened project to the recent list; read the list again after history changes while the tab is
            shown (it is read each time the tab is shown otherwise).

            Parameters
            ----------
            event : str
                What changed.

            Returns
            ----------
            None
                Nothing.
        """
        if event == EVENT_PROJECT and self.jccs.session.root is not None:
            push_recent(self.jccs, self.jccs.session.root)
        if event in (EVENT_HISTORY, EVENT_PROJECT) and self.jccs.active_tab == "projects":
            self.reload()

    def on_tab_shown(self) -> None:
        """
            Read the list again each time the tab is shown.

            Returns
            ----------
            None
                Nothing.
        """
        self.reload()

    def reload(self) -> None:
        """
            Read the registry in a `read` job (ui/08 section 10): the recent rows are shown first.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted or self.loading:
            return
        app: Any = self.jccs
        info: Any = app.global_info
        directory: Path | None = info.directory if info.problem is None or info.directory is not None else None
        recent: list[tuple[str, float]] = recent_entries(app)
        backend: Any = app.backend.project
        if self.listing is None:
            self.listing = backend.list_projects(None, recent)
            self.refresh_table()
        self.loading = True
        self.refresh_count()
        spec: JobSpec = JobSpec(JobKind.READ, "Projects", ("history", "--projects", "--json"),
                                backend.body(lambda context: backend.list_projects(directory, recent, context)),
                                on_done=self._listed)
        if app.submit(spec) is None:
            self.loading = False

    def _listed(self, job: Job) -> None:
        """
            End of the read job.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        self.loading = False
        if isinstance(job.result, ProjectListing):
            self.listing = job.result
        self.refresh_table()

    # ------------------------------------------------------------------ display

    def visible_rows(self) -> list[ProjectRow]:
        """
            Rows after the filter, the check boxes and the sort.

            Returns
            ----------
            list[ProjectRow]
                The rows.
        """
        if self.listing is None:
            return []
        text: str = self.query_one("#projects-filter", Input).value.strip().lower()
        missing_only: bool = self.query_one("#projects-missing", Checkbox).value
        recent: bool = self.query_one("#projects-recent", Checkbox).value
        rows: list[ProjectRow] = []
        for row in self.listing.rows:
            if text and text not in str(row.root).lower() and text not in row.name.lower():
                continue
            if missing_only and not row.missing:
                continue
            if not recent and not row.in_store:
                continue
            rows.append(row)
        if self.sort_key == "last_run":
            rows.sort(key=lambda row: row.last_run if row.last_run is not None else (row.opened or 0.0), reverse=not self.reverse)
        elif self.sort_key in ("runs", "score"):
            rows.sort(key=lambda row: getattr(row, self.sort_key) or 0, reverse=not self.reverse)
        else:
            rows.sort(key=lambda row: str(getattr(row, "root" if self.sort_key == "path" else self.sort_key)).lower(), reverse=self.reverse)
        return rows

    def _cells(self, row: ProjectRow) -> dict[str, str]:
        """
            Text of each column of a row.

            Parameters
            ----------
            row : ProjectRow
                The row.

            Returns
            ----------
            dict[str, str]
                Text by column id.
        """
        sparkline: str = self.jccs.symbols["sparkline"]
        trend: str = "-"
        if row.trend:
            high: int = max(row.trend) or 1
            trend = "".join(sparkline[min(len(sparkline) - 1, round(value / high * (len(sparkline) - 1)))] for value in row.trend)
        path: str = home_relative(row.root, self.jccs.services.env) + ("  missing" if row.missing else "")
        return {
            "path": path, "name": row.name,
            "last_run": date_time(row.last_run) if row.last_run is not None else "-",
            "result": row.result or "-", "counted": str(row.counted) if row.counted is not None else "-",
            "score": f"{row.score} {row.grade}" if row.score is not None else "-", "runs": str(row.runs),
            "trend": trend, "source": row.source,
        }

    def refresh_count(self) -> None:
        """
            Title line: count, missing and never checked projects.

            Returns
            ----------
            None
                Nothing.
        """
        rows: tuple[ProjectRow, ...] = self.listing.rows if self.listing is not None else ()
        missing: int = sum(1 for row in rows if row.missing)
        never: int = sum(1 for row in rows if not row.runs)
        extra: list[str] = []
        if missing:
            extra.append(f"{missing} missing")
        if never:
            extra.append(f"{never} never checked")
        text: str = f"Projects  {len(rows)}" + (f" ({', '.join(extra)})" if extra else "")
        if self.loading:
            text += f"  {self.jccs.symbols['spinner'][0]} reading"
        self.query_one("#projects-count", Static).update(text)

    def refresh_banner(self) -> None:
        """
            Banner of the states of ui/08 section 2.7.

            Returns
            ----------
            None
                Nothing.
        """
        info: Any = self.jccs.global_info
        banner: Banner = self.query_one("#projects-banner", Banner)
        retry: Button = self.query_one("#projects-retry", Button)
        doctor: Button = self.query_one("#projects-doctor", Button)
        retry.display = doctor.display = False
        if info.problem is not None:
            banner.show_text(info.problem if info.directory is not None else "No global directory: history and the recent list are not saved. " + info.problem, "warning")
        elif self.listing is not None and self.listing.busy:
            banner.show_text("History store busy: a check is writing it.", "warning")
            retry.display = True
        elif self.listing is not None and self.listing.problem:
            banner.show_text(f"{self.listing.problem} Recent projects only.", "error")
            doctor.display = True
        else:
            banner.show_text(None)

    def refresh_table(self) -> None:
        """
            Fill the table, keeping the cursor on the same root.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        table: DataTable[Any] = self.query_one("#projects-table", DataTable)
        selected: ProjectRow | None = self.selected_row()
        width: int = self.size.width or self.jccs.size.width
        columns: tuple[str, ...] = tuple(column for column, _, minimum in COLUMNS if width >= minimum or minimum == 0)
        if columns != self._columns:
            table.clear(columns=True)
            for column, title, _ in COLUMNS:
                if column in columns:
                    table.add_column(title, key=column)
            self._columns = columns
        else:
            table.clear()
        self._rows = self.visible_rows()
        for row in self._rows:
            cells: dict[str, str] = self._cells(row)
            table.add_row(*plain(*(cells[column] for column in columns)), key=str(row.root))
        target: Path | None = selected.root if selected is not None else self.jccs.session.root
        if target is not None:
            index: int = next((position for position, row in enumerate(self._rows) if row.root == target), 0)
            if self._rows:
                table.move_cursor(row=index)
        empty: bool = self.listing is not None and not self.listing.rows and not self.loading
        self.query_one("#projects-empty", Vertical).display = empty
        table.display = not empty
        self.refresh_count()
        self.refresh_banner()
        self.show_detail()

    def selected_row(self) -> ProjectRow | None:
        """
            Row under the cursor.

            Returns
            ----------
            ProjectRow | None
                The row, None when the table is empty.
        """
        if not self._rows:
            return None
        table: DataTable[Any] = self.query_one("#projects-table", DataTable)
        index: int = table.cursor_row
        return self._rows[index] if 0 <= index < len(self._rows) else None

    def show_detail(self) -> None:
        """
            Detail line of the selected root, read from the disk when the row is selected, never for the whole list
            (a few small reads: `.JCCS/`, the `# Preset:` header, the hook file).

            Returns
            ----------
            None
                Nothing.
        """
        row: ProjectRow | None = self.selected_row()
        detail: Static = self.query_one("#projects-detail", Static)
        if row is None:
            detail.update("")
            return
        detail.update(self.jccs.backend.project.project_detail(row))

    @on(DataTable.RowHighlighted, "#projects-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Cursor moved: describe the row.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.show_detail()

    @on(DataTable.RowSelected, "#projects-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` or double-click: open the project.

            Parameters
            ----------
            event : DataTable.RowSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_open_selected()

    @on(DataTable.HeaderSelected, "#projects-table")
    def _header(self, event: DataTable.HeaderSelected) -> None:
        """
            Click on a header: sort by it (a second click reverses).

            Parameters
            ----------
            event : DataTable.HeaderSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        column: str = str(event.column_key.value)
        if column in SORT_KEYS:
            self.reverse = not self.reverse if self.sort_key == column else False
            self.sort_key = column
            self.refresh_table()

    @on(Input.Changed, "#projects-filter")
    @on(Checkbox.Changed)
    def _filters(self, event: Any) -> None:
        """
            Filter or check box changed.

            Parameters
            ----------
            event : Any
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_table()

    @on(Input.Submitted, "#projects-filter")
    def _filter_done(self, event: Input.Submitted) -> None:
        """
            `Enter` in the filter: back to the table.

            Parameters
            ----------
            event : Input.Submitted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#projects-table", DataTable).focus()

    @on(Button.Pressed)
    def _button(self, event: Button.Pressed) -> None:
        """
            Buttons of the empty state and of the banner.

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
        if event.button.id == "projects-empty-open":
            self.action_open_directory()
        elif event.button.id == "projects-empty-new":
            self.action_new_project()
        elif event.button.id == "projects-retry":
            self.reload()
        elif event.button.id == "projects-doctor":
            self.jccs.show_tab("system", "doctor")

    def on_resize(self) -> None:
        """
            Drop or restore columns with the width (ui/08 section 2.8).

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_table()

    def go_back(self) -> bool:
        """
            `Escape` in the filter: clear it and go back to the table.

            Returns
            ----------
            bool
                True when the filter was cleared.
        """
        field: Input = self.query_one("#projects-filter", Input)
        if self.jccs.focused is field:
            field.value = ""
            self.query_one("#projects-table", DataTable).focus()
            return True
        return False

    # ------------------------------------------------------------------ missing root

    def check_open_root(self) -> None:
        """
            A root removed while open (ui/08 section 2.4, ui/10 E41): `ErrorModal` and back to Projects.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None or root.is_dir():
            return
        self.jccs.close_project()
        self.jccs.show_error("The project directory was removed", f"{root} no longer exists.", "Open another project with 0.")
        self.reload()

    # ------------------------------------------------------------------ actions

    def action_open_selected(self) -> None:
        """
            `Enter`: open the project; a missing row asks what to do (ui/08 section 2.4).

            Returns
            ----------
            None
                Nothing.
        """
        row: ProjectRow | None = self.selected_row()
        if row is None:
            return
        if not row.missing:
            open_directory(self.jccs, row.root)
            return
        choices: list[tuple[str, str]] = [("locate", "Locate...")]
        if row.in_store:
            choices.append(("forget", "Forget its history"))
        else:
            choices.append(("remove", "Remove from the recent list"))
        choices.append(("cancel", "Cancel"))

        def answer(choice: str | None) -> None:
            if choice == "locate":
                self.action_open_directory()
            elif choice in ("forget", "remove"):
                self.action_forget()
        self.jccs.push_screen(ChoiceModal(f"{home_relative(row.root, self.jccs.services.env)} no longer exists", choices, "locate"), answer)

    def _pick_directory(self, title: str, then: Any) -> None:
        """
            Ask for a directory with `FilePickerModal`.

            Parameters
            ----------
            title : str
                Title.
            then : Any
                Called with the path.

            Returns
            ----------
            None
                Nothing.
        """
        start: Path = self.jccs.session.root.parent if self.jccs.session.root is not None else Path(self.jccs.services.env.get("HOME") or self.jccs.services.cwd)

        def answer(path: Path | None) -> None:
            if path is not None:
                then(path)
        self.jccs.push_screen(FilePickerModal(title, start, directory=True, must_exist=True, confirm="Open"), answer)

    def action_open_directory(self) -> None:
        """
            `a`: open a directory (ui/08 section 2.5).

            Returns
            ----------
            None
                Nothing.
        """
        self._pick_directory("Open a directory", lambda path: open_directory(self.jccs, path))

    def action_new_project(self) -> None:
        """
            `n`: a directory, then the Init wizard on it (ui/08 section 2.6). The directory must exist (UIP-03).

            Returns
            ----------
            None
                Nothing.
        """
        self._pick_directory("New project: choose an existing directory", lambda path: open_init(self.jccs, path))

    def action_set_up(self) -> None:
        """
            `i`: the Init wizard on the selected root.

            Returns
            ----------
            None
                Nothing.
        """
        row: ProjectRow | None = self.selected_row()
        if row is None:
            open_init(self.jccs, None)
            return
        if row.missing:
            self.jccs.toast(f"{row.root} no longer exists.", "warning")
            return
        open_init(self.jccs, row.root)

    def action_forget(self) -> None:
        """
            `d`: forget the history of a store row after a confirmation naming the runs; remove a recent-only row
            from the recent list with Undo (ui/08 section 2.3).

            Returns
            ----------
            None
                Nothing.
        """
        row: ProjectRow | None = self.selected_row()
        if row is None:
            return
        shown: str = home_relative(row.root, self.jccs.services.env)
        if not row.in_store:
            removed: dict[str, Any] | None = remove_recent(self.jccs, row.root)

            def undo() -> None:
                if removed is not None:
                    current: Any = self.jccs.state.data.get("recent_projects")
                    entries: list[Any] = current if isinstance(current, list) else []
                    entries.insert(0, removed)
                    self.jccs.state.data["recent_projects"] = entries
                    self.jccs.state.save()
                    self.reload()
            self.listing = ProjectListing(tuple(item for item in (self.listing.rows if self.listing else ()) if item.root != row.root),
                                          self.listing.problem if self.listing else None)
            self.refresh_table()
            self.jccs.toast(f"Removed {shown} from the recent list (press N, then the toast, to undo).", action=undo)
            return
        root: Path = row.root
        self.jccs.confirm(f"Forget {plural(row.runs, 'run')} of {shown}?", "The project files are not touched: only the history store and the snapshot.",
                          "Forget history", lambda: self._forget(root), destructive=True)

    def _forget(self, root: Path | None) -> None:
        """
            Run the forget job (`maintenance`, write group).

            Parameters
            ----------
            root : Path | None
                Project root, None for every project.

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project
        argv: tuple[str, ...] = ("history", "--forget", "-r", str(root), "-y") if root is not None else ("history", "--forget", "--all", "-y")

        def done(job: Job) -> None:
            if job.state is JobState.DONE and isinstance(job.result, str):
                self.jccs.toast(job.result)
            elif job.state is JobState.FAILED:
                self.jccs.show_error("Cannot forget the history", job.output.text("stderr").strip() or str(job.error), log=True)
        self.jccs.submit(JobSpec(JobKind.MAINTENANCE, "Forget history", argv, backend.body(lambda context: backend.forget(root)),
                                 on_done=done, reloads=frozenset({RELOAD_HISTORY})))

    def action_forget_all(self) -> None:
        """
            `D`: forget every project after a typed confirmation with the totals (UIN-07).

            Returns
            ----------
            None
                Nothing.
        """
        rows: list[ProjectRow] = [row for row in (self.listing.rows if self.listing else ()) if row.in_store]
        if not rows:
            self.jccs.toast("Nothing to forget: the history store has no project.")
            return
        runs: int = sum(row.runs for row in rows)

        def answer(confirmed: bool | None) -> None:
            if confirmed:
                self._forget(None)
        self.jccs.push_screen(TypedConfirmModal(f"Forget {plural(len(rows), 'project')} ({plural(runs, 'run')})?",
                                                "Every recorded run and snapshot is removed. The project files are not touched.",
                                                "Forget everything", "all"), answer)

    def action_filter(self) -> None:
        """
            `/`: focus the filter.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#projects-filter", Input).focus()

    def action_missing_only(self) -> None:
        """
            `M`: toggle `missing only`.

            Returns
            ----------
            None
                Nothing.
        """
        box: Checkbox = self.query_one("#projects-missing", Checkbox)
        box.value = not box.value

    def action_sort(self) -> None:
        """
            `s`: sort by the next column.

            Returns
            ----------
            None
                Nothing.
        """
        self.sort_key = SORT_KEYS[(SORT_KEYS.index(self.sort_key) + 1) % len(SORT_KEYS)]
        self.reverse = False
        self.jccs.toast(f"Sorted by {self.sort_key.replace('_', ' ')}")
        self.refresh_table()

    def action_reverse_sort(self) -> None:
        """
            `S`: reverse the sort.

            Returns
            ----------
            None
                Nothing.
        """
        self.reverse = not self.reverse
        self.refresh_table()

    def action_menu(self) -> None:
        """
            `.`: context menu of the row (ui/08 section 2.3).

            Returns
            ----------
            None
                Nothing.
        """
        row: ProjectRow | None = self.selected_row()
        if row is None:
            return
        config: Path = row.root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        try:
            config = current_config_path(config)
        except JccsError:
            pass  # Both names exist: opening the project reports it.
        entries: list[MenuEntry] = [
            MenuEntry("Open", self.action_open_selected, key="Enter"),
            MenuEntry("Set up", self.action_set_up if not row.missing else None, "missing" if row.missing else "", "i"),
            MenuEntry("Copy path", lambda: self.jccs.copy(str(row.root), "the path")),
            MenuEntry("Open in $EDITOR", (lambda: self.edit_file(config)) if config.is_file() else None, "" if config.is_file() else "no .JCCS/jccs.ini"),
            MenuEntry("Forget history", self.action_forget if row.in_store else None, "" if row.in_store else "never checked", "d"),
            MenuEntry("Remove from recent", (lambda: self._remove_recent(row)) if row.source != "store" else None, "" if row.source != "store" else "not in the recent list"),
        ]
        self.jccs.open_menu(home_relative(row.root, self.jccs.services.env), entries)

    def _remove_recent(self, row: ProjectRow) -> None:
        """
            Remove a row from the recent list only.

            Parameters
            ----------
            row : ProjectRow
                The row.

            Returns
            ----------
            None
                Nothing.
        """
        remove_recent(self.jccs, row.root)
        self.reload()

    def edit_file(self, path: Path) -> None:
        """
            Open a file in `$VISUAL` or `$EDITOR` with the terminal handed over (UI-16).

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        env: Any = self.jccs.services.env
        editor: str = env.get("VISUAL") or env.get("EDITOR") or ""
        if not editor:
            self.jccs.toast("Set $VISUAL or $EDITOR to open files in your editor.", "warning")
            return
        with self.jccs.suspend():
            subprocess.run([*editor.split(), str(path)], check=False, env=dict(env) | {"PATH": env.get("PATH", os.environ.get("PATH", ""))})
        self.jccs.reload_project()

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette: open a directory, new project, and each project.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        entries: list[PaletteEntry] = [
            PaletteEntry("Projects: open a directory", lambda: self.jccs.show_tab("projects") and self.action_open_directory(), "key a"),
            PaletteEntry("Projects: new project", lambda: self.jccs.show_tab("projects") and self.action_new_project(), "key n"),
        ]
        for row in (self.listing.rows if self.listing else ())[:50]:
            if not row.missing:
                entries.append(PaletteEntry(f"Open project: {home_relative(row.root, self.jccs.services.env)}", lambda root=row.root: open_directory(self.jccs, root)))
        return entries
