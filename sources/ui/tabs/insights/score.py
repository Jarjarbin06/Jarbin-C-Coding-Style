from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import events, on
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Static

from sources.constants import STORE_NO_DIRECTORY
from sources.ui.backend.insights import CurrentNumbers, RunRow, ScoreLoad, SnapshotLoad, grade_range
from sources.ui.modals.dialogs import InputModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.insights.keys import SCORE_KEYS
from sources.ui.tabs.insights.model import ScoreOptions, command_text, score_argv, sparkline, validate_fail_under
from sources.ui.tabs.insights.modals import BadgeModal
from sources.ui.tabs.insights.parts import ClickText, EmptyBlock
from sources.ui.widgets.score_gauge import ScoreGauge

if TYPE_CHECKING:
    from sources.ui.tabs.insights.pane import Pane


# Keys bound by the view itself (the badge dialog and the sparkline have their own).
OWN_ACTIONS: frozenset[str] = frozenset({"insights.open_badge", "insights.spark_open"})

# Default badge file (as the CLI examples).
BADGE_FILE: str = "coding-style.svg"

# Text of the loading state.
LOADING: str = "Loading score..."


class ScoreSparkline(Widget, can_focus=True):
    """
        Recorded scores of the full runs with the selection of the snapshot run, oldest left (ui/07 section 6.5):
        `Left`, `Right` move a cursor, `Enter` or a click opens History at that run; hover shows date and score.
        (Widget -> ScoreSparkline)

        Attributes
        ----------
        runs : tuple[RunRow, ...]
            The runs, oldest first.
        reference : int | None
            Run id of the trend reference (marked under it).
        cursor : int
            Index under the cursor.
        levels : str
            Level characters.
    """

    BINDINGS: list[BindingType] = [
        Binding("left", "move(-1)", "Previous run", show=False),
        Binding("right", "move(1)", "Next run", show=False),
        Binding("enter", "open", "History at that run", show=False),
    ]

    class Open(Message):
        """
            Open History at a run.
            (Message -> Open)

            Attributes
            ----------
            run_id : int
                The run.
        """

        def __init__(self, run_id: int) -> None:
            """
                Create the message.

                Parameters
                ----------
                run_id : int
                    The run.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.run_id: int = run_id

    def __init__(self, *, id: str | None = None) -> None:
        """
            Create the sparkline.

            Parameters
            ----------
            id : str | None
                Widget id.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=id)
        self.runs: tuple[RunRow, ...] = ()
        self.reference: int | None = None
        self.cursor: int = -1
        self.levels: str = "▁▂▃▄▅▆▇█"

    def show(self, runs: Sequence[RunRow], reference: int | None, levels: str) -> None:
        """
            Draw runs.

            Parameters
            ----------
            runs : Sequence[RunRow]
                Runs, oldest first.
            reference : int | None
                Reference run id.
            levels : str
                Level characters.

            Returns
            ----------
            None
                Nothing.
        """
        self.runs, self.reference, self.levels = tuple(runs), reference, levels
        self.cursor = len(self.runs) - 1
        self.refresh(layout=True)

    def get_content_height(self, container: Any, viewport: Any, width: int) -> int:
        """
            Two lines: the levels and the reference marker.

            Parameters
            ----------
            container : Any
                Container size.
            viewport : Any
                Viewport size.
            width : int
                Width.

            Returns
            ----------
            int
                Lines.
        """
        return 2

    def render(self) -> Text:
        """
            Draw the sparkline.

            Returns
            ----------
            Text
                The line and the marker line.
        """
        text: Text = Text("  ")
        line: str = sparkline([int(row.payload["score"]) for row in self.runs], self.levels)
        for index, character in enumerate(line):
            text.append(character, "reverse" if index == self.cursor and self.has_focus else "")
        marker: str = "".join("^" if row.id == self.reference else " " for row in self.runs)
        text.append(f"\n  {marker.rstrip()}")
        return text

    def on_mouse_move(self, event: events.MouseMove) -> None:
        """
            Hover: date and score of the run.

            Parameters
            ----------
            event : events.MouseMove
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        index: int = event.x - 2
        self.tooltip = f"{self.runs[index].local}  score {self.runs[index].payload['score']} {self.runs[index].payload['grade']}" if 0 <= index < len(self.runs) else None

    def on_click(self, event: events.Click) -> None:
        """
            Click a cell: History at that run.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        index: int = event.x - 2
        if 0 <= index < len(self.runs) and event.y == 0:
            self.cursor = index
            self.post_message(self.Open(self.runs[index].id))

    def action_move(self, step: int) -> None:
        """
            Move the cursor.

            Parameters
            ----------
            step : int
                -1 or 1.

            Returns
            ----------
            None
                Nothing.
        """
        if self.runs:
            self.cursor = max(0, min(len(self.runs) - 1, self.cursor + step))
            self.refresh()

    def action_open(self) -> None:
        """
            `Enter`: History at the run under the cursor.

            Returns
            ----------
            None
                Nothing.
        """
        if 0 <= self.cursor < len(self.runs):
            self.post_message(self.Open(self.runs[self.cursor].id))


