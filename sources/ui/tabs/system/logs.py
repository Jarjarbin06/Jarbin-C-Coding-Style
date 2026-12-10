import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Static, TextArea, Tree
from textual.widgets.tree import TreeNode

from sources.enums import ExitCode
from sources.ui.backend.system import LOG_LOAD_LIMIT, LogEntry, home_text, log_kind
from sources.ui.jobs import Job, JobKind, JobSpec, JobState
from sources.ui.session import EVENT_PROJECT, EVENT_REPORT
from sources.ui.tabs.system.common import SystemView, scope_bindings
from sources.ui.text import clock_time, size


# Seconds between two size polls of a followed log (ui/09 section 8.3).
FOLLOW_INTERVAL: float = 0.5

# A run log modified less than this many seconds ago is followed when opened.
FOLLOW_RECENT: float = 10.0

# Empty state of the project source (ui/09 section 8.6).
NO_RUN_LOG: str = ("No run log. check writes one per run unless --no-log; jccs ui runs write none unless the Run panel "
                   "enables it (plan 04).")

# Empty state of the global source.
NO_GLOBAL_LOG: str = "No global log."

# Note of the global logs (UIS-16).
GLOBAL_NOTE: str = "Remove them by hand when you no longer need them."

# Name shown for each kind of log.
KIND_NAMES: dict[str, str] = {"run": "run", "json": "run", "doctor": "doctor", "crash": "crash", "other": "file"}


