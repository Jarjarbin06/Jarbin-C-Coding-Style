from dataclasses import replace
from typing import Any, ClassVar

from rich.text import Text
from textual import events, on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import ContentSwitcher, DataTable, Input, Select, Static

from sources.constants import (
    EXTRA_PENDING_EXPORT,
    FINDINGS_COLUMNS,
    FINDINGS_SORT_COLUMNS,
    FIX_FILTERS,
    GROUP_MODES,
    SEVERITY_NAMES_ASCENDING,
)
from sources.ui.widgets.check_tile import PlainText
from sources.ui.backend.addons import no_language_banner
from sources.ui.backend.check import FindingRow, ReportModel, group_rows, natural_key, rank_groups
from sources.ui.keymap import keys_of
from sources.ui.run_settings import RunSettings, current
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.findings import actions
from sources.ui.tabs.findings.file_view import FileView
from sources.ui.tabs.findings.keys import KEYS
from sources.ui.tabs.findings.model import (
    ViewFilters,
    candidate_rows,
    current_model,
    filter_rows,
    set_view_filters,
    sort_rows,
    stale_reasons,
    update_settings,
    view_filters,
)
from sources.ui.text import plural
from sources.ui.widgets.check_tile import CheckTile


# Re-filter delay after the last keystroke in a filter field (plan 17 section 5.3).
FILTER_DELAY: float = 0.15

# Width under which the optional columns are dropped, in drop order (ui/04 section 5.1).
NARROW_WIDTH: int = 110

# Value and label of the Language Select for every language (ui/04 section 5.2).
LANGUAGE_ALL: str = "all"
LANGUAGE_ALL_LABEL: str = "lang: all"

# Fixed widths of the table columns (the message takes the rest).
COLUMN_WIDTHS: dict[str, int] = {"mark": 2, "live": 4, "sev": 6, "code": 14, "location": 24, "fix": 4, "new": 3, "cnt": 3, "rule": 28, "category": 14, "language": 8}

# Key of the fingerprints new in the latest live run (Live column, ui/05).
EXTRA_LIVE_NEW: str = "live.new"

# Severity toggles: (key of the widget, severity, label).
SEVERITY_TOGGLES: tuple[tuple[str, str, str], ...] = (("fatal", "fatal", "F"), ("major", "major", "M"), ("minor", "minor", "W"), ("info", "info", "i"))


