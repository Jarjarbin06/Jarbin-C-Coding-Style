import time
from calendar import timegm
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, OptionList, Static
from textual.widgets.option_list import Option

from sources.ui.jobs import Job, JobKind, JobSpec, JobState
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.fixes import actions
from sources.ui.tabs.fixes.diff_view import DiffScreen
from sources.ui.tabs.fixes.keys import KEYS, SCOPE_JOURNALS
from sources.ui.text import list_names, plural

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Line above the journals (ui/04 section 7.7).
RETENTION_TEXT: str = "The 5 newest journals are kept (jccs check --fix, UI applies)"

# Empty state of the sub-tab (ui/04 section 7.7).
EMPTY_TEXT: str = "No fix journal. A journal is written each time fixes are applied with Keep a journal on; the 5 newest are kept."

# State of a journal file that a rollback restores.
RESTORABLE: str = "restorable"

# States of a journal file that a rollback keeps (reported).
KEPT_STATES: frozenset[str] = frozenset({"edited since", "missing"})

# Format of the creation time in a manifest.
CREATED_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"


def created_text(created: str | None, now: float) -> str:
    """
        Creation time of a journal for display: `today 10:12:04`, `yesterday 18:02`, `2026-12-05 09:00` (local time).

        Parameters
        ----------
        created : str | None
            ISO time of the manifest (UTC, `Z`).
        now : float
            Current wall-clock time.

        Returns
        ----------
        str
            The text, `-` when unknown.
    """
    if not created:
        return "-"
    try:
        moment: float = float(timegm(time.strptime(created.split(".")[0].rstrip("Z") + "Z", CREATED_FORMAT)))
    except ValueError:
        return created
    day: str = time.strftime("%Y-%m-%d", time.localtime(moment))
    if day == time.strftime("%Y-%m-%d", time.localtime(now)):
        return "today " + time.strftime("%H:%M:%S", time.localtime(moment))
    if day == time.strftime("%Y-%m-%d", time.localtime(now - 86400)):
        return "yesterday " + time.strftime("%H:%M", time.localtime(moment))
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))


