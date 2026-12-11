from typing import TYPE_CHECKING, Any

from textual import events, on
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, DataTable, Static

from sources.constants import LIMIT_PRESETS, METRICS, SINCE_PRESETS, STORE_BUSY, STORE_NEWER, STORE_NO_DIRECTORY
from sources.ui.backend.insights import CurrentNumbers, HistoryLoad, RunRow
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, textual_bindings
from sources.ui.tabs.insights.keys import HISTORY_KEYS
from sources.ui.tabs.insights.model import (
    RUN_COLUMNS,
    HistoryRange,
    chart_data,
    cell,
    command_text,
    compare_rows,
    detail_line,
    history_argv,
    next_metric,
    run_text,
    validate_limit,
)
from sources.ui.tabs.insights.modals import ChecklistModal, CompareModal, RecordedFindingsModal
from sources.ui.tabs.insights.parts import ClickText, EmptyBlock
from sources.ui.widgets.run_chart import RunChart

if TYPE_CHECKING:
    from sources.ui.tabs.insights.pane import Pane


# Keys handled by the chart widget itself (its own bindings).
CHART_ACTIONS: frozenset[str] = frozenset({"insights.chart_previous", "insights.chart_next", "insights.chart_oldest", "insights.chart_newest"})

# Width under which the run table keeps the narrow columns (ui/07 section 4.3).
NARROW_WIDTH: int = 100

# Columns whose values sort as numbers.
NUMERIC_COLUMNS: frozenset[str] = frozenset({"files", "fatal", "major", "minor", "info", "counted", "delta", "id", "lines", "review", "hidden", "duration"})

# Text of the loading state.
LOADING: str = "Loading history..."


def findings_actions() -> Any:
    """
        The Findings tab actions (`show_filtered`, `open_file`), None while they do not exist.

        Returns
        ----------
        Any
            The module, or None.
    """
    try:
        from sources.ui.tabs.findings import actions
    except ImportError:
        return None
    return actions