class FindingsTable(DataTable[Any]):
    """
        Table of the Findings tab: list keys (`j`, `k`, `g`, `G`, `Ctrl+D`, `Ctrl+U`), modifier clicks for marks,
        double-click to open, `Left` and `Right` fold and unfold groups.
        (DataTable -> FindingsTable)

        Attributes
        ----------
        clicked : bool
            Whether the last selection came from a mouse click (the pane ignores it; `RowClicked` carries it).
    """

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("g", "scroll_top", "First row", show=False),
        Binding("G", "scroll_bottom", "Last row", show=False),
        Binding("ctrl+d", "half_page(1)", "Half page down", show=False),
        Binding("ctrl+u", "half_page(-1)", "Half page up", show=False),
    ]

    class RowClicked(Message):
        """
            A click on a row (ui/04 section 5.9 mouse gestures).
            (Message -> RowClicked)

            Attributes
            ----------
            row_key : str
                Key of the row.
            column : int
                Column clicked.
            chain : int
                Click count (2 for a double-click).
            ctrl : bool
                Ctrl held.
            shift : bool
                Shift held.
        """

        def __init__(self, table: "FindingsTable", row_key: str, column: int, chain: int, ctrl: bool, shift: bool) -> None:
            """
                Create the message.

                Parameters
                ----------
                table : FindingsTable
                    The table.
                row_key : str
                    Key of the row.
                column : int
                    Column clicked.
                chain : int
                    Click count.
                ctrl : bool
                    Ctrl held.
                shift : bool
                    Shift held.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.table: FindingsTable = table
            self.row_key: str = row_key
            self.column: int = column
            self.chain: int = chain
            self.ctrl: bool = ctrl
            self.shift: bool = shift

        @property
        def control(self) -> "FindingsTable":
            """
                The table (for `on` selectors).

                Returns
                ----------
                FindingsTable
                    The table.
            """
            return self.table

    def __init__(self, **kwargs: Any) -> None:
        """
            Create the table.

            Parameters
            ----------
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(cursor_type="row", zebra_stripes=False, **kwargs)
        self.clicked: bool = False
        self.on_fold: Any = None

    async def _on_click(self, event: events.Click) -> None:
        """
            Clicks: the table moves its cursor, then the pane gets a RowClicked message.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        meta: Any = event.style.meta
        self.clicked = True
        await super()._on_click(event)
        if "row" in meta and meta["row"] >= 0 and meta["row"] < self.row_count:
            row_key: Any = self.ordered_rows[meta["row"]].key
            self.post_message(self.RowClicked(self, str(row_key.value), int(meta.get("column", 0)), event.chain, event.ctrl, event.shift))

    def action_select_cursor(self) -> None:
        """
            `Enter`: a keyboard selection.

            Returns
            ----------
            None
                Nothing.
        """
        self.clicked = False
        super().action_select_cursor()

    def action_half_page(self, direction: int) -> None:
        """
            `Ctrl+D`, `Ctrl+U`: half a page.

            Parameters
            ----------
            direction : int
                +1 down, -1 up.

            Returns
            ----------
            None
                Nothing.
        """
        step: int = max(1, self.size.height // 2)
        self.move_cursor(row=max(0, min(self.row_count - 1, self.cursor_row + direction * step)))

    def action_cursor_left(self) -> None:
        """
            `Left`: fold the group of the selected row (grouped table).

            Returns
            ----------
            None
                Nothing.
        """
        if self.on_fold is not None:
            self.on_fold(False)

    def action_cursor_right(self) -> None:
        """
            `Right`: unfold the group of the selected row.

            Returns
            ----------
            None
                Nothing.
        """
        if self.on_fold is not None:
            self.on_fold(True)


class Pane(TabPane):
    """
        Findings tab (ui/04 section 5): filter bar, table (flat or grouped), detail line, summary view, File screen
        (section 6) and export dialog (section 5.10).
        (TabPane -> Pane)
    """

    LAZY: ClassVar[bool] = True

    BINDINGS = textual_bindings(keys_of("findings", KEYS))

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
        self.view: str = "table"
        self.sort_column: str = "sev"
        self.sort_reverse: bool = False
        self.folded: set[str] = set()
        self.marked: set[int] = set()
        self._last_marked: int | None = None
        self.listed: list[FindingRow] = []
        self.entries: list[tuple[str, Any]] = []
        self.hidden_columns: set[str] = default_hidden()
        self._timer: Timer | None = None
        self._groups_hidden: int = 0
        self._summary_rules: list[str] = []
        self._summary_files: list[str] = []
        self._language_options: list[tuple[str, str]] = [(LANGUAGE_ALL_LABEL, LANGUAGE_ALL)]

    # ------------------------------------------------------------------ layout

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="findings-filters", classes="findings-bar"):
            for key, _, label in SEVERITY_TOGGLES:
                yield CheckTile(label, id=f"toggle-{key}", classes="findings-toggle")
            yield CheckTile("review", id="toggle-review", classes="findings-toggle")
            yield CheckTile("suppressed", id="toggle-suppressed", classes="findings-toggle")
            yield CheckTile("known", id="toggle-known", classes="findings-toggle")
            yield CheckTile("min: info", id="findings-min", classes="findings-toggle")
            yield Input(placeholder="rule", id="filter-rule", classes="findings-field")
            yield Input(placeholder="category", id="filter-category", classes="findings-field")
            yield Input(placeholder="path", id="filter-path", classes="findings-field")
            yield CheckTile("fix: any", id="filter-fix", classes="findings-toggle")
            yield Select([(LANGUAGE_ALL_LABEL, LANGUAGE_ALL)], value=LANGUAGE_ALL, allow_blank=False, id="filter-language", compact=True,
                         classes="findings-select")
            yield Input(placeholder="search", id="filter-search", classes="findings-field -search")
        with Horizontal(id="findings-options", classes="findings-bar"):
            yield CheckTile("group: flat", id="findings-group", classes="findings-toggle")
            yield CheckTile("top: -", id="findings-top", classes="findings-toggle")
            yield CheckTile("[ ] new since last", id="findings-new", classes="findings-toggle")
            yield PlainText("", id="findings-marked")
        yield Banner("", "information", id="findings-since")
        yield Banner("", "warning", id="findings-stale")
        with ContentSwitcher(id="findings-views", initial="view-table"):
            with Vertical(id="view-table"):
                yield FindingsTable(id="findings-table")
                yield PlainText("", id="findings-empty", classes="empty-state")
                yield PlainText("", id="findings-count")
            with VerticalScroll(id="view-summary"):
                yield PlainText("", id="summary-totals")
                yield FindingsTable(id="summary-rules")
                yield FindingsTable(id="summary-files")
            yield FileView(id="view-file")
        yield PlainText("", id="findings-detail")

    def on_mount(self) -> None:
        """
            Wire the toggles and draw.

            Returns
            ----------
            None
                Nothing.
        """
        for key, severity, _ in SEVERITY_TOGGLES:
            self.query_one(f"#toggle-{key}", CheckTile).set_action(lambda severity=severity: self.toggle_severity(severity))
        self.query_one("#toggle-review", CheckTile).set_action(self.action_toggle_review)
        self.query_one("#toggle-suppressed", CheckTile).set_action(self.action_toggle_suppressed)
        self.query_one("#toggle-known", CheckTile).set_action(self.action_toggle_known)
        self.query_one("#findings-min", CheckTile).set_action(self._choose_min)
        self.query_one("#filter-fix", CheckTile).set_action(self._cycle_fix)
        self.query_one("#findings-group", CheckTile).set_action(self._choose_group)
        self.query_one("#findings-top", CheckTile).set_action(self.action_set_top)
        self.query_one("#findings-new", CheckTile).set_action(self.action_toggle_new)
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        table.on_fold = self._fold_selected
        self.reload_view()

    def default_focus(self) -> Widget | None:
        """
            Default focus: the table (ui/04 section 5).

            Returns
            ----------
            Widget | None
                The table.
        """
        return self.query_one("#findings-table", FindingsTable)

    # ------------------------------------------------------------------ session

    def on_session_event(self, event: str) -> None:
        """
            Follow the session: a new report rebuilds the table (and the open file), a project change resets the
            view, run settings re-filter at once (display fields).

            Parameters
            ----------
            event : str
                Session event.

            Returns
            ----------
            None
                Nothing.
        """
        if event == "project":
            self.marked.clear()
            self.folded.clear()
            set_view_filters(self.jccs, ViewFilters())
            self.view = "table"
            if self.is_mounted:
                self.query_one("#view-file", FileView).close()
                self.query_one("#findings-views", ContentSwitcher).current = "view-table"
                self._restore_columns()
        if event == "report":
            model: ReportModel | None = current_model(self.jccs)
            if model is not None:
                kept: set[int] = {row.index for row in model.rows}
                self.marked &= kept
            if self.view == "file" and self.is_mounted and not self.query_one("#view-file", FileView).report_changed():
                self.show_table()
            pending: Any = self.jccs.session.extra.pop(EXTRA_PENDING_EXPORT, None)
            if pending is not None:
                from sources.ui.tabs.findings.export import submit_export

                submit_export(self.jccs, pending)
        if self.is_mounted and event in ("project", "report", "run-settings", "check-started", "check-failed", "config", "live"):
            self.reload_view()

    def on_tab_shown(self) -> None:
        """
            Redraw when shown.

            Returns
            ----------
            None
                Nothing.
        """
        self.reload_view()

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette entries: `Export report`, and `Open file:` for every file with findings (built lazily, E29).

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        entries: list[PaletteEntry] = [PaletteEntry("Export report", lambda: actions.open_export(self.jccs), "key X")]
        model: ReportModel | None = current_model(self.jccs)
        if model is not None:
            for path in sorted({row.path for row in model.shown}, key=natural_key):
                entries.append(PaletteEntry(f"Open file: {path}", lambda path=path: actions.open_file(self.jccs, path), "File screen"))
        return entries

    def unsaved_changes(self) -> int:
        """
            Nothing of the Findings tab is unsaved.

            Returns
            ----------
            int
                0.
        """
        return 0

    def go_back(self) -> bool:
        """
            `q`, `Escape`: close the File screen or the summary view, then clear the marks (ui/04 section 5.8).

            Returns
            ----------
            bool
                Whether the pane handled it.
        """
        if self.view == "file":
            self.show_table()
            return True
        if self.view == "summary":
            update_settings(self.jccs, summary_only=False)
            return True
        if self.marked:
            self.marked.clear()
            self.reload_view()
            return True
        return False

    def selected_code(self) -> str | None:
        """
            Code of the selected row (global `E`): the File screen diagnostic, the table row, or the first marked row.

            Returns
            ----------
            str | None
                The rule code, None without a selection.
        """
        if self.view == "file":
            row: FindingRow | None = self.query_one("#view-file", FileView).selected_row()
            return row.rule_code if row is not None else None
        selected: FindingRow | None = self.cursor_row()
        if selected is not None:
            return selected.rule_code
        marked: list[FindingRow] = self.marked_rows()
        return marked[0].rule_code if marked else None

    # ------------------------------------------------------------------ public helpers

    def shown_indexes(self) -> list[int]:
        """
            Analysed indexes of the rows the table lists (export `Rows shown`).

            Returns
            ----------
            list[int]
                The indexes.
        """
        return [row.index for row in self.listed]

    def marked_indexes(self) -> list[int]:
        """
            Analysed indexes of the marked rows (export `Marked rows`).

            Returns
            ----------
            list[int]
                The indexes.
        """
        return sorted(self.marked)

    def marked_rows(self) -> list[FindingRow]:
        """
            Marked rows.

            Returns
            ----------
            list[FindingRow]
                The rows.
        """
        model: ReportModel | None = current_model(self.jccs)
        if model is None:
            return []
        return [row for row in model.rows if row.index in self.marked]

    def files_in_order(self) -> list[str]:
        """
            Files with findings in the order of the table (`{`, `}` of the File screen).

            Returns
            ----------
            list[str]
                The files.
        """
        files: list[str] = []
        for row in self.listed or (current_model(self.jccs).shown if current_model(self.jccs) else []):
            if row.path not in files:
                files.append(row.path)
        return files

    def cursor_row(self) -> FindingRow | None:
        """
            Finding row under the table cursor.

            Returns
            ----------
            FindingRow | None
                The row, None on a group header or an empty table.
        """
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        if not self.entries or not 0 <= table.cursor_row < len(self.entries):
            return None
        kind, value = self.entries[table.cursor_row]
        return value if kind == "row" else None

    def show_table(self) -> None:
        """
            Show the table view (closes the File screen).

            Returns
            ----------
            None
                Nothing.
        """
        file_view: FileView = self.query_one("#view-file", FileView)
        file_view.close()
        self.view = "table"
        self.query_one("#findings-views", ContentSwitcher).current = "view-table"
        self.reload_view()
        self.query_one("#findings-table", FindingsTable).focus()

    def open_file(self, path: str, line: int | None = None) -> None:
        """
            Show the File screen of a file (ui/04 section 6).

            Parameters
            ----------
            path : str
                File.
            line : int | None
                Line to select.

            Returns
            ----------
            None
                Nothing.
        """
        file_view: FileView = self.query_one("#view-file", FileView)
        self.query_one("#findings-views", ContentSwitcher).current = "view-file"
        if not file_view.open(path, line):
            self.query_one("#findings-views", ContentSwitcher).current = "view-table"
            return
        self.view = "file"
        self._update_detail()

    def check_only_files(self, paths: list[str]) -> None:
        """
            `Check only this file` / `Check only these files`: scope `Paths`, then a run (ui/04 section 3.1).

            Parameters
            ----------
            paths : list[str]
                Files.

            Returns
            ----------
            None
                Nothing.
        """
        update_settings(self.jccs, scope="paths", paths=tuple(sorted(set(paths), key=natural_key)))
        self.jccs.run_check()

    def check_only_rules(self, rows: list[FindingRow]) -> None:
        """
            `Check only this rule`: `Only these rules` set to the rules of some rows, then a run (ui/04 section 3.3).

            Parameters
            ----------
            rows : list[FindingRow]
                Rows.

            Returns
            ----------
            None
                Nothing.
        """
        pairs: list[str] = []
        for row in rows:
            if row.internal or "/" not in row.rule_id:
                continue
            if row.rule_id not in pairs:
                pairs.append(row.rule_id)
        if not pairs:
            self.jccs.toast("Internal codes are not rules: nothing to select.", "warning")
            return
        update_settings(self.jccs, only=tuple(pairs))
        self.jccs.run_check()

    # ------------------------------------------------------------------ drawing

    def reload_view(self) -> None:
        """
            Rebuild the filter bar, the table or the summary, the count and the detail line from the session.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        settings: RunSettings = current(self.jccs.session)
        model: ReportModel | None = current_model(self.jccs)
        if self.view != "file":
            self.view = "summary" if settings.summary_only and model is not None else "table"
            self.query_one("#findings-views", ContentSwitcher).current = "view-summary" if self.view == "summary" else "view-table"
        self._update_bar(settings, model)
        self._update_suggesters(model)
        self._update_banners(settings, model)
        if self.view == "summary" and model is not None:
            self._fill_summary(model)
        else:
            self._fill_table(settings, model)
        self._update_detail()

    def _update_suggesters(self, model: ReportModel | None) -> None:
        """
            Completion of the rule and category fields from the catalog of the report (plan 17 section 5.3).

            Parameters
            ----------
            model : ReportModel | None
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        from textual.suggester import SuggestFromList

        if model is None or getattr(self, "_suggested", None) is model:
            return
        self._suggested = model
        entries: list[Any] = self.jccs.backend.check.catalog(self.jccs.session.analysed)
        codes: list[str] = sorted({entry.code for entry in entries} | {entry.rule_id for entry in entries})
        self.query_one("#filter-rule", Input).suggester = SuggestFromList(codes, case_sensitive=False)
        self.query_one("#filter-category", Input).suggester = SuggestFromList(sorted({entry.category for entry in entries}), case_sensitive=False)

    def _update_bar(self, settings: RunSettings, model: ReportModel | None) -> None:
        """
            Filter bar: toggles, minimum severity, fix filter, group, top, since-last, marks.

            Parameters
            ----------
            settings : RunSettings
                Run settings.
            model : ReportModel | None
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        symbols: Any = self.jccs.symbols
        filters: ViewFilters = view_filters(self.jccs)
        for key, severity, label in SEVERITY_TOGGLES:
            active: bool = severity in filters.severities
            self.query_one(f"#toggle-{key}", CheckTile).update(f"{symbols['checked'] if active else symbols['unchecked']}{label}")
        self.query_one("#toggle-review", CheckTile).update(f"{symbols['checked'] if filters.review else symbols['unchecked']}review")
        suppressed: CheckTile = self.query_one("#toggle-suppressed", CheckTile)
        hidden_count: int = len(model.suppressed) if model is not None else 0
        suppressed.update(f"{symbols['checked'] if filters.suppressed else symbols['unchecked']}suppressed {hidden_count}")
        suppressed.display = bool(hidden_count) or filters.suppressed
        suppressed.tooltip = "Also list the findings inline jccs: directives suppress; they never count (u)"
        known: CheckTile = self.query_one("#toggle-known", CheckTile)
        known_count: int = len(model.known) if model is not None else 0
        known.update(f"{symbols['checked'] if filters.known else symbols['unchecked']}known {known_count}")
        known.display = bool(known_count) or filters.known
        known.tooltip = f"Also list the known findings the baseline {model.baseline if model is not None else ''} hides; they never count (K)"
        self.query_one("#findings-min", CheckTile).update(f"min: {settings.min_severity}")
        self.query_one("#filter-fix", CheckTile).update(f"fix: {filters.fix}")
        language: Select[str] = self.query_one("#filter-language", Select)
        languages: tuple[str, ...] = tuple(model.languages) if model is not None else ()
        language.display = bool(languages)
        options: list[tuple[str, str]] = [(LANGUAGE_ALL_LABEL, LANGUAGE_ALL), *((f"lang: {name}", name) for name in languages)]
        wanted: str = filters.language if filters.language in languages else LANGUAGE_ALL
        with language.prevent(Select.Changed):
            if self._language_options != options:
                self._language_options = options
                language.set_options(options)
            if language.value != wanted:
                language.value = wanted
        language.tooltip = "Keep the findings of one language (addons)"
        for name, value in (("rule", filters.rules), ("category", filters.category), ("path", filters.path), ("search", filters.search)):
            field: Input = self.query_one(f"#filter-{name}", Input)
            if field.value != value and not field.has_focus:
                field.value = value
        self.query_one("#findings-group", CheckTile).update(f"group: {settings.group_by}")
        top: CheckTile = self.query_one("#findings-top", CheckTile)
        top.update(f"top: {settings.top if settings.top is not None else '-'}")
        top.tooltip = "Top needs a group mode" if settings.group_by == "flat" else "Keep the N largest groups (t)"
        top.set_class(settings.group_by == "flat", "-disabled")
        new: CheckTile = self.query_one("#findings-new", CheckTile)
        reference: str = ""
        if model is not None and model.since.available:
            reference = f" (run #{model.since.run_id})"
        new.update(f"{symbols['checked'] if settings.since_last else symbols['unchecked']} new since last{reference}")
        disabled: str | None = self._new_disabled(model)
        new.set_class(disabled is not None, "-disabled")
        new.tooltip = disabled or "Keep the findings new since the last recorded full run (n)"
        self.query_one("#findings-marked", Static).update(f"{len(self.marked)} marked" if self.marked else "")

    def _new_disabled(self, model: ReportModel | None) -> str | None:
        """
            Why the since-last toggle is disabled (ui/10 E50, E52).

            Parameters
            ----------
            model : ReportModel | None
                The model.

            Returns
            ----------
            str | None
                The reason, None when it can be used.
        """
        if model is None:
            return "Run the check first."
        if model.since.available:
            return None
        if model.since.problem:
            return f"Cannot read the last full run: {model.since.problem}"
        return "No previous full run to compare with: UI checks are not recorded. Run a check with Record in history on (R), or jccs check."

    def _update_banners(self, settings: RunSettings, model: ReportModel | None) -> None:
        """
            Since-last banner (ui/04 section 5.4) and stale or error banner (section 8).

            Parameters
            ----------
            settings : RunSettings
                Run settings.
            model : ReportModel | None
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        since_text: str | None = None
        if settings.since_last and model is not None:
            since_text = since_banner(model)
        self.query_one("#findings-since", Banner).show_text(since_text, "information")
        session: Any = self.jccs.session
        text: str | None = None
        severity: str = "warning"
        if session.config_error is not None:
            text, severity = f"Invalid configuration: {session.config_error} Open Project > Configuration (7).", "error"
        elif no_language_banner(session.check_error) is not None:
            text, severity = no_language_banner(session.check_error), "error"
        elif session.check_error is not None and model is not None:
            text, severity = f"Check failed: {session.check_error.splitlines()[0] if session.check_error else ''} The previous report is shown. J shows the log.", "error"
        else:
            reasons: list[str] = stale_reasons(self.jccs)
            if reasons and model is not None:
                text = f"The report predates the last changes ({', '.join(reasons)}): press r to run the check again."
        self.query_one("#findings-stale", Banner).show_text(text, severity)

    def _columns(self) -> list[str]:
        """
            Columns shown: the defaults and the ones the user chose, minus the optional ones dropped on a narrow
            terminal (ui/04 section 5.1); `Live` only in live mode.

            Returns
            ----------
            list[str]
                Column ids.
        """
        shown: list[str] = [name for name, _, _, _ in FINDINGS_COLUMNS if name not in self.hidden_columns]
        if not self.jccs.session.live and "live" in shown:
            shown.remove("live")
        model: ReportModel | None = current_model(self.jccs)
        if "language" in shown and not (model is not None and model.languages):
            shown.remove("language")
        width: int = self.jccs.size.width
        if width < NARROW_WIDTH:
            for name, _, _, order in sorted(FINDINGS_COLUMNS, key=lambda column: -column[3]):
                if order and name in shown and width < NARROW_WIDTH:
                    shown.remove(name)
                    width += COLUMN_WIDTHS.get(name, 4) + 2
                    if width >= NARROW_WIDTH:
                        break
        return shown

    def _fill_table(self, settings: RunSettings, model: ReportModel | None) -> None:
        """
            Rebuild the table: flat sortable rows, or groups with folding and `top` (ui/04 section 5.5).

            Parameters
            ----------
            settings : RunSettings
                Run settings.
            model : ReportModel | None
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        empty: Static = self.query_one("#findings-empty", Static)
        count: Static = self.query_one("#findings-count", Static)
        previous: FindingRow | None = self.cursor_row()
        previous_entry: tuple[str, Any] | None = self.entries[table.cursor_row] if self.entries and 0 <= table.cursor_row < len(self.entries) else None
        table.clear(columns=True)
        self.entries = []
        self.listed = []
        if model is None:
            running: bool = self.jccs.session.running
            empty.update(f"{self.jccs.symbols['spinner'][0]} Running the first check..." if running else "Not checked yet: press r to run the check.")
            empty.display = True
            table.display = False
            count.update("")
            return
        symbols: Any = self.jccs.symbols
        columns: list[str] = self._columns()
        titles: dict[str, str] = {name: title for name, title, _, _ in FINDINGS_COLUMNS}
        fixed: int = sum(COLUMN_WIDTHS.get(name, 4) + 2 for name in columns if name != "message")
        message_width: int = max(20, self.jccs.size.width - fixed - 6)
        for name in columns:
            label: str = titles[name]
            if name == self.sort_column and settings.group_by == "flat":
                label += symbols["sort_descending"] if self.sort_reverse else symbols["sort_ascending"]
            table.add_column(label, key=name, width=message_width if name == "message" else COLUMN_WIDTHS.get(name, 4))
        filters: ViewFilters = view_filters(self.jccs)
        new: frozenset[int] = model.since.new_indexes if model.since.available else frozenset()
        live: Any = self.jccs.session.extra.get(EXTRA_LIVE_NEW) or set()
        candidates: tuple[FindingRow, ...] = candidate_rows(model, filters)
        listed: list[FindingRow] = filter_rows(candidates, filters, new_only=settings.since_last and model.since.available, new_indexes=new)
        if self.jccs.session.extra.get("live.filter"):
            listed = [row for row in listed if row.fingerprint in live]
        listed = sort_rows(listed, self.sort_column, self.sort_reverse, new)
        self.listed = listed

        def cells(row: FindingRow) -> list[Any]:
            values: dict[str, Any] = {
                "mark": "m" if row.index in self.marked else "",
                "live": "new" if row.fingerprint in live else "",
                "sev": Text(row.severity_label, style="dim strike" if row.suppression is not None else "dim italic" if row.known
                            else "bold" if row.severity in ("fatal", "major") and not row.review else ""),
                "code": row.code, "location": row.location, "message": row.message,
                "fix": "safe" if row.safe_fix else "", "new": "known" if row.known else "new" if row.index in new else "",
                "cnt": "yes" if row.counted else "", "rule": row.rule_id, "category": row.category, "language": row.language,
            }
            return [Text(value) if isinstance(value, str) else value for value in (values[name] for name in columns)]

        if settings.group_by == "flat":
            for row in listed:
                table.add_row(*cells(row), key=f"r{row.index}")
                self.entries.append(("row", row))
            self._groups_hidden = 0
        else:
            groups = group_rows(listed, settings.group_by)
            kept, hidden = rank_groups(groups, settings.top)
            self._groups_hidden = hidden
            for key, label, rows in kept:
                folded: bool = key in self.folded
                counted: str = " counted" if rows and all(row.counted for row in rows) else ""
                marker: str = symbols["expand"] if folded else symbols["collapse"]
                header: list[Any] = [Text("")] * len(columns)
                header[header_column(columns)] = Text(f"{marker} {label} ({len(rows)}{counted})", style="bold")
                table.add_row(*header, key=f"g{key}")
                self.entries.append(("group", key))
                if folded:
                    continue
                for row in rows:
                    table.add_row(*cells(row), key=f"r{row.index}")
                    self.entries.append(("row", row))
            if hidden:
                noun: str = {"file": "files", "rule": "rules", "severity": "severities"}[settings.group_by]
                more: list[Any] = [Text("")] * len(columns)
                more[header_column(columns)] = Text(f"... {hidden} more {noun} hidden (top {settings.top})")
                table.add_row(*more, key="more")
                self.entries.append(("more", None))
        if not listed:
            empty.update(self._empty_text(model))
            empty.display = True
            table.display = False
        else:
            empty.display = False
            table.display = True
        self._restore_cursor(table, previous, previous_entry)
        filtered: int = len(candidates) - len(listed)
        stale: str = " (stale)" if stale_reasons(self.jccs) else ""
        count.update(f"{len(listed)} of {len(model.rows)} shown  {model.hidden} hidden below {model.min_severity}  {filtered} filtered{stale}")

    def _empty_text(self, model: ReportModel) -> str:
        """
            Empty state of the table (ui/04 section 8, ui/10 E49).

            Parameters
            ----------
            model : ReportModel
                The model.

            Returns
            ----------
            str
                The text.
        """
        if not model.files_analysed:
            return "No file analysed. Check the scope and the include globs (R)."
        if not model.rows:
            return "No finding. The project passes."
        return "No finding matches the filters. x clears them."

    def _restore_cursor(self, table: FindingsTable, previous: FindingRow | None, entry: tuple[str, Any] | None) -> None:
        """
            Keep the cursor on the same row (or group) after a rebuild.

            Parameters
            ----------
            table : FindingsTable
                The table.
            previous : FindingRow | None
                Row selected before.
            entry : tuple[str, Any] | None
                Entry selected before.

            Returns
            ----------
            None
                Nothing.
        """
        target: int = 0
        for position, (kind, value) in enumerate(self.entries):
            if previous is not None and kind == "row" and value.index == previous.index:
                target = position
                break
            if entry is not None and kind == entry[0] == "group" and value == entry[1]:
                target = position
                break
        if self.entries:
            table.move_cursor(row=target, animate=False)

    def _fill_summary(self, model: ReportModel) -> None:
        """
            Summary view (ui/04 section 5.7): totals per severity, review items, files, then a per-rule and a per-file
            table.

            Parameters
            ----------
            model : ReportModel
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        findings: list[FindingRow] = [row for row in model.shown if not row.review]
        review: list[FindingRow] = [row for row in model.shown if row.review]
        lines: list[str] = ["Severity   shown  counted  hidden"]
        for level in reversed(SEVERITY_NAMES_ASCENDING):
            shown: int = sum(1 for row in findings if row.severity == level)
            counted: int = sum(1 for row in findings if row.severity == level and row.counted)
            hidden: int = sum(1 for row in model.rows if row.severity == level and not row.review) - shown
            lines.append(f"{level:<10} {shown:>5}  {counted:>7}  {hidden:>6}")
        manual: int = sum(1 for row in review if row.manual)
        lines.append(f"Review items: {len(review)} ({manual} manual, {len(review) - manual} heuristic)")
        lines.append(f"Files: {len(model.files_analysed)} analysed, {len(model.files_skipped)} skipped")
        lines.append(f"{'PASSED' if model.passed else 'FAILED'}: {model.reason}")
        lines.append("= or Esc returns to the table; Enter on a row filters the table on it.")
        self.query_one("#summary-totals", Static).update("\n".join(lines))
        rank: dict[str, int] = {level: position for position, level in enumerate(SEVERITY_NAMES_ASCENDING)}
        per_rule: dict[str, list[FindingRow]] = {}
        per_file: dict[str, list[FindingRow]] = {}
        for row in findings:
            per_rule.setdefault(row.rule_id, []).append(row)
            per_file.setdefault(row.path, []).append(row)
        rules: FindingsTable = self.query_one("#summary-rules", FindingsTable)
        rules.clear(columns=True)
        for label, key in (("Code", "code"), ("Title", "title"), ("Worst", "worst"), ("Findings", "findings"), ("Counted", "counted")):
            rules.add_column(label, key=key)
        ordered: list[tuple[str, list[FindingRow]]] = sorted(per_rule.items(), key=lambda pair: (-len(pair[1]), pair[1][0].rule_code))
        self._summary_rules = []
        for rule_id, rows in ordered:
            worst: str = max((row.severity for row in rows), key=lambda level: rank[level])
            rules.add_row(Text(rows[0].rule_code), Text(rows[0].title[:40]), worst, len(rows), sum(1 for row in rows if row.counted), key=rule_id)
            self._summary_rules.append(rule_id)
        files: FindingsTable = self.query_one("#summary-files", FindingsTable)
        files.clear(columns=True)
        for label, key in (("Path", "path"), ("Findings", "findings"), ("Counted", "counted")):
            files.add_column(label, key=key)
        self._summary_files = []
        for path, rows in sorted(per_file.items(), key=lambda pair: (-len(pair[1]), natural_key(pair[0]))):
            files.add_row(Text(path), len(rows), sum(1 for row in rows if row.counted), key=path)
            self._summary_files.append(path)
        self.query_one("#findings-count", Static).update("")

    def _update_detail(self) -> None:
        """
            Detail lines under the table (ui/04 section 5.6), or the action bar of the marks (section 5.8).

            Returns
            ----------
            None
                Nothing.
        """
        detail: Static = self.query_one("#findings-detail", Static)
        if self.view == "file":
            detail.update("n N next/prev  f fix preview  . menu  o editor  e explain  ^G line  { } file  / search  q back")
            return
        if self.view == "summary":
            detail.update("")
            return
        if self.marked:
            rows: list[FindingRow] = self.marked_rows()
            safe: int = sum(1 for row in rows if row.safe_fix)
            detail.update(f"{len(rows)} marked: f fix {safe} safe  y copy locations  X export marked  e explain  . more")
            return
        row: FindingRow | None = self.cursor_row()
        if row is None:
            detail.update("")
            return
        model: ReportModel | None = current_model(self.jccs)
        explanation: Any = self.jccs.backend.check.explanation(self.jccs.session.analysed, row.rule_id)
        lead: str = explanation.lead if explanation is not None and explanation.lead else row.title
        if row.safe_fix:
            fix: str = "safe fix: f fixes it"
        else:
            advice: str = explanation.advice if explanation is not None and explanation.advice else "fix it by hand"
            fix = f"no safe fix: {advice}"
        suppression: Any = row.suppression
        if suppression is not None:
            reason: str = "suppressed: never counted, never fixed"
        elif row.known:
            reason = f"known: the baseline {model.baseline if model else ''} hides it, never counted"
        elif row.counted:
            reason = f"counted because fail-on is {model.fail_on if model else '?'}"
        elif row.review:
            reason = "review item: not counted" + ("" if row.manual else " unless --strict")
        else:
            reason = f"not counted: below fail-on {model.fail_on if model else '?'}"
        text: Text = Text()
        text.append(f"why: {lead}")
        text.append(f"   {fix}\n", style="dim")
        text.append(f"see: E explain {row.rule_code}  ({row.rule_id}, {row.severity}, {reason})")
        if suppression is not None:
            text.append("\n" + directive_text(suppression), style="dim")
        detail.update(text)

    # ------------------------------------------------------------------ table events

    @on(DataTable.RowHighlighted, "#findings-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Follow the cursor: the detail line describes the selected row.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The highlight.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._update_detail()

    @on(DataTable.RowSelected, "#findings-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter`: File screen at the row; on a group header, fold it; on the `more` row, clear `top`.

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
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        if table.clicked:
            table.clicked = False
            return
        self._activate(event.cursor_row)

    def _activate(self, position: int) -> None:
        """
            Open a table entry.

            Parameters
            ----------
            position : int
                Entry index.

            Returns
            ----------
            None
                Nothing.
        """
        if not 0 <= position < len(self.entries):
            return
        kind, value = self.entries[position]
        if kind == "group":
            self._toggle_group(value)
        elif kind == "more":
            update_settings(self.jccs, top=None)
        elif kind == "row":
            self.open_file(value.path, value.line)

    @on(FindingsTable.RowClicked, "#findings-table")
    def _clicked(self, event: FindingsTable.RowClicked) -> None:
        """
            Mouse: a click on a group header folds it; Ctrl+click marks; Shift+click marks a range; a double-click
            opens the File screen (the Explain viewer on the code cell).

            Parameters
            ----------
            event : FindingsTable.RowClicked
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        position: int = table.cursor_row
        if not 0 <= position < len(self.entries):
            return
        kind, value = self.entries[position]
        if kind in ("group", "more"):
            self._activate(position)
            return
        if event.ctrl:
            self._mark(value)
            return
        if event.shift and self._last_marked is not None:
            indexes: list[int] = [row.index for kind_, row in self.entries if kind_ == "row"]
            if self._last_marked in indexes:
                start, end = sorted((indexes.index(self._last_marked), indexes.index(value.index)))
                self.marked.update(indexes[start:end + 1])
                self.reload_view()
            return
        if event.chain >= 2:
            columns: list[str] = self._columns()
            if 0 <= event.column < len(columns) and columns[event.column] == "code":
                self.jccs.open_explain(value.rule_code)
            else:
                self.open_file(value.path, value.line)

    @on(DataTable.HeaderSelected, "#findings-table")
    def _header(self, event: DataTable.HeaderSelected) -> None:
        """
            A click on a header sorts by it; a second click reverses (plan 17).

            Parameters
            ----------
            event : DataTable.HeaderSelected
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        column: str = str(event.column_key.value)
        if column not in FINDINGS_SORT_COLUMNS:
            return
        if column == self.sort_column:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_column, self.sort_reverse = column, False
        self.reload_view()

    @on(FindingsTable.RowClicked, "#summary-rules")
    @on(DataTable.RowSelected, "#summary-rules")
    def _summary_rule(self, event: Any) -> None:
        """
            Summary view: a rule row returns to the table filtered on the rule (ui/04 UIK-16).

            Parameters
            ----------
            event : Any
                The click or selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        table: FindingsTable = self.query_one("#summary-rules", FindingsTable)
        if 0 <= table.cursor_row < len(self._summary_rules):
            rule_id: str = self._summary_rules[table.cursor_row]
            set_view_filters(self.jccs, ViewFilters(rules=rule_id))
            update_settings(self.jccs, summary_only=False)

    @on(FindingsTable.RowClicked, "#summary-files")
    @on(DataTable.RowSelected, "#summary-files")
    def _summary_file(self, event: Any) -> None:
        """
            Summary view: a file row returns to the table filtered on the file.

            Parameters
            ----------
            event : Any
                The click or selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        table: FindingsTable = self.query_one("#summary-files", FindingsTable)
        if 0 <= table.cursor_row < len(self._summary_files):
            path: str = self._summary_files[table.cursor_row]
            set_view_filters(self.jccs, ViewFilters(files=frozenset({path})))
            update_settings(self.jccs, summary_only=False)

    @on(DataTable.HeaderSelected, "#summary-rules")
    @on(DataTable.HeaderSelected, "#summary-files")
    def _summary_sort(self, event: DataTable.HeaderSelected) -> None:
        """
            Summary tables are sortable by any column.

            Parameters
            ----------
            event : DataTable.HeaderSelected
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        table: Any = event.data_table
        reverse: bool = getattr(table, "_sorted_by", None) == event.column_key
        table.sort(event.column_key, reverse=not reverse)
        table._sorted_by = None if reverse else event.column_key
        keys: list[str] = [str(row.key.value) for row in table.ordered_rows]
        if table.id == "summary-rules":
            self._summary_rules = keys
        else:
            self._summary_files = keys

    @on(Input.Changed, ".findings-field")
    def _field_changed(self, event: Input.Changed) -> None:
        """
            Filter fields re-filter 150 ms after the last keystroke (plan 17 section 5.3).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if self._timer is not None:
            self._timer.stop()
        self._timer = self.set_timer(FILTER_DELAY, self._apply_fields)

    @on(Input.Submitted, ".findings-field")
    def _field_submitted(self, event: Input.Submitted) -> None:
        """
            `Enter` in a filter field applies it at once and goes back to the table.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._apply_fields()
        self.query_one("#findings-table", FindingsTable).focus()

    def _apply_fields(self) -> None:
        """
            Read the filter fields into the view filters.

            Returns
            ----------
            None
                Nothing.
        """
        self._timer = None
        if not self.is_mounted:
            return
        values: dict[str, str] = {name: self.query_one(f"#filter-{name}", Input).value for name in ("rule", "category", "path", "search")}
        filters: ViewFilters = replace(view_filters(self.jccs), rules=values["rule"], category=values["category"], path=values["path"], search=values["search"])
        if filters != view_filters(self.jccs):
            set_view_filters(self.jccs, filters)
            self.reload_view()

    # ------------------------------------------------------------------ filters

    def toggle_severity(self, severity: str) -> None:
        """
            Severity toggle (`F`, `M`, `W`, `i`).

            Parameters
            ----------
            severity : str
                The severity.

            Returns
            ----------
            None
                Nothing.
        """
        filters: ViewFilters = view_filters(self.jccs)
        severities: set[str] = set(filters.severities)
        severities.symmetric_difference_update({severity})
        set_view_filters(self.jccs, replace(filters, severities=frozenset(severities)))
        self.reload_view()

    def action_toggle_fatal(self) -> None:
        """
            `F`: fatal findings.

            Returns
            ----------
            None
                Nothing.
        """
        self.toggle_severity("fatal")

    def action_toggle_major(self) -> None:
        """
            `M`: major findings.

            Returns
            ----------
            None
                Nothing.
        """
        self.toggle_severity("major")

    def action_toggle_minor(self) -> None:
        """
            `W`: minor findings.

            Returns
            ----------
            None
                Nothing.
        """
        self.toggle_severity("minor")

    def action_toggle_info(self) -> None:
        """
            `i`: info findings.

            Returns
            ----------
            None
                Nothing.
        """
        self.toggle_severity("info")

    def action_toggle_suppressed(self) -> None:
        """
            `u`: also list the suppressed findings (plan 25, section 11).

            Returns
            ----------
            None
                Nothing.
        """
        filters: ViewFilters = view_filters(self.jccs)
        set_view_filters(self.jccs, replace(filters, suppressed=not filters.suppressed))
        self.reload_view()

    def action_toggle_known(self) -> None:
        """
            `K`: also list the known findings the baseline hid (plan 36, POLISH-03).

            Returns
            ----------
            None
                Nothing.
        """
        filters: ViewFilters = view_filters(self.jccs)
        set_view_filters(self.jccs, replace(filters, known=not filters.known))
        self.reload_view()

    def action_toggle_review(self) -> None:
        """
            `v`: review items.

            Returns
            ----------
            None
                Nothing.
        """
        filters: ViewFilters = view_filters(self.jccs)
        set_view_filters(self.jccs, replace(filters, review=not filters.review))
        self.reload_view()

    def _move_min(self, step: int) -> None:
        """
            Lower or raise the minimum severity (a display setting, ui/04 section 5.3).

            Parameters
            ----------
            step : int
                -1 lower, +1 raise.

            Returns
            ----------
            None
                Nothing.
        """
        settings: RunSettings = current(self.jccs.session)
        index: int = SEVERITY_NAMES_ASCENDING.index(settings.min_severity) + step
        if 0 <= index < len(SEVERITY_NAMES_ASCENDING):
            update_settings(self.jccs, min_severity=SEVERITY_NAMES_ASCENDING[index])

    def action_lower_min(self) -> None:
        """
            `<`: lower the minimum severity.

            Returns
            ----------
            None
                Nothing.
        """
        self._move_min(-1)

    def action_raise_min(self) -> None:
        """
            `>`: raise the minimum severity.

            Returns
            ----------
            None
                Nothing.
        """
        self._move_min(1)

    def _choose_min(self) -> None:
        """
            Click on `min:`: choose the minimum severity.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import ChoiceModal

        def chosen(value: str | None) -> None:
            if value:
                update_settings(self.jccs, min_severity=value)
        self.jccs.push_screen(ChoiceModal("Minimum severity", [(level, level) for level in SEVERITY_NAMES_ASCENDING], current(self.jccs.session).min_severity), chosen)

    def _cycle_fix(self) -> None:
        """
            Click on `fix:`: `any`, `safe`, `none`.

            Returns
            ----------
            None
                Nothing.
        """
        filters: ViewFilters = view_filters(self.jccs)
        value: str = FIX_FILTERS[(FIX_FILTERS.index(filters.fix) + 1) % len(FIX_FILTERS)]
        set_view_filters(self.jccs, replace(filters, fix=value))
        self.reload_view()

    @on(Select.Changed, "#filter-language")
    def _language_changed(self, event: Select.Changed) -> None:
        """
            Language Select of the filter bar: one language of the report, or every language (3.0.0, only with
            addons, ui/04 section 5.2). A view filter: no check runs.

            Parameters
            ----------
            event : Select.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        value: str = str(event.value) if event.value is not Select.BLANK else LANGUAGE_ALL
        language: str = "" if value == LANGUAGE_ALL else value
        if view_filters(self.jccs).language != language:
            set_view_filters(self.jccs, replace(view_filters(self.jccs), language=language))
            self.reload_view()

    def action_toggle_new(self) -> None:
        """
            `n`: since-last toggle; disabled without a reference (ui/10 E50).

            Returns
            ----------
            None
                Nothing.
        """
        settings: RunSettings = current(self.jccs.session)
        reason: str | None = self._new_disabled(current_model(self.jccs))
        if reason is not None and not settings.since_last:
            self.jccs.toast(reason, "warning")
            return
        update_settings(self.jccs, since_last=not settings.since_last)

    def action_clear_filters(self) -> None:
        """
            `x`: clear the view filters and `new`; the minimum severity stays (ui/04 section 5.2).

            Returns
            ----------
            None
                Nothing.
        """
        set_view_filters(self.jccs, ViewFilters())
        if current(self.jccs.session).since_last:
            update_settings(self.jccs, since_last=False)
        else:
            self.reload_view()

    def action_search(self) -> None:
        """
            `/`: focus the search field.

            Returns
            ----------
            None
                Nothing.
        """
        if self.view == "table":
            self.query_one("#filter-search", Input).focus()

    # ------------------------------------------------------------------ groups

    def action_cycle_group(self) -> None:
        """
            `b`: cycle `flat`, `file`, `rule`, `severity`.

            Returns
            ----------
            None
                Nothing.
        """
        settings: RunSettings = current(self.jccs.session)
        update_settings(self.jccs, group_by=GROUP_MODES[(GROUP_MODES.index(settings.group_by) + 1) % len(GROUP_MODES)])

    def _choose_group(self) -> None:
        """
            Click on `group:`: choose the group mode.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import ChoiceModal

        def chosen(value: str | None) -> None:
            if value:
                update_settings(self.jccs, group_by=value)
        self.jccs.push_screen(ChoiceModal("Group by", [(mode, mode) for mode in GROUP_MODES], current(self.jccs.session).group_by), chosen)

    def action_set_top(self) -> None:
        """
            `t`: keep the N largest groups (integer >= 1, empty for all); disabled in `flat` mode.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.dialogs import InputModal

        settings: RunSettings = current(self.jccs.session)
        if settings.group_by == "flat":
            self.jccs.toast("Top needs a group mode: press b to group the table.", "warning")
            return

        def valid(value: str) -> str | None:
            if value.strip() and (not value.strip().isdigit() or int(value) < 1):
                return "Enter an integer >= 1, or nothing for all."
            return None

        def chosen(value: str | None) -> None:
            if value is not None:
                update_settings(self.jccs, top=int(value) if value.strip() else None)
        self.jccs.push_screen(InputModal("Top N groups", "Groups kept (empty for all)", str(settings.top or ""), validate=valid, confirm="Apply"), chosen)

    def _toggle_group(self, key: str) -> None:
        """
            Fold or unfold one group.

            Parameters
            ----------
            key : str
                Group key.

            Returns
            ----------
            None
                Nothing.
        """
        self.folded.symmetric_difference_update({key})
        self.reload_view()

    def _group_of_cursor(self) -> str | None:
        """
            Group key of the row under the cursor.

            Returns
            ----------
            str | None
                The key, None in flat mode.
        """
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        for position in range(min(table.cursor_row, len(self.entries) - 1), -1, -1):
            kind, value = self.entries[position]
            if kind == "group":
                return value
        return None

    def _fold_selected(self, unfold: bool) -> None:
        """
            `Left` folds the group of the selected row and moves to its header; `Right` unfolds it.

            Parameters
            ----------
            unfold : bool
                Whether to unfold.

            Returns
            ----------
            None
                Nothing.
        """
        key: str | None = self._group_of_cursor()
        if key is None:
            return
        if unfold:
            self.folded.discard(key)
        else:
            self.folded.add(key)
        self.reload_view()
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        for position, (kind, value) in enumerate(self.entries):
            if kind == "group" and value == key:
                table.move_cursor(row=position, animate=False)
                break

    def action_fold(self) -> None:
        """
            `Space`: fold or unfold the group header under the cursor.

            Returns
            ----------
            None
                Nothing.
        """
        table: FindingsTable = self.query_one("#findings-table", FindingsTable)
        if 0 <= table.cursor_row < len(self.entries) and self.entries[table.cursor_row][0] == "group":
            self._toggle_group(self.entries[table.cursor_row][1])

    def action_fold_all(self) -> None:
        """
            `z`: fold every group.

            Returns
            ----------
            None
                Nothing.
        """
        self.folded.update(value for kind, value in self.entries if kind == "group")
        self.reload_view()

    def action_unfold_all(self) -> None:
        """
            `Z`: unfold every group.

            Returns
            ----------
            None
                Nothing.
        """
        self.folded.clear()
        self.reload_view()

    # ------------------------------------------------------------------ sort

    def action_sort(self) -> None:
        """
            `s`: next sort column.

            Returns
            ----------
            None
                Nothing.
        """
        index: int = FINDINGS_SORT_COLUMNS.index(self.sort_column) if self.sort_column in FINDINGS_SORT_COLUMNS else -1
        self.sort_column, self.sort_reverse = FINDINGS_SORT_COLUMNS[(index + 1) % len(FINDINGS_SORT_COLUMNS)], False
        self.reload_view()

    def action_reverse_sort(self) -> None:
        """
            `S`: reverse the sort.

            Returns
            ----------
            None
                Nothing.
        """
        self.sort_reverse = not self.sort_reverse
        self.reload_view()

    # ------------------------------------------------------------------ marks

    def _mark(self, row: FindingRow) -> None:
        """
            Mark or unmark a row.

            Parameters
            ----------
            row : FindingRow
                The row.

            Returns
            ----------
            None
                Nothing.
        """
        if row.index in self.marked:
            self.marked.discard(row.index)
        elif row.suppression is not None:
            self.jccs.toast("A suppressed finding is never fixed: remove its directive to work on it.")
            return
        else:
            self.marked.add(row.index)
            self._last_marked = row.index
        self.reload_view()

    def action_mark(self) -> None:
        """
            `m`: mark or unmark the selected row.

            Returns
            ----------
            None
                Nothing.
        """
        row: FindingRow | None = self.cursor_row()
        if row is not None:
            self._mark(row)

    def action_mark_all(self) -> None:
        """
            `Ctrl+A`: mark every shown row.

            Returns
            ----------
            None
                Nothing.
        """
        self.marked.update(row.index for row in self.listed if row.suppression is None)
        self.reload_view()

    # ------------------------------------------------------------------ actions

    def action_open(self) -> None:
        """
            `Enter` (when the table does not handle it): open the selected entry.

            Returns
            ----------
            None
                Nothing.
        """
        self._activate(self.query_one("#findings-table", FindingsTable).cursor_row)

    def action_explain_selected(self) -> None:
        """
            `e`: Explain viewer of the selected code (the first marked code with marks).

            Returns
            ----------
            None
                Nothing.
        """
        if self.view == "file":
            self.query_one("#view-file", FileView).action_explain_selected()
            return
        code: str | None = self.selected_code()
        if code is not None:
            self.jccs.open_explain(code)

    def action_fix(self) -> None:
        """
            `f`: fix the marked rows, or the selected one; a row without a safe fix does nothing (footer message).

            Returns
            ----------
            None
                Nothing.
        """
        rows: list[FindingRow] = self.marked_rows() if self.marked else [row for row in [self.cursor_row()] if row is not None]
        safe: list[FindingRow] = [row for row in rows if row.safe_fix]
        if not safe:
            if rows:
                self.jccs.toast(f"No safe fix for {rows[0].code}" if len(rows) == 1 else "No safe fix in the marked rows.")
            return
        actions.fix_rows(self.jccs, safe)

    def action_export(self) -> None:
        """
            `X`: export dialog (`Marked rows` first when rows are marked).

            Returns
            ----------
            None
                Nothing.
        """
        actions.open_export(self.jccs, rows="marked" if self.marked else "report")

    def action_summary(self) -> None:
        """
            `=`: summary view and back (ui/04 section 5.7).

            Returns
            ----------
            None
                Nothing.
        """
        if self.view == "file":
            return
        update_settings(self.jccs, summary_only=not current(self.jccs.session).summary_only)

    def action_copy_location(self) -> None:
        """
            `y`: copy `path:line:col` of the selection (every marked row with marks).

            Returns
            ----------
            None
                Nothing.
        """
        rows: list[FindingRow] = self.marked_rows() if self.marked else [row for row in [self.cursor_row()] if row is not None]
        if rows:
            self.jccs.copy("\n".join(row.location for row in rows), plural(len(rows), "location") if len(rows) > 1 else rows[0].location)

    def action_copy_row(self) -> None:
        """
            `Y`: copy the rows as the flat text layout.

            Returns
            ----------
            None
                Nothing.
        """
        rows: list[FindingRow] = self.marked_rows() if self.marked else [row for row in [self.cursor_row()] if row is not None]
        if rows:
            text: str = "\n".join(f"{row.location}: {row.severity_label} {row.code} {row.message}" for row in rows)
            self.jccs.copy(text, plural(len(rows), "row"))

    def action_menu(self) -> None:
        """
            `.`: context menu of the selected row or of the marks (ui/04 section 5.8).

            Returns
            ----------
            None
                Nothing.
        """
        rows: list[FindingRow] = self.marked_rows() if self.marked else [row for row in [self.cursor_row()] if row is not None]
        entries: list[MenuEntry] = []
        if rows:
            first: FindingRow = rows[0]
            safe: int = sum(1 for row in rows if row.safe_fix)
            entries += [
                MenuEntry("Open", (lambda: self.open_file(first.path, first.line)) if len(rows) == 1 else None, "" if len(rows) == 1 else "one row only", "Enter"),
                MenuEntry(f"Fix {plural(safe, 'safe fix', 'safe fixes')}", self.action_fix if safe else None, "" if safe else "no safe fix", "f"),
                MenuEntry("Explain", self.action_explain_selected, key="e"),
                MenuEntry("Copy locations" if len(rows) > 1 else "Copy location", self.action_copy_location, key="y"),
                MenuEntry("Copy rows" if len(rows) > 1 else "Copy row", self.action_copy_row, key="Y"),
                MenuEntry("Mark" if first.index not in self.marked else "Unmark", self.action_mark, key="m") if len(rows) == 1 else
                MenuEntry("Clear the marks", lambda: self.go_back(), key="Esc"),
                MenuEntry("Export marked rows", (lambda: actions.open_export(self.jccs, rows="marked")) if self.marked else None, "" if self.marked else "no marked row", "X"),
                MenuEntry("Filter to these rules", lambda: self._filter_rules(rows)),
                MenuEntry("Check only these files", lambda: self.check_only_files([row.path for row in rows])),
                MenuEntry("Check only these rules", lambda: self.check_only_rules(rows)),
                MenuEntry("Disable these rules for these files", lambda: actions.disable_rules_for_files(self.jccs, rows)),
            ]
        entries.append(MenuEntry("Columns...", self._columns_menu))
        self.jccs.open_menu(f"{len(rows)} marked" if self.marked else (rows[0].location if rows else "Findings"), entries)

    def _filter_rules(self, rows: list[FindingRow]) -> None:
        """
            Rule filter set to the codes of some rows.

            Parameters
            ----------
            rows : list[FindingRow]
                Rows.

            Returns
            ----------
            None
                Nothing.
        """
        codes: list[str] = []
        for row in rows:
            if row.rule_code not in codes:
                codes.append(row.rule_code)
        set_view_filters(self.jccs, replace(view_filters(self.jccs), rules=",".join(codes)))
        self.reload_view()

    def _columns_menu(self) -> None:
        """
            Column menu: show or hide each optional column, reset (ui/04 section 5.1); kept per project.

            Returns
            ----------
            None
                Nothing.
        """
        entries: list[MenuEntry] = []
        model: ReportModel | None = current_model(self.jccs)
        for name, title, _, order in FINDINGS_COLUMNS:
            if not order or name == "language" and not (model is not None and model.languages):
                continue
            shown: bool = name not in self.hidden_columns
            entries.append(MenuEntry(f"{'Hide' if shown else 'Show'} {title}", lambda name=name: self._toggle_column(name)))
        entries.append(MenuEntry("Reset columns", self._reset_columns))
        self.jccs.open_menu("Columns", entries)

    def _toggle_column(self, name: str) -> None:
        """
            Show or hide a column.

            Parameters
            ----------
            name : str
                Column id.

            Returns
            ----------
            None
                Nothing.
        """
        self.hidden_columns.symmetric_difference_update({name})
        self._save_columns()
        self.reload_view()

    def _reset_columns(self) -> None:
        """
            Default columns.

            Returns
            ----------
            None
                Nothing.
        """
        self.hidden_columns = default_hidden()
        self._save_columns()
        self.reload_view()

    def _save_columns(self) -> None:
        """
            Keep the hidden columns of the project in `state.json` (UIN-08).

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.session.root is not None:
            self.jccs.state.project(self.jccs.session.root)["findings_hidden_columns"] = sorted(self.hidden_columns)

    def _restore_columns(self) -> None:
        """
            Hidden columns of the project from `state.json`.

            Returns
            ----------
            None
                Nothing.
        """
        self.hidden_columns = default_hidden()
        if self.jccs.session.root is None:
            return
        stored: Any = self.jccs.state.project(self.jccs.session.root).get("findings_hidden_columns")
        known: set[str] = {name for name, _, _, order in FINDINGS_COLUMNS if order}
        if isinstance(stored, list):
            self.hidden_columns = {str(name) for name in stored if str(name) in known}


def since_banner(model: ReportModel) -> str:
    """
        Since-last banner (ui/04 section 5.4).

        Parameters
        ----------
        model : ReportModel
            The model.

        Returns
        ----------
        str
            The text.
    """
    since: Any = model.since
    if not since.available:
        return "No previous full run: every finding is new."
    started: str = since.started_at[:16].replace("T", " ")
    text: str = f"New since run #{since.run_id} ({started}, jccs {since.version}): {since.new} new, {since.fixed} fixed"
    if since.suppressed:
        text += f", {since.suppressed} suppressed"
    if since.selection_changed:
        text += "\nThe reference used a different rule selection: new and fixed may include rule changes."
    if since.partial:
        text += "\nFixed counts only the analysed files."
    return text


def directive_text(suppression: Any) -> str:
    """
        Line of the detail pane that names the directive of a suppressed row (plan 25, section 11).

        Parameters
        ----------
        suppression : Suppression
            The suppression of the row's diagnostic.

        Returns
        ----------
        str
            E.g. `directive: jccs line, line 9: aligned`.
    """
    scope: str = str(suppression.scope).replace("_", " ")
    reason: str = suppression.reason or "(no reason)"
    return f"directive: {suppression.form} {scope}, line {suppression.line}: {reason}"


def header_column(columns: list[str]) -> int:
    """
        Column of the text of a group header or of the `more` row: the widest one (Message, else Location).

        Parameters
        ----------
        columns : list[str]
            Shown columns.

        Returns
        ----------
        int
            The column index.
    """
    for name in ("message", "location", "code", "sev"):
        if name in columns:
            return columns.index(name)
    return 0


def default_hidden() -> set[str]:
    """
        Columns hidden by default: Rule and Category (`Live` shows itself in live mode, ui/04 section 5.1).

        Returns
        ----------
        set[str]
            Column ids.
    """
    return {name for name, _, shown, _ in FINDINGS_COLUMNS if not shown and name != "live"}