class LogsView(SystemView):
    """
        System > Logs (ui/09 section 8): project run logs, doctor repair logs and crash logs; read-only viewer with
        search, follow, table view of JSON lines, last 5 MiB of large files (UIS-15).
        (SystemView -> LogsView)

        Attributes
        ----------
        entries : list[LogEntry]
            Listed files.
        path : Path | None
            File shown.
        text : str
            Its text.
        matches : list[int]
            Lines that hold the search text.
    """

    SUB_TAB: str = "logs"
    BINDINGS = scope_bindings("system.logs")

    def __init__(self) -> None:
        """
            Create the view.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.entries: list[LogEntry] = []
        self.path: Path | None = None
        self.text: str = ""
        self.cut: bool = False
        self.file_size: int = 0
        self.matches: list[int] = []
        self.match_index: int = -1
        self.table_view: bool = True
        self.crash: LogEntry | None = None
        self.pending: Path | None = None
        self.listed: bool = False
        self._follow: Timer | None = None
        self._read_size: int = 0

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(classes="system-split"):
            with Vertical(classes="system-list"):
                tree: Tree[Any] = Tree("logs", id="logs-list")
                tree.show_root = False
                yield tree
                yield Static("", id="logs-note", markup=False)
                with Horizontal(classes="system-buttons"):
                    yield Button("Copy path", id="logs-copy-folder")
                    yield Button("Clean project logs (c)", id="logs-clean")
            with Vertical(classes="system-detail"):
                with Horizontal(classes="system-toolbar"):
                    yield Label("", id="logs-title")
                    yield Input(placeholder="search", id="logs-search")
                    yield Label("", id="logs-matches")
                yield Static("", id="logs-banner", classes="banner -information", markup=False)
                yield Button("Load all", id="logs-load-all")
                yield TextArea("", read_only=True, id="logs-text", soft_wrap=False)
                yield DataTable(id="logs-table", cursor_type="row", zebra_stripes=True)
                with Horizontal(classes="system-buttons"):
                    yield Checkbox("follow", False, id="logs-follow")
                    yield Button("Table / raw (t)", id="logs-toggle-view")
                    yield Button("Open in $EDITOR (e)", id="logs-editor")
                    yield Button("Copy for a bug report", id="logs-copy-bug")

    def on_mount(self) -> None:
        """
            Columns and hidden widgets.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#logs-table", DataTable)
        for key, label in (("time", "Time"), ("level", "Level"), ("scope", "Scope"), ("message", "Message")):
            table.add_column(label, key=key)
        for widget_id in ("#logs-banner", "#logs-load-all", "#logs-table", "#logs-toggle-view", "#logs-copy-bug", "#logs-copy-folder"):
            self.query_one(widget_id).display = False

    def default_focus(self) -> Widget | None:
        """
            The log list.

            Returns
            ----------
            Widget | None
                The tree.
        """
        return self.query_one("#logs-list", Tree)

    def on_shown(self) -> None:
        """
            List the files.

            Returns
            ----------
            None
                Nothing.
        """
        self.load_list()

    def on_session_event(self, event: str) -> None:
        """
            After each check and clean the list is read again (when shown).

            Parameters
            ----------
            event : str
                Event.

            Returns
            ----------
            None
                Nothing.
        """
        if event in (EVENT_REPORT, EVENT_PROJECT, "config") and self.listed and self.jccs.active_tab == "system" and self.pane.sub_tab == "logs":
            self.load_list()

    # ------------------------------------------------------------------ crash logs

    def look_for_crash(self, previous_start: float | None) -> None:
        """
            Compare the newest crash log with the start of the previous session (ui/09 section 8.5).

            Parameters
            ----------
            previous_start : float | None
                Start of the previous session, None when unknown.

            Returns
            ----------
            None
                Nothing.
        """
        directory: Path | None = self.jccs.global_info.directory
        if directory is None or previous_start is None:
            return
        backend = self.jccs.backend.system

        def body(context: Any) -> Any:
            from sources.ui.jobs import JobResult

            return JobResult(ExitCode.OK, backend.newest_crash_log(directory))

        def done(job: Job) -> None:
            crash: Any = job.result
            if isinstance(crash, LogEntry) and crash.modified > previous_start:
                self.crash = crash
                self.set_mark(True)
                self.jccs.toast("The last jccs ui session crashed. Open the log (System > Logs)", "warning",
                                lambda: self.pane.open_log(crash.path))
        self.jccs.submit(JobSpec(JobKind.READ, "Crash logs", (), body, on_done=done))

    # ------------------------------------------------------------------ list

    def load_list(self) -> None:
        """
            Read the log list in a `read` job.

            Returns
            ----------
            None
                Nothing.
        """
        self.listed = True
        root: Path | None = self.jccs.session.root
        directory: Path | None = self.jccs.global_info.directory
        self.jccs.submit(JobSpec(JobKind.READ, "Logs", (), self.jccs.backend.system.log_list_body(root, directory), cwd=root,
                                 on_done=self._listed))

    def _listed(self, job: Job) -> None:
        """
            Fill the list: newest first per source; empty states; unreadable rows.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if not isinstance(job.result, list):
            return
        self.entries = job.result
        tree: Tree[Any] = self.query_one("#logs-list", Tree)
        tree.clear()
        env: Any = self.jccs.services.env
        root: Path | None = self.jccs.session.root
        directory: Path | None = self.jccs.global_info.directory
        cursor: TreeNode[Any] | None = None
        sources: list[tuple[str, Path | None, str]] = []
        if root is not None:
            sources.append(("project", root / ".JCCS" / "logs", NO_RUN_LOG))
        sources.append(("global", directory / "logs" if directory is not None else None, NO_GLOBAL_LOG))
        for source, folder, empty in sources:
            shown: str = home_text(folder, env) if folder is not None else ""
            node: TreeNode[Any] = tree.root.add(f"{source}  {shown}", data=("source", source, folder), expand=True)
            rows: list[LogEntry] = [entry for entry in self.entries if entry.source == source]
            if not rows:
                node.add_leaf(empty, data=None)
            for entry in rows:
                label: str = (f"{entry.path.name}  {entry.error}" if entry.error else
                              f"{entry.path.name}  {size(entry.size)}  {KIND_NAMES.get(entry.kind, entry.kind)}")
                leaf: TreeNode[Any] = node.add_leaf(label, data=entry)
                if self.path is not None and entry.path == self.path:
                    cursor = leaf
        if cursor is not None:
            tree.move_cursor(cursor)
        if self.pending is not None:
            path: Path = self.pending
            self.pending = None
            entry: LogEntry = next((item for item in self.entries if item.path == path), LogEntry(path, "global", log_kind(path), 0, 0.0))
            self.open_entry(entry)

    @on(Tree.NodeHighlighted, "#logs-list")
    def _highlighted(self, event: Tree.NodeHighlighted[Any]) -> None:
        """
            A source node shows its folder note and `Copy path` (global logs).

            Parameters
            ----------
            event : Tree.NodeHighlighted[Any]
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        data: Any = event.node.data
        source: str | None = data[1] if isinstance(data, tuple) else (data.source if isinstance(data, LogEntry) else None)
        self.query_one("#logs-note", Static).update(GLOBAL_NOTE if source == "global" else "")
        self.query_one("#logs-copy-folder").display = source == "global"

    @on(Tree.NodeSelected, "#logs-list")
    def _selected(self, event: Tree.NodeSelected[Any]) -> None:
        """
            Enter or click on a file opens it.

            Parameters
            ----------
            event : Tree.NodeSelected[Any]
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(event.node.data, LogEntry):
            self.open_entry(event.node.data)

    def action_open_log(self) -> None:
        """
            `Enter`: open the highlighted file.

            Returns
            ----------
            None
                Nothing.
        """
        node: TreeNode[Any] | None = self.query_one("#logs-list", Tree).cursor_node
        if node is not None and isinstance(node.data, LogEntry):
            self.open_entry(node.data)

    def open_path(self, path: Path) -> None:
        """
            Open a file by its path (from Doctor or a toast); the list is read first when needed.

            Parameters
            ----------
            path : Path
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        self.pending = path
        self.load_list()

    # ------------------------------------------------------------------ viewer

    def open_entry(self, entry: LogEntry, *, whole: bool = False) -> None:
        """
            Read a file in a `read` job and show it.

            Parameters
            ----------
            entry : LogEntry
                The file.
            whole : bool
                Load the whole file (`Load all`).

            Returns
            ----------
            None
                Nothing.
        """
        if entry.error:
            self.jccs.toast(f"{entry.path.name}: {entry.error}", "warning")
            return
        self.path = entry.path
        self.query_one("#logs-title", Label).update(entry.path.name)
        if self.crash is not None and entry.path == self.crash.path:
            self.set_mark(False)
        self.query_one("#logs-copy-bug").display = entry.kind == "crash"
        self.jccs.submit(JobSpec(JobKind.READ, f"Log {entry.path.name}", (), self.jccs.backend.system.read_log_body(entry.path, None if whole else LOG_LOAD_LIMIT),
                                 on_done=lambda job: self._read(job, entry)))

    def _read(self, job: Job, entry: LogEntry) -> None:
        """
            Show the text read; JSON lines as a table; follow a recent run log.

            Parameters
            ----------
            job : Job
                The job.
            entry : LogEntry
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        if job.state is not JobState.DONE or not isinstance(job.result, tuple):
            self._banner(f"{entry.path.name}: {job.result if isinstance(job.result, str) else 'unreadable'}")
            return
        text, total, cut = job.result
        self.text, self.file_size, self.cut = text, total, cut
        self._read_size = total
        self._banner(f"Showing the last {size(LOG_LOAD_LIMIT)} of {size(total)}" if cut else None)
        self.query_one("#logs-load-all").display = cut
        json_lines: bool = entry.kind == "json"
        self.query_one("#logs-toggle-view").display = json_lines
        self.table_view = json_lines
        self._show()
        recent: bool = entry.kind in ("run", "json") and self.jccs.wall_clock() - entry.modified < FOLLOW_RECENT
        self.query_one("#logs-follow", Checkbox).value = recent
        self._search(self.query_one("#logs-search", Input).value)

    def _show(self) -> None:
        """
            Fill the text area or the table with the loaded text.

            Returns
            ----------
            None
                Nothing.
        """
        area: TextArea = self.query_one("#logs-text", TextArea)
        table: DataTable[Any] = self.query_one("#logs-table", DataTable)
        area.display = not self.table_view
        table.display = self.table_view
        if not self.table_view:
            area.load_text(self.text)
            area.scroll_end(animate=False)
            return
        table.clear()
        for line in self.text.splitlines():
            table.add_row(*json_row(line))
        if table.row_count:
            table.move_cursor(row=table.row_count - 1)

    def _banner(self, text: str | None) -> None:
        """
            Show or hide the banner of the viewer.

            Parameters
            ----------
            text : str | None
                Text.

            Returns
            ----------
            None
                Nothing.
        """
        banner: Static = self.query_one("#logs-banner", Static)
        banner.update(text or "")
        banner.display = bool(text)

    # ------------------------------------------------------------------ search

    @on(Input.Changed, "#logs-search")
    def _search_changed(self, event: Input.Changed) -> None:
        """
            Search as the text is typed.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._search(event.value)

    @on(Input.Submitted, "#logs-search")
    def _search_submitted(self, event: Input.Submitted) -> None:
        """
            Enter in the search field goes to the next match.

            Parameters
            ----------
            event : Input.Submitted
                The submission.

            Returns
            ----------
            None
                Nothing.
        """
        self.action_next_match()

    def _search(self, needle: str) -> None:
        """
            Lines holding a text (plain, case-insensitive); the count is shown.

            Parameters
            ----------
            needle : str
                The text.

            Returns
            ----------
            None
                Nothing.
        """
        wanted: str = needle.strip().lower()
        self.matches = [index for index, line in enumerate(self.text.splitlines()) if wanted and wanted in line.lower()]
        self.match_index = -1
        self._match_label()

    def _match_label(self) -> None:
        """
            `3 of 7` next to the search field.

            Returns
            ----------
            None
                Nothing.
        """
        label: Label = self.query_one("#logs-matches", Label)
        if not self.query_one("#logs-search", Input).value.strip():
            label.update("")
        elif not self.matches:
            label.update("0 matches")
        else:
            label.update(f"{self.match_index + 1 if self.match_index >= 0 else 0} of {len(self.matches)}")

    def _goto(self, step: int) -> None:
        """
            Move to the next or previous match.

            Parameters
            ----------
            step : int
                +1 or -1.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.matches:
            return
        self.match_index = (self.match_index + step) % len(self.matches)
        line: int = self.matches[self.match_index]
        if self.table_view:
            self.query_one("#logs-table", DataTable).move_cursor(row=line)
        else:
            area: TextArea = self.query_one("#logs-text", TextArea)
            area.select_line(line)
            area.scroll_cursor_visible()
        self._match_label()

    def action_search_log(self) -> None:
        """
            `/`: focus the search field.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#logs-search", Input).focus()

    def action_next_match(self) -> None:
        """
            `n`: next match.

            Returns
            ----------
            None
                Nothing.
        """
        self._goto(1)

    def action_previous_match(self) -> None:
        """
            `p`: previous match.

            Returns
            ----------
            None
                Nothing.
        """
        self._goto(-1)

    # ------------------------------------------------------------------ follow, view, editor

    @on(Checkbox.Changed, "#logs-follow")
    def _follow_changed(self, event: Checkbox.Changed) -> None:
        """
            Start or stop following the file.

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        if event.value and self._follow is None:
            self._follow = self.set_interval(FOLLOW_INTERVAL, self.poll)
        elif not event.value and self._follow is not None:
            self._follow.stop()
            self._follow = None

    def action_toggle_follow(self) -> None:
        """
            `f`: toggle follow.

            Returns
            ----------
            None
                Nothing.
        """
        box: Checkbox = self.query_one("#logs-follow", Checkbox)
        box.value = not box.value

    def poll(self) -> None:
        """
            Follow: append the new lines; a file that shrinks is reloaded with a note; a removed file keeps its text
            with a banner (ui/09 sections 8.3 and 8.6).

            Returns
            ----------
            None
                Nothing.
        """
        path: Path | None = self.path
        if path is None:
            return
        try:
            current: int = path.stat().st_size
        except OSError:
            self._banner("The file was removed")
            return
        if current < self._read_size:
            self._read_size = 0
            self.text = ""
            self._banner("The file was replaced or cleaned: reloaded")
        if current == self._read_size:
            return
        try:
            with path.open("rb") as stream:
                stream.seek(self._read_size)
                added: str = stream.read(current - self._read_size).decode("utf-8", "replace")
        except OSError:
            return
        self._read_size = current
        self.text += added
        if self.table_view:
            table: DataTable[Any] = self.query_one("#logs-table", DataTable)
            follow_end: bool = table.cursor_row >= table.row_count - 1
            for line in added.splitlines():
                table.add_row(*json_row(line))
            if follow_end and table.row_count:
                table.move_cursor(row=table.row_count - 1)
        else:
            area: TextArea = self.query_one("#logs-text", TextArea)
            at_end: bool = area.scroll_y >= area.max_scroll_y - 1
            area.load_text(self.text)
            if at_end:
                area.scroll_end(animate=False)
        self._search(self.query_one("#logs-search", Input).value)

    def action_toggle_view(self) -> None:
        """
            `t`: table or raw view of a JSON lines log.

            Returns
            ----------
            None
                Nothing.
        """
        if self.path is None or not self.query_one("#logs-toggle-view").display:
            return
        self.table_view = not self.table_view
        self._show()

    def action_open_editor(self) -> None:
        """
            `e`: open the file in `$VISUAL` or `$EDITOR`, the UI suspended (UI-16).

            Returns
            ----------
            None
                Nothing.
        """
        if self.path is None:
            self.jccs.toast("Open a log first", "information")
            return
        env: Any = self.jccs.services.env
        editor: str = env.get("VISUAL") or env.get("EDITOR") or ""
        if not editor:
            self.jccs.toast("Set $VISUAL or $EDITOR to open the log in an editor", "warning")
            return
        try:
            with self.jccs.suspend():
                subprocess.call([*shlex.split(editor), str(self.path)], env=dict(env))
        except (OSError, ValueError) as error:
            self.jccs.show_error("Cannot open the editor", f"{editor}: {error}")

    def action_clean_logs(self) -> None:
        """
            `c`: project logs are deleted only by `--clean` (UIS-16), after the clean confirmation of the Project tab.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            self.jccs.toast("No project: global logs are never deleted by jccs ui", "information")
            return
        project: Any = self.jccs.pane("project")
        hook: Any = getattr(project, "confirm_clean", None)
        if callable(hook):
            self.jccs.show_tab("project", "maintenance")
            hook()
            return
        body: str = ("jccs --clean removes the generated state of the project: logs, cache, fix journals and the status file. "
                     "The configuration and custom rules are kept. There is no command that deletes one log file.")
        self.jccs.confirm(f"Clean {root}?", body, "Clean", lambda: self._clean(root), destructive=True)

    def _clean(self, root: Path) -> None:
        """
            Run `jccs --clean` as a `maintenance` job.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            None
                Nothing.
        """
        def done(job: Job) -> None:
            self.text = ""
            self.path = None
            self.load_list()
        self.jccs.submit(JobSpec(JobKind.MAINTENANCE, "Clean", ("--clean",), self.jccs.backend.core.command_body(("--clean",)), cwd=root,
                                 reloads=frozenset({"project"}), on_done=done))

    # ------------------------------------------------------------------ buttons

    def bug_report(self) -> str:
        """
            `Copy for a bug report`: the crash log, the `info --plain` text and the `doctor --offline --json` summary
            known in this session; never source text (plan 12 section 11).

            Returns
            ----------
            str
                The text.
        """
        parts: list[str] = [f"# {self.path.name if self.path else 'log'}", self.text.rstrip()]
        info: Any = self.pane.view("info").data
        if info is not None:
            parts += ["", "# jccs info --plain", self.jccs.backend.system.info_plain(info["summary"]).rstrip()]
        doctor: Any = self.pane.view("doctor").last
        if doctor is not None and doctor.offline:
            parts += ["", "# jccs doctor --offline --json (summary)", json.dumps(doctor.counts(), indent=2)]
        return "\n".join(parts) + "\n"

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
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
        button: str = event.button.id or ""
        if button == "logs-load-all" and self.path is not None:
            entry: LogEntry | None = next((item for item in self.entries if item.path == self.path), None)
            self.open_entry(entry or LogEntry(self.path, "global", "other", self.file_size, 0.0), whole=True)
        elif button == "logs-toggle-view":
            self.action_toggle_view()
        elif button == "logs-editor":
            self.action_open_editor()
        elif button == "logs-clean":
            self.action_clean_logs()
        elif button == "logs-copy-bug":
            self.jccs.copy(self.bug_report(), "bug report")
        elif button == "logs-copy-folder":
            directory: Path | None = self.jccs.global_info.directory
            if directory is not None:
                self.jccs.copy(str(directory / "logs"), "path")


def json_row(line: str) -> tuple[str, str, str, str]:
    """
        Cells of one JSON lines record: time, level, scope, message and the other keys (ui/09 section 8.3).

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        tuple[str, str, str, str]
            The cells; a line that is not a JSON object goes to the message.
    """
    try:
        record: Any = json.loads(line)
    except ValueError:
        return "", "", "", line
    if not isinstance(record, dict):
        return "", "", "", line
    when: Any = record.get("time") or record.get("timestamp") or ""
    if isinstance(when, (int, float)):
        when = clock_time(float(when))
    others: str = " ".join(f"{key}={value}" for key, value in record.items() if key not in ("time", "timestamp", "level", "scope", "message"))
    message: str = str(record.get("message", "")) + (f"  {others}" if others else "")
    return str(when), str(record.get("level", "")), str(record.get("scope", "")), message
