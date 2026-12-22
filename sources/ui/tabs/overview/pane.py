from typing import Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, OptionList
from textual.widgets.option_list import Option

from sources.constants import SEVERITY_NAMES_ASCENDING
from sources.ui.widgets.check_tile import PlainText
from sources.ui.backend.addons import crash_lines, no_language_banner
from sources.ui.backend.check import CheckRun, ReportModel, top_counts
from sources.ui.jobs import JobKind, JobSpec
from sources.ui.run_settings import RunSettings, current
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.findings import actions
from sources.ui.tabs.findings.model import ViewFilters, current_model, current_run, stale_reasons, track_event
from sources.ui.tabs.overview.keys import KEYS
from sources.ui.text import date_time, home_relative, plural, seconds
from sources.ui.widgets.check_tile import CheckTile


# Number of analysed files from which a project is large (ui/10 E28).
LARGE_PROJECT_FILES: int = 5000

# Width of the score gauge and limit bars, in cells.
GAUGE_WIDTH: int = 25

# Severity tiles of the Overview, in order (ui/04 section 4).
SEVERITY_TILES: tuple[str, ...] = ("fatal", "major", "minor", "info", "review", "hidden", "new", "known", "fixed")

# Key of the trend rows in `session.extra`.
EXTRA_TREND: str = "overview.trend"

# Projects already warned as large in this session (ui/10 E28: once per project and session).
_LARGE_WARNED: set[str] = set()


