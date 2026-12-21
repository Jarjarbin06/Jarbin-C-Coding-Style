import shlex
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import events, on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, OptionList, Static
from textual.widgets.option_list import Option

from sources.enums import FixDecision, FixItemState
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.keymap import LIST_KEYS
from sources.ui.modals.dialogs import ConfirmModal
from sources.ui.modals.tools import FilePickerModal, diff_text
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.fixes import actions
from sources.ui.tabs.fixes.diff_view import DiffScreen
from sources.ui.tabs.fixes.keys import KEYS, SCOPE_SESSION
from sources.ui.text import list_names, plural

if TYPE_CHECKING:
    from sources.engine.api import CheckReport
    from sources.ui.app import JccsApp


# Mark of each item state (ui/04 section 7.1, UIK-20): words and brackets, never colour only.
MARKS: dict[FixItemState, str] = {
    FixItemState.PENDING: "[ ]", FixItemState.ACCEPTED: "[y]", FixItemState.SKIPPED: "[n]", FixItemState.REJECTED: "[!]",
}

# Mark of each decision, shown while the file of the item is being verified again.
DECISION_MARKS: dict[FixDecision, str] = {FixDecision.PENDING: "[ ]", FixDecision.ACCEPTED: "[y]", FixDecision.SKIPPED: "[n]"}

# Order of the click on a mark: pending, accepted, skipped (ui/04 section 7.6).
CLICK_CYCLE: dict[FixItemState, FixDecision] = {
    FixItemState.PENDING: FixDecision.ACCEPTED, FixItemState.ACCEPTED: FixDecision.SKIPPED,
    FixItemState.SKIPPED: FixDecision.PENDING, FixItemState.REJECTED: FixDecision.PENDING,
}

# Short names of the states in the file rows.
SHORT_STATES: tuple[tuple[FixItemState, str], ...] = (
    (FixItemState.ACCEPTED, "acc"), (FixItemState.SKIPPED, "skip"), (FixItemState.PENDING, "pend"), (FixItemState.REJECTED, "rej"),
)

# Columns of a row that hold the mark of an item (a click there cycles the decision).
MARK_COLUMNS: range = range(2, 10)

# Width under which the hunk pane goes under the tree (ui/04 section 7.2).
STACK_WIDTH: int = 120

# Text of the empty session (ui/04 section 8).
EMPTY_TEXT: str = "No safe fix to apply."

# Text before the first report (ui/04 section 8).
WAITING_TEXT: str = "Waiting for the first check..."

# Default name of a saved diff (ui/04 section 7.3).
DIFF_FILE_NAME: str = "jccs-fixes.diff"