class HistoryView(Vertical):
    """
        History sub-tab (ui/07 section 4): range toolbar, run chart, run table, detail line; compare, forget,
        exports.
        (Vertical -> HistoryView)

        Attributes
        ----------
        pane : Pane
            The Insights pane (data and shared actions).
        fetching : bool
            Whether a load runs.
        selected : int | None
            Run id of the selected row.
        marked : list[int]
            Run ids marked for a two-run compare (`m`).
        sort : tuple[str, bool] | None
            Sort column and descending flag, None for newest first.
    """

    BINDINGS = textual_bindings(tuple(binding for binding in HISTORY_KEYS if binding.action not in CHART_ACTIONS))

    def __init__(self, pane: "Pane") -> None:
        """
            Create the view.

            Parameters
            ----------
            pane : Pane
                The Insights pane.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id="insights-history", classes="insights-view")
        self.pane: "Pane" = pane
        self.fetching: bool = False
        self.selected: int | None = None
        self.marked: list[int] = []
        self.sort: tuple[str, bool] | None = None
        self._shown_columns: tuple[str, ...] = ()

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Banner("", id="history-banner")
        with Horizontal(classes="insights-strip"):
            yield Static("", id="history-strip", markup=False)
            yield Button("Open configuration", id="history-open-config", classes="insights-small")
            yield Button("Record a full check", id="history-record", classes="insights-small")
            yield ClickText("", action=self.copy_command, id="history-command", classes="insights-command")
        with Horizontal(classes="insights-toolbar"):
            yield ClickText("", action=self.action_range, id="history-range")
            yield ClickText("", action=self.action_partial, id="history-partial")
            yield ClickText("", action=self.action_metric, id="history-metric")
        with Vertical(id="history-content"):
            yield RunChart(id="history-chart")
            yield DataTable(id="history-table", cursor_type="row", zebra_stripes=True)
            yield Static("", id="history-detail", markup=False)
        yield EmptyBlock([("record", "Record a full check"), ("retry", "Retry"), ("doctor", "Run doctor"), ("update", "System > Update")],
                         id="history-empty")

    def on_mount(self) -> None:
        """
            First drawing.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#history-chart", RunChart).tooltip_of = self.tooltip_of
        self.refresh_view()

    def default_focus(self) -> Widget | None:
        """
            The run table.

            Returns
            ----------
            Widget | None
                The widget.
        """
        return self.query_one("#history-table", DataTable) if self.is_mounted else None

    # ------------------------------------------------------------------ data

    def rows(self) -> tuple[RunRow, ...]:
        """
            Loaded rows, newest first.

            Returns
            ----------
            tuple[RunRow, ...]
                The rows.
        """
        return self.pane.history.rows if self.pane.history is not None else ()

    def row(self, run_id: int | None) -> RunRow | None:
        """
            Row of a run id.

            Parameters
            ----------
            run_id : int | None
                The run.

            Returns
            ----------
            RunRow | None
                The row.
        """
        return next((row for row in self.rows() if row.id == run_id), None)

    def in_error(self) -> bool:
        """
            Whether History shows an error state (sub-tab marked `!`).

            Returns
            ----------
            bool
                True on a store error.
        """
        history: HistoryLoad | None = self.pane.history
        return history is not None and history.problem is not None and (history.problem.kind != STORE_BUSY or self.pane.busy_tries >= 3)

    def data_changed(self) -> None:
        """
            New rows: keep the selected run (by id), the marks that still exist, redraw.

            Returns
            ----------
            None
                Nothing.
        """
        ids: set[int] = {row.id for row in self.rows()}
        self.marked = [run_id for run_id in self.marked if run_id in ids]
        if self.selected not in ids:
            self.selected = self.rows()[0].id if self.rows() else None
        self.refresh_view()

    def command(self) -> str:
        """
            Equivalent command of History.

            Returns
            ----------
            str
                `jccs history --limit 20 ...`.
        """
        return command_text(history_argv(None, self.pane.history_range, metric=self.pane.metric))

    def export(self) -> tuple[str, Any, str] | None:
        """
            JSON of `history --json` with the range flags.

            Returns
            ----------
            tuple[str, Any, str] | None
                Default file name, payload, what; None before a load.
        """
        history: HistoryLoad | None = self.pane.history
        if history is None or history.problem is not None or not history.payload:
            return None
        return f"history-{self.pane.project_name()}.json", history.payload, "history JSON"

    def export_argv(self) -> tuple[str, ...]:
        """
            Command line of the export.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        return history_argv(self.pane.root, self.pane.history_range, as_json=True)

    def tooltip_of(self, run_id: int) -> str:
        """
            Tooltip of a chart bar: date, value of the metric, score and grade, scope, commit.

            Parameters
            ----------
            run_id : int
                The run.

            Returns
            ----------
            str
                The text.
        """
        row: RunRow | None = self.row(run_id)
        if row is None:
            return ""
        payload: dict[str, Any] = row.payload
        metric: str = self.pane.metric
        value: str = (f"fatal {payload['fatal']} major {payload['major']} minor {payload['minor']} info {payload['info']}"
                      if metric == "severity" else f"{metric} {payload[metric]}")
        snapshot: str = " (snapshot)" if self.pane.history is not None and run_id == self.pane.history.snapshot_run else ""
        return f"{row.local}{snapshot}  {value}  score {payload['score']} {payload['grade']}  {payload['scope']}  {cell(row, 'commit')}"

    # ------------------------------------------------------------------ drawing

    def refresh_view(self) -> None:
        """
            Redraw the strip, the toolbar, the chart, the table and the states.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        pane: "Pane" = self.pane
        history: HistoryLoad | None = pane.history
        symbols: Any = pane.jccs.symbols
        history_range: HistoryRange = pane.history_range
        banner: Banner = self.query_one("#history-banner", Banner)
        banner_text: str | None = None
        if pane.forgetting:
            banner_text = "Forgetting..."
        elif history is not None and history.problem is not None and history.problem.kind == STORE_BUSY and pane.busy_tries < 3:
            banner_text = "History is locked by another jccs process: retrying."
        banner.show_text(banner_text, "information" if pane.forgetting else "warning")
        shown: int = len(self.rows())
        recorded: int = history.recorded if history is not None else 0
        narrow: bool = pane.jccs.size.width < NARROW_WIDTH
        strip: str = (f"{recorded} runs, {shown} shown" if narrow else
                      f"{recorded} recorded runs, {shown} shown. Checks run in this UI are not recorded.")
        if pane.recording.reason is not None and pane.recording.config_file is not None:
            strip = f"{pane.recording.reason}. {strip}"
        self.query_one("#history-strip", Static).update(strip)
        config_button: Button = self.query_one("#history-open-config", Button)
        config_button.display = pane.recording.config_file is not None
        record: Button = self.query_one("#history-record", Button)
        reason: str | None = pane.record_disabled()
        record.disabled = reason is not None
        record.tooltip = reason or "Run a plain jccs check that records this run in history."
        self.query_one("#history-command", ClickText).update(self.command())
        self.query_one("#history-command", ClickText).tooltip = "K or click copies the command"
        command: ClickText = self.query_one("#history-command", ClickText)
        command.display = not narrow
        self.query_one("#history-range", ClickText).update(f"Range [{history_range.label()}] (l)")
        self.query_one("#history-partial", ClickText).update(f"{symbols['checked'] if history_range.all_scopes else symbols['unchecked']} "
                                                             f"{'partial' if narrow else 'Partial runs'} (a)")
        metrics: str = "  ".join(f"{symbols['radio_on'] if name == pane.metric else symbols['radio_off']} {name}" for name in METRICS)
        self.query_one("#history-metric", ClickText).update(f"{pane.metric} (M)" if narrow else f"Metric {metrics} (M)")
        content: Vertical = self.query_one("#history-content", Vertical)
        empty: EmptyBlock = self.query_one("#history-empty", EmptyBlock)
        state: tuple[str, str, tuple[str, ...]] | None = self._state()
        if state is not None:
            content.display = False
            title, text, buttons = state
            disabled: dict[str, str] = {"record": reason} if reason is not None else {}
            empty.show(title, text, buttons, disabled)
            return
        empty.display = False
        content.display = True
        self._fill_chart()
        self._fill_table()
        self._fill_detail()

    def _state(self) -> tuple[str, str, tuple[str, ...]] | None:
        """
            Empty or error state of History (ui/07 section 7, ui/10 E80 to E83), None when rows are shown.

            Returns
            ----------
            tuple[str, str, tuple[str, ...]] | None
                Title, text and buttons.
        """
        pane: "Pane" = self.pane
        history: HistoryLoad | None = pane.history
        if history is None:
            return (LOADING, "", ()) if self.fetching or pane.root is not None else ("", "", ())
        problem: Any = history.problem
        if problem is not None:
            if problem.kind == STORE_NO_DIRECTORY:
                if "absolute" in problem.message:
                    return problem.message, "Run doctor to check the environment.", ("doctor",)
                return "No history: no global directory. Set HOME or JCCS_GLOBAL_DIR.", "Recording is off until one is set.", ()
            if problem.kind == STORE_BUSY:
                if pane.busy_tries < 3 and history.rows:
                    return None
                if pane.busy_tries < 3:
                    return "History is locked by another jccs process: retrying.", "", ()
                return "History is locked by another jccs process. Press Retry.", problem.message, ("retry",)
            if problem.kind == STORE_NEWER:
                return f"{problem.message.rstrip('.')}. Update jccs to read it (System > Update).", problem.hint or "", ("update", "retry")
            return (f"Cannot read the history store: {problem.message} History and the project list are unavailable; "
                    "run doctor to move the file aside.", problem.hint or "", ("doctor", "retry"))
        if not history.rows:
            if history.recorded == 0 and history.project_runs > 0 and not pane.history_range.all_scopes:
                return "No full run recorded: only partial runs. a shows them.", "Record a full check (!) records a full run.", ("record",)
            if history.recorded == 0:
                return "No history yet. Each recorded jccs check run is listed here.", "Record a full check (!) adds the first run.", ("record",)
            return "No run in this range. l changes it.", f"{history.recorded} recorded runs outside the range.", ()
        return None

    def _fill_chart(self) -> None:
        """
            Draw the chart from the rows.

            Returns
            ----------
            None
                Nothing.
        """
        chart: RunChart = self.query_one("#history-chart", RunChart)
        chart.show(chart_data(self.rows(), self.pane.metric, self.pane.score_options.fail_under), self.selected, self.pane.jccs.symbols["sparkline"])

    def visible_columns(self) -> tuple[str, ...]:
        """
            Columns shown: the chosen set, reduced to the narrow set under 100 columns.

            Returns
            ----------
            tuple[str, ...]
                Column keys.
        """
        narrow: set[str] = {column.key for column in RUN_COLUMNS if column.narrow}
        chosen: tuple[str, ...] = tuple(column.key for column in RUN_COLUMNS if column.key in self.pane.columns)
        if self.pane.jccs.size.width < NARROW_WIDTH:
            chosen = tuple(key for key in chosen if key in narrow) or tuple(column.key for column in RUN_COLUMNS if column.narrow)
        return chosen

    def sorted_rows(self) -> list[RunRow]:
        """
            Rows in table order: newest first, or sorted on a column (`s`, `S`).

            Returns
            ----------
            list[RunRow]
                The rows.
        """
        rows: list[RunRow] = list(self.rows())
        if self.sort is None:
            return rows
        key, descending = self.sort

        def value(row: RunRow) -> Any:
            if key == "date":
                return row.id
            if key == "score":
                return row.payload["score"]
            if key in NUMERIC_COLUMNS:
                raw: Any = row.payload.get(key, row.payload.get("duration_ms", 0) if key == "duration" else 0)
                return float("-inf") if raw is None else raw
            return cell(row, key)
        return sorted(rows, key=value, reverse=descending)

    def _fill_table(self) -> None:
        """
            Fill the run table, keeping the selected row.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[str] = self.query_one("#history-table", DataTable)
        columns: tuple[str, ...] = self.visible_columns()
        symbols: Any = self.pane.jccs.symbols
        titles: dict[str, str] = {column.key: column.title for column in RUN_COLUMNS}
        if self.sort is not None and self.sort[0] != "date":
            titles["delta"] = "Delta (by date)"
        if self.sort is not None:
            titles[self.sort[0]] += f" {symbols['sort_descending'] if self.sort[1] else symbols['sort_ascending']}"
        table.clear(columns=True)
        table.add_column(" ", key="mark")
        for key in columns:
            table.add_column(titles[key], key=key)
        self._shown_columns = columns
        snapshot: int | None = self.pane.history.snapshot_run if self.pane.history is not None else None
        for row in self.sorted_rows():
            mark: str = symbols["marked"] if row.id in self.marked else (symbols["badge"] if row.id == snapshot else " ")
            table.add_row(mark, *(cell(row, key) for key in columns), key=str(row.id))
        if self.selected is not None:
            try:
                table.move_cursor(row=table.get_row_index(str(self.selected)), animate=False)
            except Exception:
                pass

    def _fill_detail(self) -> None:
        """
            Detail line of the selected run, and the chart note.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.row(self.selected)
        snapshot: int | None = self.pane.history.snapshot_run if self.pane.history is not None else None
        text: str = detail_line(row, snapshot) if row is not None else ""
        if self.marked:
            text += f"\nmarked: {', '.join('#' + str(run_id) for run_id in self.marked)} (Enter compares two marked runs)"
        self.query_one("#history-detail", Static).update(text)

    # ------------------------------------------------------------------ events

    @on(DataTable.RowHighlighted, "#history-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            The table moved: the chart cursor and the detail line follow.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        if event.row_key is None or event.row_key.value is None:
            return
        self.selected = int(event.row_key.value)
        self.query_one("#history-chart", RunChart).select(self.selected)
        self._fill_detail()

    @on(DataTable.RowSelected, "#history-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` or double-click on a row: compare.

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
        if event.row_key.value is not None:
            self.selected = int(event.row_key.value)
        self.action_compare()

    @on(RunChart.Moved)
    def _chart_moved(self, event: RunChart.Moved) -> None:
        """
            The chart cursor moved: the table follows.

            Parameters
            ----------
            event : RunChart.Moved
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        self.selected = event.run_id
        table: DataTable[str] = self.query_one("#history-table", DataTable)
        try:
            table.move_cursor(row=table.get_row_index(str(event.run_id)), animate=False)
        except Exception:
            pass
        self._fill_detail()

    @on(RunChart.Compare)
    def _chart_compare(self, event: RunChart.Compare) -> None:
        """
            `Enter` on the chart: compare the run under the cursor.

            Parameters
            ----------
            event : RunChart.Compare
                The request.

            Returns
            ----------
            None
                Nothing.
        """
        self.selected = event.run_id
        self.action_compare()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons of the strip and of the empty and error states.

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
        if button.endswith("record"):
            self.pane.action_record()
        elif button.endswith("retry"):
            self.pane.retry_history()
        elif button.endswith("doctor"):
            self.pane.jccs.show_tab("system", "doctor")
        elif button.endswith("update"):
            self.pane.jccs.show_tab("system", "update")
        elif button == "history-open-config":
            self.pane.jccs.show_tab("project", "configuration")

    def on_click(self, event: events.Click) -> None:
        """
            Right click in the table: the run menu.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if event.button == 3:
            event.stop()
            self.action_run_menu()

    # ------------------------------------------------------------------ actions

    def copy_command(self) -> None:
        """
            Click on the command: copy it.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.jccs.copy(self.command())

    def action_range(self) -> None:
        """
            `l`: the range menu (limit and since presets, custom values).

            Returns
            ----------
            None
                Nothing.
        """
        history_range: HistoryRange = self.pane.history_range
        choices: list[tuple[str, str]] = [(f"limit:{value}", ("all runs" if value == 0 else f"last {value}") + (" (current)" if value == history_range.limit else ""))
                                          for value in LIMIT_PRESETS]
        choices.append(("limit:custom", "last ... (custom number)"))
        choices += [(f"since:{value}", f"since {label}" + (" (current)" if value == history_range.since else "")) for value, label in SINCE_PRESETS]
        choices.append(("since:custom", "since ... (custom date or duration)"))

        def chosen(value: str | None) -> None:
            if value is None:
                return
            kind, _, choice = value.partition(":")
            if choice == "custom":
                self._custom(kind)
            elif kind == "limit":
                self.set_range(HistoryRange(int(choice), history_range.since, history_range.all_scopes))
            else:
                self.set_range(HistoryRange(history_range.limit, choice, history_range.all_scopes))
        self.pane.jccs.push_screen(ChoiceModal("Range", choices, f"limit:{history_range.limit}"), chosen)

    def _custom(self, kind: str) -> None:
        """
            Custom limit or since, checked like the CLI.

            Parameters
            ----------
            kind : str
                `limit` or `since`.

            Returns
            ----------
            None
                Nothing.
        """
        history_range: HistoryRange = self.pane.history_range
        if kind == "limit":
            def limit(value: str | None) -> None:
                if value is not None:
                    self.set_range(HistoryRange(int(value.strip()), history_range.since, history_range.all_scopes))
            self.pane.jccs.push_screen(InputModal("Range", "Runs shown (--limit, 0 for all):", str(history_range.limit), validate=validate_limit), limit)
            return

        def since(value: str | None) -> None:
            if value is not None:
                self.set_range(HistoryRange(history_range.limit, value.strip(), history_range.all_scopes))
        self.pane.jccs.push_screen(InputModal("Since", "Runs since (--since: 2026-11-01, 30m, 12h, 7d, 2w):", history_range.since,
                                              validate=lambda text: self.pane.backend.check_since(text.strip()) if text.strip() else None), since)

    def set_range(self, history_range: HistoryRange) -> None:
        """
            Apply a new range: keep it and reload History.

            Parameters
            ----------
            history_range : HistoryRange
                The range.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.history_range = history_range
        self.pane.save_state()
        self.pane.load_history()
        self.refresh_view()

    def action_partial(self) -> None:
        """
            `a`: partial runs (`--all-scopes`).

            Returns
            ----------
            None
                Nothing.
        """
        current: HistoryRange = self.pane.history_range
        self.set_range(HistoryRange(current.limit, current.since, not current.all_scopes))

    def action_metric(self) -> None:
        """
            `M`: next chart metric.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.metric = next_metric(self.pane.metric)
        self.pane.save_state()
        self.refresh_view()

    def action_mark(self) -> None:
        """
            `m`: mark the selected run for a two-run compare (two marks at most; the oldest mark goes).

            Returns
            ----------
            None
                Nothing.
        """
        if self.selected is None:
            return
        if self.selected in self.marked:
            self.marked.remove(self.selected)
        else:
            self.marked = (self.marked + [self.selected])[-2:]
        self.refresh_view()

    def action_compare(self) -> None:
        """
            `Enter`: compare the selected run with the current report, or the two marked runs (UII-07).

            Returns
            ----------
            None
                Nothing.
        """
        if len(self.marked) == 2:
            first, second = sorted(self.marked)
            older, newer = self.row(first), self.row(second)
            if older is not None and newer is not None:
                self._compare_runs(older, newer)
            return
        row: RunRow | None = self.row(self.selected)
        if row is None:
            return
        if self.pane.jccs.session.analysed is None:
            self.pane.jccs.toast("Run a check first (r) to compare.", "warning")
            return
        self.pane.load_current(then=lambda: self._compare_current(row))

    def _compare_runs(self, older: RunRow, newer: RunRow) -> None:
        """
            Compare two recorded runs.

            Parameters
            ----------
            older : RunRow
                Left run.
            newer : RunRow
                Right run.

            Returns
            ----------
            None
                Nothing.
        """
        notes: list[str] = [self._settings_note(older.fail_on, older.strict, newer.fail_on, newer.strict, older.payload["selection"],
                                                newer.payload["selection"], "both runs")]
        notes.append("Findings: only against the snapshot run.")
        modal: CompareModal = CompareModal((f"Run #{older.id} {older.local}", f"Run #{newer.id} {newer.local}"),
                                           compare_rows(older.payload, newer.payload), notes, on_copy=lambda text: self.pane.jccs.copy(text, "comparison"))
        self.pane.jccs.push_screen(modal)

    @staticmethod
    def _settings_note(left_fail_on: str, left_strict: bool, right_fail_on: str, right_strict: bool, left_selection: str,
                       right_selection: str, both: str) -> str:
        """
            Line on the settings of two sides: `fail on minor in both; same selection signature`.

            Parameters
            ----------
            left_fail_on : str
                `fail_on` of the left side.
            left_strict : bool
                Strict of the left side.
            right_fail_on : str
                `fail_on` of the right side.
            right_strict : bool
                Strict of the right side.
            left_selection : str
                Selection signature of the left side.
            right_selection : str
                Selection signature of the right side.
            both : str
                Name of both sides.

            Returns
            ----------
            str
                The line.
        """
        parts: list[str] = []
        if left_fail_on == right_fail_on and left_strict == right_strict:
            parts.append(f"fail on {left_fail_on} in {both}" + ("; strict in both" if left_strict else ""))
        else:
            parts.append(f"different settings: fail on {left_fail_on}{' strict' if left_strict else ''} then {right_fail_on}{' strict' if right_strict else ''}")
        parts.append("same selection signature" if left_selection == right_selection else "different selection: the rules, their settings or the files differ")
        return "; ".join(parts)

    def _compare_current(self, row: RunRow) -> None:
        """
            Compare a run with the current report; against the snapshot run, add the new and fixed findings.

            Parameters
            ----------
            row : RunRow
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        current: CurrentNumbers | None = self.pane.current
        session: Any = self.pane.jccs.session
        if current is None or session.analysed is None or session.report is None:
            self.pane.jccs.toast("Run a check first (r) to compare.", "warning")
            return
        right: dict[str, Any] = {"files": current.files, "lines": current.lines, "fatal": current.fatal, "major": current.major, "minor": current.minor,
                                 "info": current.info, "counted": current.counted, "review": current.review, "score": current.score, "grade": current.grade}
        notes: list[str] = [self._settings_note(row.fail_on, row.strict, current.fail_on, current.strict, row.payload["selection"],
                                                current.selection, "both")]
        if current.partial:
            notes.append("the current report is partial")
        history: HistoryLoad | None = self.pane.history
        snapshot_run: int | None = history.snapshot_run if history is not None else None
        header: tuple[str, str] = (f"Run #{row.id} {row.local}", f"Current report (UI run #{session.run_number})")
        lines: list[tuple[str, str, str, str]] = compare_rows(row.payload, right)
        copy: Any = lambda text: self.pane.jccs.copy(text, "comparison")
        if row.id != snapshot_run or self.pane.snapshot is None or self.pane.snapshot.snapshot is None:
            snapshot_row: RunRow | None = self.row(snapshot_run)
            where: str = f" (#{snapshot_run}, {snapshot_row.local})" if snapshot_row is not None else ""
            notes.append(f"Findings: only against the snapshot run{where}")
            self.pane.jccs.push_screen(CompareModal(header, lines, notes, on_copy=copy))
            return
        snapshot: Any = self.pane.snapshot.snapshot
        backend: Any = self.pane.backend
        root: Any = self.pane.root
        report, analysed = session.report, session.analysed
        partial, selection = current.partial, current.selection

        def opened(result: Any) -> None:
            if result == "findings":
                actions: Any = findings_actions()
                if actions is None or not hasattr(actions, "show_filtered"):
                    self.pane.jccs.toast("Findings are not available.", "warning")
                    return
                from sources.ui.tabs.findings.model import ViewFilters
                actions.show_filtered(self.pane.jccs, ViewFilters(), since_last=True)

        def done(new_fixed: Any) -> None:
            self.pane.jccs.push_screen(CompareModal(header, lines, notes, new_fixed=new_fixed, on_copy=copy), opened)
        self.pane.submit_read("Compare with the snapshot run", tuple(self.pane.last_check_argv()) + ("--since-last",),
                               lambda: backend.compare_since_last(root, report, analysed, snapshot, partial, selection), done, "insights-compare")

    def action_forget(self) -> None:
        """
            `F`: forget this project.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.forget_project()

    def action_copy_commit(self) -> None:
        """
            `y`: copy the full commit hash of the selected run.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.row(self.selected)
        if row is None:
            return
        commit: str = row.payload["git"]["commit"]
        if commit == "-":
            self.pane.jccs.toast("No commit: the run was not in a git work tree.", "warning")
            return
        self.pane.jccs.copy(commit, f"commit {commit[:7]}")

    def action_copy_run(self) -> None:
        """
            `Y`: copy the selected run as text.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.row(self.selected)
        if row is not None:
            self.pane.jccs.copy(run_text(row), f"run #{row.id}")

    def copy_run_json(self) -> None:
        """
            Copy the selected run as JSON (one element of `runs[]`).

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.row(self.selected)
        if row is not None:
            self.pane.jccs.copy(self.pane.backend.to_json(row.payload), f"run #{row.id} as JSON")

    def _sort(self, descending: bool) -> None:
        """
            Sort on the column under the table cursor; the same sort again goes back to newest first.

            Parameters
            ----------
            descending : bool
                Order.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[str] = self.query_one("#history-table", DataTable)
        index: int = table.cursor_column - 1
        key: str = self._shown_columns[index] if 0 <= index < len(self._shown_columns) else "date"
        self.sort = None if self.sort == (key, descending) else (key, descending)
        self.refresh_view()

    def action_sort(self) -> None:
        """
            `s`: sort on the column, ascending.

            Returns
            ----------
            None
                Nothing.
        """
        self._sort(False)

    def action_reverse_sort(self) -> None:
        """
            `S`: sort on the column, descending.

            Returns
            ----------
            None
                Nothing.
        """
        self._sort(True)

    def action_run_menu(self) -> None:
        """
            `.`: the run menu (ui/07 section 4.4).

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.row(self.selected)
        history: HistoryLoad | None = self.pane.history
        is_snapshot: bool = row is not None and history is not None and row.id == history.snapshot_run
        forget: str | None = self.pane.forget_disabled()
        forget_all: str | None = self.pane.forget_disabled(every=True)
        commit: str = row.payload["git"]["commit"] if row is not None else "-"
        entries: list[MenuEntry] = [
            MenuEntry("Compare with current", self.action_compare if row is not None else None, "" if row is not None else "No run selected", "Enter"),
            MenuEntry("Recorded findings of this run", self.recorded_findings if is_snapshot else None,
                      "" if is_snapshot else "Only the snapshot run keeps its findings"),
            MenuEntry("Copy commit", self.action_copy_commit if commit != "-" else None, "" if commit != "-" else "No commit", "y"),
            MenuEntry("Copy run as text", self.action_copy_run if row is not None else None, "", "Y"),
            MenuEntry("Copy run as JSON", self.copy_run_json if row is not None else None),
            MenuEntry("Columns...", self.choose_columns),
            MenuEntry("Forget this project", self.pane.forget_project if forget is None else None, forget or "", "F"),
            MenuEntry("Forget all projects", self.pane.forget_all if forget_all is None else None, forget_all or ""),
        ]
        self.pane.jccs.open_menu(f"Run #{row.id} {row.local}" if row is not None else "History", entries)

    def choose_columns(self) -> None:
        """
            `Columns...`: show or hide run table columns (kept in the UI state).

            Returns
            ----------
            None
                Nothing.
        """
        entries: list[tuple[str, str, bool]] = [(column.key, column.title, column.key in self.pane.columns) for column in RUN_COLUMNS]

        def chosen(values: list[str] | None) -> None:
            if values:
                self.pane.columns = tuple(values)
                self.pane.save_state()
                self.refresh_view()
        self.pane.jccs.push_screen(ChecklistModal("Columns", entries), chosen)

    def recorded_findings(self) -> None:
        """
            Read-only table of the snapshot diagnostics; `Enter` opens the File screen at the line.

            Returns
            ----------
            None
                Nothing.
        """
        if self.pane.snapshot is None or self.pane.snapshot.snapshot is None:
            return
        snapshot: Any = self.pane.snapshot.snapshot
        rows: list[tuple[str, str, str, str, int, bool, bool, bool]] = [
            (item.code, item.check or "", item.severity.value, item.path, item.line, item.counted, item.review, item.fixable) for item in snapshot.diagnostics
        ]

        def opened(target: Any) -> None:
            if target is None:
                return
            actions: Any = findings_actions()
            if actions is None or not hasattr(actions, "open_file"):
                self.pane.jccs.toast("The File screen is not available.", "warning")
                return
            actions.open_file(self.pane.jccs, target[0], target[1])
        self.pane.jccs.push_screen(RecordedFindingsModal(f"Recorded findings of run #{snapshot.run.get('id')} (no messages: the snapshot keeps none)", rows), opened)