def sparkline(values: list[int], symbols: Any) -> str:
    """
        One-line chart of some values (ui/03 sparkline glyphs, ASCII set included).

        Parameters
        ----------
        values : list[int]
            Values, oldest first.
        symbols : Any
            Symbol set.

        Returns
        ----------
        str
            The line.
    """
    glyphs: str = symbols["sparkline"]
    if not values:
        return ""
    high: int = max(values)
    low: int = min(values)
    span: int = max(1, high - low)
    return "".join(glyphs[min(len(glyphs) - 1, (value - low) * (len(glyphs) - 1) // span)] for value in values)


def bar(fraction: float, width: int, symbols: Any) -> str:
    """
        Gauge `[#####-----]` of a fraction.

        Parameters
        ----------
        fraction : float
            0 to 1.
        width : int
            Cells inside the brackets.
        symbols : Any
            Symbol set.

        Returns
        ----------
        str
            The gauge.
    """
    filled: int = max(0, min(width, round(fraction * width)))
    return "[" + symbols["bar_fill"] * filled + symbols["bar_rest"] * (width - filled) + "]"


class Pane(TabPane):
    """
        Overview tab (ui/04 section 4): verdict, score, limits, severity tiles, trend, top rules and files, last run,
        scope and settings, quick actions; every part opens the screen that details it.
        (TabPane -> Pane)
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
        self._restored: str | None = None
        self._top_rule_codes: list[str] = []
        self._top_file_paths: list[str] = []

    # ------------------------------------------------------------------ layout

    def compose(self) -> Any:
        """
            Build the pane.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="overview-setup"):
            yield PlainText("", id="overview-setup-text", classes="banner -warning")
            yield CheckTile("[ Set up with a preset ]", id="overview-setup-init", classes="overview-setup-action")
            yield CheckTile("[ Check with the defaults ]", id="overview-setup-check", classes="overview-setup-action")
        yield Banner("", "information", id="overview-restored")
        yield Banner("", "warning", id="overview-stale")
        yield Banner("", "error", id="overview-error")
        yield Banner("", "warning", id="overview-notes")
        with VerticalScroll(id="overview-body"):
            with Horizontal(id="overview-top", classes="overview-row"):
                yield CheckTile(id="overview-verdict", classes="overview-panel")
                yield CheckTile(id="overview-score", classes="overview-panel")
                yield CheckTile(id="overview-limits", classes="overview-panel")
            with Horizontal(id="overview-severities", classes="overview-row"):
                for name in SEVERITY_TILES:
                    yield CheckTile(id=f"tile-{name}", classes="severity-tile")
            yield CheckTile(id="overview-trend", classes="overview-panel -wide")
            with Horizontal(id="overview-tops", classes="overview-row"):
                with Vertical(classes="overview-panel"):
                    yield PlainText("Top rules (counted)", classes="overview-title")
                    yield OptionList(id="overview-top-rules")
                with Vertical(classes="overview-panel"):
                    yield PlainText("Top files (counted)", classes="overview-title")
                    yield OptionList(id="overview-top-files")
            with Horizontal(id="overview-info", classes="overview-row"):
                yield CheckTile(id="overview-last-run", classes="overview-panel")
                yield CheckTile(id="overview-scope", classes="overview-panel")
            with Horizontal(id="overview-actions"):
                yield Button("r Run", id="overview-run", variant="primary")
                yield Button("R Options", id="overview-options")
                yield Button("f Fix", id="overview-fix")
                yield Button("X Export", id="overview-export")
                yield Button("w Live", id="overview-live")
                yield Button("E Explain", id="overview-explain")

    def on_mount(self) -> None:
        """
            Give the backend the stdin of `--stdin-filelist` runs and draw.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.backend.check.stdin_source = lambda: current(self.jccs.session).stdin_text()
        self.query_one("#overview-setup-init", CheckTile).set_action(lambda: self.jccs.show_tab("project", "init"))
        self.query_one("#overview-setup-check", CheckTile).set_action(self.jccs.run_check)
        self.query_one("#overview-verdict", CheckTile).set_action(lambda: actions.show_filtered(self.jccs, ViewFilters()))
        self.query_one("#overview-score", CheckTile).set_action(lambda: self.jccs.show_tab("insights", "score"))
        self.query_one("#overview-limits", CheckTile).set_action(lambda: self.jccs.show_tab("project", "configuration"))
        self.query_one("#overview-trend", CheckTile).set_action(lambda: self.jccs.show_tab("insights", "history"))
        self.query_one("#overview-last-run", CheckTile).set_action(self.jccs.action_jobs)
        self.query_one("#overview-scope", CheckTile).set_action(self.jccs.action_run_panel)
        for name in SEVERITY_TILES:
            tile: CheckTile = self.query_one(f"#tile-{name}", CheckTile)
            tile.set_action(self._tile_action(name))
        self.refresh_view()

    def default_focus(self) -> Widget | None:
        """
            Default focus: the quick actions row (ui/04 section 4).

            Returns
            ----------
            Widget | None
                The Run button.
        """
        return self.query_one("#overview-run", Button)

    # ------------------------------------------------------------------ events

    def on_session_event(self, event: str) -> None:
        """
            Follow the session: restore the run settings on project open, track staleness, redraw.

            Parameters
            ----------
            event : str
                Session event.

            Returns
            ----------
            None
                Nothing.
        """
        track_event(self.jccs, event)
        if event == "check-started":
            self._refuse_invalid()
        if event == "project":
            dropped: list[str] = actions.restore_settings(self.jccs)
            self._restored = actions.restore_banner(self.jccs, current(self.jccs.session), dropped)
            self.jccs.session.extra.pop(EXTRA_TREND, None)
            if self.jccs.session.root is not None and self.jccs.session.config_error is None:
                self._load_trend()
        elif event == "report":
            self._after_report()
        elif event == "history" or (event == "config" and EXTRA_TREND not in self.jccs.session.extra and self.jccs.session.config_error is None):
            self._load_trend()
        if self.is_mounted:
            self.refresh_view()

    def _refuse_invalid(self) -> None:
        """
            A check started with run settings that became invalid (a path deleted since it was chosen) runs nothing:
            the job is cancelled, the toast `Run settings invalid: <field>` is shown and the run panel opens
            (ui/04 section 2.6).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.jobs import JobKind

        session: Any = self.jccs.session
        errors: dict[str, str] = current(session).errors(session.root)
        if not errors:
            return
        for job in self.jccs.jobs.running():
            if job.kind is JobKind.CHECK and job.spec.key == f"check:{session.root}":
                self.jccs.jobs.cancel(job.id)
        self.jccs.toast(f"Run settings invalid: {next(iter(errors))}", "warning")
        self.jccs.call_later(self.jccs.action_run_panel)

    def _after_report(self) -> None:
        """
            After a report: large project toast (E28), trend reload when the run was recorded.

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        root: Any = self.jccs.session.root
        if model is not None and root is not None and len(model.files_analysed) >= LARGE_PROJECT_FILES and str(root) not in _LARGE_WARNED:
            _LARGE_WARNED.add(str(root))
            self.jccs.toast(f"Large project: {len(model.files_analysed)} files. The first check takes longer; later checks use the cache.")
        if current(self.jccs.session).record_history:
            self._load_trend()

    def _load_trend(self) -> None:
        """
            Read the trend of the recorded full runs in a `read` job.

            Returns
            ----------
            None
                Nothing.
        """
        root: Any = self.jccs.session.root
        if root is None:
            return

        def done(job: Any) -> None:
            if self.jccs.session.root == root and isinstance(job.result, list):
                self.jccs.session.extra[EXTRA_TREND] = job.result
                if self.is_mounted:
                    self.refresh_view()
        self.jccs.submit(JobSpec(JobKind.READ, "Read the history trend", ("history", "-r", str(root), "--limit", "30"),
                                 self.jccs.backend.check.trend_body(root), cwd=root, on_done=done))

    def on_tab_shown(self) -> None:
        """
            Redraw when shown.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh_view()

    def palette_entries(self) -> list[PaletteEntry]:
        """
            Palette entries of the tab.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        return [
            PaletteEntry("Run with options...", self.jccs.action_run_panel, "key R"),
            PaletteEntry("Export report", lambda: actions.open_export(self.jccs), "key X"),
            PaletteEntry("Fix all safe fixes", lambda: actions.fix_all(self.jccs), "key f in Overview"),
            PaletteEntry("Check changed files", self._check_changed, "Changed since HEAD"),
        ]

    def _check_changed(self) -> None:
        """
            Palette `Check changed files`: scope `Changed since HEAD`, then a run (ui/04 section 3.1).

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.tabs.findings.model import update_settings

        reason: str | None = self.jccs.session.extra.get("check.git")
        if reason:
            self.jccs.toast(reason, "warning")
            return
        update_settings(self.jccs, scope="changed", changed_ref="HEAD")
        self.jccs.run_check()

    def _tile_action(self, name: str) -> Any:
        """
            Action of a severity tile: Findings filtered on it (ui/04 section 4).

            Parameters
            ----------
            name : str
                Tile name.

            Returns
            ----------
            Any
                The action, None for FIXED.
        """
        app: Any = self.jccs
        if name in SEVERITY_NAMES_ASCENDING:
            return lambda: actions.show_filtered(app, ViewFilters(severities=frozenset({name}), review=False))
        if name == "review":
            return lambda: actions.show_filtered(app, ViewFilters(severities=frozenset(), review=True))
        if name == "hidden":
            return lambda: self._show_hidden()
        if name == "new":
            return lambda: self._show_new()
        if name == "known":
            return lambda: actions.show_filtered(app, ViewFilters(known=True))
        return None

    def _show_hidden(self) -> None:
        """
            HIDDEN tile: lower the minimum severity to `info` so hidden rows show.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.tabs.findings.model import update_settings

        update_settings(self.jccs, min_severity="info")
        actions.show_filtered(self.jccs, ViewFilters())

    def _show_new(self) -> None:
        """
            NEW tile: Findings with the since-last toggle on, unless there is no reference (E50).

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        if model is not None and not model.since.available:
            self.jccs.toast(model.since.problem and f"Cannot read the last full run: {model.since.problem}" or
                            "No previous full run to compare with: UI checks are not recorded. Run a check with Record in history on (R), or jccs check.", "warning")
            return
        actions.show_filtered(self.jccs, ViewFilters(), since_last=True)

    # ------------------------------------------------------------------ actions

    def action_fix_all(self) -> None:
        """
            `f`: fix every safe fix (ui/04 section 4, UIK-18).

            Returns
            ----------
            None
                Nothing.
        """
        model: ReportModel | None = current_model(self.jccs)
        if model is not None and not any(row.safe_fix for row in model.rows):
            self.jccs.toast(f"No safe fix: none of the {model.counted + sum(1 for row in model.rows if not row.counted)} findings has an automatic fix.")
            return
        actions.fix_all(self.jccs)

    def action_export(self) -> None:
        """
            `X`: export dialog.

            Returns
            ----------
            None
                Nothing.
        """
        actions.open_export(self.jccs)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Quick actions.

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
        button: str | None = event.button.id
        if button == "overview-run":
            self.jccs.run_check()
        elif button == "overview-options":
            self.jccs.action_run_panel()
        elif button == "overview-fix":
            self.action_fix_all()
        elif button == "overview-export":
            self.action_export()
        elif button == "overview-live":
            self.jccs.action_toggle_live()
        elif button == "overview-explain":
            self.jccs.open_explain(self._top_rule_codes[0] if self._top_rule_codes else None)

    @on(OptionList.OptionSelected, "#overview-top-rules")
    def _rule_selected(self, event: OptionList.OptionSelected) -> None:
        """
            Top rule: Findings filtered on the rule.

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
        if event.option.id:
            actions.show_filtered(self.jccs, ViewFilters(rules=event.option.id))

    @on(OptionList.OptionSelected, "#overview-top-files")
    def _file_selected(self, event: OptionList.OptionSelected) -> None:
        """
            Top file: File screen of the file.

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
        if event.option.id:
            actions.open_file(self.jccs, event.option.id)

    # ------------------------------------------------------------------ drawing

    def refresh_view(self) -> None:
        """
            Redraw every part from the session.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        app: Any = self.jccs
        session: Any = app.session
        symbols: Any = app.symbols
        model: ReportModel | None = current_model(app)
        run: CheckRun | None = current_run(app)
        settings: RunSettings = current(session)
        reasons: list[str] = stale_reasons(app)
        self._update_setup()
        self.query_one("#overview-restored", Banner).show_text(self._restored, "information")
        stale_text: str | None = None
        if reasons and model is not None:
            stale_text = f"The report predates the last changes ({', '.join(reasons)}): press r to run the check again."
        self.query_one("#overview-stale", Banner).show_text(stale_text, "warning")
        error: str | None = None
        if session.config_error is not None:
            error = f"Invalid configuration: {session.config_error} Open Project > Configuration (7)."
        elif no_language_banner(session.check_error) is not None:
            error = no_language_banner(session.check_error)
        elif session.check_error is not None:
            error = f"Check failed: {session.check_error.splitlines()[0] if session.check_error else ''} J shows the log; System > Doctor (8) checks the installation."
        self.query_one("#overview-error", Banner).show_text(error, "error")
        self.query_one("#overview-notes", Banner).show_text(self._notes(model), "warning")
        self.badge = bool(error or self._notes(model))
        verdict: CheckTile = self.query_one("#overview-verdict", CheckTile)
        if model is None:
            waiting: str = f"{symbols['spinner'][0]} Running the first check..." if session.running else "Not checked yet: press r to run the check."
            verdict.update(waiting)
            for name in ("overview-score", "overview-limits", "overview-last-run", "overview-scope"):
                self.query_one(f"#{name}", CheckTile).update("")
            for name in SEVERITY_TILES:
                self.query_one(f"#tile-{name}", CheckTile).update(Text(f"{name.upper()}\n{symbols['spinner'][0] if session.running else '-'}"))
            self.query_one("#tile-known", CheckTile).display = False
            self.query_one("#overview-trend", CheckTile).update(self._trend_text(None))
            self._fill_tops(None)
            self.query_one("#overview-fix", Button).display = False
            return
        verdict.update(self._verdict_text(model, bool(reasons)))
        self.query_one("#overview-score", CheckTile).update(self._score_text(run, model))
        self.query_one("#overview-limits", CheckTile).update(self._limits_text(model))
        self._fill_tiles(model, settings)
        self.query_one("#overview-trend", CheckTile).update(self._trend_text(run))
        self._fill_tops(model)
        self.query_one("#overview-last-run", CheckTile).update(self._last_run_text(model, settings))
        self.query_one("#overview-scope", CheckTile).update(self._scope_text(model, settings))
        fixes: int = sum(1 for row in model.rows if row.safe_fix)
        fix_button: Button = self.query_one("#overview-fix", Button)
        fix_button.display = fixes > 0
        fix_button.label = f"f Fix {plural(fixes, 'safe fix', 'safe fixes')}"
        explain: Button = self.query_one("#overview-explain", Button)
        explain.label = f"E Explain {self._top_rule_codes[0]}" if self._top_rule_codes else "E Explain"

    def _update_setup(self) -> None:
        """
            Banner of a project opened but not set up (ui/08 UIP-02): `Not set up: <root> has no .JCCS directory.`
            with `Set up with a preset` (Project > Init) and `Check with the defaults` (a check, which creates
            `.JCCS`); it goes away once the flag drops.

            Returns
            ----------
            None
                Nothing.
        """
        session: Any = self.jccs.session
        shown: bool = bool(session.extra.get("not_set_up")) and session.root is not None
        self.query_one("#overview-setup", Horizontal).display = shown
        if shown:
            self.query_one("#overview-setup-text", PlainText).update(f"Not set up: {session.root} has no .JCCS directory.")

    def _notes(self, model: ReportModel | None) -> str | None:
        """
            Warning lines of the report (ui/10 E26, E27, E42, E137): empty project, Makefiles only, internal errors (by
            addon for the checks of an addon).

            Parameters
            ----------
            model : ReportModel | None
                The model.

            Returns
            ----------
            str | None
                The lines, None when there is nothing to say.
        """
        if model is None:
            return None
        lines: list[str] = []
        lines.extend(crash_lines(model.rows, plural))
        if not model.files_analysed:
            if not model.file_kinds and not model.files_skipped and not model.rows:
                lines.append(f"No file to check: jccs found no C file, header or Makefile under {home_relative(model.root, self.jccs.services.env)}. Check include and exclude in Project > Configuration.")
            else:
                lines.append("No file analysed. Check the scope and the include globs (R).")
        elif model.file_kinds and all(kind == "make" for kind in model.file_kinds.values()):
            lines.append("Only Makefiles were found: C rules had nothing to check.")
        return "\n".join(lines) or None

    def _verdict_text(self, model: ReportModel, stale: bool) -> Text:
        """
            Verdict panel: PASSED or FAILED, the outcome reason, the limits sentence.

            Parameters
            ----------
            model : ReportModel
                The model.
            stale : bool
                Whether the report is stale.

            Returns
            ----------
            Text
                The text.
        """
        symbols: Any = self.jccs.symbols
        word: str = "ERROR" if model.internal_error else ("PASSED" if model.passed else "FAILED")
        mark: str = symbols["error"] if model.internal_error else (symbols["pass"] if model.passed else symbols["fail"])
        text: Text = Text()
        text.append(f"{mark} {word}", style="bold " + ("green" if model.passed else "red"))
        if stale:
            text.append(" (stale)", style="dim")
        text.append(f"\n{model.reason}")
        sentence: str | None = self.jccs.backend.check.limits_sentence(model)
        if sentence:
            text.append(f"\n{sentence}")
        if model.passed and not model.rows:
            text.append("\nNo finding: the project passes.")
        return text

    def _score_text(self, run: CheckRun | None, model: ReportModel) -> Text:
        """
            Score panel: score, grade, gauge, density, trend since the last recorded run, `strict`.

            Parameters
            ----------
            run : CheckRun | None
                The run (score).
            model : ReportModel
                The model.

            Returns
            ----------
            Text
                The text.
        """
        symbols: Any = self.jccs.symbols
        score: Any = run.score if run is not None else None
        if score is None:
            return Text("Score -\nno analysed line")
        text: Text = Text()
        text.append(f"Score {score.value} / 100  {score.grade}\n", style="bold")
        text.append(bar(score.value / 100, GAUGE_WIDTH, symbols) + ("  strict" if model.strict else "") + "\n")
        text.append(f"density {score.density:.1f} per kLOC")
        trend: Any = self.jccs.session.extra.get(EXTRA_TREND)
        if trend:
            last: Any = trend[-1]
            delta: int = score.value - int(last[3])
            sign: str = "+" if delta > 0 else ""
            text.append(f"\ntrend {sign}{delta} since {str(last[1])[:10]}")
        return text

    def _limits_text(self, model: ReportModel) -> Text:
        """
            Limits panel: one row per limited severity, `ok` or `over` in words (UI-12).

            Parameters
            ----------
            model : ReportModel
                The model.

            Returns
            ----------
            Text
                The text.
        """
        rows: list[tuple[str, int, int, bool]] = self.jccs.backend.check.limits_rows(model)
        if not rows:
            return Text("No limits set\nEdit in Project > Configuration")
        symbols: Any = self.jccs.symbols
        passed: bool = not any(over for _, _, _, over in rows)
        text: Text = Text()
        text.append(f"Limits ({model.limits.name})  ")
        text.append("ACCEPTED" if passed else "REJECTED", style="bold " + ("green" if passed else "red"))
        for severity, count, maximum, over in rows:
            fraction: float = 1.0 if maximum == 0 and count else (count / maximum if maximum else 0.0)
            text.append(f"\n {severity:<6} {count:>3} / {maximum:<3} {'over' if over else 'ok  '}")
            if over:
                text.append(" " + bar(min(1.0, fraction), 5, symbols))
        return text

    def _fill_tiles(self, model: ReportModel, settings: RunSettings) -> None:
        """
            Severity tiles (ui/04 section 4): counts, `counted`, review kinds, hidden, new and fixed.

            Parameters
            ----------
            model : ReportModel
                The model.
            settings : RunSettings
                Run settings.

            Returns
            ----------
            None
                Nothing.
        """
        rank: dict[str, int] = {level: position for position, level in enumerate(SEVERITY_NAMES_ASCENDING)}
        for level in SEVERITY_NAMES_ASCENDING:
            count: int = sum(1 for row in model.shown if not row.review and row.severity == level)
            word: str = "counted" if rank[level] >= rank[model.fail_on] else "shown"
            tile: CheckTile = self.query_one(f"#tile-{level}", CheckTile)
            tile.update(Text(f"{level.upper()} {count}\n{word}"))
            tile.tooltip = f"{count} {level} findings; {word} with fail-on {model.fail_on}"
        review: list[Any] = [row for row in model.shown if row.review]
        manual: int = sum(1 for row in review if row.manual)
        heuristic: int = len(review) - manual
        self.query_one("#tile-review", CheckTile).update(Text(f"REVIEW {len(review)}\nmanual {manual}" + (f" heur {heuristic}" if heuristic else "")))
        hidden_tile: CheckTile = self.query_one("#tile-hidden", CheckTile)
        hidden_tile.update(Text(f"HIDDEN {model.hidden}\nbelow {model.min_severity}"))
        known_tile: CheckTile = self.query_one("#tile-known", CheckTile)
        known_tile.display = bool(model.baseline)
        known_tile.update(Text(f"KNOWN {len(model.known)}\nbaseline"))
        known_tile.tooltip = f"{len(model.known)} known findings hidden by the baseline {model.baseline}; they never count (K in Findings)"
        since: Any = model.since
        new_tile: CheckTile = self.query_one("#tile-new", CheckTile)
        fixed_tile: CheckTile = self.query_one("#tile-fixed", CheckTile)
        if not since.available:
            new_tile.update(Text("NEW -\nno ref"))
            fixed_tile.update(Text("FIXED -\nno ref"))
            reason: str = f"Cannot read the last full run: {since.problem}" if since.problem else \
                "No previous full run to compare with: UI checks are not recorded. Run a check with Record in history on (R), or jccs check."
            new_tile.tooltip = reason
            fixed_tile.tooltip = reason
            return
        label: str = "vs last full run" if since.partial else f"since #{since.run_id}"
        new_tile.update(Text(f"NEW {since.new}\n{label}"))
        fixed_tile.update(Text(f"FIXED {since.fixed}\n{label}"))
        new_tile.tooltip = "This run checks a subset: FIXED counts only the checked files and rules." if since.partial else f"{since.new} findings are not in run #{since.run_id}"
        fixed_tile.tooltip = f"{since.fixed} findings of run #{since.run_id} are gone" + (" (this run checks a subset: FIXED counts only the checked files and rules)" if since.partial else "")

    def _trend_text(self, run: CheckRun | None) -> Text:
        """
            Trend panel: counted findings over the last recorded full runs.

            Parameters
            ----------
            run : CheckRun | None
                The run.

            Returns
            ----------
            Text
                The text.
        """
        trend: Any = self.jccs.session.extra.get(EXTRA_TREND)
        if not trend:
            return Text(f"Counted over the last {TREND_LABEL} runs\nNo recorded full run yet: jccs check records one.")
        values: list[int] = [int(item[2]) for item in trend]
        last: Any = trend[-1]
        text: Text = Text(f"Counted over the last {len(values)} runs".ljust(60) + f"run #{last[0]} {str(last[1])[:16].replace('T', ' ')}\n")
        text.append(sparkline(values, self.jccs.symbols))
        return text

    def _fill_tops(self, model: ReportModel | None) -> None:
        """
            Top rules and top files.

            Parameters
            ----------
            model : ReportModel | None
                The model.

            Returns
            ----------
            None
                Nothing.
        """
        rules_list: OptionList = self.query_one("#overview-top-rules", OptionList)
        files_list: OptionList = self.query_one("#overview-top-files", OptionList)
        rules_list.clear_options()
        files_list.clear_options()
        if model is None:
            self._top_rule_codes = []
            self._top_file_paths = []
            return
        top_rules, top_files = top_counts(model.shown)
        self._top_rule_codes = [code for code, _, _ in top_rules]
        self._top_file_paths = [path for path, _ in top_files]
        if not top_rules:
            rules_list.add_option(Option("Nothing to fix.", id=None, disabled=True))
            files_list.add_option(Option("Nothing to fix.", id=None, disabled=True))
            return
        for code, title, count in top_rules:
            rules_list.add_option(Option(Text(f"{code:<6} {title[:28]:<28} {count:>4}"), id=code))
        for path, count in top_files:
            files_list.add_option(Option(Text(f"{path[:40]:<40} {count:>4}"), id=path))

    def _last_run_text(self, model: ReportModel, settings: RunSettings) -> Text:
        """
            Last run panel: number, time, duration, cache reuse, recording, since-last reference.

            Parameters
            ----------
            model : ReportModel
                The model.
            settings : RunSettings
                Run settings.

            Returns
            ----------
            Text
                The text.
        """
        session: Any = self.jccs.session
        when: str = date_time(session.last_run_time) if session.last_run_time else "-"
        duration: str = seconds(session.last_run_duration) if session.last_run_duration is not None else "-"
        ran: Any = session.extra.get("check.ran")
        recorded: bool = bool(ran is not None and ran[list_index("record_history")])
        lines: list[str] = [
            "Last run",
            f" run #{session.run_number}   {when}   {duration}",
            f" {model.cache}",
            " recorded in history" if recorded else " not recorded in history",
        ]
        if model.since.available:
            lines.append(f" new since run #{model.since.run_id} (last full run)")
        else:
            lines.append(" no previous full run to compare with")
        return Text("\n".join(lines))

    def _scope_text(self, model: ReportModel, settings: RunSettings) -> Text:
        """
            Scope and settings panel.

            Parameters
            ----------
            model : ReportModel
                The model.
            settings : RunSettings
                Run settings.

            Returns
            ----------
            Text
                The text.
        """
        from sources.ui.run_settings import summary

        config: Any = self.jccs.backend.check.config_values(self.jccs.session.analysed)
        differ: int = len(settings.differing(config))
        lines: list[str] = [
            "Scope and settings",
            f" {summary(settings, 'scope')}, {plural(len(model.files_analysed), 'file')} analysed, {len(model.files_skipped)} skipped",
            f" {model.config_source}, {plural(model.active_rules, 'active rule')}",
            f" {plural(differ, 'run setting')} {'differs' if differ == 1 else 'differ'} from the config (R)",
            f" min severity {settings.min_severity}, since-last {'on' if settings.since_last else 'off'}",
        ]
        return Text("\n".join(lines))


# Label of the trend window.
TREND_LABEL: int = 30


def list_index(name: str) -> int:
    """
        Position of a field in the analysis key of the run settings.

        Parameters
        ----------
        name : str
            Field name.

        Returns
        ----------
        int
            The position.
    """
    from sources.constants import RUN_ANALYSIS_FIELDS

    return RUN_ANALYSIS_FIELDS.index(name)
