import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widget import Widget
from textual.timer import Timer
from textual.widgets import Button, DataTable, Input, Label, ProgressBar, Static, Tree

from sources.addons.discovery import addons_disabled
from sources.addons.install import install_command
from sources.enums import AddonState, ExitCode
from sources.configs.editor import IniEditor
from sources.configs.project import default_text
from sources.constants import (
    ADDON_COLUMNS,
    ADDON_SECTION_PREFIX,
    ADDONS_SECTION,
    CONFIG_SCOPE_GLOBAL,
    DISABLE_KEY,
    SELFTEST_EXPORT_FORMATS,
    SELFTEST_PROBLEMS,
    SELFTEST_RERUN_LIMIT,
    SESSION_DISABLED_REASON,
    STATUS_LABELS,
)
from sources.ui.backend.addons import (
    AddonRow,
    AddonsOutput,
    addon_rows,
    addons_body,
    addons_test_argv,
    disable_addon,
    enable_addon,
    list_items,
    missing_message,
    set_addon_settings,
    spec_type,
    toggle_machine_disable,
)
from sources.ui.backend.project import check_value, read_disk
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import ChoiceModal, JccsModal
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.project.keys import ADDONS_KEYS
from sources.ui.backend.system import TestProgress
from sources.ui.tabs.system.selftest import TestRow, fill_test_tree, merged_report
from sources.ui.tabs.system.viewers import ask_path
from sources.ui.text import home_relative, plural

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
        details of the selected addon, `--check` of one or every addon, and the JSON copy. The UI never installs or
        removes an addon (SETUP-17). Enable, Disable and Settings are changes of the project configuration
        (`[addons] enable`, `[addon:<name>]`), Machine disable a change of the global `[addons] disable`: each is a
        pending change of the session draft, shown as a diff before the Configuration save path writes it.
        Test runs `jccs addons --test [<name>]` in a child, like System > Self-test runs `jccs test`, with the same
        test tree (`addons --test --list`), filter, seed, timeout, progress bar, rerun of the failures and export.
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
        test_ids : list[str]
            Ids of `addons --test --list -f json`.
        test_rows : dict[str, TestRow]
            Results of the current or last Test run (provisional from the progress lines, final from the report).
        test_total : int
            Number of tests of the running Test run, from its progress lines.
        rerun_queue : list[str]
            Failed tests (or groups) still to rerun.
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
        self.test_ids: list[str] = []
        self.test_rows: dict[str, TestRow] = {}
        self.test_total: int = 0
        self.rerun_queue: list[str] = []
        self._parsed: list[TestProgress] = []
        self._timer: Timer | None = None
        self._rerun_active: bool = False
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
        with Horizontal(id="addons-config-bar"):
            yield Button("Enable (e)", id="addons-enable", compact=True)
            yield Button("Disable (d)", id="addons-disable", compact=True)
            yield Button("Settings (o)", id="addons-settings", compact=True)
            yield Button("Machine disable (D)", id="addons-machine", compact=True)
        with Horizontal(id="addons-test-bar"):
            yield Label("Filter")
            yield Input(placeholder="glob (empty: every test)", id="addons-test-filter", compact=True)
            yield Label("Seed")
            yield Input(placeholder="none", id="addons-test-seed", type="integer", compact=True)
            yield Label("Timeout (s)")
            yield Input(placeholder="none", id="addons-test-timeout", type="number", compact=True)
            yield Button("Test (t)", id="addons-test", compact=True)
            yield Button("All (T)", id="addons-test-all", compact=True)
            yield Button("Rerun failed (F)", id="addons-test-rerun", compact=True, disabled=True)
            yield Button("Export (X)", id="addons-test-export", compact=True, disabled=True)
        with Horizontal(id="addons-test-progress"):
            yield ProgressBar(id="addons-test-bar-progress", show_eta=False)
            yield Static("", id="addons-test-counters", markup=False)
        with Horizontal(id="addons-body"):
            with Vertical(id="addons-left"):
                yield DataTable(id="addons-table", cursor_type="row", zebra_stripes=True)
                yield Static("", id="addons-test-summary", markup=False)
                with Horizontal(id="addons-test-split"):
                    tree: Tree[Any] = Tree("tests", id="addons-test-tree")
                    tree.show_root = False
                    yield tree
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
        self.query_one("#addons-test-split").display = False
        self.query_one("#addons-test-progress").display = False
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
                self.list_tests()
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
        self.render_config_bar()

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
        self.render_config_bar()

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

    def list_tests(self) -> Job | None:
        """
            `jccs addons --test --list -f json` in a child, after each addon list: the ids fill the test tree, as
            `jccs test --list` fills the one of System > Self-test. Skipped while addons are off for the session or
            when no addon is installed.

            Returns
            ----------
            Job | None
                The job.
        """
        if self.disabled_session or not any(row.state != AddonState.MISSING.value for row in self.rows):
            self.test_ids = []
            self.render_tests()
            return None
        argv: tuple[str, ...] = ("addons", "--test", "--list", "-f", "json")

        def done(job: Job) -> None:
            result: Any = job.result
            self.test_ids = [str(test_id) for test_id in result.get("tests", [])] if isinstance(result, dict) else []
            if not isinstance(result, dict):
                from sources.ui.backend.system import child_error

                message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
                self.query_one("#addons-test-summary", Static).update(f"Cannot list the addon tests: {message}")
            fill_test_tree(self.query_one("#addons-test-tree", Tree), self.test_ids)
            self.render_tests()
        return self.jccs.submit(JobSpec(JobKind.SELFTEST, "Addons test list", argv, self.jccs.backend.system.update_child_body(argv),
                                        group=LockGroup.FREE, cwd=self.jccs.session.root, on_done=done))

    @on(Tree.NodeSelected, "#addons-test-tree")
    def _test_node_selected(self, event: Tree.NodeSelected[Any]) -> None:
        """
            A node of the test tree sets the filter: `<group>/*` or the exact id (as in System > Self-test).

            Parameters
            ----------
            event : Tree.NodeSelected[Any]
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        data: Any = event.node.data
        if isinstance(data, tuple):
            kind, key = data
            self.query_one("#addons-test-filter", Input).value = f"{key}/*" if kind == "group" else key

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
        self.rerun_queue = []
        return self.start_tests(addons_test_argv(name, *options))

    def start_tests(self, argv: tuple[str, ...], rerun: bool = False) -> Job | None:
        """
            Submit a Test run: its progress lines fill the rows, the progress bar and the counters while it goes.

            Parameters
            ----------
            argv : tuple[str, ...]
                Arguments of `addons_test_argv`.
            rerun : bool
                Whether the rows replace those of the same id (rerun of the failures).

            Returns
            ----------
            Job | None
                The job.
        """
        backend: Any = self.jccs.backend.system
        self._runs += 1
        report: Path = self._directory / f"addons-test-{self._runs}.json"
        progress: list[TestProgress] = []
        self._parsed = progress
        if not rerun:
            self.test_report = None
            self.test_rows = {}
        self._rerun_active = rerun
        self.test_total = 0
        self.query_one("#addons-test-summary", Static).update(f"Running: jccs {' '.join(argv)}")
        spec: JobSpec = JobSpec(JobKind.SELFTEST, "Addons test", argv, backend.test_run_body(argv, report, progress.append),
                                group=LockGroup.FREE, cwd=self.jccs.session.root, on_done=lambda job: self._tested(job, rerun))
        job: Job | None = self.jccs.submit(spec)
        if job is not None:
            self.test_job = job.id
            if not rerun:
                self.test_argv = argv
            if self._timer is None:
                self._timer = self.set_interval(0.2, self._test_tick)
        self.render_tests()
        return job

    def _test_tick(self) -> None:
        """
            While a Test run goes: parsed progress lines into rows, progress bar and counters.

            Returns
            ----------
            None
                Nothing.
        """
        progress: list[TestProgress] = self._parsed
        if not progress:
            return
        fresh: list[TestProgress] = progress[:]
        del progress[:len(fresh)]
        for item in fresh:
            previous: TestRow | None = self.test_rows.get(item.id)
            self.test_rows[item.id] = TestRow(item.id, item.status, item.duration_ms, rerun=self._rerun_active or (previous is not None and previous.rerun))
            self.test_total = item.total
        self.render_tests()

    def _tested(self, job: Job, rerun: bool = False) -> None:
        """
            End of a Test run: the report replaces the provisional rows and fills the summary; a usage or environment
            error is a line in the summary; failures are a toast; the next queued rerun starts.

            Parameters
            ----------
            job : Job
                The job.
            rerun : bool
                Whether it was a rerun of failures.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.backend.system import child_error

        self._test_tick()
        self.test_job = None
        summary: Static = self.query_one("#addons-test-summary", Static)
        report: Any = job.result
        if job.state is JobState.CANCELLED:
            summary.update(f"Test run interrupted after {plural(len(self.test_rows), 'test')}: no report was written.")
            self.rerun_queue = []
        elif isinstance(report, dict):
            for entry in report.get("tests", []):
                test_id: str = str(entry.get("id"))
                self.test_rows[test_id] = TestRow(test_id, str(entry.get("status")), float(entry.get("duration_ms") or 0),
                                                  str(entry.get("message") or ""), str(entry.get("output") or ""), rerun)
            self.test_report = report if not rerun or self.test_report is None else merged_report(self.test_report, self.test_rows)
            passed: int = sum(1 for row in self.test_rows.values() if row.status == "passed")
            failed: int = sum(1 for row in self.test_rows.values() if row.status == "failed")
            errors: int = sum(1 for row in self.test_rows.values() if row.status == "error")
            summary.update(f"Tests: {passed} passed, {failed} failed, {errors} errors ({len(self.test_rows)} total), "
                           f"exit {int(job.exit_code) if job.exit_code is not None else '-'}" + (" (rerun)" if rerun else ""))
            if not self.rerun_queue:
                self.jccs.toast(f"addons --test: {passed} passed, {failed + errors} failed.", "warning" if failed + errors else "information")
        else:
            message, hint = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            summary.update(f"addons --test exits {int(job.exit_code) if job.exit_code is not None else '-'}: {message}" + (f" ({hint})" if hint else ""))
            self.rerun_queue = []
        if self.rerun_queue:
            options: tuple[str | None, int | None, float | None] | None = self._test_options()
            self.start_tests(addons_test_argv(None, self.rerun_queue.pop(0), options[1] if options else None, options[2] if options else None), rerun=True)
            return
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.render_tests()

    def render_tests(self) -> None:
        """
            Test tree, progress bar, counters and results table (failures first); the area shows once tests are
            listed or a run started.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        table: DataTable[Any] = self.query_one("#addons-test-results", DataTable)
        table.clear()
        rows: list[TestRow] = sorted(self.test_rows.values(), key=lambda row: row.status == "passed")
        for row in rows:
            table.add_row(*plain(row.id, STATUS_LABELS.get(row.status, row.status.upper()) + (" rerun" if row.rerun else ""),
                                 f"{row.duration_ms:.1f}", row.message.split("\n")[0]))
        running: bool = self.test_job is not None and (job := self.jccs.jobs.get(self.test_job)) is not None and not job.finished
        self.query_one("#addons-test-split").display = bool(self.test_ids or rows)
        self.query_one("#addons-test-progress").display = bool(rows) or running
        total: int = max(self.test_total, len(rows))
        self.query_one("#addons-test-bar-progress", ProgressBar).update(total=total or None, progress=len(rows))
        counts: dict[str, int] = {status: sum(1 for row in rows if row.status == status) for status in ("passed", "failed", "error")}
        self.query_one("#addons-test-counters", Static).update(f"[{len(rows)}/{total}]  {counts['passed']} passed  {counts['failed']} failed  "
                                                               f"{plural(counts['error'], 'error')}")
        self.query_one("#addons-test-export", Button).disabled = self.test_report is None
        self.query_one("#addons-test-rerun", Button).disabled = running or not any(row.status in SELFTEST_PROBLEMS for row in rows)

    def action_rerun_failed(self) -> None:
        """
            `F`: rerun the failed and errored tests of the last Test run one by one (`addons --test --filter <id>`),
            at most 20; more asks to rerun their groups (as System > Self-test).

            Returns
            ----------
            None
                Nothing.
        """
        if self.test_job is not None and (running := self.jccs.jobs.get(self.test_job)) is not None and not running.finished:
            self.jccs.toast("An addon test run is already running", "warning")
            return
        failed: list[str] = [row.id for row in self.test_rows.values() if row.status in SELFTEST_PROBLEMS]
        if not failed:
            self.jccs.toast("No failed addon test to rerun", "information")
            return
        options: tuple[str | None, int | None, float | None] | None = self._test_options()
        if options is None:
            return
        _, seed, timeout = options
        if len(failed) > SELFTEST_RERUN_LIMIT:
            groups: list[str] = sorted({test_id.rpartition("/")[0] or test_id for test_id in failed})

            def by_groups() -> None:
                self.rerun_queue = list(groups[1:])
                self.start_tests(addons_test_argv(None, groups[0], seed, timeout), rerun=True)
            self.jccs.confirm(f"Rerun {plural(len(groups), 'group')}?", f"{len(failed)} tests failed; rerunning each starts {len(failed)} runs. "
                              f"Rerun their groups instead:\n" + "\n".join(groups), f"Rerun {plural(len(groups), 'group')}", by_groups)
            return
        self.rerun_queue = failed[1:]
        self.start_tests(addons_test_argv(None, failed[0], seed, timeout), rerun=True)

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
            ask_path(self, f"Export the addon tests as {report_format}", str(root / f"jccs-addons-test.{SELFTEST_EXPORT_FORMATS[report_format]}"), write)
        self.jccs.push_screen(ChoiceModal("Export format", [(name, name) for name in SELFTEST_EXPORT_FORMATS], "json"), chosen)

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

    @on(Button.Pressed, "#addons-test-rerun")
    def _rerun(self, event: Button.Pressed) -> None:
        """
            `Rerun failed`.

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
        self.action_rerun_failed()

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

    # ------------------------------------------------------------------ configuration (ui/08 section 9)

    def config_refusal(self, action: str) -> str | None:
        """
            Why a configuration action of the selected addon cannot run, None when it can.

            Parameters
            ----------
            action : str
                `enable`, `disable`, `settings` or `machine`.

            Returns
            ----------
            str | None
                The reason (tooltip of the disabled button, toast of the key).
        """
        row: AddonRow | None = self.selected()
        if row is None:
            return "No addon installed."
        if action != "machine" and self.jccs.session.root is None and self.jccs.session.config_file is None:
            return "Open a project first: enabling is a decision of each project."
        if action == "enable":
            if row.state in (AddonState.ENABLED.value, AddonState.MISSING.value):
                return f"{row.name} is already enabled in this project."
            if row.state == AddonState.INVALID.value:
                return f"{row.name} cannot be enabled: {row.text}"
        elif action == "disable":
            if row.state == AddonState.REQUIRED.value:
                return f"{row.name} is required by {', '.join(str(item) for item in row.entry.get('required_by') or ())}: disable that addon first."
            if row.state not in (AddonState.ENABLED.value, AddonState.MISSING.value, AddonState.DISABLED.value):
                return f"{row.name} is not enabled in this project."
        elif action == "settings":
            if row.state not in (AddonState.ENABLED.value, AddonState.REQUIRED.value):
                return f"Enable {row.name} first: [addon:{row.name}] is read only for an enabled addon."
        return None

    def render_config_bar(self) -> None:
        """
            Enable, Disable, Settings and Machine disable: disabled with the reason as tooltip; Machine disable reads
            `Machine enable` for an addon this machine disables.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        for action, button_id in (("enable", "#addons-enable"), ("disable", "#addons-disable"), ("settings", "#addons-settings"), ("machine", "#addons-machine")):
            button: Button = self.query_one(button_id, Button)
            reason: str | None = self.config_refusal(action)
            button.disabled = reason is not None
            button.tooltip = reason
        row: AddonRow | None = self.selected()
        machine: Button = self.query_one("#addons-machine", Button)
        machine.label = "Machine enable (D)" if row is not None and row.name in self.machine_disabled() else "Machine disable (D)"

    def machine_disabled(self) -> tuple[str, ...]:
        """
            `[addons] disable` of the global configuration (the global draft when it has unsaved changes).

            Returns
            ----------
            tuple[str, ...]
                Addon names.
        """
        path: Path | None = self.jccs.backend.project.global_config_path()
        draft: Any = self.configuration().drafts.get(path) if path is not None else None
        text: str | None = draft.text if draft is not None else (read_disk(path)[1] if path is not None else None)
        return tuple(list_items(IniEditor(text or "").get(ADDONS_SECTION, DISABLE_KEY)))

    def configuration(self) -> Any:
        """
            The Configuration view of the Project pane: it holds the drafts and the save path.

            Returns
            ----------
            ConfigurationView
                The view.
        """
        from sources.ui.tabs.project.configuration import ConfigurationView

        return self.jccs.pane("project").query_one(ConfigurationView)

    def _project_target(self) -> tuple[Path | None, str]:
        """
            Project configuration file of the session (the `-c` file when one is used) and its scope.

            Returns
            ----------
            tuple[Path | None, str]
                The file and the scope.
        """
        session: Any = self.jccs.session
        return self.jccs.backend.project.config_path(session.root, session.config_file)

    def _refused(self, action: str) -> AddonRow | None:
        """
            The selected row when the action can run, else None after a toast with the reason.

            Parameters
            ----------
            action : str
                The action.

            Returns
            ----------
            AddonRow | None
                The row.
        """
        reason: str | None = self.config_refusal(action)
        if reason is not None:
            self.jccs.toast(reason, "warning")
            return None
        return self.selected()

    def action_enable(self) -> None:
        """
            `e`: add the selected addon to `[addons] enable` of the project (diff, then the Configuration save path).

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self._refused("enable")
        path, scope = self._project_target()
        if row is None or path is None:
            return
        name: str = row.name
        self.configuration().propose_change(path, scope, f"Enable {name}", lambda draft: draft.edit(f"[addons] enable += {name}", lambda editor: enable_addon(editor, name)),
                                            title=f"Enable the addon {name}", after=self.saved)

    def action_disable(self) -> None:
        """
            `d`: remove the selected addon from the project with its settings, languages and rule selectors (diff,
            then the Configuration save path).

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self._refused("disable")
        path, scope = self._project_target()
        if row is None or path is None:
            return
        name: str = row.name
        languages: tuple[str, ...] = tuple(str(item) for item in row.entry.get("languages") or ())
        self.configuration().propose_change(path, scope, f"Disable {name}",
                                            lambda draft: draft.edit(f"[addons] enable -= {name}", lambda editor: disable_addon(editor, name, languages)),
                                            title=f"Disable the addon {name} in this project", after=self.saved)

    def action_machine_disable(self) -> None:
        """
            `D`: add the selected addon to `[addons] disable` of the global configuration, or remove it (ui/08
            section 9): it applies to every project on this machine.

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self._refused("machine")
        path: Path | None = self.jccs.backend.project.global_config_path()
        if row is None:
            return
        if path is None:
            self.jccs.toast("No global directory: set JCCS_GLOBAL_DIR or HOME.", "warning")
            return
        name: str = row.name
        enabling: bool = name in self.machine_disabled()
        verb: str = "Enable" if enabling else "Disable"
        self.configuration().propose_change(path, CONFIG_SCOPE_GLOBAL, f"{verb} {name} on this machine",
                                            lambda draft: draft.edit(f"[addons] disable {'-=' if enabling else '+='} {name}", lambda editor: toggle_machine_disable(editor, name)),
                                            title=f"{verb} the addon {name} on this machine (applies to every project on this machine)", after=self.saved)

    def action_settings(self) -> None:
        """
            `o`: the Settings form of the selected addon, generated from the `config` keys of its manifest (types,
            defaults, field validation by the converters of the reader); Save writes `[addon:<name>]` after the
            file validation and the diff.

            Returns
            ----------
            None
                Nothing.
        """
        row: AddonRow | None = self._refused("settings")
        path, scope = self._project_target()
        if row is None or path is None:
            return
        name: str = row.name
        specs: tuple[Any, ...] = self.jccs.backend.project.addon_config_specs(name)
        if not specs:
            self.jccs.toast(f"{name} declares no setting ([addon:{name}] takes no key).")
            return
        draft: Any = self.configuration().drafts.get(path)
        text: str = draft.text if draft is not None else (read_disk(path)[1] or "")
        editor: IniEditor = IniEditor(text)
        current: dict[str, str] = {spec.name: editor.get(f"{ADDON_SECTION_PREFIX}{name}", spec.name) or "" for spec in specs}

        def answer(values: dict[str, str] | None) -> None:
            if values is None:
                return
            self.configuration().propose_change(path, scope, f"Settings of {name}",
                                                lambda target: target.edit(f"[addon:{name}]", lambda ini: set_addon_settings(ini, name, values)),
                                                title=f"[addon:{name}]", after=self.saved)
        self.jccs.push_screen(AddonSettingsModal(name, specs, current), answer)

    def saved(self) -> None:
        """
            After a write: read the addon states again.

            Returns
            ----------
            None
                Nothing.
        """
        self.load()

    @on(Button.Pressed, "#addons-enable")
    def _enable(self, event: Button.Pressed) -> None:
        """
            `Enable`.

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
        self.action_enable()

    @on(Button.Pressed, "#addons-disable")
    def _disable(self, event: Button.Pressed) -> None:
        """
            `Disable`.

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
        self.action_disable()

    @on(Button.Pressed, "#addons-settings")
    def _settings(self, event: Button.Pressed) -> None:
        """
            `Settings`.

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
        self.action_settings()

    @on(Button.Pressed, "#addons-machine")
    def _machine(self, event: Button.Pressed) -> None:
        """
            `Machine disable`.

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
        self.action_machine_disable()