class SessionList(OptionList):
    """
        Tree of the fix session (ui/04 section 7.2): one row per file, then its items; a click on a mark cycles the
        decision, a click on a file folds it, a double-click on an item opens the File screen.
        (OptionList -> SessionList)
    """

    BINDINGS = textual_bindings(tuple(binding for binding in LIST_KEYS if binding.action in ("cursor_down", "cursor_up", "first", "last", "page_down", "page_up")))

    async def _on_click(self, event: events.Click) -> None:
        """
            Select the clicked row and tell the view (instead of the selection of OptionList, which would accept).

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.prevent_default()
        index: Any = event.style.meta.get("option")
        if index is None:
            return
        self.highlighted = index
        view: Any = next((node for node in self.ancestors if isinstance(node, SessionView)), None)
        if view is not None:
            view.clicked(index, event.x, event.chain)


class SessionView(Vertical):
    """
        Fixes > Session (ui/04 sections 7.1 to 7.6): the fix session of the current report, its toolbar (totals,
        `Keep a journal`, `Apply N`), the dirty files, the stale banner, the tree and the hunk of the selected item.
        (Vertical -> SessionView)

        Attributes
        ----------
        session : Any
            The FixSession, None before the first build.
        report : CheckReport | None
            Report the session was built on.
        context : Any
            FixContext of the last build (dirty files, journals).
        rows : list[tuple[str, Any]]
            (`file`, path) or (`item`, FixKey) of each row of the list.
        folded : set[str]
            Folded files.
        recomputing : dict[str, int]
            Files being verified again, with the version of the decision that started it.
        versions : dict[str, int]
            Number of decisions taken on each file.
        building : Job | None
            Running build job.
        stale : bool
            Whether a newer report exists than the one of the session.
        rebuild_after_write : bool
            Whether the next report rebuilds the session silently (after a write, ui/04 section 7.4).
        writing : bool
            Whether a write job runs.
        error : str | None
            Why the last build failed.
    """

    BINDINGS = textual_bindings(tuple(binding for binding in KEYS if binding.scope == SCOPE_SESSION))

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
        self.session: Any = None
        self.report: "CheckReport | None" = None
        self.context: Any = None
        self.rows: list[tuple[str, Any]] = []
        self.folded: set[str] = set()
        self.recomputing: dict[str, int] = {}
        self.versions: dict[str, int] = {}
        self.building: Job | None = None
        self.stale: bool = False
        self.rebuild_after_write: bool = False
        self.writing: bool = False
        self.error: str | None = None
        self._then_apply: list[str] | None = None
        self._journal_guard: bool = False
        self._unsafe_guard: bool = False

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
        with Horizontal(id="fixes-toolbar"):
            yield Static("", id="fixes-totals", markup=False)
            yield Checkbox("Include unsafe fixes", False, id="fixes-unsafe")
            yield Checkbox("Keep a journal", True, id="fixes-journal")
            yield Button("Apply 0  ^S", id="fixes-apply", variant="primary", disabled=True)
        yield Static("", id="fixes-dirty", markup=False)
        yield Banner("", id="fixes-banner")
        yield Static("", id="fixes-status", markup=False)
        with Horizontal(id="fixes-body"):
            yield SessionList(id="fixes-list")
            with VerticalScroll(id="fixes-hunk-pane"):
                yield Static("", id="fixes-hunk", markup=False)

    def on_mount(self) -> None:
        """
            Draw the empty view and follow the build progress.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_interval(0.25, self._progress)
        self.refresh_view()

    def on_resize(self, event: events.Resize) -> None:
        """
            Stack the hunk pane under the tree below 120 columns (ui/04 section 7.2).

            Parameters
            ----------
            event : events.Resize
                The resize.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#fixes-body").set_class(event.size.width < STACK_WIDTH, "-stacked")
        self.refresh_view()

    # ------------------------------------------------------------------ build

    def report_changed(self, visible: bool) -> None:
        """
            A new report arrived (ui/04 section 7.5, UIK-23): rebuild at once without decisions (or after a write),
            else show the stale banner.

            Parameters
            ----------
            visible : bool
                Whether the session sub-tab is shown (an unseen session is built when it is shown).

            Returns
            ----------
            None
                Nothing.
        """
        report: "CheckReport | None" = self.jccs.session.analysed
        if report is None or report is self.report:
            self.refresh_view()
            return
        if self.session is not None and self.session.has_decisions and not self.rebuild_after_write:
            self.stale = True
            self.refresh_view()
            return
        self.stale = self.session is not None
        if visible:
            self.build(keep=self.rebuild_after_write)
        else:
            self.refresh_view()

    def ensure(self) -> None:
        """
            Build the session when the sub-tab is shown and it is missing or out of date without decisions.

            Returns
            ----------
            None
                Nothing.
        """
        report: "CheckReport | None" = self.jccs.session.analysed
        if report is None or self.building is not None:
            self.refresh_view()
            return
        if self.session is None or (report is not self.report and (not self.session.has_decisions or self.rebuild_after_write)):
            self.build(keep=self.rebuild_after_write)
        else:
            self.refresh_view()

    def reset(self) -> None:
        """
            Forget the session (another project).

            Returns
            ----------
            None
                Nothing.
        """
        self.session = None
        self.report = None
        self.context = None
        self.folded.clear()
        self.recomputing.clear()
        self.versions.clear()
        self.stale = False
        self.rebuild_after_write = False
        self.error = None
        self._then_apply = None
        if self.building is not None:
            self.jccs.jobs.cancel(self.building.id)
            self.building = None
        self.refresh_view()

    def build(self, *, keep: bool = True) -> None:
        """
            Build the session from the current report in a `fix` job (shared lock, ui/04 UIK-24); decisions are kept by
            FixKey.

            Parameters
            ----------
            keep : bool
                Whether the decisions of the current session are kept.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        report: "CheckReport | None" = app.session.analysed
        if report is None or app.session.root is None:
            return
        decisions: Any = app.backend.fixes.decisions_of(self.session) if keep and self.session is not None else None
        previous: Any = self.session

        def done(job: Job) -> None:
            if self.building is job:
                self.building = None
            if job.state is not JobState.DONE:
                if job.state is JobState.FAILED:
                    self.error = job.output.text("stderr").strip() or (str(job.error) if job.error is not None else "the build failed")
                self.refresh_view()
                return
            self.built(job.result, report, previous)
        unsafe: bool = actions.include_unsafe(app)
        job: Job | None = app.submit(JobSpec(JobKind.FIX, "Fix session", actions.fix_argv(app, diff=True, unsafe=unsafe),
                                             app.backend.fixes.build_body(report, decisions=decisions, unsafe=unsafe), group=LockGroup.ANALYSIS,
                                             cwd=app.session.root, key=f"fixes-build:{app.session.root}", on_done=actions.in_app(app, done)))
        self.building = job
        self.error = None
        self.refresh_view()

    def built(self, build: Any, report: "CheckReport", previous: Any) -> None:
        """
            A build ended: show the new session; continue a pending apply (ui/04 section 7.5).

            Parameters
            ----------
            build : Any
                The SessionBuild.
            report : CheckReport
                Report it was built on.
            previous : Any
                The session it replaces.

            Returns
            ----------
            None
                Nothing.
        """
        self.session = build.session
        self.context = build.context
        self.report = report
        self.stale = report is not self.jccs.session.analysed
        self.rebuild_after_write = False
        self.recomputing.clear()
        self.refresh_view()
        if self._then_apply is not None:
            old_keys: set[Any] = set(self._then_apply)
            self._then_apply = None
            changed: list[str] = [] if previous is None else sorted(
                path for path in set(self.session.contents) | set(previous.contents) if previous.contents.get(path) != self.session.contents.get(path))
            new: int = sum(1 for item in self.session.items() if item.state is FixItemState.PENDING and item.key not in old_keys)
            note: str = f"{plural(len(changed), 'file')} {'was' if len(changed) == 1 else 'were'} rebuilt; "
            note += f"{plural(new, 'new fix', 'new fixes')} {'is' if new == 1 else 'are'} pending and {'is' if new == 1 else 'are'} not written."
            self.confirm_apply(note)

    def _progress(self) -> None:
        """
            Show the progress of a running build (`Collecting safe fixes: 12 of 42 files`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.building is not None and self.building.progress is not None:
            progress: Any = self.building.progress
            if progress.total:
                status_line: Static = self.query_one("#fixes-status", Static)
                status_line.display = True
                status_line.update(f"{progress.phase}: {progress.done or 0} of {plural(progress.total, 'file')}")

    # ------------------------------------------------------------------ drawing

    def display_state(self, item: Any) -> str:
        """
            Mark of an item: its state, or its decision while its file is verified again.

            Parameters
            ----------
            item : Any
                A FixItem.

            Returns
            ----------
            str
                The mark.
        """
        if item.path in self.recomputing and item.state is not FixItemState.REJECTED:
            return DECISION_MARKS[self.session.decisions().decision(item.key)]
        return MARKS[item.state]

    def refresh_view(self) -> None:
        """
            Draw the toolbar, the banners, the tree and the hunk.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        app: "JccsApp" = self.jccs
        counts: Counter[Any] = self.session.counts() if self.session is not None else Counter()
        total: int = sum(counts.values())
        files: int = len(self.session.paths()) if self.session is not None else 0
        if self.size.width and self.size.width < STACK_WIDTH:
            totals: str = (f"{counts[FixItemState.ACCEPTED]} acc {counts[FixItemState.SKIPPED]} skip "
                           f"{counts[FixItemState.PENDING]} pend {counts[FixItemState.REJECTED]} rej")
        else:
            kind: tuple[str, str] = ("fix", "fixes") if self.session is not None and self.session.unsafe else ("safe fix", "safe fixes")
            totals = (f"{plural(total, *kind)} in {plural(files, 'file')}   {counts[FixItemState.ACCEPTED]} accepted  "
                      f"{counts[FixItemState.SKIPPED]} skipped  {counts[FixItemState.PENDING]} pending  {counts[FixItemState.REJECTED]} rejected")
        self.query_one("#fixes-totals", Static).update(totals if self.session is not None else "")
        blocked: str | None = self.blocked_reason()
        apply: Button = self.query_one("#fixes-apply", Button)
        apply.label = f"Apply {counts[FixItemState.ACCEPTED]}  ^S"
        apply.disabled = blocked is not None or not counts[FixItemState.ACCEPTED]
        self.query_one("#fixes-journal", Checkbox).disabled = self.writing
        unsafe_box: Checkbox = self.query_one("#fixes-unsafe", Checkbox)
        unsafe_box.disabled = self.writing or self.building is not None
        unsafe_label: str = "Unsafe" if self.size.width and self.size.width < STACK_WIDTH else "Include unsafe fixes"
        if str(unsafe_box.label) != unsafe_label:
            unsafe_box.label = unsafe_label
        dirty: list[str] = [path for path in (self.context.dirty if self.context is not None else ()) if self.session is not None and path in self.session.files]
        dirty_line: Static = self.query_one("#fixes-dirty", Static)
        dirty_line.display = bool(dirty)
        dirty_line.update(f"{plural(len(dirty), 'file')} {'has' if len(dirty) == 1 else 'have'} uncommitted git changes: "
                          f"{', '.join(dirty[:5])}{', ...' if len(dirty) > 5 else ''} (the journal keeps their originals)" if dirty else "")
        banner: Banner = self.query_one("#fixes-banner", Banner)
        if app.session.config_error is not None or app.session.check_error is not None:
            banner.show_text("Apply is disabled until a check succeeds: fix the problem, then press r.", "error")
        elif self.stale and self.session is not None and self.session.has_decisions:
            changed: int = self.changed_files()
            banner.show_text(f"The project changed since this session was built ({plural(changed, 'file')}). b rebuilds it and keeps your decisions.", "warning")
        else:
            banner.show_text(None)
        status: str = self.status_text()
        status_line: Static = self.query_one("#fixes-status", Static)
        status_line.display = bool(status)
        status_line.update(status)
        self._fill_list()
        self._show_hunk()

    def blocked_reason(self) -> str | None:
        """
            Why Apply is disabled now, None when it is enabled.

            Returns
            ----------
            str | None
                The reason.
        """
        app: "JccsApp" = self.jccs
        if app.session.config_error is not None or app.session.check_error is not None:
            return "Apply is disabled until a check succeeds: fix the problem, then press r."
        if self.writing:
            return "Writing fixes..."
        if self.building is not None:
            return "The session is being built."
        if self.recomputing:
            return "The accepted fixes are being verified: try again in a moment."
        if self.session is None:
            return "No fix session yet."
        return None

    def status_text(self) -> str:
        """
            Status line: waiting, building, writing, empty session, build error.

            Returns
            ----------
            str
                The text.
        """
        app: "JccsApp" = self.jccs
        if self.writing:
            return "Writing fixes..."
        if self.building is not None:
            progress: Any = self.building.progress
            if progress is not None and progress.total:
                return f"{progress.phase}: {progress.done or 0} of {plural(progress.total, 'file')}"
            return "Collecting safe fixes..."
        if self.error is not None:
            return f"Cannot collect the safe fixes: {self.error}"
        if self.session is None:
            return WAITING_TEXT if app.session.analysed is None else ""
        if not self.session.paths():
            return EMPTY_TEXT
        if self.recomputing:
            return f"Verifying the accepted fixes of {plural(len(self.recomputing), 'file')}..."
        return ""

    def changed_files(self) -> int:
        """
            Files whose content differs between the session and the current report.

            Returns
            ----------
            int
                The count.
        """
        report: "CheckReport | None" = self.jccs.session.analysed
        if report is None or self.session is None:
            return 0
        current: dict[str, bytes] = {path: source.raw for path, source in report.project.files.items() if source.skipped is None}
        return sum(1 for path in set(current) | set(self.session.contents) if current.get(path) != self.session.contents.get(path))

    def _file_row(self, path: str) -> Text:
        """
            Text of a file row: fold mark, path, counts by state.

            Parameters
            ----------
            path : str
                The file.

            Returns
            ----------
            Text
                The row.
        """
        symbols: Any = self.jccs.symbols
        counts: Counter[Any] = Counter(item.state for item in self.session.items(path))
        summary: str = "  ".join(f"{counts[state]} {name}" for state, name in SHORT_STATES if counts[state])
        if path in self.recomputing:
            summary += "  verifying..."
        mark: str = symbols["expand"] if path in self.folded else symbols["collapse"]
        return Text.assemble((f"{mark} {path}", "bold"), "   ", summary)

    def _item_row(self, item: Any) -> Text:
        """
            Text of an item row: mark, location, code, message, pass, and the reason of a rejection.

            Parameters
            ----------
            item : Any
                A FixItem.

            Returns
            ----------
            Text
                The row.
        """
        text: Text = Text(f"   {self.display_state(item)} {item.line}:{item.column}".ljust(18) + f"{item.code}  {actions.item_message(item)}")
        if item.pass_number > 1:
            text.append(f"   pass {item.pass_number}", style="italic")
        if item.unsafe:
            text.append("   unsafe", style="bold")
        if item.state is FixItemState.REJECTED:
            text.append("   rejected", style="bold")
            text.append(f"\n         verification: {item.reason}")
        return text

    def _fill_list(self) -> None:
        """
            Fill the tree, keeping the selected row.

            Returns
            ----------
            None
                Nothing.
        """
        listing: SessionList = self.query_one("#fixes-list", SessionList)
        selected: tuple[str, Any] | None = self.current_row()
        self.rows = []
        options: list[Option] = []
        if self.session is not None:
            for path in self.session.paths():
                self.rows.append(("file", path))
                options.append(Option(self._file_row(path)))
                if path in self.folded:
                    continue
                for item in self.session.items(path):
                    self.rows.append(("item", item.key))
                    options.append(Option(self._item_row(item)))
        listing.set_options(options)
        listing.display = bool(options)
        if not options:
            return
        index: int = 0
        if selected is not None:
            if selected in self.rows:
                index = self.rows.index(selected)
            elif selected[0] == "item" and ("file", selected[1][0]) in self.rows:
                index = self.rows.index(("file", selected[1][0]))
        elif len(self.rows) > 1:
            index = 1
        listing.highlighted = index

    def current_row(self) -> tuple[str, Any] | None:
        """
            Row under the cursor.

            Returns
            ----------
            tuple[str, Any] | None
                (`file`, path) or (`item`, FixKey).
        """
        listing: SessionList = self.query_one("#fixes-list", SessionList)
        index: int | None = listing.highlighted
        if index is None or not 0 <= index < len(self.rows):
            return None
        return self.rows[index]

    def current_item(self) -> Any:
        """
            Item under the cursor.

            Returns
            ----------
            Any
                The FixItem, None on a file row.
        """
        row: tuple[str, Any] | None = self.current_row()
        if row is None or row[0] != "item" or self.session is None:
            return None
        return self.session.item(row[1])

    def current_path(self) -> str | None:
        """
            File of the row under the cursor.

            Returns
            ----------
            str | None
                The file.
        """
        row: tuple[str, Any] | None = self.current_row()
        if row is None:
            return None
        return row[1] if row[0] == "file" else row[1][0]

    @on(OptionList.OptionHighlighted, "#fixes-list")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        """
            Show the hunk of the selected item.

            Parameters
            ----------
            event : OptionList.OptionHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        self._show_hunk()

    def _show_hunk(self) -> None:
        """
            Hunk pane: the selected fix against the text before it, its location, code, pass and verification.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Static = self.query_one("#fixes-hunk", Static)
        item: Any = self.current_item()
        path: str | None = self.current_path()
        if self.session is None or path is None:
            pane.update("")
            return
        if item is None:
            counts: Counter[Any] = Counter(entry.state for entry in self.session.items(path))
            pane.update(f"{path}\n" + "  ".join(f"{counts[state]} {state.value}" for state in FixItemState if counts[state])
                        + "\n\nEnter or Right unfolds, Left folds; a accepts and z skips the rest of the file.")
            return
        items: list[Any] = self.session.items(path)
        position: int = items.index(item) + 1 if item in items else 0
        header: str = (f"{path}  fix {position} of {len(items)}  {item.code}:{item.fix.kind}  {item.line}:{item.column}  pass {item.pass_number}\n"
                       f"{item.fix.description}\n\n")
        verification: str = {
            FixItemState.PENDING: "Verification: passes alone",
            FixItemState.ACCEPTED: "Verification: accepted with the other accepted fixes of the file",
            FixItemState.SKIPPED: "Skipped: not written",
            FixItemState.REJECTED: f"Verification: rejected: {item.reason}",
        }[item.state]
        body: Text = Text(header)
        body.append_text(diff_text(item.hunk) if item.hunk else Text("No diff: the verification refused this fix alone.\n"))
        body.append(f"\n{verification}")
        pane.update(body)

    # ------------------------------------------------------------------ decisions

    def _recompute(self, paths: list[str]) -> None:
        """
            Verify the files of a decision again in a `fix` job (shared lock, ui/04 UIK-24), with the files multi-file
            fixes link to them (`FixSession.linked`, plan 28 C6).

            Parameters
            ----------
            paths : list[str]
                Files to recompute.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        if self.session is None or not paths:
            return
        session: Any = self.session
        paths = sorted(session.linked(paths))
        for path in paths:
            self.versions[path] = self.versions.get(path, 0) + 1
            self.recomputing[path] = self.versions[path]
        started: dict[str, int] = {path: self.versions[path] for path in paths}

        def done(job: Job) -> None:
            if session is not self.session:
                return
            current: list[str] = [path for path in paths if self.recomputing.get(path) == started[path]]
            if job.state is JobState.DONE and isinstance(job.result, dict):
                session.update({path: files for path, files in job.result.items() if path in current}, current)
            elif job.state is JobState.FAILED:
                app.toast("Cannot verify the accepted fixes: " + (job.output.text("stderr").strip() or str(job.error)), "error")
            for path in current:
                self.recomputing.pop(path, None)
            self.refresh_view()
        app.submit(JobSpec(JobKind.FIX, "Fix session: verify", actions.fix_argv(app, diff=True),
                           app.backend.fixes.recompute_body(session, list(paths), session.decisions()), group=LockGroup.ANALYSIS,
                           cwd=app.session.root, on_done=actions.in_app(app, done)))
        self.refresh_view()

    def _ready(self) -> bool:
        """
            Whether decisions can be taken now (a session, no write running).

            Returns
            ----------
            bool
                True when ready.
        """
        if self.session is None or self.building is not None:
            self.jccs.toast(WAITING_TEXT if self.session is None else "The session is being built.", "information")
            return False
        if self.writing:
            self.jccs.toast("Writing fixes...", "information")
            return False
        return True

    def decide(self, decision: FixDecision) -> None:
        """
            `y`, `n`, `u` on the selected row (on a file row: its pending items).

            Parameters
            ----------
            decision : FixDecision
                The decision.

            Returns
            ----------
            None
                Nothing.
        """
        if not self._ready():
            return
        row: tuple[str, Any] | None = self.current_row()
        if row is None:
            return
        if row[0] == "file":
            if decision is FixDecision.PENDING:
                for item in self.session.items(row[1]):
                    self.session.decide(item.key, FixDecision.PENDING)
                self.session.file_defaults.pop(row[1], None)
                self._recompute([row[1]])
            else:
                self._recompute([self.session.decide_file(row[1], decision)])
            return
        item: Any = self.session.item(row[1])
        if item is None:
            return
        path: str = self.session.decide(item.key, decision)
        self._move_next()
        self._recompute([path])

    def _move_next(self) -> None:
        """
            Move the cursor to the next item after a decision (as `check -i` asks the next fix).

            Returns
            ----------
            None
                Nothing.
        """
        listing: SessionList = self.query_one("#fixes-list", SessionList)
        index: int | None = listing.highlighted
        if index is None:
            return
        following: list[int] = [position for position in range(index + 1, len(self.rows)) if self.rows[position][0] == "item"]
        if following:
            listing.highlighted = following[0]

    def clicked(self, index: int, x: int, chain: int) -> None:
        """
            Mouse on the tree: click a mark cycles pending, accepted, skipped; click a file folds it; double-click an
            item opens the File screen (ui/04 section 7.6).

            Parameters
            ----------
            index : int
                Row.
            x : int
                Column of the click in the widget.
            chain : int
                1 for a click, 2 for a double-click.

            Returns
            ----------
            None
                Nothing.
        """
        if not 0 <= index < len(self.rows) or self.session is None:
            return
        kind, value = self.rows[index]
        if kind == "file":
            self._toggle_fold(value)
            return
        if chain >= 2:
            self.action_open_file()
            return
        if x in MARK_COLUMNS and self._ready():
            item: Any = self.session.item(value)
            if item is not None:
                self._recompute([self.session.decide(item.key, CLICK_CYCLE[item.state])])

    @on(OptionList.OptionSelected, "#fixes-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        """
            `Enter`: accept an item, fold or unfold a file (clicks are handled by `clicked`).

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
        row: tuple[str, Any] | None = self.current_row()
        if row is None:
            return
        if row[0] == "file":
            self._toggle_fold(row[1])
        else:
            self.decide(FixDecision.ACCEPTED)

    def _toggle_fold(self, path: str) -> None:
        """
            Fold or unfold a file.

            Parameters
            ----------
            path : str
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        if path in self.folded:
            self.folded.discard(path)
        else:
            self.folded.add(path)
        self._fill_list()
        if ("file", path) in self.rows:
            self.query_one("#fixes-list", SessionList).highlighted = self.rows.index(("file", path))
        self._show_hunk()

    def action_accept(self) -> None:
        """
            `y`, `Space`: accept the fix.

            Returns
            ----------
            None
                Nothing.
        """
        self.decide(FixDecision.ACCEPTED)

    def action_skip(self) -> None:
        """
            `n`: skip the fix.

            Returns
            ----------
            None
                Nothing.
        """
        self.decide(FixDecision.SKIPPED)

    def action_pending(self) -> None:
        """
            `u`: back to pending.

            Returns
            ----------
            None
                Nothing.
        """
        self.decide(FixDecision.PENDING)

    def _decide_file(self, decision: FixDecision) -> None:
        """
            `a`, `z`: every pending fix of the file, later passes included.

            Parameters
            ----------
            decision : FixDecision
                ACCEPTED or SKIPPED.

            Returns
            ----------
            None
                Nothing.
        """
        path: str | None = self.current_path()
        if path is not None and self._ready():
            self._recompute([self.session.decide_file(path, decision)])

    def _decide_all(self, decision: FixDecision) -> None:
        """
            `A`, `Z`: every pending fix of every file.

            Parameters
            ----------
            decision : FixDecision
                ACCEPTED or SKIPPED.

            Returns
            ----------
            None
                Nothing.
        """
        if self._ready():
            self._recompute(self.session.decide_all(decision))

    def action_accept_file(self) -> None:
        """
            `a`: accept every pending fix of the file.

            Returns
            ----------
            None
                Nothing.
        """
        self._decide_file(FixDecision.ACCEPTED)

    def action_skip_file(self) -> None:
        """
            `z`: skip the rest of the file.

            Returns
            ----------
            None
                Nothing.
        """
        self._decide_file(FixDecision.SKIPPED)

    def action_accept_all(self) -> None:
        """
            `A`: accept every pending fix of every file.

            Returns
            ----------
            None
                Nothing.
        """
        self._decide_all(FixDecision.ACCEPTED)

    def action_skip_all(self) -> None:
        """
            `Z`: skip every pending fix.

            Returns
            ----------
            None
                Nothing.
        """
        self._decide_all(FixDecision.SKIPPED)

    # ------------------------------------------------------------------ navigation

    def _move_file(self, step: int) -> None:
        """
            Move to the previous or next file row.

            Parameters
            ----------
            step : int
                -1 or +1.

            Returns
            ----------
            None
                Nothing.
        """
        listing: SessionList = self.query_one("#fixes-list", SessionList)
        index: int = listing.highlighted or 0
        files: list[int] = [position for position, row in enumerate(self.rows) if row[0] == "file"]
        targets: list[int] = [position for position in files if (position > index if step > 0 else position < index)]
        if targets:
            listing.highlighted = targets[0] if step > 0 else targets[-1]

    def action_previous_file(self) -> None:
        """
            `{`: previous file.

            Returns
            ----------
            None
                Nothing.
        """
        self._move_file(-1)

    def action_next_file(self) -> None:
        """
            `}`: next file.

            Returns
            ----------
            None
                Nothing.
        """
        self._move_file(1)

    def action_fold(self) -> None:
        """
            `Left`: fold the file of the row.

            Returns
            ----------
            None
                Nothing.
        """
        path: str | None = self.current_path()
        if path is not None and path not in self.folded:
            self._toggle_fold(path)

    def action_unfold(self) -> None:
        """
            `Right`: unfold the file of the row.

            Returns
            ----------
            None
                Nothing.
        """
        path: str | None = self.current_path()
        if path is not None and path in self.folded:
            self._toggle_fold(path)

    def action_open_file(self) -> None:
        """
            `o`: the File screen at the fix (owned by Findings: `open_file(path, line)` of its pane).

            Returns
            ----------
            None
                Nothing.
        """
        path: str | None = self.current_path()
        if path is None:
            return
        item: Any = self.current_item()
        line: int = item.line if item is not None else 1
        try:
            module: Any = import_module("sources.ui.tabs.findings.actions")
        except ModuleNotFoundError:
            module = None
        opener: Any = getattr(module, "open_file", None)
        if callable(opener):
            opener(self.jccs, path, line)
            return
        pane: Any = self.jccs.pane("findings")
        opener = getattr(pane, "open_file", None)
        if callable(opener):
            self.jccs.show_tab("findings", then=lambda: opener(path, line))
            return
        self.jccs.toast("The File screen is not available yet.", "warning")

    def action_rebuild(self) -> None:
        """
            `b`: rebuild the session from the current report, keeping the decisions (ui/04 section 7.5).

            Returns
            ----------
            None
                Nothing.
        """
        if self.writing:
            self.jccs.toast("Writing fixes...", "information")
            return
        if self.jccs.session.analysed is None:
            self.jccs.toast(WAITING_TEXT, "information")
            return
        self.build(keep=True)

    # ------------------------------------------------------------------ diffs

    def action_diff_accepted(self) -> None:
        """
            `d`: diff of the accepted fixes, what Apply writes (ui/04 section 7.3).

            Returns
            ----------
            None
                Nothing.
        """
        if self.session is None:
            self.jccs.toast(WAITING_TEXT, "information")
            return
        if self.recomputing:
            self.jccs.toast("The accepted fixes are being verified: try again in a moment.", "information")
            return
        self.app.push_screen(DiffScreen("Accepted fixes (what Apply writes)", self.session.diff(), save=lambda text: self.save_diff(text, None)))

    def action_diff_all(self) -> None:
        """
            `D`: diff of every safe fix, the output of `jccs check --fix --diff` with the run settings (ui/04
            section 7.3).

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        if app.session.root is None or app.session.config_error is not None:
            app.toast("Open a project with a valid configuration first.", "warning")
            return
        argv: tuple[str, ...] = actions.fix_argv(app, diff=True)

        def done(job: Job) -> None:
            if job.state is not JobState.DONE:
                if job.state is JobState.FAILED:
                    app.show_error("Cannot compute the diff", job.output.text("stderr").strip() or str(job.error), log=True)
                return
            app.push_screen(DiffScreen("Every safe fix", job.output.text("stdout"), command="jccs " + shlex.join(argv),
                                       save=lambda text: self.save_diff(text, argv)))
        app.submit(JobSpec(JobKind.FIX, "Fix diff", argv, app.backend.check.check_body(argv), group=LockGroup.ANALYSIS,
                           cwd=app.session.root, on_done=actions.in_app(app, done)))

    def save_diff(self, text: str, argv: tuple[str, ...] | None) -> None:
        """
            `Ctrl+S` of a diff view: ask a file (`jccs-fixes.diff`), then write it in an `export` job.

            Parameters
            ----------
            text : str
                The diff.
            argv : tuple[str, ...] | None
                Command line of the diff (`check --fix --diff ...`), None when it has none (accepted fixes).

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        root: Path | None = app.session.root
        if root is None:
            return

        def chosen(value: Any) -> None:
            if not value:
                return
            target: Path = Path(value) if Path(value).is_absolute() else root / value
            export: tuple[str, ...] = (*argv[:3], "-o", str(target), *argv[3:]) if argv is not None else ()

            def saved(job: Job) -> None:
                if job.state is JobState.DONE:
                    app.toast(f"Diff saved to {target}", "information")
                else:
                    app.toast(f"Cannot save the diff to {target}: " + (job.output.text("stderr").strip() or str(job.error)), "error")
            app.submit(JobSpec(JobKind.EXPORT, "Save diff", export, app.backend.fixes.save_body(target, text), cwd=root,
                               on_done=actions.in_app(app, saved)))
        app.push_screen(FilePickerModal("Save the diff", root, value=DIFF_FILE_NAME, confirm="Save"), chosen)

    # ------------------------------------------------------------------ apply

    @on(Checkbox.Changed, "#fixes-journal")
    def _journal_changed(self, event: Checkbox.Changed) -> None:
        """
            `Keep a journal`: turning it off asks first (ui/04 UIK-22).

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self._journal_guard:
            self._journal_guard = False
            return
        pane: Any = actions.fixes_pane(self.jccs)
        if event.value:
            if pane is not None:
                pane.keep_journal = True
            return

        def answer(confirmed: bool | None) -> None:
            if confirmed:
                if pane is not None:
                    pane.keep_journal = False
                return
            self._journal_guard = True
            self.query_one("#fixes-journal", Checkbox).value = True
        self.app.push_screen(ConfirmModal("Write fixes without a journal for this session?",
                                          "Without a journal, jccs check --rollback cannot undo the fixes written by this session.",
                                          "Turn off the journal", destructive=True), answer)

    @on(Checkbox.Changed, "#fixes-unsafe")
    def _unsafe_changed(self, event: Checkbox.Changed) -> None:
        """
            `Include unsafe fixes` (plan 31, FIXQ-03): the session is built again with or without the unsafe fixes, the
            decisions kept; each unsafe fix starts skipped and is accepted on its own (`y`).

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self._unsafe_guard:
            self._unsafe_guard = False
            return
        pane: Any = actions.fixes_pane(self.jccs)
        if pane is not None:
            pane.include_unsafe = bool(event.value)
        if self.session is not None or self.building is not None:
            self.build(keep=True)

    def set_unsafe(self, value: bool) -> None:
        """
            Show the `Include unsafe fixes` state without building (start, another project).

            Parameters
            ----------
            value : bool
                The state.

            Returns
            ----------
            None
                Nothing.
        """
        checkbox: Checkbox = self.query_one("#fixes-unsafe", Checkbox)
        if checkbox.value != value:
            self._unsafe_guard = True
            checkbox.value = value

    def set_journal(self, value: bool) -> None:
        """
            Show the journal state without asking (start, another project).

            Parameters
            ----------
            value : bool
                The state.

            Returns
            ----------
            None
                Nothing.
        """
        checkbox: Checkbox = self.query_one("#fixes-journal", Checkbox)
        if checkbox.value != value:
            self._journal_guard = True
            checkbox.value = value

    @on(Button.Pressed, "#fixes-apply")
    def _apply_pressed(self, event: Button.Pressed) -> None:
        """
            `Apply N`.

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
        self.action_apply()

    def action_apply(self) -> None:
        """
            `Ctrl+S`, `Apply N`: on a stale session, rebuild the changed files first; then confirm and write
            (ui/04 sections 7.4 and 7.5).

            Returns
            ----------
            None
                Nothing.
        """
        reason: str | None = self.blocked_reason()
        if reason is not None:
            self.jccs.toast(reason, "warning" if self.session is not None else "information")
            return
        if not self.session.counts()[FixItemState.ACCEPTED]:
            self.jccs.toast("Nothing accepted: accept fixes with y, a or A first.", "information")
            return
        if self.jccs.session.analysed is not self.report:
            self._then_apply = [item.key for item in self.session.items()]
            self.build(keep=True)
            return
        self.confirm_apply(None)

    def confirm_apply(self, note: str | None) -> None:
        """
            The confirmation of ui/04 section 7.4, then the write.

            Parameters
            ----------
            note : str | None
                Line about a rebuild before the apply.

            Returns
            ----------
            None
                Nothing.
        """
        app: "JccsApp" = self.jccs
        accepted: int = self.session.counts()[FixItemState.ACCEPTED]
        if not accepted:
            app.toast("Nothing accepted any more: the rebuilt session has no accepted fix.", "information")
            return
        files: list[str] = sorted({item.path for item in self.session.items() if item.state is FixItemState.ACCEPTED})
        backup: bool = actions.keep_journal(app)
        lines: list[str] = [note] if note else []
        if self.context is not None:
            lines.extend(actions.context_lines(self.context, backup, files))
        lines.append("Files: " + list_names(files, 5).replace("\n", ", "))
        report: "CheckReport" = self.report  # type: ignore[assignment]
        decisions: Any = self.session.decisions()

        def write() -> None:
            actions.submit_apply(app, report, decisions, backup=backup, title="Apply fixes", from_session=True)
        app.confirm(actions.write_question(accepted, files, backup), "\n".join(lines), "Write", write, destructive=not backup)

    def write_started(self) -> None:
        """
            A write job started: disable the toolbar.

            Returns
            ----------
            None
                Nothing.
        """
        self.writing = True
        self.refresh_view()

    def write_ended(self, job: Job, from_session: bool) -> None:
        """
            A write job ended. After a write of this session that changed files, only the skipped keys are kept and
            the check that follows rebuilds the session (ui/04 section 7.4); other writes make the session stale.

            Parameters
            ----------
            job : Job
                The write.
            from_session : bool
                Whether the write applied this session.

            Returns
            ----------
            None
                Nothing.
        """
        self.writing = False
        written: bool = bool(getattr(job.result, "written", ()))
        if self.session is not None and from_session and written:
            self.session.keep_skipped()
            self.rebuild_after_write = True
        self.refresh_view()

    def unsaved(self) -> int:
        """
            Accepted fixes not written yet (ui/10 E67).

            Returns
            ----------
            int
                The count.
        """
        if self.session is None or self.writing:
            return 0
        return self.session.counts()[FixItemState.ACCEPTED]

    def selected_code(self) -> str | None:
        """
            Code of the selected item (global `E`).

            Returns
            ----------
            str | None
                The code.
        """
        item: Any = self.current_item()
        return item.code if item is not None else None
