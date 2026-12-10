import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, DataTable, Input, Label, Static

from sources.addons.discovery import addons_disabled
from sources.addons.install import install_command
from sources.enums import AddonState, ExitCode
from sources.ui.backend.addons import (
    ADDON_COLUMNS,
    SESSION_DISABLED_REASON,
    AddonRow,
    AddonsOutput,
    addon_rows,
    addons_body,
    addons_test_argv,
    missing_message,
)
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import ChoiceModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.project.keys import ADDONS_KEYS
from sources.ui.tabs.system.selftest import EXPORT_FORMATS
from sources.ui.tabs.system.viewers import ask_path
from sources.ui.text import home_relative

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Text of the sub-tab when no addon is installed or enabled.
NO_ADDON_TEXT: str = ("No addon installed. Addons are Python packages that add languages and rules; install one in the "
                      "terminal (jccs addons prints the command), then enable it in [addons] enable of the configuration.")

# Columns of the Test results table, as System > Self-test shows them.
TEST_COLUMNS: tuple[str, ...] = ("Test", "Status", "ms", "Message")


class AddonsView(Vertical):
    """
        Project > Addons (ui/08 section 9, plan 18 section 6.3): the rows of `jccs addons --list`, the `--show`
        details of the selected addon, `--check` of one or every addon, and the JSON copy. Read-only: the UI never
        installs or removes an addon (SETUP-17); enabling one is a change of `[addons] enable` in Configuration.
        Test runs `jccs addons --test [<name>]` in a child, like System > Self-test runs `jccs test`, with the same
        filter, seed, timeout and export.
        (Vertical -> AddonsView)

        Attributes
        ----------
        output : AddonsOutput | None
            Last `--list --json` output.
        rows : tuple[AddonRow, ...]
            Rows of the table.
        details : dict[str, str]
            `--show` text of the addons read so far, by name.
        check_text : str
            Output of the last `--check`.
        test_report : dict[str, Any] | None
            JSON report of the last Test run, None before a run or when it was interrupted.
        test_argv : tuple[str, ...]
            Command line of the last Test run (without `-o`).
        test_job : int | None
            Id of the running Test job.
    """

    BINDINGS = textual_bindings(ADDONS_KEYS)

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
        super().__init__(id="project-addons", **kwargs)
        self.output: AddonsOutput | None = None
        self.rows: tuple[AddonRow, ...] = ()
        self.details: dict[str, str] = {}
        self.check_text: str = ""
        self.test_report: dict[str, Any] | None = None
        self.test_argv: tuple[str, ...] = ()
        self.test_job: int | None = None
        self._runs: int = 0
        self._directory: Path = Path(tempfile.gettempdir()) / f"jccs-ui-{os.getpid()}"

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

    @property
    def disabled_session(self) -> bool:
        """
            Whether addons are off for the session (`jccs ui --no-addons`, JCCS_DISABLE_ADDONS; ui/10 E138).

            Returns
            ----------
            bool
                True when disabled.
        """
        return addons_disabled(self.jccs.services.env)

    def compose(self) -> Any:
        """
            Build the view: banner, buttons, table and the detail pane.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Banner("", "warning", id="addons-banner")
        with Horizontal(id="addons-toolbar"):
            yield Button("Check (c)", id="addons-check", compact=True)
            yield Button("Check all (C)", id="addons-check-all", compact=True)
            yield Button("Copy JSON (y)", id="addons-copy-json", compact=True)
            yield Static("", id="addons-command", markup=False)
        with Horizontal(id="addons-test-bar"):
            yield Label("Filter")
            yield Input(placeholder="glob (empty: every test)", id="addons-test-filter", compact=True)
            yield Label("Seed")
            yield Input(placeholder="none", id="addons-test-seed", type="integer", compact=True)
            yield Label("Timeout (s)")
            yield Input(placeholder="none", id="addons-test-timeout", type="number", compact=True)
            yield Button("Test (t)", id="addons-test", compact=True)
            yield Button("All (T)", id="addons-test-all", compact=True)
            yield Button("Export (X)", id="addons-test-export", compact=True, disabled=True)
        with Horizontal(id="addons-body"):
            with Vertical(id="addons-left"):
                yield DataTable(id="addons-table", cursor_type="row", zebra_stripes=True)
                yield Static("", id="addons-test-summary", markup=False)
                yield DataTable(id="addons-test-results", cursor_type="row", zebra_stripes=True)
            with VerticalScroll(id="addons-detail-scroll"):
                yield Static("", id="addons-detail", markup=False)

    def on_mount(self) -> None:
        """
            Prepare the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#addons-table", DataTable)
        for title in ADDON_COLUMNS:
            table.add_column(title)
        results: DataTable[Any] = self.query_one("#addons-test-results", DataTable)
        for title in TEST_COLUMNS:
            results.add_column(title)
        results.display = False
        self.query_one("#addons-banner", Banner).show_text(None)

    def default_focus(self) -> Widget:
        """
            The table.

            Returns
            ----------
            Widget
                The table.
        """
        return self.query_one("#addons-table", DataTable)

    # ------------------------------------------------------------------ jobs

    def load(self) -> None:
        """
            Read `jccs addons --list --json` in a `read` job (ui/08 section 10).

            Returns
            ----------
            None
                Nothing.
        """
        root: Path | None = self.jccs.session.root

        def done(job: Job) -> None:
            if isinstance(job.result, AddonsOutput):
                self.output = job.result
                self.rows = addon_rows(job.result.data)
                self.details = {}
                self.render_all()
                self.show_selected()
        self.jccs.submit(JobSpec(JobKind.READ, "Addons", ("addons", "--list", "--json"), addons_body(root, ("--list", "--json")), cwd=root, on_done=done))

    def show_selected(self) -> None:
        """
            Detail pane of the selected addon: `jccs addons --show <name>` read once per addon in a `read` job; a
            disabled, missing or invalid addon shows its row only (`--show` imports the addon).

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self.selected()
        if row is None:
            self.render_detail()
            return
        if row.name in self.details or row.state in (AddonState.MISSING.value, AddonState.DISABLED.value) or self.disabled_session:
            self.render_detail()
            return
        root: Path | None = self.jccs.session.root
        name: str = row.name

        def done(job: Job) -> None:
            if isinstance(job.result, AddonsOutput):
                self.details[name] = job.result.text or job.result.error
                self.render_detail()
        self.jccs.submit(JobSpec(JobKind.READ, f"Addon {name}", ("addons", "--show", name), addons_body(root, ("--show", name)), cwd=root, on_done=done))

    def run_check(self, name: str | None) -> None:
        """
            `jccs addons --check [<name>]` in a `read` job: every broken addon shows its error (exit 3 of the
            command). Refused while addons are off for the session (the command exits 2).

            Parameters
            ----------
            name : str | None
                Addon to check, None for every addon.

            Returns
            ----------
            None
                Nothing.
        """
        if self.disabled_session:
            self.jccs.toast(f"Check imports addons, but addons are disabled for this session ({SESSION_DISABLED_REASON}).", "warning")
            return
        argv: tuple[str, ...] = ("--check", name) if name else ("--check",)
        root: Path | None = self.jccs.session.root

        def done(job: Job) -> None:
            if not isinstance(job.result, AddonsOutput):
                return
            self.check_text = job.result.text or job.result.error
            self.render_detail()
            if job.result.exit_code == ExitCode.OK:
                self.jccs.toast(f"addons --check{' ' + name if name else ''}: every addon loads.")
            else:
                self.jccs.toast(f"addons --check{' ' + name if name else ''} exits {int(job.result.exit_code)}: see the detail pane.", "error")
        self.jccs.submit(JobSpec(JobKind.READ, "Addons check", ("addons", *argv), addons_body(root, argv), cwd=root, on_done=done))

    # ------------------------------------------------------------------ drawing

    def render_all(self) -> None:
        """
            Fill the banner, the command line and the table.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        table: DataTable[Any] = self.query_one("#addons-table", DataTable)
        cursor: int = table.cursor_row
        table.clear()
        for row in self.rows:
            table.add_row(*plain(row.name, row.version, row.source, row.api, row.state, row.text))
        if self.rows:
            table.move_cursor(row=min(max(cursor, 0), len(self.rows) - 1))
        self.query_one("#addons-banner", Banner).show_text(self.banner_text() or None, "error" if self.output is not None and self.output.error else "warning")
        self.query_one("#addons-command", Static).update("jccs addons --list")
        for button in ("#addons-check", "#addons-check-all", "#addons-test", "#addons-test-all"):
            self.query_one(button, Button).disabled = self.disabled_session or not self.rows

    def banner_text(self) -> str:
        """
            Banner of the sub-tab: the command error, `--no-addons` (every state is `disabled`, ui/10 E138 and E140),
            or the enabled addons that are not installed (E135).

            Returns
            ----------
            str
                The text, "" for none.
        """
        if self.output is None:
            return ""
        if self.output.error:
            return f"addons --list exits {int(self.output.exit_code)}: {self.output.error}"
        if self.disabled_session:
            return (f"Addons are disabled for this session ({SESSION_DISABLED_REASON}): every addon is off, and the languages "
                    "only addons provide are not checked. Start jccs ui without --no-addons to use them.")
        session: Any = self.jccs.session
        config: str = ".JCCS/.jccs.ini"
        if session.root is not None:
            path: Path | None = self.jccs.backend.project.config_path(session.root, session.config_file)[0]
            if path is not None:
                config = str(path.relative_to(session.root)) if path.is_relative_to(session.root) else home_relative(path, self.jccs.services.env)
        return "\n".join(missing_message(row, config) for row in self.rows if row.state == AddonState.MISSING.value)

    def render_detail(self) -> None:
        """
            Detail pane: the `--show` text of the selected addon (or its row when it cannot be imported), its install
            command, then the output of the last check.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        row: AddonRow | None = self.selected()
        parts: list[str] = []
        if self.output is not None and not self.rows and not self.output.error:
            parts.append(NO_ADDON_TEXT)
        if row is not None:
            if row.name in self.details:
                parts.append(self.details[row.name].rstrip("\n"))
            else:
                parts.append(f"{row.name} {row.version}: {row.state}" + (f"\n{row.text}" if row.text else ""))
                parts.append(f"  install       {install_command(row.name)}")
        if self.check_text:
            parts.append(self.check_text.rstrip("\n"))
        self.query_one("#addons-detail", Static).update("\n\n".join(parts))

    def selected(self) -> AddonRow | None:
        """
            Row under the cursor.

            Returns
            ----------
            AddonRow | None
                The row.
        """
        index: int = self.query_one("#addons-table", DataTable).cursor_row
        return self.rows[index] if 0 <= index < len(self.rows) else None

    # ------------------------------------------------------------------ events and actions

    @on(DataTable.RowHighlighted, "#addons-table")
    def _highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Another row: show its details.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.show_selected()

    @on(Button.Pressed, "#addons-check")
    def _check(self, event: Button.Pressed) -> None:
        """
            `Check`.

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
        self.action_check()

    @on(Button.Pressed, "#addons-check-all")
    def _check_all(self, event: Button.Pressed) -> None:
        """
            `Check all`.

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
        self.action_check_all()

    @on(Button.Pressed, "#addons-copy-json")
    def _copy_json(self, event: Button.Pressed) -> None:
        """
            `Copy JSON`.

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
        self.action_copy_json()

    def action_check(self) -> None:
        """
            `c`: `addons --check <name>` of the selected addon.

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self.selected()
        if row is None:
            return
        if row.state == AddonState.MISSING.value:
            self.jccs.toast(f"{row.name} is not installed: nothing to check.", "warning")
            return
        self.run_check(row.name)

    def action_check_all(self) -> None:
        """
            `C`: `addons --check` of every installed addon.

            Returns
            ----------
            None
                Nothing.
        """
        self.run_check(None)

    def action_copy_json(self) -> None:
        """
            `y`: the `jccs addons --list --json` document.

            Returns
            ----------
            None
                Nothing.
        """
        if self.output is None or self.output.data is None:
            return
        self.jccs.copy(json.dumps(self.output.data, indent=2) + "\n", "the addons --json document")

    def action_copy_install(self) -> None:
        """
            `I`: the install command of the selected addon (the UI never installs one, SETUP-17).

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self.selected()
        if row is not None:
            self.jccs.copy(install_command(row.name), "the install command")

    # ------------------------------------------------------------------ test

    def _test_options(self) -> tuple[str | None, int | None, float | None] | None:
        """
            Filter, seed and timeout of the Test fields, checked as System > Self-test checks them; an invalid field
            is a toast.

            Returns
            ----------
            tuple[str | None, int | None, float | None] | None
                The options, None when invalid.
        """
        pattern: str = self.query_one("#addons-test-filter", Input).value.strip()
        seed_text: str = self.query_one("#addons-test-seed", Input).value.strip()
        timeout_text: str = self.query_one("#addons-test-timeout", Input).value.strip()
        try:
            seed: int | None = int(seed_text) if seed_text else None
        except ValueError:
            self.jccs.toast("Seed: give an integer, or leave it empty", "warning")
            return None
        try:
            timeout: float | None = float(timeout_text) if timeout_text else None
        except ValueError:
            timeout = -1.0
        if timeout is not None and timeout <= 0:
            self.jccs.toast("Timeout: give a number of seconds above 0, or leave it empty", "warning")
            return None
        return pattern or None, seed, timeout

    def run_tests(self, name: str | None) -> Job | None:
        """
            `jccs addons --test [<name>] -f json -o <report>` in a child (plan 18 section 12.3), like the self-test
            run of System > Self-test: the JSON report fills the results table; failures exit 84. Refused while
            addons are off for the session (the tests import addon code) or while a Test run goes.

            Parameters
            ----------
            name : str | None
                Addon to test, None for every addon.

            Returns
            ----------
            Job | None
                The job.
        """
        if self.disabled_session:
            self.jccs.toast(f"Test imports addons, but addons are disabled for this session ({SESSION_DISABLED_REASON}).", "warning")
            return None
        if self.test_job is not None and (running := self.jccs.jobs.get(self.test_job)) is not None and not running.finished:
            self.jccs.toast("An addon test run is already running", "warning")
            return None
        options: tuple[str | None, int | None, float | None] | None = self._test_options()
        if options is None:
            return None
        backend: Any = self.jccs.backend.system
        argv: tuple[str, ...] = addons_test_argv(name, *options)
        self._runs += 1
        report: Path = self._directory / f"addons-test-{self._runs}.json"
        self.test_report = None
        self.query_one("#addons-test-summary", Static).update(f"Running: jccs {' '.join(argv)}")
        spec: JobSpec = JobSpec(JobKind.SELFTEST, "Addons test", argv, backend.test_run_body(argv, report, lambda progress: None),
                                group=LockGroup.FREE, cwd=self.jccs.session.root, on_done=self._tested)
        job: Job | None = self.jccs.submit(spec)
        if job is not None:
            self.test_job = job.id
            self.test_argv = argv
        return job

    def _tested(self, job: Job) -> None:
        """
            End of a Test run: the report fills the table and the summary; a usage or environment error is a banner
            line in the summary; failures are a toast.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.backend.system import child_error

        self.test_job = None
        summary: Static = self.query_one("#addons-test-summary", Static)
        report: Any = job.result
        if job.state is JobState.CANCELLED:
            summary.update("Test run interrupted: no report was written.")
        elif isinstance(report, dict):
            self.test_report = report
            counts: dict[str, Any] = report.get("summary", {})
            text: str = (f"Tests: {counts.get('passed', 0)} passed, {counts.get('failed', 0)} failed, {counts.get('errors', 0)} errors "
                         f"({counts.get('total', 0)} total), exit {int(job.exit_code) if job.exit_code is not None else '-'}")
            summary.update(text)
            problems: int = int(counts.get("failed", 0)) + int(counts.get("errors", 0))
            self.jccs.toast(f"addons --test: {counts.get('passed', 0)} passed, {problems} failed.", "warning" if problems else "information")
        else:
            message, hint = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            summary.update(f"addons --test exits {int(job.exit_code) if job.exit_code is not None else '-'}: {message}" + (f" ({hint})" if hint else ""))
        self.render_tests()

    def render_tests(self) -> None:
        """
            Results table of the last Test run, failures first.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#addons-test-results", DataTable)
        table.clear()
        tests: list[dict[str, Any]] = list((self.test_report or {}).get("tests", []))
        tests.sort(key=lambda entry: entry.get("status") == "passed")
        for entry in tests:
            table.add_row(*plain(str(entry.get("id")), str(entry.get("status")), f"{float(entry.get('duration_ms') or 0):.1f}",
                                 str(entry.get("message") or "").split("\n")[0]))
        table.display = bool(tests)
        self.query_one("#addons-test-export", Button).disabled = self.test_report is None

    def action_test(self) -> None:
        """
            `t`: `addons --test <name>` of the selected addon.

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self.selected()
        if row is None:
            return
        if row.state == AddonState.MISSING.value:
            self.jccs.toast(f"{row.name} is not installed: nothing to test.", "warning")
            return
        self.run_tests(row.name)

    def action_test_all(self) -> None:
        """
            `T`: `addons --test` of every installed addon.

            Returns
            ----------
            None
                Nothing.
        """
        self.run_tests(None)

    def action_export_tests(self) -> None:
        """
            `X`: the report of the last Test run as text, json or junit, written in an `export` job (as System >
            Self-test exports `jccs test`).

            Returns
            ----------
            None
                Nothing.
        """
        if self.test_report is None:
            self.jccs.toast("Run the addon tests first.", "information")
            return
        report: dict[str, Any] = self.test_report
        root: Path = self.jccs.session.root or Path(self.jccs.services.env.get("HOME") or ".")

        def chosen(report_format: str | None) -> None:
            if report_format is None:
                return
            text: str = self.jccs.backend.system.test_export(report, report_format)

            def write(value: str) -> None:
                path: Path = Path(value).expanduser()
                path = path if path.is_absolute() else root / path
                argv: tuple[str, ...] = (*[part for part in self.test_argv if part not in ("-f", "json")], "-f", report_format, "-o", str(path))

                def done(job: Job) -> None:
                    if job.state is JobState.DONE:
                        self.jccs.toast(f"Saved {path}", "information")
                    elif job.state is JobState.FAILED:
                        self.jccs.show_error("Cannot save the addon tests", str(job.result or job.error), "Choose another path.")
                self.jccs.submit(JobSpec(JobKind.EXPORT, f"Export addon tests {report_format}", argv, self.jccs.backend.system.write_body(path, text),
                                         cwd=self.jccs.session.root, on_done=done))
            ask_path(self, f"Export the addon tests as {report_format}", str(root / f"jccs-addons-test.{EXPORT_FORMATS[report_format]}"), write)
        self.jccs.push_screen(ChoiceModal("Export format", [(name, name) for name in EXPORT_FORMATS], "json"), chosen)

    @on(Button.Pressed, "#addons-test")
    def _test(self, event: Button.Pressed) -> None:
        """
            `Test`.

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
        self.action_test()

    @on(Button.Pressed, "#addons-test-all")
    def _test_all(self, event: Button.Pressed) -> None:
        """
            `Test all`.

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
        self.action_test_all()

    @on(Button.Pressed, "#addons-test-export")
    def _export(self, event: Button.Pressed) -> None:
        """
            `Export`.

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
        self.action_export_tests()