class ScoreView(Vertical):
    """
        Score sub-tab (ui/07 section 6): gauge, values, formula, trend, current report score, badge and shields.
        (Vertical -> ScoreView)

        Attributes
        ----------
        pane : Pane
            The Insights pane.
        fetching : bool
            Whether a load runs.
    """

    BINDINGS = textual_bindings(tuple(binding for binding in SCORE_KEYS if binding.action not in OWN_ACTIONS))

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
        super().__init__(id="insights-score", classes="insights-view")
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
        yield Banner("", id="score-banner")
        with Horizontal(classes="insights-toolbar"):
            yield ClickText("", action=self.action_strict, id="score-strict")
            yield ClickText("", action=self.action_fail_under, id="score-fail-under")
            yield ClickText("", action=self.copy_command, id="score-command", classes="insights-command")
        with VerticalScroll(id="score-body"):
            with Horizontal(id="score-main"):
                with Vertical(id="score-left"):
                    yield Static("Score of the recorded full check", classes="stats-section-title")
                    yield ScoreGauge(id="score-gauge")
                    yield Static("", id="score-values", markup=False)
                with Vertical(id="score-right"):
                    yield Static("How the score is computed", classes="stats-section-title")
                    yield Static("", id="score-formula", markup=False)
                    yield Static("", id="score-trend", markup=False)
                    yield ScoreSparkline(id="score-sparkline")
                    yield Static("", id="score-spark-note", markup=False)
                    yield Static("", id="score-current", markup=False)
            yield Static("", id="score-badge", markup=False)
            yield Static("", id="score-shields", markup=False)
            with Horizontal(classes="insights-strip"):
                yield Button("Save badge... (b)", id="score-save-badge", classes="insights-small")
                yield Button("Copy shields JSON (B)", id="score-copy-shields", classes="insights-small")
                yield Button("Copy JSON (c)", id="score-copy-json", classes="insights-small")
                yield Button("Record a full check", id="score-record", classes="insights-small")
        yield EmptyBlock([("record", "Record a full check"), ("retry", "Retry"), ("doctor", "Run doctor")], id="score-empty")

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
            First focus: the sparkline (the toolbar toggles are keys and clicks, not focusable fields).

            Returns
            ----------
            Widget | None
                The sparkline.
        """
        return self.query_one("#score-sparkline", ScoreSparkline) if self.is_mounted else None

    # ------------------------------------------------------------------ data

    def in_error(self) -> bool:
        """
            Whether Score shows an error state.

            Returns
            ----------
            bool
                True when the snapshot cannot be read.
        """
        snapshot: SnapshotLoad | None = self.pane.snapshot
        return snapshot is not None and snapshot.problem is not None

    def data_changed(self) -> None:
        """
            New score: redraw.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_view()

    def command(self) -> str:
        """
            Equivalent command.

            Returns
            ----------
            str
                `jccs score ...`.
        """
        return command_text(score_argv(None, self.pane.score_options))

    def export(self) -> tuple[str, Any, str] | None:
        """
            JSON of `score --json` with strict and fail under (UII-12: never the current report score).

            Returns
            ----------
            tuple[str, Any, str] | None
                Default file name, payload, what; None without a score.
        """
        if self.pane.score is None:
            return None
        return f"score-{self.pane.project_name()}.json", self.pane.score.payload, "score JSON"

    def export_argv(self) -> tuple[str, ...]:
        """
            Command line of the export.

            Returns
            ----------
            tuple[str, ...]
                The arguments.
        """
        return score_argv(self.pane.root, self.pane.score_options, extra=("--json",))

    # ------------------------------------------------------------------ drawing

    def _state(self) -> tuple[str, str, tuple[str, ...]] | None:
        """
            Empty or error state (ui/07 section 7), None when the score is shown.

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
                return "No history: no global directory. Set HOME or JCCS_GLOBAL_DIR.", "Score reads the last recorded full check.", ()
            return f"Cannot read the recorded check: {snapshot.problem.message} Run doctor to move it aside.", snapshot.problem.hint or "", ("doctor", "retry")
        if snapshot.snapshot is None:
            return ("No recorded full check for this project.",
                    f"Reason: {snapshot.missing_reason}. Stats and Score read the last full check recorded in history.", ("record",))
        if self.pane.score is None:
            return LOADING, "", ()
        return None

    def refresh_view(self) -> None:
        """
            Redraw the toolbar and the score.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        pane: "Pane" = self.pane
        options: ScoreOptions = pane.score_options
        symbols: Any = pane.jccs.symbols
        score: ScoreLoad | None = pane.score
        self.query_one("#score-strict", ClickText).update(f"{symbols['checked'] if options.strict else symbols['unchecked']} Strict (t)")
        status: str = ""
        if options.fail_under is not None and score is not None:
            value: int = score.score.value
            status = ": met" if value >= options.fail_under else f": not met, {value} < {options.fail_under}"
        self.query_one("#score-fail-under", ClickText).update(f"Fail under [{'' if options.fail_under is None else options.fail_under}] (u){status}")
        self.query_one("#score-command", ClickText).update(self.command())
        self.query_one("#score-banner", Banner).show_text(pane.stale_strip(), "information")
        body: VerticalScroll = self.query_one("#score-body", VerticalScroll)
        empty: EmptyBlock = self.query_one("#score-empty", EmptyBlock)
        state: tuple[str, str, tuple[str, ...]] | None = self._state()
        reason: str | None = pane.record_disabled()
        record: Button = self.query_one("#score-record", Button)
        record.disabled = reason is not None
        record.tooltip = reason or "Updates the recorded score with the current files."
        if state is not None:
            body.display = False
            empty.show(*state, {"record": reason} if reason is not None else None)
            return
        empty.display = False
        body.display = True
        assert score is not None
        self._fill(score, options)

    def _fill(self, score: ScoreLoad, options: ScoreOptions) -> None:
        """
            Gauge, values, formula, trend, current report, badge and shields.

            Parameters
            ----------
            score : ScoreLoad
                The score.
            options : ScoreOptions
                Toolbar.

            Returns
            ----------
            None
                Nothing.
        """
        pane: "Pane" = self.pane
        symbols: Any = pane.jccs.symbols
        value: Any = score.score
        self.query_one("#score-gauge", ScoreGauge).show(value.value, value.grade, grade_range(value.grade), options.fail_under,
                                                         symbols["bar_fill"], symbols["bar_rest"])
        counts: Any = value.counts
        counted: str = f"fatal {counts.fatal}  major {counts.major}  minor {counts.minor}" + (f"  review {counts.review}" if score.strict else "")
        note: str = "strict: every severity and review items count" if score.strict else f"failing findings (fail on {score.fail_on})"
        weights: str = "fatal 10, major 3, minor 1" + (", review 0.5" if score.strict else "")
        self.query_one("#score-values", Static).update(
            f"Counted  {counted}\n         {note}\nLines    {value.lines} non-blank lines of code\n"
            f"Density  {float(value.density):.1f} per kLOC\n         weighted failing findings: {weights}"
        )
        numbers: dict[str, str] = pane.backend.formula(value)
        review: str = f" + 0.5 x review {counts.review}" if score.strict else ""
        self.query_one("#score-formula", Static).update(
            f"weighted = 10 x fatal {counts.fatal} + 3 x major {counts.major} + 1 x minor {counts.minor}{review} = {numbers['weighted']}\n"
            f"kloc     = max(1, {value.lines} / 1000) = {numbers['kloc']}\n"
            f"density  = {numbers['weighted']} / {numbers['kloc']} = {numbers['density']}\n"
            f"score    = floor(100 / (1 + {numbers['density']} / 10) + 0.5) = {numbers['score']}\n"
            f"grade    = {numbers['grade']}"
        )
        trend: str
        if score.reference_problem is not None:
            trend = "Trend  -  history store unavailable"
        elif score.reference is None:
            trend = "Trend  -  no earlier full run with the same selection"
        else:
            delta: int = value.value - int(score.reference.payload["score"])
            trend = f"Trend  {delta:+d} since {score.reference.day} (score then {score.reference.payload['score']})"
            if score.strict:
                trend += " (recorded, not strict)"
        self.query_one("#score-trend", Static).update(trend)
        self.query_one("#score-sparkline", ScoreSparkline).show(score.sparkline, score.reference.id if score.reference else None, symbols["sparkline"])
        self.query_one("#score-spark-note", Static).update(f"  last {len(score.sparkline)} full runs with the same selection" if score.sparkline else "")
        self.query_one("#score-current", Static).update(self._current_line())
        colour, name = score.badge_colour
        self.query_one("#score-badge", Static).update(f"Badge  [ coding style | {value.value} {value.grade} ]   {name} {colour}, flat, 20 px, "
                                                      f"{score.badge_width} px wide   title: {score.badge_title}")
        self.query_one("#score-shields", Static).update(f"Shields {pane.backend.to_json(score.shields, indent=None).strip()}")

    def _current_line(self) -> str:
        """
            `Current report of this UI (not recorded): 61 D` (ui/07 section 6.8); never exported.

            Returns
            ----------
            str
                The line, "" without a current report.
        """
        current: CurrentNumbers | None = self.pane.current
        if current is None or self.pane.jccs.session.analysed is None:
            return ""
        partial: str = " (partial run, not comparable)" if current.partial else ""
        return f"Current report of this UI (not recorded): {current.score} {current.grade}{partial}"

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

    def action_strict(self) -> None:
        """
            `t`: strict (`--strict`), recomputed from the snapshot.

            Returns
            ----------
            None
                Nothing.
        """
        self.pane.score_options = replace(self.pane.score_options, strict=not self.pane.score_options.strict)
        self.pane.recompute_score()
        self.refresh_view()

    def action_fail_under(self) -> None:
        """
            `u`: fail under (0 to 100, empty clears it), kept per project; informational only.

            Returns
            ----------
            None
                Nothing.
        """
        current: int | None = self.pane.score_options.fail_under

        def chosen(value: str | None) -> None:
            if value is None:
                return
            self.pane.score_options = replace(self.pane.score_options, fail_under=int(value.strip()) if value.strip() else None)
            self.pane.save_state()
            self.pane.recompute_score()
            self.pane.history_view.refresh_view()
            self.refresh_view()
        self.pane.jccs.push_screen(InputModal("Fail under", "Score threshold (--fail-under, 0 to 100, empty clears it):",
                                              "" if current is None else str(current), validate=validate_fail_under), chosen)

    @on(ScoreGauge.Clicked)
    def _gauge_clicked(self, event: ScoreGauge.Clicked) -> None:
        """
            A click on the gauge edits fail under.

            Parameters
            ----------
            event : ScoreGauge.Clicked
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_fail_under()

    @on(ScoreSparkline.Open)
    def _spark_open(self, event: ScoreSparkline.Open) -> None:
        """
            History at a run of the sparkline.

            Parameters
            ----------
            event : ScoreSparkline.Open
                The request.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.pane.history_view.selected = event.run_id
        self.pane.jccs.show_tab("insights", "history")
        self.pane.history_view.refresh_view()

    def action_badge(self) -> None:
        """
            `b`: save the badge (preview, path, replace confirmation, `export` job).

            Returns
            ----------
            None
                Nothing.
        """
        score: ScoreLoad | None = self.pane.score
        if score is None or self.pane.root is None:
            self.pane.jccs.toast("No recorded score yet.", "warning")
            return
        colour, name = score.badge_colour
        preview: str = (f"[ coding style | {score.score.value} {score.score.grade} ]\n"
                        f"value colour {name} {colour}, flat, 20 px high, {score.badge_width} px wide\n"
                        f"title: {score.badge_title}" + ("\nstrict score (score --strict --badge)" if score.strict else ""))
        content: str = score.badge

        def save(path: Path, modal: BadgeModal) -> None:
            argv: tuple[str, ...] = score_argv(self.pane.root, self.pane.score_options, extra=("--badge", str(path)))
            self.pane.save_text(content, path.name, "Save badge", argv, path=path, done=modal.saved_to, failed=modal.failed)

        def opener(path: Path) -> None:
            self.pane.jccs.open_url(path.resolve().as_uri())
        self.pane.jccs.push_screen(BadgeModal(preview, self.pane.root / BADGE_FILE, save, opener))

    def action_shields(self) -> None:
        """
            `B`: copy the shields JSON (`score --shields`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.pane.score is None:
            self.pane.jccs.toast("No recorded score yet.", "warning")
            return
        self.pane.jccs.copy(self.pane.backend.to_json(self.pane.score.shields, indent=None), "shields JSON")

    def save_shields(self) -> None:
        """
            Save the shields JSON to a file (`jccs score --shields > <file>`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.pane.score is None:
            self.pane.jccs.toast("No recorded score yet.", "warning")
            return
        self.pane.save_text(self.pane.backend.to_json(self.pane.score.shields, indent=None), f"shields-{self.pane.project_name()}.json",
                            "Save shields JSON", score_argv(self.pane.root, self.pane.score_options, extra=("--shields",)))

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
        if button == "score-save-badge":
            self.action_badge()
        elif button == "score-copy-shields":
            self.action_shields()
        elif button == "score-copy-json":
            self.pane.action_copy_json()
        elif button.endswith("record"):
            self.pane.action_record()
        elif button.endswith("retry"):
            self.pane.retry_history()
        elif button.endswith("doctor"):
            self.pane.jccs.show_tab("system", "doctor")