class AddonSettingsModal(JccsModal):
    """
        Settings form of an addon (ui/08 section 9): one field per `config` key of its manifest, with its type,
        default and description; each field is checked by the converter of its spec while typing (the reader of
        `[addon:<name>]` uses the same specs). An empty field means the default. Result: the raw value by key, or
        None.
        (JccsModal -> AddonSettingsModal)
    """

    def __init__(self, name: str, specs: tuple[Any, ...], values: dict[str, str]) -> None:
        """
            Create the form.

            Parameters
            ----------
            name : str
                Addon name.
            specs : tuple[ArgumentSpec, ...]
                Keys of `[addon:<name>]`.
            values : dict[str, str]
                Current raw value by key, "" when the key is not set.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.name_: str = name
        self.specs: tuple[Any, ...] = specs
        self.values: dict[str, str] = values

    def compose(self) -> Any:
        """
            Build the form.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(f"Settings of {self.name_}: [addon:{self.name_}]", classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                for spec in self.specs:
                    yield Label(f"{spec.name} ({spec_type(spec)}, default {default_text(spec) or 'none'})")
                    if spec.description:
                        yield Static(spec.description, markup=False, classes="addon-setting-help")
                    yield Input(self.values.get(spec.name, ""), placeholder=default_text(spec) or "not set", id=f"setting-{spec.name}", compact=True)
                    yield Static("", id=f"setting-error-{spec.name}", classes="field-error", markup=False)
            yield Static("Empty field: the default of the addon. Save shows the diff of .jccs.ini first.", classes="addon-setting-help", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save", id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the first field and check every value.

            Returns
            ----------
            None
                Nothing.
        """
        if self.specs:
            self.query_one(f"#setting-{self.specs[0].name}", Input).focus()
        self.check_all()

    def check_all(self) -> bool:
        """
            Check every field and show the errors; Save is disabled while one is invalid.

            Returns
            ----------
            bool
                Whether every field is valid.
        """
        valid: bool = True
        for spec in self.specs:
            field: Input = self.query_one(f"#setting-{spec.name}", Input)
            error: str = check_value(spec, field.value)
            self.query_one(f"#setting-error-{spec.name}", Static).update(error)
            field.set_class(bool(error), "-invalid")
            valid = valid and not error
        self.query_one("#confirm", Button).disabled = not valid
        return valid

    @on(Input.Changed)
    def _changed(self, event: Input.Changed) -> None:
        """
            Check while typing.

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
        self.check_all()

    def result(self) -> dict[str, str]:
        """
            The raw value of every field.

            Returns
            ----------
            dict[str, str]
                Value by key, "" for the default.
        """
        return {spec.name: self.query_one(f"#setting-{spec.name}", Input).value.strip() for spec in self.specs}

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Enter saves when every field is valid.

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
        if self.check_all():
            self.dismiss(self.result())

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Save or cancel.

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
        if event.button.id == "confirm" and self.check_all():
            self.dismiss(self.result())
        elif event.button.id == "cancel":
            self.dismiss(None)
