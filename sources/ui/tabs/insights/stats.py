from dataclasses import replace
from typing import TYPE_CHECKING, Any

from textual import events, on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, DataTable, OptionList, Static
from textual.widgets.option_list import Option

from sources.ui.backend.insights import STORE_NO_DIRECTORY, SnapshotLoad, StatsLoad
from sources.ui.modals.dialogs import ChoiceModal, InputModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, textual_bindings
from sources.ui.tabs.insights.keys import STATS_KEYS
from sources.ui.tabs.insights.model import (
    SEVERITY_LEVELS, STATS_SECTIONS, StatsOptions, command_text, lower_min_severity, stats_argv, stats_bar, step_severity, validate_top,
)
from sources.ui.tabs.insights.modals import ChecklistModal
from sources.ui.tabs.insights.parts import ClickText, EmptyBlock

if TYPE_CHECKING:
    from sources.ui.tabs.insights.pane import Pane


# Title of each section (plan 13 section 8.1).
SECTION_TITLES: dict[str, str] = {"rule": "Top rules", "file": "Top files", "category": "Categories", "ruleset": "Rulesets", "language": "Languages", "directory": "Directories", "severity": "Severities"}

# Singular and plural noun of the rows of each section.
SECTION_NOUNS: dict[str, tuple[str, str]] = {"rule": ("rule", "rules"), "file": ("file", "files"), "category": ("category", "categories"), "ruleset": ("ruleset", "rulesets"),
                                             "directory": ("folder", "folders"), "severity": ("severity", "severities")}

# Sections with a density column.
DENSITY_SECTIONS: frozenset[str] = frozenset({"file", "directory"})

# Name of the Directories row of the files at the project root, and how it is shown.
ROOT_DIRECTORY: str = "."

# Label of the root directory row.
ROOT_LABEL: str = "(root)"

# Widest bar of the bars view (ui/07 section 5.3).
MAXIMUM_BAR: int = 60

# Text of the loading state.
LOADING: str = "Loading stats..."


def density_text(value: float | None) -> str:
    """
        Density with two decimals, `n/a` without lines.

        Parameters
        ----------
        value : float | None
            The density.

        Returns
        ----------
        str
            The text.
    """
    return "n/a" if value is None else f"{value:.2f}"


