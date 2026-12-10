from typing import Any

from textual import events, on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Select, Static

from sources.ui.jobs import Job, JobKind, JobResult, JobSpec, JobState
from sources.ui.session import EVENT_LIVE
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import MenuEntry, PaletteEntry, TabPane, textual_bindings
from sources.ui.tabs.live.keys import KEYS
from sources.ui.tabs.live.session import NOTIFY_CHOICES, LiveController, RunRow
from sources.ui.text import clock_time


# Columns of the run log (ui/05 section 9).
RUN_COLUMNS: tuple[str, ...] = ("#", "Time", "Took", "Trigger", "Result", "Cnt", "New", "Fix", "Hook", "")


class Pane(TabPane):
    """
        The Live tab (ui/05 section 3): state, session fields, notifications, hook, exports, equivalent command, run
        log and details. `toggle_live` serves the global `w` key and the header part `live`.
        (TabPane -> Pane)

        Attributes
        ----------
        live : LiveController
            The live session.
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
        self.live: LiveController | None = None
        self._rows_version: tuple[int, int, str] = (-1, -1, "")

    @property
    def controller(self) -> LiveController:
        """
            The live session (created on first use).

            Returns
            ----------
            LiveController
                The controller.
        """
        if self.live is None:
            self.live = LiveController(self.jccs, self.refresh_view)
        return self.live

    # ------------------------------------------------------------------ layout

    def compose(self) -> Any:
        """
            Build the tab.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Banner(id="live-banner")
        with Horizontal(id="live-body"):
            with VerticalScroll(id="live-left"):
                yield Static("", id="live-state", classes="live-state")
                with Horizontal(classes="live-buttons"):
                    yield Button("Start  w", id="live-start", compact=True)
                    yield Button("Pause  p", id="live-pause", compact=True)
                    yield Button("Run now  r", id="live-run", compact=True)
                yield Static("", id="live-watching", classes="live-muted")
                yield Static("Session", id="live-session-title", classes="live-title")
                with Horizontal(classes="live-row"):
                    yield Label("Interval", classes="live-label")
                    yield Input("0.5", id="live-interval", classes="live-number", compact=True)
                    yield Static("", id="live-interval-hint", classes="live-muted")
                yield Static("", id="live-interval-error", classes="live-error")
                with Horizontal(classes="live-row"):
                    yield Label("Debounce", classes="live-label")
                    yield Input("0.2", id="live-debounce", classes="live-number", compact=True)
                    yield Static("", id="live-debounce-hint", classes="live-muted")
                yield Static("", id="live-debounce-error", classes="live-error")
                with Horizontal(classes="live-row"):
                    yield Checkbox("Auto back-off", True, id="live-backoff", compact=True)
                    yield Static("", id="live-effective", classes="live-muted")
                yield Button("Save to [watch]  Ctrl+W", id="live-save", compact=True)
                yield Static("Notifications", classes="live-title")
                with Horizontal(classes="live-row"):
                    yield Checkbox("Desktop notifications", False, id="live-notify", compact=True)
                    yield Static("", id="live-backend", classes="live-muted")
                with Horizontal(classes="live-row"):
                    yield Label("When", classes="live-label")
                    yield Select([(value, value) for value, _ in NOTIFY_CHOICES], value="change", allow_blank=False,
                                 id="live-notify-on", compact=True)
                    yield Button("Send test", id="live-test", compact=True)
                    yield Button("Detect again", id="live-detect", compact=True)
                yield Static("", id="live-notify-help", classes="live-muted")
                yield Static("", id="live-notify-last", classes="live-muted")
                yield Static("Hook", id="live-hook-title", classes="live-title")
                yield Input("", placeholder="command run after each live run (make -s test)", id="live-hook", compact=True)
                with Horizontal(classes="live-row"):
                    yield Checkbox("Run after each run", False, id="live-hook-on", compact=True)
                    yield Static("runs in /bin/sh -c", classes="live-muted")
                yield Static("", id="live-hook-error", classes="live-error")
                with Horizontal(classes="live-row"):
                    yield Static("", id="live-hook-status")
                    yield Button("Kill", id="live-kill", compact=True)
                yield Static("", id="live-hook-output", classes="live-output")
                yield Static("Export each run", classes="live-title")
                with Horizontal(classes="live-row"):
                    yield Checkbox("JSON lines", False, id="live-json", compact=True)
                    yield Input(".JCCS/live.jsonl", id="live-json-path", compact=True)
                yield Static("", id="live-json-error", classes="live-error")
                with Horizontal(classes="live-row"):
                    yield Checkbox("Reports", False, id="live-reports", compact=True)
                    yield Input("", placeholder="sarif:jccs.sarif json:report.json", id="live-targets", compact=True)
                yield Static("", id="live-targets-error", classes="live-error")
                with Horizontal(classes="live-row", id="live-warning-actions"):
                    yield Button("Exclude for this session", id="live-exclude-session", compact=True)
                    yield Button("Exclude in configuration", id="live-exclude-config", compact=True)
                yield Static("Command", classes="live-title")
                yield Static("", id="live-command", classes="live-command")
            with Vertical(id="live-right"):
                yield Static("", id="live-runs-title", classes="live-title")
                yield DataTable(id="live-runs", cursor_type="row", zebra_stripes=False)
                with VerticalScroll(id="live-details-box"):
                    yield Static("", id="live-details", classes="live-details")

    def on_mount(self) -> None:
        """
            Set up the run log, the loop of the controller, the job and suspend listeners, and the 1 s tick.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#live-runs", DataTable)
        for column in RUN_COLUMNS:
            table.add_column(column, key=column or "flags")
        controller: LiveController = self.controller
        controller.bind_loop()
        self.jccs.jobs.subscribe(controller.on_job)
        try:
            self.jccs.app_suspend_signal.subscribe(self, lambda _: controller.pause_for("suspend"))
            self.jccs.app_resume_signal.subscribe(self, lambda _: controller.resume_from("suspend"))
        except Exception:
            pass
        self.set_interval(1.0, controller.tick)
        self.refresh_view()

    def default_focus(self) -> Widget | None:
        """
            The run log (ui/05 section 3).

            Returns
            ----------
            Widget | None
                The table.
        """
        return self.query_one("#live-runs", DataTable)

    # ------------------------------------------------------------------ hooks of the shell

    def toggle_live(self) -> None:
        """
            Global `w` and the header part `live` (ui/05 section 4.1).

            Returns
            ----------
            None
                Nothing.
        """
        self.controller.toggle()

    def run_now(self) -> None:
        """
            Global `r` while live mode is on (ui/05 section 5.1).

            Returns
            ----------
            None
                Nothing.
        """
        self.controller.run_now()

    def on_session_event(self, event: str) -> None:
        """
            Session events.

            Parameters
            ----------
            event : str
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        if event == EVENT_LIVE:
            self.refresh_view()
            return
        self.controller.on_session_event(event)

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
            Palette entries of live mode.

            Returns
            ----------
            list[PaletteEntry]
                The entries.
        """
        controller: LiveController = self.controller
        entries: list[PaletteEntry] = [
            PaletteEntry("Stop live mode" if controller.active else "Start live mode", controller.toggle, "key w"),
            PaletteEntry("Resume live mode" if controller.user_paused else "Pause live mode", controller.toggle_pause, "key p"),
            PaletteEntry("Live: send a test notification", controller.send_test, "key t"),
            PaletteEntry("Live: save the session values to [watch]", controller.save_to_watch, "key Ctrl+W"),
            PaletteEntry("Live: copy the equivalent jccs watch command", self.action_copy_command, "key Y"),
        ]
        return entries

    # ------------------------------------------------------------------ drawing

    def refresh_view(self) -> None:
        """
            Draw every part from the controller.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted or self.live is None:
            return
        live: LiveController = self.live
        state: Static = self.query_one("#live-state", Static)
        state.update(f"Live   {live.state_text()}")
        self.query_one("#live-start", Button).label = "Stop  w" if live.active else "Start  w"
        pause: Button = self.query_one("#live-pause", Button)
        pause.label = "Resume  p" if live.user_paused else "Pause  p"
        pause.disabled = not live.active
        self.query_one("#live-watching", Static).update(live.watching_text())
        banner: tuple[str, str] | None = live.banner()
        self.query_one("#live-banner", Banner).show_text(banner[0] if banner else None, banner[1] if banner else "warning")
        self.query_one("#live-warning-actions").display = bool(live.warning) and banner is not None and banner[0] == live.warning
        differs: bool = any(live.differs(name) for name in ("interval", "debounce"))
        self.query_one("#live-session-title", Static).update("Session  *" if differs else "Session")
        self._set_input("#live-interval", f"{live.interval:g}", "interval" in live.field_errors)
        self._set_input("#live-debounce", f"{live.debounce:g}", "debounce" in live.field_errors)
        defaults: Any = live.defaults
        for name in ("interval", "debounce"):
            hint: str = f"config {getattr(defaults, name):g}" + ("  *" if live.differs(name) else "") if defaults is not None else ""
            self.query_one(f"#live-{name}-hint", Static).update(hint)
            self.query_one(f"#live-{name}-error", Static).update(live.field_errors.get(name, ""))
        self._set_check("#live-backoff", live.backoff)
        self.query_one("#live-effective", Static).update(live.effective_text())
        save: Button = self.query_one("#live-save", Button)
        save.disabled = defaults is None or bool(defaults.save_reason)
        save.tooltip = (defaults.save_reason if defaults is not None and defaults.save_reason else
                        f"To change the global default, edit {defaults.global_config}" if defaults is not None and defaults.global_config else
                        "Start live mode to read [watch]")
        self._set_check("#live-notify", live.notify)
        self.query_one("#live-backend", Static).update(live.backend_line() if live.notify or live.notify_off_reason else "")
        when: Select[str] = self.query_one("#live-notify-on", Select)
        if when.value != live.notify_on:
            with when.prevent(Select.Changed):
                when.value = live.notify_on
        when.disabled = not live.notify
        self.query_one("#live-test", Button).disabled = not live.notify
        self.query_one("#live-detect", Button).display = live.notify and live.app.backend.live.notify.backend is None
        self.query_one("#live-notify-help", Static).update(dict(NOTIFY_CHOICES).get(live.notify_on, "") if live.notify else "")
        self.query_one("#live-notify-last", Static).update(live.notify_line)
        self.query_one("#live-hook-title", Static).update(
            "Hook   confirmed for this session" if live.hook_active() else "Hook")
        hook: Input = self.query_one("#live-hook", Input)
        if not hook.has_focus and hook.value != live.hook_text:
            with hook.prevent(Input.Changed):
                hook.value = live.hook_text
        self._set_check("#live-hook-on", live.hook_on)
        self.query_one("#live-hook-error", Static).update(live.field_errors.get("hook", ""))
        self.query_one("#live-hook-status", Static).update(live.hook_status())
        self.query_one("#live-kill", Button).display = live.hook_started is not None
        output: Any = live.hook_last
        self.query_one("#live-hook-output", Static).update("\n".join(f"| {line}" for _, line in output.output[-20:]) if output is not None else "")
        self._set_check("#live-json", live.json_on)
        self._set_input("#live-json-path", live.json_path, "json" in live.field_errors)
        self.query_one("#live-json-error", Static).update(live.field_errors.get("json", ""))
        self._set_check("#live-reports", live.targets_on)
        targets: Input = self.query_one("#live-targets", Input)
        if not targets.has_focus and targets.value != " ".join(live.targets):
            with targets.prevent(Input.Changed):
                targets.value = " ".join(live.targets)
        self.query_one("#live-targets-error", Static).update(live.field_errors.get("targets", ""))
        if live.app.session.root is not None:
            _, notes = live.command_line()
            self.query_one("#live-command", Static).update("\n".join([live.command_text() + "  Y", *notes]))
        else:
            self.query_one("#live-command", Static).update("")
        self.query_one("#live-runs-title", Static).update(f"Runs  {live.runs_title()}")
        self._draw_rows()
        self.query_one("#live-details", Static).update(live.details(self.selected_row()))

    def _set_input(self, selector: str, value: str, invalid: bool) -> None:
        """
            Show a value in an input unless the user is typing in it.

            Parameters
            ----------
            selector : str
                The input.
            value : str
                The value.
            invalid : bool
                Whether the field has an error.

            Returns
            ----------
            None
                Nothing.
        """
        field: Input = self.query_one(selector, Input)
        field.set_class(invalid, "-invalid")
        if not field.has_focus and not invalid and field.value != value:
            with field.prevent(Input.Changed):
                field.value = value

    def _set_check(self, selector: str, value: bool) -> None:
        """
            Show a check box value.

            Parameters
            ----------
            selector : str
                The check box.
            value : bool
                The value.

            Returns
            ----------
            None
                Nothing.
        """
        box: Checkbox = self.query_one(selector, Checkbox)
        if box.value != value:
            with box.prevent(Checkbox.Changed):
                box.value = value

    def _draw_rows(self) -> None:
        """
            Redraw the run log when it changed, keeping the selected row.

            Returns
            ----------
            None
                Nothing.
        """
        live: LiveController = self.controller
        table: DataTable[Any] = self.query_one("#live-runs", DataTable)
        version: tuple[int, int, str] = (len(live.rows), id(live.rows[0]) if live.rows else 0,
                                         "|".join(f"{row.hook}{row.notified}{row.export_failed}" for row in live.rows[:5]))
        if version == self._rows_version:
            return
        self._rows_version = version
        selected: str | None = None
        if table.row_count and table.cursor_row >= 0:
            try:
                selected = str(table.coordinate_to_cell_key((table.cursor_row, 0)).row_key.value)
            except Exception:
                selected = None
        table.clear()
        for index, row in enumerate(live.rows):
            table.add_row(*self._cells(row), key=self._key(row, index))
        if selected is not None:
            try:
                table.move_cursor(row=table.get_row_index(selected))
            except Exception:
                pass

    @staticmethod
    def _key(row: RunRow, index: int) -> str:
        """
            Key of a run log row.

            Parameters
            ----------
            row : RunRow
                The row.
            index : int
                Position (separators).

            Returns
            ----------
            str
                The key.
        """
        return f"s{row.session}-{row.number}" if not row.separator else f"sep-{row.session}-{row.started}"

    @staticmethod
    def _cells(row: RunRow) -> tuple[str, ...]:
        """
            Cells of a run log row.

            Parameters
            ----------
            row : RunRow
                The row.

            Returns
            ----------
            tuple[str, ...]
                The cells.
        """
        if row.separator:
            return ("", "", "", "", row.separator, "", "", "", "", "")
        result: str = row.result if row.result != "ERROR" else f"ERROR  {row.message}"
        flags: str = ("N" if row.notified else "") + ("E" if row.export_failed else "")
        return (str(row.number), clock_time(row.started), f"{row.took:.2f}s", row.trigger, result,
                "" if row.counted is None else str(row.counted),
                "-" if row.new is None else f"+{row.new}", "-" if row.fixed is None else f"-{row.fixed}", row.hook, flags)

    def selected_row(self) -> RunRow | None:
        """
            Run under the cursor of the run log.

            Returns
            ----------
            RunRow | None
                The row, the newest when none is selected.
        """
        live: LiveController = self.controller
        if not live.rows:
            return None
        table: DataTable[Any] = self.query_one("#live-runs", DataTable)
        index: int = table.cursor_row if table.row_count else 0
        return live.rows[index] if 0 <= index < len(live.rows) else live.rows[0]

    # ------------------------------------------------------------------ events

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
        live: LiveController = self.controller
        actions: dict[str, Any] = {
            "live-start": live.toggle, "live-pause": live.toggle_pause, "live-run": live.run_now, "live-save": live.save_to_watch,
            "live-test": live.send_test, "live-detect": live.detect, "live-kill": live.kill_hook,
            "live-exclude-session": lambda: live.exclude_warning_path(False),
            "live-exclude-config": lambda: live.exclude_warning_path(True),
        }
        action: Any = actions.get(event.button.id or "")
        if action is not None:
            event.stop()
            action()

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        """
            `Enter` in a field.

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
        self._apply_input(event.input, submitted=True)

    @on(Input.Blurred)
    def _blurred(self, event: Input.Blurred) -> None:
        """
            Leaving a field applies it.

            Parameters
            ----------
            event : Input.Blurred
                The blur.

            Returns
            ----------
            None
                Nothing.
        """
        self._apply_input(event.input, submitted=False)

    @on(Input.Changed, "#live-hook")
    def _hook_changed(self, event: Input.Changed) -> None:
        """
            Any change of the hook text unchecks the box until it is confirmed (ui/05 section 7.1).

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        if event.input.has_focus:
            self.controller.set_hook_text(event.value)

    def _apply_input(self, field: Input, *, submitted: bool) -> None:
        """
            Apply the value of a field.

            Parameters
            ----------
            field : Input
                The field.
            submitted : bool
                Whether `Enter` was pressed.

            Returns
            ----------
            None
                Nothing.
        """
        live: LiveController = self.controller
        name: str = field.id or ""
        if name == "live-interval" and field.value != f"{live.interval:g}":
            live.set_interval(field.value)
        elif name == "live-debounce" and field.value != f"{live.debounce:g}":
            live.set_debounce(field.value)
        elif name == "live-hook":
            live.set_hook_text(field.value)
            if submitted:
                live.submit_hook()
        elif name == "live-json-path" and field.value != live.json_path:
            live.set_json(live.json_on, field.value)
        elif name == "live-targets" and field.value.split() != live.targets:
            live.set_targets(field.value)

    @on(Checkbox.Changed)
    def _checked(self, event: Checkbox.Changed) -> None:
        """
            Check boxes.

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
        live: LiveController = self.controller
        name: str = event.checkbox.id or ""
        value: bool = event.value
        if name == "live-backoff" and value != live.backoff:
            live.set_backoff(value)
        elif name == "live-notify" and value != live.notify:
            live.set_notify(value)
        elif name == "live-hook-on" and value != live.hook_on:
            live.set_hook_text(self.query_one("#live-hook", Input).value)
            live.set_hook_on(value)
        elif name == "live-json" and value != live.json_on:
            live.set_json(value, self.query_one("#live-json-path", Input).value)
        elif name == "live-reports" and value != live.targets_on:
            live.set_targets(self.query_one("#live-targets", Input).value, value)

    @on(Select.Changed, "#live-notify-on")
    def _when(self, event: Select.Changed) -> None:
        """
            When select.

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
        if isinstance(event.value, str) and event.value != self.controller.notify_on:
            self.controller.set_notify_on(event.value)

    @on(DataTable.RowHighlighted, "#live-runs")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            A run is selected: its details.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        if self.live is not None:
            self.query_one("#live-details", Static).update(self.live.details(self.selected_row()))

    @on(DataTable.RowSelected, "#live-runs")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter` or a click on the selected run: focus its details.

            Parameters
            ----------
            event : DataTable.RowSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        self.action_details()

    def on_click(self, event: events.Click) -> None:
        """
            Right-click on the run log opens the run menu (ui/05 section 13).

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if event.button == 3 and event.widget is not None and event.widget.id == "live-runs":
            self.action_run_menu()

    # ------------------------------------------------------------------ actions of the keys

    def action_pause(self) -> None:
        """
            `p`.

            Returns
            ----------
            None
                Nothing.
        """
        self.controller.toggle_pause()

    def action_details(self) -> None:
        """
            `Enter`: focus the details of the selected run.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#live-details-box").focus()

    def action_hook_output(self) -> None:
        """
            `h`: show the hook output.

            Returns
            ----------
            None
                Nothing.
        """
        output: Widget = self.query_one("#live-hook-output")
        self.query_one("#live-left", VerticalScroll).scroll_to_widget(output)
        self.query_one("#live-hook", Input).focus()

    def action_test_notification(self) -> None:
        """
            `t`.

            Returns
            ----------
            None
                Nothing.
        """
        self.controller.send_test()

    def action_open(self) -> None:
        """
            `o`: open the first new finding of the run, else its first changed source file, in the File screen.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.selected_row()
        if row is None or row.separator:
            return
        target: tuple[str, int | None] | None = None
        if row.new_items:
            path, line, _ = row.new_items[0][1].rsplit(":", 2)
            target = (path, int(line))
        elif row.changed:
            target = (row.changed[0], None)
        if target is None:
            self.jccs.toast("Nothing to open: the run has no new finding and no changed file.", "information")
            return
        self._open_file(*target)

    def _open_file(self, path: str, line: int | None) -> None:
        """
            Open a file in the File screen (Findings tab actions).

            Parameters
            ----------
            path : str
                Project-relative path.
            line : int | None
                Line.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            from sources.ui.tabs.findings.actions import open_file
        except ModuleNotFoundError:
            self.jccs.toast("The File screen is not available.", "warning")
            return
        open_file(self.jccs, path, line)

    def action_copy_json(self) -> None:
        """
            `y`: copy the JSON line of the selected run (plan 14 section 2.10), built in a read job.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.selected_row()
        if row is None or row.effects is None:
            self.jccs.toast("No run selected.", "information")
            return
        effects: Any = row.effects
        backend: Any = self.jccs.backend.live

        def body(context: Any) -> JobResult:
            import json

            return JobResult(result=json.dumps(backend.json_line(effects), separators=(", ", ": ")))

        def done(job: Job) -> None:
            if job.state is JobState.DONE and isinstance(job.result, str):
                self.jccs.copy(job.result, f"the JSON line of run #{row.number}")
        self.jccs.submit(JobSpec(JobKind.READ, f"JSON line of run #{row.number}", (), body, on_done=done))

    def action_copy_command(self) -> None:
        """
            `Y`: copy the equivalent `jccs watch` line.

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.session.root is None:
            return
        self.jccs.copy(self.controller.command_text(), "the jccs watch command")

    def action_save_watch(self) -> None:
        """
            `Ctrl+W`.

            Returns
            ----------
            None
                Nothing.
        """
        self.controller.save_to_watch()

    def action_run_menu(self) -> None:
        """
            Menu of the selected run: copy its JSON line, open its changed files, show the hook output, show the log.

            Returns
            ----------
            None
                Nothing.
        """
        row: RunRow | None = self.selected_row()
        if row is None or row.separator:
            return
        entries: list[MenuEntry] = [
            MenuEntry("Copy JSON line", self.action_copy_json, key="y"),
            MenuEntry("Open changed files", (lambda: self._open_file(row.changed[0], None)) if row.changed else None,
                      "" if row.changed else "no changed file"),
            MenuEntry("Show hook output", self.action_hook_output if row.hook_result is not None else None,
                      "" if row.hook_result is not None else "the hook did not run", key="h"),
            MenuEntry("Show log", self.jccs.action_jobs, key="J"),
        ]
        self.jccs.open_menu(f"Run #{row.number}", entries)

    def unsaved_changes(self) -> int:
        """
            Live mode keeps nothing unsaved (session fields are per session).

            Returns
            ----------
            int
                0.
        """
        return 0

