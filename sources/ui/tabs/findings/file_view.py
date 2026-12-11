import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical
from textual.timer import Timer
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from sources.constants import SEVERITY_LETTERS, STALE_FILES
from sources.ui.widgets.check_tile import PlainText
from sources.ui.backend.check import FindingRow, ReportModel
from sources.ui.jobs import JobKind, JobSpec
from sources.ui.keymap import keys_of
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, textual_bindings
from sources.ui.tabs.findings import actions
from sources.ui.tabs.findings.keys import KEYS, SCOPE_FILE
from sources.ui.tabs.findings.model import current_model, mark_stale, sort_rows, view_filters
from sources.ui.text import plural
from sources.ui.widgets.file_source import FileSource


# Editors known to accept `+<line> <path>` (ui/04 section 6.4).
LINE_EDITORS: frozenset[str] = frozenset({"vi", "vim", "nvim", "nano", "emacs", "micro", "kak", "hx"})

# Seconds between two stats of the open file (ui/04 UIK-19).
STAT_INTERVAL: float = 1.0

# Columns the splitter moves per key press (plan 17 section 6.2).
SPLITTER_STEP: int = 2

# Narrowest terminal that shows the panes side by side.
SIDE_BY_SIDE_WIDTH: int = 100


def editor_command(env: Any, path: Path, line: int) -> list[str] | None:
    """
        Command that opens a file in `$VISUAL`, else `$EDITOR`, split with `shlex.split` (never a shell); known
        editors get `+<line>`.

        Parameters
        ----------
        env : Any
            Environment.
        path : Path
            File.
        line : int
            Line.

        Returns
        ----------
        list[str] | None
            The command, None when neither variable is set.
    """
    value: str = (env.get("VISUAL") or env.get("EDITOR") or "").strip()
    if not value:
        return None
    command: list[str] = shlex.split(value)
    if not command:
        return None
    if Path(command[0]).name in LINE_EDITORS:
        return [*command, f"+{line}", str(path)]
    return [*command, str(path)]