class JournalsView(Vertical):
    """
        Fixes > Journals (ui/04 section 7.7, UIK-25): the journals of `.JCCS/fix-journal/`, the files of the selected
        one with what a rollback does to each, `u` roll back, `Enter` diff of a file, `c` copy the command, `y` copy
        the id.
        (Vertical -> JournalsView)

        Attributes
        ----------
        journals : list[Any]
            JournalInfo rows, newest first.
        detail : Any
            JournalDetail of the selected journal, None while it loads.
        loading : bool
            Whether the list is being read.
        dirty : bool
            Whether the list must be read again when the sub-tab is shown.
        last_result : str
            Result of the last rollback.
    """

    BINDINGS = textual_bindings(tuple(binding for binding in KEYS if binding.scope == SCOPE_JOURNALS and binding.action != "fixes.file_diff"))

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
        self.journals: list[Any] = []
        self.detail: Any = None
        self.loading: bool = False
        self.dirty: bool = True
        self.last_result: str = ""
        self._wanted: str | None = None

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
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static(RETENTION_TEXT, id="journals-retention", markup=False)
        yield Static(EMPTY_TEXT, id="journals-empty", classes="empty-state", markup=False)
        with Horizontal(id="journals-body"):
            table: DataTable[str] = DataTable(id="journals-table", cursor_type="row", zebra_stripes=False)
            table.add_columns("ID", "Created", "Files", "")
            yield table
            with Vertical(id="journal-side"):
                yield Static("", id="journal-title", markup=False)
                yield OptionList(id="journal-files")
                yield Static("", id="journal-summary", markup=False)
                with Horizontal(id="journal-actions"):
                    yield Button("Roll back  u", id="journal-rollback", variant="error", disabled=True)
                    yield Static("Enter diff   c copy command   y copy id", id="journal-hint", markup=False)
        yield Static("", id="journal-result", markup=False)

    def on_mount(self) -> None:
        """
            Draw the empty view.

            Returns
            ----------
            None
                Nothing.
        """
        self._draw()

    # ------------------------------------------------------------------ loading

    def load(self, select: str | None = None) -> None:
        """
            Read the journals in a `read` job (ui/04 section 9).

            Parameters
            ----------
            select : str | None
                Journal to select once read.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        root: Path | None = app.session.root
        if root is None:
            self.journals = []
            self._draw()
            return
        self._wanted = select or self._wanted
        self.loading = True
        self.dirty = False

        def done(job: Job) -> None:
            self.loading = False
            if job.state is JobState.DONE and isinstance(job.result, list):
                self.journals = job.result
            self._draw()
        app.submit(JobSpec(JobKind.READ, "Fix journals", (), app.backend.fixes.journals_body(root), cwd=root,
                           key=f"fixes-journals:{root}", on_done=actions.in_app(app, done)))

    def reset(self) -> None:
        """
            Forget the journals (another project).

            Returns
            ----------
            None
                Nothing.
        """
        self.journals = []
        self.detail = None
        self.dirty = True
        self.last_result = ""
        self._wanted = None
        self._draw()

    def select_journal(self, journal_id: str) -> None:
        """
            Select a journal (after a write: `Show journal`); the list is read again first.

            Parameters
            ----------
            journal_id : str
                The journal.

            Returns
            ----------
            None
                Nothing.
        """
        self.load(journal_id)

    def _draw(self) -> None:
        """
            Fill the table and keep the selection.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        table: DataTable[str] = self.query_one("#journals-table", DataTable)
        previous: str | None = self.selected_id()
        table.clear()
        now: float = self.jccs.wall_clock()
        for index, journal in enumerate(self.journals):
            tag: str = "damaged" if journal.damaged else ("latest" if index == 0 else "")
            table.add_row(journal.journal_id, created_text(journal.created, now), str(journal.files) if not journal.damaged else "-", tag, key=journal.journal_id)
        empty: bool = not self.journals
        self.query_one("#journals-empty").display = empty and not self.loading
        self.query_one("#journals-body").display = not empty
        self.query_one("#journal-result", Static).update(self.last_result)
        if empty:
            self.detail = None
            return
        wanted: str | None = self._wanted or previous
        self._wanted = None
        ids: list[str] = [journal.journal_id for journal in self.journals]
        row: int = ids.index(wanted) if wanted in ids else 0
        table.move_cursor(row=row)
        self._load_detail(ids[row])

    def selected_id(self) -> str | None:
        """
            Id of the selected journal.

            Returns
            ----------
            str | None
                The id.
        """
        table: DataTable[str] = self.query_one("#journals-table", DataTable)
        if not self.journals or table.row_count == 0:
            return None
        row: int = table.cursor_row
        return self.journals[row].journal_id if 0 <= row < len(self.journals) else None

    def selected_journal(self) -> Any:
        """
            The selected journal.

            Returns
            ----------
            Any
                The JournalInfo, None without journal.
        """
        journal_id: str | None = self.selected_id()
        return next((journal for journal in self.journals if journal.journal_id == journal_id), None)

    @on(DataTable.RowHighlighted, "#journals-table")
    def _row(self, event: DataTable.RowHighlighted) -> None:
        """
            Load the files of the highlighted journal.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        journal_id: str | None = self.selected_id()
        if journal_id is not None and (self.detail is None or self.detail.journal_id != journal_id):
            self._load_detail(journal_id)

    def _load_detail(self, journal_id: str) -> None:
        """
            Compute the state of the files of a journal in a `read` job (ui/04 section 7.7).

            Parameters
            ----------
            journal_id : str
                The journal.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        root: Path | None = app.session.root
        if root is None:
            return
        self.detail = None
        self._draw_detail()

        def done(job: Job) -> None:
            if job.state is JobState.DONE and self.selected_id() == journal_id:
                self.detail = job.result
                self._draw_detail()
        app.submit(JobSpec(JobKind.READ, "Fix journal files", (), app.backend.fixes.journal_body(root, journal_id, app.backend.fixes.rule_codes(app.session.analysed)), cwd=root,
                           key=f"fixes-journal:{root}", on_done=actions.in_app(app, done)))

    def counts(self) -> tuple[list[str], list[tuple[str, str]]]:
        """
            Files a rollback restores and files it keeps, from the detail.

            Returns
            ----------
            tuple[list[str], list[tuple[str, str]]]
                Restorable paths; kept (path, state).
        """
        if self.detail is None or self.detail.error is not None:
            return [], []
        restorable: list[str] = [file.path for file in self.detail.files if file.state == RESTORABLE]
        kept: list[tuple[str, str]] = [(file.path, file.state) for file in self.detail.files if file.state in KEPT_STATES]
        return restorable, kept

    def _draw_detail(self) -> None:
        """
            Right pane: files, rules and states; the summary; the rollback button.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        journal: Any = self.selected_journal()
        title: Static = self.query_one("#journal-title", Static)
        files: OptionList = self.query_one("#journal-files", OptionList)
        summary: Static = self.query_one("#journal-summary", Static)
        button: Button = self.query_one("#journal-rollback", Button)
        files.clear_options()
        button.disabled = True
        if journal is None:
            title.update("")
            summary.update("")
            return
        title.update(f"Files of {journal.journal_id}")
        if journal.damaged or (self.detail is not None and self.detail.error is not None):
            summary.update(f"Cannot roll back {journal.journal_id}: {journal.damaged or self.detail.error}.")
            button.label = "Roll back  u"
            return
        if self.detail is None:
            summary.update("Reading the files...")
            return
        width: int = max((len(file.path) for file in self.detail.files), default=0) + 2
        files.add_options([Option(f"{file.path.ljust(width)}{', '.join(file.rules).ljust(18)} {file.state}") for file in self.detail.files])
        restorable, kept = self.counts()
        unchanged: int = len(self.detail.files) - len(restorable) - len(kept)
        parts: list[str] = [f"{len(restorable)} restorable"]
        if kept:
            parts.append(f"{len(kept)} edited since the fix or missing (kept)")
        if unchanged:
            parts.append(f"{unchanged} already original")
        summary.update(", ".join(parts))
        button.label = f"Roll back {plural(len(restorable), 'file')}  u" if restorable else "Nothing to restore"
        button.disabled = not restorable

    # ------------------------------------------------------------------ actions

    @on(Button.Pressed, "#journal-rollback")
    def _rollback_pressed(self, event: Button.Pressed) -> None:
        """
            `Roll back N files`.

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
        self.action_rollback()

    def action_rollback(self) -> None:
        """
            `u`: confirm, then roll back the selected journal in a `rollback` job (ui/04 section 7.7, ui/10 E65, E66).

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        journal: Any = self.selected_journal()
        root: Path | None = app.session.root
        if journal is None or root is None:
            app.toast("No fix journal to roll back.", "information")
            return
        if journal.damaged or (self.detail is not None and self.detail.error is not None):
            app.show_error(f"Cannot roll back {journal.journal_id}", f"Cannot roll back {journal.journal_id}: {journal.damaged or self.detail.error}. No file was changed.")
            return
        if self.detail is None:
            app.toast("Reading the files of the journal...", "information")
            return
        restorable, kept = self.counts()
        if not restorable:
            app.toast("Nothing to restore: every file of the journal is original, edited since the fix or missing.", "information")
            return
        question: str = f"Roll back {plural(len(restorable), 'file')} from {journal.journal_id}?"
        if kept:
            verb: str = "is" if len(kept) == 1 else "are"
            question += f" {plural(len(kept), 'file')} edited since the fix {verb} kept: {', '.join(path for path, _ in kept)}."
        body: str = "Restore:\n" + list_names(restorable)
        if kept:
            body += "\nSkip (changed since the fix):\n" + list_names([f"{path} ({state})" for path, state in kept])
        app.confirm(question, body, "Roll back", lambda: self._rollback(root, journal.journal_id), destructive=True)

    def _rollback(self, root: Path, journal_id: str) -> None:
        """
            Submit the rollback job (`jccs check --rollback <id>`, write group); a check follows (UIJ-05).

            Parameters
            ----------
            root : Path
                Project root.
            journal_id : str
                The journal.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs

        def done(job: Job) -> None:
            outcome: Any = job.result
            if outcome is None or getattr(outcome, "error", None) is not None:
                message: str = getattr(outcome, "error", None) or job.output.text("stderr").strip() or str(job.error)
                app.show_error(f"Cannot roll back {journal_id}", f"Cannot roll back {journal_id}: {message} No file was changed.", log=True)
                self.load(journal_id)
                return
            restored: int = len(outcome.restored)
            if outcome.kept:
                self.last_result = f"Rolled back {plural(restored, 'file')}; {len(outcome.kept)} kept (edited since the fix)"
                app.toast(self.last_result, "warning")
            else:
                self.last_result = f"Rolled back {plural(restored, 'file')}"
                app.toast(self.last_result, "information")
            self.load(journal_id)
        app.submit(JobSpec(JobKind.ROLLBACK, "Roll back fixes", ("check", "--rollback", journal_id, "-r", str(root)),
                           app.backend.fixes.rollback_body(root, journal_id), cwd=root, on_done=actions.in_app(app, done), reloads=actions.WRITE_RELOADS))

    def action_copy_command(self) -> None:
        """
            `c`: copy `jccs check --rollback <id>`.

            Returns
            ----------
            None
                Nothing.
        """
        journal_id: str | None = self.selected_id()
        if journal_id is not None:
            self.jccs.copy(f"jccs check --rollback {journal_id}", "the rollback command")

    def action_copy_id(self) -> None:
        """
            `y`: copy the journal id.

            Returns
            ----------
            None
                Nothing.
        """
        journal_id: str | None = self.selected_id()
        if journal_id is not None:
            self.jccs.copy(journal_id, "the journal id")

    @on(OptionList.OptionSelected, "#journal-files")
    def _file_selected(self, event: OptionList.OptionSelected) -> None:
        """
            `Enter` on a file: diff of its original against its current content.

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
        if self.detail is None or not 0 <= event.option_index < len(self.detail.files):
            return
        self.show_file_diff(self.detail.files[event.option_index].path)

    @on(DataTable.RowSelected, "#journals-table")
    def _journal_selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` on a journal: diff of its first file.

            Parameters
            ----------
            event : DataTable.RowSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self.detail is not None and self.detail.files:
            self.show_file_diff(self.detail.files[0].path)

    def show_file_diff(self, path: str) -> None:
        """
            `DiffView` of the original of a file against its current content, in a `read` job.

            Parameters
            ----------
            path : str
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        root: Path | None = app.session.root
        journal_id: str | None = self.selected_id()
        if root is None or journal_id is None:
            return

        def done(job: Job) -> None:
            if job.state is not JobState.DONE:
                app.show_error("Cannot read the journal", job.output.text("stderr").strip() or str(job.error))
                return
            app.push_screen(DiffScreen(f"{path}: original (journal {journal_id}) against the current file", str(job.result)))
        app.submit(JobSpec(JobKind.READ, "Journal diff", (), app.backend.fixes.journal_diff_body(root, journal_id, path), cwd=root, on_done=actions.in_app(app, done)))