class StatsView(Vertical):
    """
        Stats sub-tab (ui/07 section 5): toolbar with a control per `stats` flag, totals, sections as tables or bars,
        Next actions, click-through to Findings.
        (Vertical -> StatsView)

        Attributes
        ----------
        pane : Pane
            The Insights pane.
        fetching : bool
            Whether a load or recompute runs.
    """

    BINDINGS = textual_bindings(STATS_KEYS)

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
        super().__init__(id="insights-stats", classes="insights-view")
        self.pane: "Pane" = pane
        self.fetching: bool = False

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Banner("", id="stats-banner")
        with Horizontal(classes="insights-toolbar"):
            yield ClickText("", action=self.action_sections, id="stats-by")
            yield ClickText("", action=self.action_view, id="stats-view")
            yield ClickText("", action=self.edit_top, id="stats-top")
        with Horizontal(classes="insights-toolbar"):
            yield ClickText("", action=self.action_all_rows, id="stats-all-rows")
            yield ClickText("", action=self.action_fail_on, id="stats-fail-on")
            yield ClickText("", action=self.choose_min_severity, id="stats-min")
            yield ClickText("", action=self.copy_command, id="stats-command", classes="insights-command")
        with VerticalScroll(id="stats-body"):
            yield Static("", id="stats-totals", markup=False)
            with Horizontal(classes="insights-strip"):
                yield Static("", id="stats-fixable", markup=False)
                yield Button("Fix them", id="stats-fix", classes="insights-small")
            for section in STATS_SECTIONS:
                with Vertical(id=f"stats-section-{section}", classes="stats-section"):
                    yield Static(SECTION_TITLES[section], classes="stats-section-title")
                    yield DataTable(id=f"stats-table-{section}", cursor_type="row", classes="stats-table")
                    yield ClickText("", action=lambda section=section: self.show_all_top(section), id=f"stats-more-{section}", classes="stats-left-out")
                    yield ClickText("", action=self.action_all_rows, id=f"stats-clean-{section}", classes="stats-left-out")
            yield Static("Next", classes="stats-section-title")
            yield OptionList(id="stats-next")
            yield Static("Enter on a row: Findings filtered on it (current report, which may differ from this recorded check)", classes="hint")
        yield EmptyBlock([("record", "Record a full check"), ("retry", "Retry"), ("doctor", "Run doctor")], id="stats-empty")

    def on_mount(self) -> None:
        """
            First drawing.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_view()

    def default_focus(self) -> Widget | None:
        """
            The first shown section.

            Returns
            ----------
            Widget | None
                The widget.
        """
        if not self.is_mounted:
            return None
        for section in self.pane.stats_options.sections:
            return self.query_one(f"#stats-table-{section}", DataTable)
        return None

    # ------------------------------------------------------------------ data

    def in_error(self) -> bool:
        """
            Whether Stats shows an error state.

            Returns
            ----------
            bool
                True when the snapshot cannot be read.
        """
        snapshot: SnapshotLoad | None = self.pane.snapshot
        return snapshot is not None and snapshot.problem is not None

    def data_changed(self) -> None:
        """
            New statistics: redraw.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_view()

    def command(self) -> str:
        """
            Equivalent command (or the command of the focused Next line).

            Returns
            ----------
            str
                The command.
        """
        focused: Any = self.app.focused
        next_list: OptionList = self.query_one("#stats-next", OptionList)
        if focused is next_list and next_list.highlighted is not None:
            option: Option = next_list.get_option_at_index(next_list.highlighted)
            return self.next_command(str(option.id))
        return command_text(stats_argv(None, self.pane.stats_options))

    def export(self) -> tuple[str, Any, str] | None:
        """
            JSON of `stats --json` with the toolbar flags (every row, ST11).

            Returns
            ----------
            tuple[str, Any, str] | None
                Default file name, payload, what; None without statistics.
        """
        if self.pane.stats is None:
            return None
        return f"stats-{self.pane.project_name()}.json", self.pane.stats.payload, "stats JSON"

    def export_argv(self) -> tuple[str, ...]:
        """
            Command line of the export (without `--graph` and `--all-rows`).

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        return stats_argv(self.pane.root, self.pane.stats_options, as_json=True)

    # ------------------------------------------------------------------ drawing

    def _state(self) -> tuple[str, str, tuple[str, ...]] | None:
        """
            Empty or error state (ui/07 section 7, ui/10 E85, E86), None when statistics are shown.

            Returns
            ----------
            tuple[str, str, tuple[str, ...]] | None
                Title, text, buttons.
        """
        snapshot: SnapshotLoad | None = self.pane.snapshot
        if snapshot is None:
            return LOADING, "", ()
        if snapshot.problem is not None:
            if snapshot.problem.kind == STORE_NO_DIRECTORY:
                return "No history: no global directory. Set HOME or JCCS_GLOBAL_DIR.", "Stats read the last recorded full check.", ()
            return f"Cannot read the recorded check: {snapshot.problem.message} Run doctor to move it aside.", snapshot.problem.hint or "", ("doctor", "retry")
        if snapshot.snapshot is None:
            return ("No recorded full check for this project.",
                    f"Reason: {snapshot.missing_reason}. Stats and Score read the last full check recorded in history.", ("record",))
        if self.pane.stats is None:
            return LOADING, "", ()
        return None

    def refresh_view(self) -> None:
        """
            Redraw the toolbar, the strip, the totals, the sections and Next.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        pane: "Pane" = self.pane
        options: StatsOptions = pane.stats_options
        symbols: Any = pane.jccs.symbols
        stats: StatsLoad | None = pane.stats
        recorded: str = stats.recorded_fail_on if stats is not None else (
            str(pane.snapshot.snapshot.run.get("fail_on", "minor")) if pane.snapshot is not None and pane.snapshot.snapshot is not None else "minor")
        by: str = " ".join(f"{symbols['checked'] if section in options.sections else symbols['unchecked']} {section}" for section in STATS_SECTIONS)
        self.query_one("#stats-by", ClickText).update(f"By {by} (b)")
        self.query_one("#stats-by", ClickText).tooltip = "At least one section"
        view: str = f"{symbols['radio_off'] if options.graph else symbols['radio_on']} table {symbols['radio_on'] if options.graph else symbols['radio_off']} bars"
        self.query_one("#stats-view", ClickText).update(f"View {view} (v)")
        self.query_one("#stats-top", ClickText).update(f"Top [{options.top}] (+ -)")
        self.query_one("#stats-all-rows", ClickText).update(f"{symbols['checked'] if options.all_rows else symbols['unchecked']} All rows (a)")
        self.query_one("#stats-fail-on", ClickText).update(f"Fail on [{options.fail_on or f'recorded: {recorded}'}] (f)")
        effective_fail_on: str = options.fail_on or recorded
        applied: str = lower_min_severity(options.min_severity, effective_fail_on)
        minimum: str = options.min_severity if applied == options.min_severity else f"{options.min_severity} (lowered to {applied}: fail on)"
        self.query_one("#stats-min", ClickText).update(f"Min severity [{minimum}] (< >)")
        self.query_one("#stats-command", ClickText).update(command_text(stats_argv(None, options)))
        strips: list[str] = []
        stale: str | None = pane.stale_strip()
        if stale is not None:
            strips.append(stale)
        if options.fail_on is not None and options.fail_on != recorded:
            strips.append(f"recomputed for fail on {options.fail_on}")
        if self.fetching and stats is not None:
            strips.append("recomputing...")
        self.query_one("#stats-banner", Banner).show_text("  ".join(strips) or None, "information")
        body: VerticalScroll = self.query_one("#stats-body", VerticalScroll)
        empty: EmptyBlock = self.query_one("#stats-empty", EmptyBlock)
        state: tuple[str, str, tuple[str, ...]] | None = self._state()
        if state is not None:
            body.display = False
            reason: str | None = pane.record_disabled()
            empty.show(*state, {"record": reason} if reason is not None else None)
            return
        empty.display = False
        body.display = True
        assert stats is not None
        self._fill_totals(stats)
        shown: dict[str, Any] = {section.section.value: section for section in stats.stats.sections}
        for section in STATS_SECTIONS:
            self._fill_section(section, shown.get(section), stats)
        self._fill_next(stats)

    def _fill_totals(self, stats: StatsLoad) -> None:
        """
            Totals, density and fixable blocks with the CLI notes as tooltips.

            Parameters
            ----------
            stats : StatsLoad
                The statistics.

            Returns
            ----------
            None
                Nothing.
        """
        data: Any = stats.stats
        severities: str = ", ".join(f"{level.value} {count}" for level, count in data.severities.items())
        score: str = f"   score {data.run['score']}/100 ({data.run['grade']}) of the recorded check" if "score" in data.run and "grade" in data.run else ""
        totals: Static = self.query_one("#stats-totals", Static)
        totals.update(
            f"Totals   files {data.files}   lines {data.lines}   diagnostics {data.diagnostics} ({severities})   failing {data.counted}   "
            f"to review {data.review}{score}\n"
            f"Density  {density_text(data.density)} failing per 1000 lines of code (lower is better)"
        )
        totals.tooltip = (f"lines of code: non-blank lines\nfailing: at or above {data.fail_on.value}: these make jccs check fail\n"
                          "to review: heuristic or manual checks: never fail, read them by hand")
        fixable: str = f"Fixable  {data.fixable} of {data.diagnostics} diagnostics have a safe fix"
        self.query_one("#stats-fixable", Static).update(fixable)
        fix: Button = self.query_one("#stats-fix", Button)
        fix.display = data.fixable > 0
        fix.tooltip = "Fixes session on the current report"

    def _fill_section(self, section: str, data: Any, stats: StatsLoad) -> None:
        """
            One section as a table or bars, with its left-out lines.

            Parameters
            ----------
            section : str
                Section name.
            data : Any
                Its SectionStats, None when not selected.
            stats : StatsLoad
                The statistics.

            Returns
            ----------
            None
                Nothing.
        """
        container: Vertical = self.query_one(f"#stats-section-{section}", Vertical)
        container.display = data is not None
        if data is None:
            return
        graph: bool = self.pane.stats_options.graph
        table: DataTable[str] = self.query_one(f"#stats-table-{section}", DataTable)
        cursor: int = table.cursor_row
        table.clear(columns=True)
        table.show_header = not graph
        fail_on: str = stats.stats.fail_on.value
        symbols: Any = self.pane.jccs.symbols
        if graph:
            table.add_columns("", "", "", "")
            largest: int = max((row.total for row in data.rows), default=0)
            width: int = max(10, min(MAXIMUM_BAR, self.size.width - 60))
            for row in data.rows:
                extra: str = ""
                if section in DENSITY_SECTIONS:
                    extra = f"{density_text(row.density)} per kLOC"
                elif section == "severity" and SEVERITY_LEVELS.index(row.name) < SEVERITY_LEVELS.index(fail_on):
                    extra = f"below {fail_on}: never fails"
                table.add_row(self.row_name(section, row), stats_bar(row.counted, row.total, largest, width, symbols["bar_fill"], symbols["bar_rest"]),
                              f"{row.counted} of {row.total}", extra, key=row.name)
        else:
            headers: list[str] = ["name", "title", "failing", "all"] if section == "rule" else ["name", "failing", "all"]
            if section in DENSITY_SECTIONS:
                headers.append("per kLOC")
            if section == "severity":
                headers.append("note")
            table.add_columns(*headers)
            for row in data.rows:
                cells: list[str] = [self.row_name(section, row)]
                if section == "rule":
                    cells.append(row.title or row.rule_id or "")
                cells += [str(row.counted), str(row.total)]
                if section in DENSITY_SECTIONS:
                    cells.append(density_text(row.density))
                if section == "severity":
                    cells.append(f"below {fail_on}: never fails" if SEVERITY_LEVELS.index(row.name) < SEVERITY_LEVELS.index(fail_on) else "")
                table.add_row(*cells, key=row.name)
            if not data.rows:
                table.add_row("none", *([""] * (len(headers) - 1)), key="")
        if cursor < table.row_count:
            table.move_cursor(row=cursor, animate=False)
        more: ClickText = self.query_one(f"#stats-more-{section}", ClickText)
        more.display = data.dropped > 0
        more.update(f"  ... {data.dropped} more (--top)")
        clean: ClickText = self.query_one(f"#stats-clean-{section}", ClickText)
        clean.display = data.clean > 0
        noun: str = SECTION_NOUNS[section][0 if data.clean == 1 else 1]
        clean.update(f"  ... {data.clean} {noun} without failing findings (a)")

    @staticmethod
    def row_name(section: str, row: Any) -> str:
        """
            Name cell of a row: `(root)` for the files at the project root.

            Parameters
            ----------
            section : str
                Section.
            row : Any
                StatsRow.

            Returns
            ----------
            str
                The name.
        """
        return ROOT_LABEL if section == "directory" and row.name == ROOT_DIRECTORY else row.name

    def _fill_next(self, stats: StatsLoad) -> None:
        """
            The Next block: the CLI lines as actions (UII-20).

            Parameters
            ----------
            stats : StatsLoad
                The statistics.

            Returns
            ----------
            None
                Nothing.
        """
        data: Any = stats.stats
        options: list[Option] = []
        if data.top_rule:
            options.append(Option(f"Explain {data.top_rule}  why the rule with most failing findings exists and how to fix it", id=f"explain:{data.top_rule}"))
        if data.top_file:
            options.append(Option(f"Findings of {data.top_file}  the file with most failing findings", id=f"file:{data.top_file}"))
        if data.fixable:
            options.append(Option(f"Fix {data.fixable} safe fix{'es' if data.fixable != 1 else ''}  opens 5 Fixes", id="fix"))
        options.append(Option("History  how these numbers changed over time", id="history"))
        next_list: OptionList = self.query_one("#stats-next", OptionList)
        highlighted: int | None = next_list.highlighted
        next_list.clear_options()
        next_list.add_options(options)
        if highlighted is not None and highlighted < len(options):
            next_list.highlighted = highlighted

    # ------------------------------------------------------------------ Next and click-through

    def next_command(self, action: str) -> str:
        """
            CLI command of a Next line.

            Parameters
            ----------
            action : str
                Option id.

            Returns
            ----------
            str
                The command.
        """
        kind, _, value = action.partition(":")
        return {"explain": f"jccs explain {value}", "file": f"jccs check {value}", "fix": "jccs check --fix", "history": "jccs history --graph"}.get(kind, "")

    @on(OptionList.OptionSelected, "#stats-next")
    def _next_selected(self, event: OptionList.OptionSelected) -> None:
        """
            Run the action of a Next line.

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
        self.run_next(str(event.option.id))

    def run_next(self, action: str) -> None:
        """
            Action of a Next line (ui/07 section 5.4).

            Parameters
            ----------
            action : str
                Option id.

            Returns
            ----------
            None
                Nothing.
        """
        kind, _, value = action.partition(":")
        if kind == "explain":
            self.pane.jccs.open_explain(value)
        elif kind == "file":
            self.findings(frozenset({value}), None, None, None, "file")
        elif kind == "fix":
            self.pane.jccs.show_tab("fixes")
        elif kind == "history":
            self.pane.metric = "counted"
            self.pane.save_state()
            self.pane.jccs.show_tab("insights", "history")

    @on(DataTable.RowSelected, ".stats-table")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` or double-click on a section row: Findings filtered on it (UII-11).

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
        section: str = (event.data_table.id or "").removeprefix("stats-table-")
        name: str = str(event.row_key.value or "")
        if name:
            self.open_row(section, name)

    def open_row(self, section: str, name: str) -> None:
        """
            Open Findings with the filter of a row (ui/07 section 5.5).

            Parameters
            ----------
            section : str
                Section.
            name : str
                Row name.

            Returns
            ----------
            None
                Nothing.
        """
        if section == "rule":
            self.findings(frozenset(), name, None, None, "rule")
        elif section == "file":
            self.findings(frozenset({name}), None, None, None, "file")
        elif section == "category":
            self.findings(frozenset(), None, name, None, "category")
        elif section == "directory":
            if name == ROOT_DIRECTORY and self.pane.snapshot is not None and self.pane.snapshot.snapshot is not None:
                files: frozenset[str] = frozenset(path for path in self.pane.snapshot.snapshot.files if "/" not in path)
                self.findings(files or frozenset({"(none)"}), None, None, None, "directory")
            else:
                self.findings(frozenset(), None, None, f"{name}/", "directory")
        elif section == "severity":
            self.findings(frozenset(), None, None, None, "severity", severity=name)

    def findings(self, files: frozenset[str], rule: str | None, category: str | None, path: str | None, source: str, *,
                 severity: str | None = None) -> None:
        """
            Show Findings with view filters, and say that the numbers came from the recorded check.

            Parameters
            ----------
            files : frozenset[str]
                Exact files.
            rule : str | None
                Rule code.
            category : str | None
                Category.
            path : str | None
                Path prefix.
            source : str
                Section (for the message).
            severity : str | None
                The only severity listed.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            from sources.ui.tabs.findings.actions import show_filtered
            from sources.ui.tabs.findings.model import ViewFilters
        except ImportError:
            self.pane.jccs.toast("Findings are not available.", "warning")
            return
        values: dict[str, Any] = {"files": files}
        if rule:
            values["rules"] = rule
        if category:
            values["category"] = category
        if path:
            values["path"] = path
        if severity:
            values["severities"] = frozenset({severity})
            values["review"] = False
        show_filtered(self.pane.jccs, replace(ViewFilters(), **values))
        when: str = self.pane.snapshot.described.removeprefix("last check ").split(",")[0] if self.pane.snapshot is not None else ""
        self.pane.jccs.toast(f"Filtered from Stats (recorded check of {when}); the current report may differ.")

    # ------------------------------------------------------------------ toolbar

    def set_options(self, options: StatsOptions) -> None:
        """
            Apply new toolbar values and recompute (debounced).

            Parameters
            ----------
            options : StatsOptions
                The values.

            Returns
            ----------
            None
                Nothing.
        """
        if options == self.pane.stats_options:
            return
        graph_only: bool = replace(options, graph=self.pane.stats_options.graph) == self.pane.stats_options
        self.pane.stats_options = options
        if graph_only:
            self.refresh_view()
            return
        self.pane.recompute_stats()

    def copy_command(self) -> None:
        """
            Click on the command: copy it.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.jccs.copy(command_text(stats_argv(None, self.pane.stats_options)))

    def action_sections(self) -> None:
        """
            `b`: the sections checklist (the last checked one stays).

            Returns
            ----------
            None
                Nothing.
        """
        options: StatsOptions = self.pane.stats_options
        entries: list[tuple[str, str, bool]] = [(section, SECTION_TITLES[section], section in options.sections) for section in STATS_SECTIONS]

        def chosen(values: list[str] | None) -> None:
            if values:
                self.set_options(replace(self.pane.stats_options, sections=tuple(item for item in STATS_SECTIONS if item in values)))
        self.pane.jccs.push_screen(ChecklistModal("Sections (--by)", entries), chosen)

    def action_view(self) -> None:
        """
            `v`: table or bars (`--graph`).

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, graph=not self.pane.stats_options.graph))

    def action_top_up(self) -> None:
        """
            `+`: Top + 1.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, top=self.pane.stats_options.top + 1))

    def action_top_down(self) -> None:
        """
            `-`: Top - 1 (never below 1, ST4).

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, top=max(1, self.pane.stats_options.top - 1)))

    def edit_top(self) -> None:
        """
            Click on Top: type a value (refused below 1).

            Returns
            ----------
            None
                Nothing.
        """
        def chosen(value: str | None) -> None:
            if value is not None:
                self.set_options(replace(self.pane.stats_options, top=int(value.strip())))
        self.pane.jccs.push_screen(InputModal("Top", "Rows per section (--top):", str(self.pane.stats_options.top), validate=validate_top), chosen)

    def show_all_top(self, section: str) -> None:
        """
            `... n more (--top)`: Top becomes the size of that section.

            Parameters
            ----------
            section : str
                Section.

            Returns
            ----------
            None
                Nothing.
        """
        stats: StatsLoad | None = self.pane.stats
        if stats is None:
            return
        for data in stats.stats.sections:
            if data.section.value == section:
                self.set_options(replace(self.pane.stats_options, top=len(data.rows) + data.dropped))

    def action_all_rows(self) -> None:
        """
            `a`: rows without failing findings (`--all-rows`).

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, all_rows=not self.pane.stats_options.all_rows))

    def action_fail_on(self) -> None:
        """
            `f`: the Fail on menu (recorded, or another level recomputed from the snapshot, ST7).

            Returns
            ----------
            None
                Nothing.
        """
        recorded: str = self.pane.stats.recorded_fail_on if self.pane.stats is not None else "minor"
        choices: list[tuple[str, str]] = [("recorded", f"recorded ({recorded})"), *((level, level) for level in SEVERITY_LEVELS)]

        def chosen(value: str | None) -> None:
            if value is not None:
                self.set_options(replace(self.pane.stats_options, fail_on=None if value == "recorded" else value))
        self.pane.jccs.push_screen(ChoiceModal("Fail on (--fail-on)", choices, self.pane.stats_options.fail_on or "recorded"), chosen)

    def choose_min_severity(self) -> None:
        """
            Click on Min severity: the list of levels.

            Returns
            ----------
            None
                Nothing.
        """
        def chosen(value: str | None) -> None:
            if value is not None:
                self.set_options(replace(self.pane.stats_options, min_severity=value))
        self.pane.jccs.push_screen(ChoiceModal("Min severity (--min-severity)", [(level, level) for level in SEVERITY_LEVELS],
                                               self.pane.stats_options.min_severity), chosen)

    def action_min_down(self) -> None:
        """
            `<`: lower Min severity.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, min_severity=step_severity(self.pane.stats_options.min_severity, -1)))

    def action_min_up(self) -> None:
        """
            `>`: raise Min severity.

            Returns
            ----------
            None
                Nothing.
        """
        self.set_options(replace(self.pane.stats_options, min_severity=step_severity(self.pane.stats_options.min_severity, 1)))

    def _focused_row(self) -> tuple[str, str] | None:
        """
            Section and row name under the cursor of the focused section table.

            Returns
            ----------
            tuple[str, str] | None
                The pair, None when no section table is focused.
        """
        focused: Any = self.app.focused
        if not isinstance(focused, DataTable) or not (focused.id or "").startswith("stats-table-") or focused.row_count == 0:
            return None
        key: Any = focused.coordinate_to_cell_key(focused.cursor_coordinate).row_key
        return (focused.id or "").removeprefix("stats-table-"), str(key.value or "")

    def action_open_row(self) -> None:
        """
            `Enter` (bound when the table does not take it): Findings filtered on the focused row.

            Returns
            ----------
            None
                Nothing.
        """
        row: tuple[str, str] | None = self._focused_row()
        if row is not None and row[1]:
            self.open_row(*row)

    def action_explain_row(self) -> None:
        """
            `e`: explain the rule of the focused rule row.

            Returns
            ----------
            None
                Nothing.
        """
        row: tuple[str, str] | None = self._focused_row()
        if row is None or row[0] != "rule" or not row[1]:
            self.pane.jccs.toast("Select a row of Top rules first.", "warning")
            return
        self.pane.jccs.open_explain(row[1])

    def selected_code(self) -> str | None:
        """
            Rule code under the cursor (global `E`).

            Returns
            ----------
            str | None
                The code.
        """
        row: tuple[str, str] | None = self._focused_row()
        return row[1] if row is not None and row[0] == "rule" and row[1] else None

    def on_click(self, event: events.Click) -> None:
        """
            Right click on a section row: its menu (`Copy name`, and for rules `Explain`, `Show in Rules`).

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if event.button != 3:
            return
        event.stop()
        row: tuple[str, str] | None = self._focused_row()
        if row is None or not row[1]:
            return
        section, name = row
        entries: list[MenuEntry] = [
            MenuEntry("Findings filtered on it", lambda: self.open_row(section, name), key="Enter"),
            MenuEntry("Copy name", lambda: self.pane.jccs.copy(name)),
        ]
        if section == "rule":
            entries.append(MenuEntry("Explain", lambda: self.pane.jccs.open_explain(name), key="e"))
            entries.append(MenuEntry("Show in Rules", lambda: self.pane.jccs.show_tab("rules")))
        self.pane.jccs.open_menu(f"{SECTION_TITLES[section]}: {name}", entries)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons.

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
        if button == "stats-fix":
            self.pane.jccs.show_tab("fixes")
        elif button.endswith("record"):
            self.pane.action_record()
        elif button.endswith("retry"):
            self.pane.retry_history()
        elif button.endswith("doctor"):
            self.pane.jccs.show_tab("system", "doctor")