class FileView(Vertical):
    """
        File screen of the Findings tab (ui/04 section 6): source with gutter, diagnostics of the file, why pane, fix
        preview, editor, change detection on disk.
        (Vertical -> FileView)

        Attributes
        ----------
        path : str | None
            Open file.
        rows : list[FindingRow]
            Diagnostics of the file kept by the minimum severity, in line order.
        selected : int
            Index in `rows` of the selected diagnostic.
        apply_filters : bool
            Whether the rows the Findings filters hide are left out (`a`).
        changed : bool
            Whether the file changed on disk since the report.
        deleted : bool
            Whether the file is gone.
    """

    BINDINGS = textual_bindings(keys_of(SCOPE_FILE, KEYS))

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
        self.path: str | None = None
        self.rows: list[FindingRow] = []
        self.selected: int = 0
        self.apply_filters: bool = False
        self.changed: bool = False
        self.deleted: bool = False
        self.search_text: str = ""
        self._state: tuple[int, int] | None = None
        self._timer: Timer | None = None
        self._side_width: int = 58
        self._problem: str | None = None
        self._run_number: int = 0

    @property
    def jccs(self) -> Any:
        """
            The JCCS application.

            Returns
            ----------
            Any
                The app.
        """
        return self.app

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield PlainText("", id="file-header")
        yield Banner("", "warning", id="file-banner")
        with Horizontal(id="file-panes"):
            yield FileSource(id="file-source")
            with Vertical(id="file-side"):
                yield PlainText("", id="file-diagnostics-title")
                yield OptionList(id="file-diagnostics")
                yield PlainText("", id="file-why")

    def on_mount(self) -> None:
        """
            Wire the source clicks.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#file-source", FileSource).on_line_click = self._line_clicked

    # ------------------------------------------------------------------ opening

    def open(self, path: str, line: int | None = None) -> bool:
        """
            Show a file (ui/04 section 6): refused with an ErrorModal when it is gone (E34) or unreadable (E36).

            Parameters
            ----------
            path : str
                File, relative to the root.
            line : int | None
                Line of the diagnostic to select.

            Returns
            ----------
            bool
                Whether the file is shown.
        """
        root: Path | None = self.jccs.session.root
        if root is None:
            return False
        target: Path = root / path
        if not target.exists():
            self.jccs.show_error(f"Cannot open {path}", "the file no longer exists.", "Press r to check again.")
            return False
        if not os.access(target, os.R_OK):
            self.jccs.show_error(f"Cannot read {path}", "permission denied.", "Give jccs read access, or exclude the file.")
            return False
        self.path = path
        self.changed = False
        self.deleted = False
        self._state = self.jccs.backend.check.file_state(root, path)
        self._run_number = self.jccs.session.run_number
        self._load(line)
        if self._timer is None:
            self._timer = self.set_interval(STAT_INTERVAL, self.check_disk)
        self.query_one("#file-diagnostics", OptionList).focus()
        return True

    def close(self) -> None:
        """
            Stop watching the file (back to the table).

            Returns
            ----------
            None
                Nothing.
        """
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.path = None

    def report_changed(self) -> bool:
        """
            A new report arrived: reload the file from it. A file that left the report (deleted or renamed, E35)
            closes the view.

            Returns
            ----------
            bool
                Whether the view stays open.
        """
        if self.path is None:
            return False
        report: Any = self.jccs.session.analysed
        if report is None or self.path not in report.project.files:
            return False
        root: Path = self.jccs.session.root
        self._state = self.jccs.backend.check.file_state(root, self.path)
        self.changed = False
        self.deleted = False
        self._run_number = self.jccs.session.run_number
        current: FindingRow | None = self.rows[self.selected] if self.rows else None
        self._load(current.line if current is not None else None)
        return True

    def _load(self, line: int | None) -> None:
        """
            Rows and source of the open file from the current report.

            Parameters
            ----------
            line : int | None
                Line of the diagnostic to select.

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        if model is None or self.path is None:
            return
        self.rows = sort_rows([row for row in model.shown if row.path == self.path], "location")
        text, problem = self.jccs.backend.check.source_text(self.jccs.session.analysed, self.path)
        self._problem = problem
        self._show_text(text, problem)
        self.selected = 0
        if line is not None:
            for position, row in enumerate(self.rows):
                if row.line >= line:
                    self.selected = position
                    break
        self._fill_list()
        self._select(self.selected)

    def _show_text(self, text: str | None, problem: str | None, *, stale: bool = False) -> None:
        """
            Put a text in the source pane with its markers.

            Parameters
            ----------
            text : str | None
                The text, None when it is not shown.
            problem : str | None
                Why it is not shown, or a note.
            stale : bool
                Whether the markers are stale.

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        new: frozenset[int] = model.since.new_indexes if model is not None and model.since.available else frozenset()
        markers: dict[int, tuple[str, bool, bool]] = {}
        rank: dict[str, int] = {"?": 0, "i": 1, "m": 2, "M": 3, "F": 4}
        for row in self.rows:
            letter: str = "?" if row.review else SEVERITY_LETTERS[row.severity]
            old: tuple[str, bool, bool] | None = markers.get(row.line)
            if old is not None and rank[old[0]] > rank[letter]:
                letter = old[0]
            markers[row.line] = (letter, (old is not None and old[1]) or row.safe_fix, (old is not None and old[2]) or row.index in new)
        message: str | None = None
        if text is None and problem is not None:
            message = self._not_shown(problem)
        self.query_one("#file-source", FileSource).show_source(text, markers, message=message, stale=stale)
        self._update_banner()

    def _not_shown(self, problem: str) -> str:
        """
            Text of the source pane when the file is not shown (ui/10 E31).

            Parameters
            ----------
            problem : str
                `binary content`, a skip reason...

            Returns
            ----------
            str
                The message.
        """
        return f"{self.path} is not shown: {problem}. Exclude it in Project > Configuration if it is not a source."

    # ------------------------------------------------------------------ drawing

    def _fill_list(self) -> None:
        """
            Fill the diagnostics list (tags `safe`, `new`, `filtered`).

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        new: frozenset[int] = model.since.new_indexes if model is not None and model.since.available else frozenset()
        filters: Any = view_filters(self.jccs)
        options: OptionList = self.query_one("#file-diagnostics", OptionList)
        options.clear_options()
        listed: list[FindingRow] = []
        for row in self.rows:
            filtered: bool = not filters.matches(row)
            if filtered and self.apply_filters:
                continue
            listed.append(row)
            tags: str = ("  safe" if row.safe_fix else "") + ("  new" if row.index in new else "") + ("  filtered" if filtered else "")
            options.add_option(Option(Text(f"{row.line}:{row.column:<5} {row.severity_label:<6} {row.code:<10} {row.message[:60]}{tags}"), id=str(row.index)))
        if not listed:
            options.add_option(Option("No finding in this file.", disabled=True))
        self.rows_listed = listed
        title: Static = self.query_one("#file-diagnostics-title", Static)
        title.update(f"Diagnostics  {len(listed)} of {len(self.rows)}  filters {'on' if self.apply_filters else 'off'}")
        self._update_header()

    def _update_header(self) -> None:
        """
            Header line: path, findings, safe fixes, selected line.

            Returns
            ----------
            None
                Nothing.
        """
        source: FileSource = self.query_one("#file-source", FileSource)
        safe: int = sum(1 for row in self.rows if row.safe_fix)
        position: str = f"line {source.cursor_line} of {len(source.lines)}" if source.lines else ""
        self.query_one("#file-header", Static).update(f"{self.path}  {plural(len(self.rows), 'finding')}  {safe} safe  {position}")

    def _update_banner(self) -> None:
        """
            Banner of the file: deleted (E35), changed (UIK-19), not UTF-8 (E30).

            Returns
            ----------
            None
                Nothing.
        """
        banner: Banner = self.query_one("#file-banner", Banner)
        if self.deleted:
            banner.show_text(f"{self.path} was deleted after run #{self._run_number}: its findings come from that run. Press r to check again.", "warning")
        elif self.changed:
            text: str = "File changed: a live run follows" if self.jccs.session.live else "File changed on disk since the last check: r re-runs it"
            banner.show_text(text, "warning")
        elif self._problem == "not valid UTF-8":
            banner.show_text(f"{self.path} is not valid UTF-8: it is shown with replacement characters (U+FFFD). Rules ran on the decoded text; save the file as UTF-8.", "warning")
        else:
            banner.show_text(None)

    def _select(self, position: int) -> None:
        """
            Select a diagnostic: source span, list highlight, why pane.

            Parameters
            ----------
            position : int
                Index in `rows_listed`.

            Returns
            ----------
            None
                Nothing.
        """
        listed: list[FindingRow] = getattr(self, "rows_listed", self.rows)
        why: Static = self.query_one("#file-why", Static)
        if not listed:
            why.update("")
            return
        position = max(0, min(position, len(listed) - 1))
        self.selected = position
        row: FindingRow = listed[position]
        self.query_one("#file-source", FileSource).select(row.line, row.column, row.end_column)
        options: OptionList = self.query_one("#file-diagnostics", OptionList)
        if options.highlighted != position:
            options.highlighted = position
        explanation: Any = self.jccs.backend.check.explanation(self.jccs.session.analysed, row.rule_id)
        text: Text = Text()
        text.append(f"Why  {row.rule_code} {row.title} ({row.rule_id})\n", style="bold")
        if explanation is not None:
            text.append((explanation.rationale or explanation.lead) + "\n")
            if explanation.advice:
                text.append(f"Advice: {explanation.advice}\n")
        text.append("Fix: safe fix, f previews it.\n" if row.safe_fix else "Fix: no safe fix.\n")
        text.append("E full explanation  y copy location")
        why.update(text)
        self._update_header()

    def selected_row(self) -> FindingRow | None:
        """
            Selected diagnostic.

            Returns
            ----------
            FindingRow | None
                The row.
        """
        listed: list[FindingRow] = getattr(self, "rows_listed", self.rows)
        return listed[self.selected] if listed and 0 <= self.selected < len(listed) else None

    # ------------------------------------------------------------------ disk changes

    def check_disk(self) -> None:
        """
            Once a second: compare `(st_mtime_ns, st_size)` with the one of the report (ui/04 UIK-19); a change
            re-reads the file in a `read` job.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if self.path is None or root is None or not self.display:
            return
        state: tuple[int, int] | None = self.jccs.backend.check.file_state(root, self.path)
        if state == self._state:
            return
        self._state = state
        if state is None:
            self.deleted = True
            self.changed = False
            mark_stale(self.jccs, STALE_FILES)
            self._update_banner()
            return
        self.changed = True
        mark_stale(self.jccs, STALE_FILES)
        path: str = self.path

        def done(job: Any) -> None:
            if self.path != path or not isinstance(job.result, tuple):
                return
            text, problem, _ = job.result
            if text is None and problem == "deleted":
                self.deleted = True
                self._update_banner()
                return
            self._show_text(text, problem if text is None else None, stale=True)
            self._select(self.selected)
        self.jccs.submit(JobSpec(JobKind.READ, f"Read {path}", (), self.jccs.backend.check.read_file_body(root, path), cwd=root, on_done=done))

    # ------------------------------------------------------------------ events

    def _line_clicked(self, line: int) -> None:
        """
            Click in the source: select the first diagnostic of the line.

            Parameters
            ----------
            line : int
                Line number.

            Returns
            ----------
            None
                Nothing.
        """
        listed: list[FindingRow] = getattr(self, "rows_listed", self.rows)
        for position, row in enumerate(listed):
            if row.line == line:
                self._select(position)
                return
        self._update_header()

    @on(OptionList.OptionHighlighted, "#file-diagnostics")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        """
            Follow the list highlight.

            Parameters
            ----------
            event : OptionList.OptionHighlighted
                The highlight.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if event.option_index != self.selected:
            self._select(event.option_index)

    @on(OptionList.OptionSelected, "#file-diagnostics")
    def _chosen(self, event: OptionList.OptionSelected) -> None:
        """
            `Enter` or a click on a diagnostic scrolls the source to it.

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
        self._select(event.option_index)

    # ------------------------------------------------------------------ actions

    def action_next_diagnostic(self) -> None:
        """
            `n`: next diagnostic.

            Returns
            ----------
            None
                Nothing.
        """
        self._select(self.selected + 1)

    def action_previous_diagnostic(self) -> None:
        """
            `N`: previous diagnostic.

            Returns
            ----------
            None
                Nothing.
        """
        self._select(self.selected - 1)

    def action_explain_selected(self) -> None:
        """
            `e`: Explain viewer of the selected code.

            Returns
            ----------
            None
                Nothing.
        """
        row: FindingRow | None = self.selected_row()
        self.jccs.open_explain(row.rule_code if row is not None else None)

    def action_fix_preview(self) -> None:
        """
            `f`: fix preview of the file (Fixes tab, ui/04 section 6.3); disabled for a deleted file.

            Returns
            ----------
            None
                Nothing.
        """
        if self.path is None:
            return
        if self.deleted:
            self.jccs.toast(f"{self.path} was deleted: nothing to fix.", "warning")
            return
        if not any(row.safe_fix for row in self.rows):
            self.jccs.toast(f"No safe fix in {self.path}.")
            return
        if self.changed:
            self.jccs.toast("Checking again before fixing: 1 file changed.")
            self.jccs.run_check()
            return
        actions.preview_file(self.jccs, self.path)

    def action_open_editor(self) -> None:
        """
            `o`: open the file in `$VISUAL` or `$EDITOR` at the line, the app suspended (ui/04 section 6.4); then a
            check runs unless live mode watches the files.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root
        if self.path is None or root is None:
            return
        row: FindingRow | None = self.selected_row()
        line: int = row.line if row is not None else self.query_one("#file-source", FileSource).cursor_line
        command: list[str] | None = editor_command(self.jccs.services.env, root / self.path, line)
        if command is None:
            self.jccs.show_error("Cannot open an editor", "Set $VISUAL or $EDITOR to open files from jccs ui.")
            return
        try:
            with self.jccs.suspend():
                subprocess.run(command, cwd=root, env=dict(self.jccs.services.env) or None, check=False)
        except FileNotFoundError as error:
            self.jccs.show_error(f"Cannot run {shlex.join(command)}", f"{error.strerror or error}.", "Check $VISUAL or $EDITOR.")
            return
        except Exception as error:
            self.jccs.show_error(f"Cannot run {shlex.join(command)}", f"{error}.", "Check $VISUAL or $EDITOR.")
            return
        if not self.jccs.session.live:
            self.jccs.run_check()

    def action_goto_line(self) -> None:
        """
            `Ctrl+G`: go to a line (InputModal).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import InputModal

        source: FileSource = self.query_one("#file-source", FileSource)
        total: int = len(source.lines)

        def valid(value: str) -> str | None:
            if not value.strip().isdigit() or not 1 <= int(value) <= max(1, total):
                return f"Enter a line from 1 to {max(1, total)}."
            return None

        def go(value: str | None) -> None:
            if value:
                source.select(int(value))
                self._update_header()
        self.jccs.push_screen(InputModal("Go to line", f"Line (1 to {max(1, total)})", "", validate=valid, confirm="Go"), go)

    def action_search(self) -> None:
        """
            `/`: search a text in the source; the next match after the cursor is selected.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import InputModal

        def go(value: str | None) -> None:
            if value:
                self.search_text = value
                self.next_match()
        self.jccs.push_screen(InputModal("Search in the source", "Text", self.search_text, confirm="Search"), go)

    def next_match(self) -> None:
        """
            Select the next line holding the search text (wraps).

            Returns
            ----------
            None
                Nothing.
        """
        source: FileSource = self.query_one("#file-source", FileSource)
        if not self.search_text or not source.lines:
            return
        needle: str = self.search_text.lower()
        total: int = len(source.lines)
        for step in range(1, total + 1):
            line: int = (source.cursor_line - 1 + step) % total + 1
            if needle in source.lines[line - 1].lower():
                column: int = source.lines[line - 1].lower().index(needle) + 1
                source.select(line, column, column + len(needle))
                self._update_header()
                return
        self.jccs.toast(f"No match for {self.search_text}.")

    def _neighbour(self, step: int) -> None:
        """
            `{`, `}`: previous or next file with findings, in the Findings order.

            Parameters
            ----------
            step : int
                -1 or +1.

            Returns
            ----------
            None
                Nothing.
        """
        pane: Any = self.jccs.pane("findings")
        files: list[str] = pane.files_in_order() if hasattr(pane, "files_in_order") else []
        if self.path is None or not files:
            return
        index: int = files.index(self.path) + step if self.path in files else 0
        if 0 <= index < len(files):
            self.open(files[index])
        else:
            self.jccs.toast("No other file with findings in that direction.")

    def action_previous_file(self) -> None:
        """
            `{`: previous file with findings.

            Returns
            ----------
            None
                Nothing.
        """
        self._neighbour(-1)

    def action_next_file(self) -> None:
        """
            `}`: next file with findings.

            Returns
            ----------
            None
                Nothing.
        """
        self._neighbour(1)

    def action_apply_filters(self) -> None:
        """
            `a`: hide the rows the Findings filters hide (ui/04 section 6.2).

            Returns
            ----------
            None
                Nothing.
        """
        self.apply_filters = not self.apply_filters
        self._fill_list()
        self._select(0)

    def action_copy_location(self) -> None:
        """
            `y`: copy `path:line:col`.

            Returns
            ----------
            None
                Nothing.
        """
        row: FindingRow | None = self.selected_row()
        if row is not None:
            self.jccs.copy(row.location)

    def action_copy_line(self) -> None:
        """
            `Y`: copy the selected source line, whole.

            Returns
            ----------
            None
                Nothing.
        """
        source: FileSource = self.query_one("#file-source", FileSource)
        self.jccs.copy(source.line_text(source.cursor_line), f"line {source.cursor_line}")

    def action_menu(self) -> None:
        """
            `.`: context menu of the selected diagnostic.

            Returns
            ----------
            None
                Nothing.
        """
        row: FindingRow | None = self.selected_row()
        if row is None or self.path is None:
            return
        pane: Any = self.jccs.pane("findings")
        entries: list[MenuEntry] = [
            MenuEntry("Fix this", (lambda: actions.fix_rows(self.jccs, [row])) if row.safe_fix and not self.deleted else None,
                      "" if row.safe_fix else "no safe fix", "f"),
            MenuEntry("Explain", self.action_explain_selected, key="e"),
            MenuEntry("Copy location", self.action_copy_location, key="y"),
            MenuEntry("Disable this rule for this file", lambda: actions.disable_rules_for_files(self.jccs, [row])),
            MenuEntry("Check only this file", lambda: pane.check_only_files([self.path or ""]) if hasattr(pane, "check_only_files") else None),
        ]
        self.jccs.open_menu(row.location, entries)

    def action_splitter_left(self) -> None:
        """
            `Ctrl+Left`: widen the side pane.

            Returns
            ----------
            None
                Nothing.
        """
        self._side_width = min(100, self._side_width + SPLITTER_STEP)
        self.query_one("#file-side").styles.width = self._side_width

    def action_splitter_right(self) -> None:
        """
            `Ctrl+Right`: narrow the side pane.

            Returns
            ----------
            None
                Nothing.
        """
        self._side_width = max(20, self._side_width - SPLITTER_STEP)
        self.query_one("#file-side").styles.width = self._side_width

    def action_cycle_pane(self) -> None:
        """
            `Tab`: source, diagnostics (and back).

            Returns
            ----------
            None
                Nothing.
        """
        source: FileSource = self.query_one("#file-source", FileSource)
        options: OptionList = self.query_one("#file-diagnostics", OptionList)
        (options if source.has_focus else source).focus()

    def on_resize(self) -> None:
        """
            Side by side from 100 columns, stacked below (ui/04 section 6).

            Returns
            ----------
            None
                Nothing.
        """
        self.set_class(self.app.size.width < SIDE_BY_SIDE_WIDTH, "-stacked")
