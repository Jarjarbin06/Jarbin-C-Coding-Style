import os
import random
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, DataTable, Input, Label, ProgressBar, Static, Tree
from textual.widgets.tree import TreeNode

from sources.enums import ExitCode
from sources.ui.backend.system import TestProgress, child_error
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.modals.dialogs import ChoiceModal
from sources.ui.tabs.system.common import SystemView, scope_bindings
from sources.ui.tabs.system.viewers import ask_path
from sources.ui.text import plural, running_clock


# Failed tests rerun one by one at most; more asks to rerun their groups (ui/09 UIS-08).
RERUN_LIMIT: int = 20

# Seconds without a progress line before the watchdog warns (ui/10 E97, UIE-15).
WATCHDOG_SECONDS: float = 120.0

# Tests finished before the ETA is shown (ui/09 section 5.3).
ETA_AFTER: int = 10

# Export formats and their file extension (ui/09 section 5.5).
EXPORT_FORMATS: dict[str, str] = {"text": "txt", "json": "json", "junit": "xml"}

# Label of each status in the results table.
STATUS_LABELS: dict[str, str] = {"passed": "PASS", "failed": "FAIL", "error": "ERROR"}

# Statuses that need attention.
PROBLEMS: frozenset[str] = frozenset({"failed", "error"})


@dataclass(slots=True)
class TestRow:
    """
        One row of the results table: provisional from a progress line, final from the JSON report.
        (dataclass)

        Attributes
        ----------
        id : str
            Test id.
        status : str
            passed, failed or error.
        duration_ms : float
            Duration.
        message : str
            Why it did not pass (report only).
        output : str
            Captured output (report only).
        rerun : bool
            Whether the row comes from a rerun.
    """

    id: str
    status: str
    duration_ms: float
    message: str = ""
    output: str = ""
    rerun: bool = False


def fill_test_tree(tree: Tree[Any], test_ids: list[str]) -> None:
    """
        Fill a test tree with test ids grouped by their `/` segments, with counts; the top groups are expanded (System >
        Self-test, Project > Addons Test). A group node holds `("group", <prefix>)`, a leaf `("test", <id>)`.

        Parameters
        ----------
        tree : Tree[Any]
            The tree.
        test_ids : list[str]
            Ids from `test --list -f json` or `addons --test --list -f json`.

        Returns
        ----------
        None
            Nothing.
    """
    tree.clear()
    counts: dict[str, int] = {}
    for test_id in test_ids:
        parts: list[str] = test_id.split("/")
        for depth in range(1, len(parts)):
            counts["/".join(parts[:depth])] = counts.get("/".join(parts[:depth]), 0) + 1
    nodes: dict[str, TreeNode[Any]] = {}
    for test_id in test_ids:
        parts = test_id.split("/")
        parent: TreeNode[Any] = tree.root
        for depth in range(1, len(parts)):
            key: str = "/".join(parts[:depth])
            if key not in nodes:
                nodes[key] = parent.add(f"{parts[depth - 1]}  ({counts[key]})", data=("group", key))
            parent = nodes[key]
        parent.add_leaf(parts[-1], data=("test", test_id))
    for key, node in nodes.items():
        if "/" not in key:
            node.expand()


def merged_report(report: dict[str, Any], rows: dict[str, TestRow]) -> dict[str, Any]:
    """
        A JSON test report with the rows of the reruns of its failures.

        Parameters
        ----------
        report : dict[str, Any]
            Report of the complete run.
        rows : dict[str, TestRow]
            Current rows, by id.

        Returns
        ----------
        dict[str, Any]
            The report.
    """
    tests: list[dict[str, Any]] = []
    for entry in report.get("tests", []):
        row: TestRow | None = rows.get(str(entry.get("id")))
        tests.append(entry if row is None else {**entry, "status": row.status, "duration_ms": row.duration_ms, "message": row.message, "output": row.output})
    return {**report, "tests": tests}


class SelfTestView(SystemView):
    """
        System > Self-test (ui/09 section 5): test tree, filter, seed, timeout, run with live progress, cancel,
        rerun of failures, export.
        (SystemView -> SelfTestView)

        Attributes
        ----------
        test_ids : list[str]
            Ids from `test --list -f json`.
        unavailable : dict[str, str]
            Unavailable suites and why.
        rows : dict[str, TestRow]
            Results of the current or last run, in execution order.
        report : dict[str, Any] | None
            JSON report of the last complete run.
        interrupted : str | None
            Banner of an interrupted run.
    """

    SUB_TAB: str = "selftest"
    BINDINGS = scope_bindings("system.selftest")

    def __init__(self) -> None:
        """
            Create the view.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.test_ids: list[str] = []
        self.unavailable: dict[str, str] = {}
        self.rows: dict[str, TestRow] = {}
        self.report: dict[str, Any] | None = None
        self.interrupted: str | None = None
        self.failures_only: bool = False
        self.listed: bool = False
        self.list_job: int | None = None
        self.run_job: int | None = None
        self.run_argv: tuple[str, ...] = ()
        self.total: int = 0
        self.last_line: float = 0.0
        self.current: str = ""
        self.warned: bool = False
        self.rerun_queue: list[str] = []
        self._parsed: list[TestProgress] = []
        self._timer: Timer | None = None
        self._runs: int = 0
        self._rerun_active: bool = False
        self._directory: Path = Path(tempfile.gettempdir()) / f"jccs-ui-{os.getpid()}"
        self._sort: tuple[str, bool] = ("order", False)

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield Static("", id="selftest-banner", classes="banner -warning", markup=False)
        with Horizontal(classes="system-toolbar"):
            yield Label("Filter")
            yield Input(placeholder="glob or group (empty: every test)", id="selftest-filter")
            yield Label("", id="selftest-matches")
            yield Label("Seed")
            yield Input(placeholder="none", id="selftest-seed", type="integer")
            yield Button("Random", id="selftest-random")
            yield Label("Timeout")
            yield Input(placeholder="none", id="selftest-timeout", type="number")
            yield Label("s")
            yield Button("Run (t)", id="selftest-run", disabled=True)
            yield Button("Cancel (c)", id="selftest-cancel")
        with Horizontal(classes="system-toolbar"):
            yield ProgressBar(id="selftest-progress", show_eta=False)
            yield Static("", id="selftest-counters", markup=False)
        yield Static("", id="selftest-current", markup=False)
        with Horizontal(classes="system-split"):
            tree: Tree[Any] = Tree("tests", id="selftest-tree", classes="system-list")
            tree.show_root = False
            yield tree
            with Vertical(classes="system-detail"):
                table: DataTable[Any] = DataTable(id="selftest-results", cursor_type="row", zebra_stripes=True)
                yield table
                with VerticalScroll(id="selftest-detail-box"):
                    yield Static("", id="selftest-detail", markup=False)
                with Horizontal(classes="system-buttons"):
                    yield Button("Rerun failed (T)", id="selftest-rerun", disabled=True)
                    yield Button("Failures only (F)", id="selftest-failures")
                    yield Button("Export (X)", id="selftest-export", disabled=True)

    def on_mount(self) -> None:
        """
            Columns, timeout availability, hidden widgets.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#selftest-results", DataTable)
        table.add_column("Status", key="status")
        table.add_column("Test", key="id")
        table.add_column("Time", key="time")
        self.query_one("#selftest-banner").display = False
        self.query_one("#selftest-cancel").display = False
        if not self.jccs.backend.system.timeout_supported():
            timeout: Input = self.query_one("#selftest-timeout", Input)
            timeout.disabled = True
            timeout.tooltip = "Needs POSIX interval timers"

    def default_focus(self) -> Widget | None:
        """
            The test tree.

            Returns
            ----------
            Widget | None
                The tree.
        """
        return self.query_one("#selftest-tree", Tree)

    def on_shown(self) -> None:
        """
            List the tests the first time the sub-tab is shown.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.listed:
            self.action_reload_tests()

    # ------------------------------------------------------------------ listing

    def action_reload_tests(self) -> None:
        """
            `l`: `jccs test --list -f json` in a child job (ui/09 section 5.1).

            Returns
            ----------
            None
                Nothing.
        """
        if self.list_job is not None and self._job_running(self.list_job):
            return
        self.listed = True
        tree: Tree[Any] = self.query_one("#selftest-tree", Tree)
        tree.clear()
        tree.root.add_leaf("Listing the tests...")
        self.query_one("#selftest-run", Button).disabled = True
        job: Job | None = self.jccs.submit(JobSpec(JobKind.SELFTEST, "Self-test list", ("test", "--list", "-f", "json"),
                                                   self.jccs.backend.system.test_list_body(), group=LockGroup.FREE, on_done=self._listed))
        self.list_job = job.id if job is not None else None

    def _listed(self, job: Job) -> None:
        """
            The list arrived: tree, banner of an unavailable suite, match count.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        tree: Tree[Any] = self.query_one("#selftest-tree", Tree)
        tree.clear()
        result: Any = job.result
        if not isinstance(result, dict):
            message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            tree.root.add_leaf("Cannot list the tests.")
            self._banner(f"Cannot list the tests: {message}")
            return
        self.test_ids = [str(test_id) for test_id in result.get("tests", [])]
        self.unavailable = {str(key): str(value) for key, value in (result.get("unavailable") or {}).items()}
        if self.unavailable:
            reason: str = "; ".join(f"{suite}: {why}" for suite, why in self.unavailable.items())
            self._banner(f"Development tests are not installed: only the shipped self-test runs. JarTest suite skipped: {reason}", "information")
        elif self.interrupted is None:
            self._banner(None)
        self._fill_tree()
        self._count()

    def _fill_tree(self) -> None:
        """
            Tree of the test ids, grouped by their `/` segments, with counts.

            Returns
            ----------
            None
                Nothing.
        """
        fill_test_tree(self.query_one("#selftest-tree", Tree), self.test_ids)

    @on(Tree.NodeSelected, "#selftest-tree")
    def _node_selected(self, event: Tree.NodeSelected[Any]) -> None:
        """
            A tree node sets the filter: `<group>/*` or the exact id (UIS-08).

            Parameters
            ----------
            event : Tree.NodeSelected[Any]
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        data: Any = event.node.data
        if not isinstance(data, tuple):
            return
        kind, key = data
        self.query_one("#selftest-filter", Input).value = f"{key}/*" if kind == "group" else key

    @on(Input.Changed, "#selftest-filter")
    def _filter_changed(self, event: Input.Changed) -> None:
        """
            Recount the matches.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._count()

    def matching(self) -> int:
        """
            Listed tests the filter selects, with the rule of `jccs test` (UIJ-07).

            Returns
            ----------
            int
                The count.
        """
        pattern: str = self.query_one("#selftest-filter", Input).value.strip()
        if not pattern:
            return len(self.test_ids)
        return sum(1 for test_id in self.test_ids if self.jccs.backend.system.test_matches(test_id, pattern))

    def _count(self) -> None:
        """
            Match count; `0 match` disables Run (the command would exit 2).

            Returns
            ----------
            None
                Nothing.
        """
        count: int = self.matching()
        self.query_one("#selftest-matches", Label).update(f"{count} of {len(self.test_ids)} match" if self.test_ids else "")
        run: Button = self.query_one("#selftest-run", Button)
        running: bool = self.run_job is not None and self._job_running(self.run_job)
        run.disabled = running or not self.test_ids or count == 0
        run.label = "Running (c cancels)" if running else "Run (t)"
        run.tooltip = "No test matches the filter" if self.test_ids and count == 0 else None

    # ------------------------------------------------------------------ run

    def _job_running(self, job_id: int) -> bool:
        """
            Whether a job is queued or running.

            Parameters
            ----------
            job_id : int
                The job.

            Returns
            ----------
            bool
                True until it ends.
        """
        job: Job | None = self.jccs.jobs.get(job_id)
        return job is not None and not job.finished

    def _options(self) -> tuple[str | None, int | None, float | None] | None:
        """
            Filter, seed and timeout of the fields; an invalid field is a toast.

            Returns
            ----------
            tuple[str | None, int | None, float | None] | None
                The options, None when invalid.
        """
        pattern: str = self.query_one("#selftest-filter", Input).value.strip()
        seed_text: str = self.query_one("#selftest-seed", Input).value.strip()
        timeout_text: str = self.query_one("#selftest-timeout", Input).value.strip()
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

    def action_run_tests(self) -> None:
        """
            `t`: run the self-test in a child (ui/09 section 5.3).

            Returns
            ----------
            None
                Nothing.
        """
        if self.run_job is not None and self._job_running(self.run_job):
            self.jccs.toast("A self-test is already running", "warning")
            return
        if self.test_ids and self.matching() == 0:
            self.jccs.toast("No test matches the filter", "warning")
            return
        options = self._options()
        if options is None:
            return
        self.rerun_queue = []
        self.start(*options)

    def start(self, pattern: str | None, seed: int | None, timeout: float | None, *, rerun: bool = False) -> Job | None:
        """
            Submit a run.

            Parameters
            ----------
            pattern : str | None
                Filter.
            seed : int | None
                Seed.
            timeout : float | None
                Per-test timeout.
            rerun : bool
                Whether the rows replace those of the same id (rerun of failures).

            Returns
            ----------
            Job | None
                The job.
        """
        backend = self.jccs.backend.system
        argv: tuple[str, ...] = backend.test_run_argv(pattern, seed, timeout)
        self._runs += 1
        report: Path = self._directory / f"selftest-{self._runs}.json"
        progress: list[TestProgress] = []
        self._parsed = progress
        if not rerun:
            self.rows = {}
            self.report = None
            self._render_rows()
        self.interrupted = None
        self._rerun_active = rerun
        self.total = 0
        self.current = ""
        self.warned = False
        self.last_line = self.jccs.clock()
        spec: JobSpec = JobSpec(JobKind.SELFTEST, "Self-test", argv, backend.test_run_body(argv, report, progress.append),
                                group=LockGroup.FREE, on_done=lambda job: self._done(job, rerun, seed))
        job: Job | None = self.jccs.submit(spec)
        if job is None:
            return None
        self.run_job = job.id
        self.run_argv = argv
        self.query_one("#selftest-cancel").display = True
        self._count()
        if self._timer is None:
            self._timer = self.set_interval(0.2, self._tick)
        return job

    def _tick(self) -> None:
        """
            While a run goes: parsed lines into rows, progress bar, counters, ETA, watchdog (ui/09 section 5.3).

            Returns
            ----------
            None
                Nothing.
        """
        progress: list[TestProgress] = self._parsed
        if progress:
            fresh: list[TestProgress] = progress[:]
            del progress[:len(fresh)]
            for item in fresh:
                previous: TestRow | None = self.rows.get(item.id)
                self.rows[item.id] = TestRow(item.id, item.status, item.duration_ms, rerun=self._rerun_active or (previous is not None and previous.rerun))
                self.total = item.total
                self.current = item.id
            self.last_line = self.jccs.clock()
            self._render_rows()
        self._counters()
        job: Job | None = self.jccs.jobs.get(self.run_job) if self.run_job is not None else None
        if job is not None and job.state is JobState.RUNNING and not self.warned and self.jccs.clock() - self.last_line > WATCHDOG_SECONDS:
            self.warned = True
            self.jccs.toast(f"Self-test shows no progress for 2 minutes (case {self.current or 'first'}). Cancel it in the jobs panel, or set a per-test timeout.", "warning")

    def _counters(self) -> None:
        """
            Progress bar, counters, ETA, current test.

            Returns
            ----------
            None
                Nothing.
        """
        done: list[TestRow] = list(self.rows.values())
        passed: int = sum(1 for row in done if row.status == "passed")
        failed: int = sum(1 for row in done if row.status == "failed")
        errors: int = sum(1 for row in done if row.status == "error")
        bar: ProgressBar = self.query_one("#selftest-progress", ProgressBar)
        total: int = self.total or len(done)
        bar.update(total=total or None, progress=len(done))
        text: str = f"[{len(done)}/{total}]  {passed} passed  {failed} failed  {plural(errors, 'error')}"
        remaining: int = max(0, total - len(done))
        running: bool = self.run_job is not None and self._job_running(self.run_job)
        if running and len(done) >= ETA_AFTER and remaining:
            mean: float = sum(row.duration_ms for row in done) / len(done) / 1000
            text += f"   ETA {running_clock(mean * remaining)}"
        self.query_one("#selftest-counters", Static).update(text)
        self.query_one("#selftest-current", Static).update(f"running: {self.current}" if running and self.current else "")

    def _done(self, job: Job, rerun: bool, seed: int | None) -> None:
        """
            End of a run: the report replaces the provisional rows; interruption, failures and marks (ui/09
            sections 5.3 and 5.4).

            Parameters
            ----------
            job : Job
                The job.
            rerun : bool
                Whether it was a rerun of one id.
            seed : int | None
                Seed of the run.

            Returns
            ----------
            None
                Nothing.
        """
        self._tick()
        self.query_one("#selftest-cancel").display = False
        report: Any = job.result
        if job.state is JobState.CANCELLED:
            self.interrupted = f"Interrupted after {len(self.rows)} of {self.total or len(self.rows)} tests"
            self._banner(self.interrupted)
            self.rerun_queue = []
            self._stop()
            return
        if isinstance(report, dict):
            for entry in report.get("tests", []):
                test_id: str = str(entry.get("id"))
                self.rows[test_id] = TestRow(test_id, str(entry.get("status")), float(entry.get("duration_ms") or 0),
                                             str(entry.get("message") or ""), str(entry.get("output") or ""), rerun)
            if not rerun:
                self.report = report
            elif self.report is not None:
                self.report = self._merged_report()
            self._banner(None if not self.unavailable else self._banner_text())
            self._render_rows()
            problems: int = sum(1 for row in self.rows.values() if row.status in PROBLEMS)
            self.set_mark(problems > 0)
            if self.jccs.active_tab != "system" or self.pane.sub_tab != "selftest":
                passed: int = sum(1 for row in self.rows.values() if row.status == "passed")
                self.jccs.toast(f"Self-test finished: {passed} passed, {problems} failed.", "warning" if problems else "information",
                                lambda: self.jccs.show_tab("system", "selftest"))
        elif job.exit_code in (ExitCode.USAGE, ExitCode.ENVIRONMENT):
            message, hint = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            self._banner(f"exit {int(job.exit_code)}: {message}" + (f" ({hint})" if hint else ""), "error")
        else:
            message, _ = child_error([text for stream, text in job.output.lines() if stream == "stderr"])
            self.jccs.show_error("The self-test stopped", message, "The rows read so far are kept.", log=True)
        if self.rerun_queue:
            options = self._options()
            timeout: float | None = options[2] if options else None
            self.start(self.rerun_queue.pop(0), seed, timeout, rerun=True)
            return
        self._stop()

    def _stop(self) -> None:
        """
            Stop the refresh timer and update the buttons.

            Returns
            ----------
            None
                Nothing.
        """
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._count()
        self._counters()
        self._buttons()

    def _merged_report(self) -> dict[str, Any]:
        """
            The last report with the rows of the reruns.

            Returns
            ----------
            dict[str, Any]
                The report.
        """
        assert self.report is not None
        return merged_report(self.report, self.rows)

    def _banner_text(self) -> str:
        """
            Banner of an unavailable suite.

            Returns
            ----------
            str
                The text.
        """
        return "Development tests are not installed: only the shipped self-test runs."

    def _banner(self, text: str | None, severity: str = "warning") -> None:
        """
            Show or hide the banner.

            Parameters
            ----------
            text : str | None
                Text, None to hide.
            severity : str
                `information`, `warning` or `error`.

            Returns
            ----------
            None
                Nothing.
        """
        banner: Static = self.query_one("#selftest-banner", Static)
        banner.update(text or "")
        banner.set_classes(f"banner -{severity}")
        banner.display = bool(text)

    def _buttons(self) -> None:
        """
            States of Rerun and Export.

            Returns
            ----------
            None
                Nothing.
        """
        failed: bool = any(row.status in PROBLEMS for row in self.rows.values())
        self.query_one("#selftest-rerun", Button).disabled = not failed
        export: Button = self.query_one("#selftest-export", Button)
        export.disabled = self.report is None
        export.tooltip = "The run was interrupted; no report was written" if self.interrupted else None

    # ------------------------------------------------------------------ table

    def _render_rows(self) -> None:
        """
            Rows of the results table (failures only with `F`; sorted by status, id or time when asked).

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#selftest-results", DataTable)
        selected: str | None = None
        if table.row_count and table.cursor_row >= 0:
            try:
                selected = str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)
            except Exception:
                selected = None
        table.clear()
        rows: list[TestRow] = [row for row in self.rows.values() if not self.failures_only or row.status in PROBLEMS]
        column, reverse = self._sort
        if column == "status":
            rows.sort(key=lambda row: (row.status == "passed", row.status), reverse=reverse)
        elif column == "id":
            rows.sort(key=lambda row: row.id, reverse=reverse)
        elif column == "time":
            rows.sort(key=lambda row: row.duration_ms, reverse=not reverse)
        for row in rows:
            status: str = STATUS_LABELS.get(row.status, row.status.upper()) + (" rerun" if row.rerun else "")
            table.add_row(status, row.id, f"{row.duration_ms / 1000:.2f} s", key=row.id)
        if selected is not None and selected in self.rows:
            try:
                table.move_cursor(row=table.get_row_index(selected))
            except Exception:
                pass
        self._buttons()

    @on(DataTable.HeaderSelected, "#selftest-results")
    def _sort_by(self, event: DataTable.HeaderSelected) -> None:
        """
            Sort by the clicked column (a second click reverses).

            Parameters
            ----------
            event : DataTable.HeaderSelected
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        column: str = str(event.column_key.value)
        self._sort = (column, not self._sort[1] if self._sort[0] == column else False)
        self._render_rows()

    @on(DataTable.RowHighlighted, "#selftest-results")
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """
            Show the highlighted result: status, id, message, output.

            Parameters
            ----------
            event : DataTable.RowHighlighted
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        row: TestRow | None = self.rows.get(str(event.row_key.value)) if event.row_key is not None else None
        if row is None:
            return
        lines: list[str] = [f"{STATUS_LABELS.get(row.status, row.status)} {row.id}"]
        if row.message:
            lines += [f"    {line}" for line in row.message.splitlines()]
        if row.output.strip():
            lines += ["    output:"] + [f"      {line}" for line in row.output.strip().splitlines()]
        if not row.message and not row.output and row.status in PROBLEMS and self.report is None:
            lines.append("    (message and output come with the report at the end of the run)")
        self.query_one("#selftest-detail", Static).update("\n".join(lines))

    # ------------------------------------------------------------------ other actions

    def action_cancel_tests(self) -> None:
        """
            `c`: cancel the run (SIGINT to the child; no report, the parsed rows stay, UIS-10).

            Returns
            ----------
            None
                Nothing.
        """
        if self.run_job is None or not self._job_running(self.run_job):
            self.jccs.toast("No self-test is running", "information")
            return
        self.rerun_queue = []
        self.jccs.jobs.cancel(self.run_job)

    def action_rerun_failed(self) -> None:
        """
            `T`: rerun the failed and errored tests one by one (at most 20; more asks to rerun their groups).

            Returns
            ----------
            None
                Nothing.
        """
        if self.run_job is not None and self._job_running(self.run_job):
            self.jccs.toast("A self-test is already running", "warning")
            return
        failed: list[str] = [row.id for row in self.rows.values() if row.status in PROBLEMS]
        if not failed:
            self.jccs.toast("No failed test to rerun", "information")
            return
        options = self._options()
        if options is None:
            return
        _, seed, timeout = options
        if len(failed) > RERUN_LIMIT:
            groups: list[str] = sorted({test_id.rpartition("/")[0] or test_id for test_id in failed})

            def by_groups() -> None:
                self.rerun_queue = list(groups[1:])
                self.start(groups[0], seed, timeout, rerun=True)
            self.jccs.confirm(f"Rerun {plural(len(groups), 'group')}?", f"{len(failed)} tests failed; rerunning each starts {len(failed)} runs. "
                              f"Rerun their groups instead:\n" + "\n".join(groups), f"Rerun {plural(len(groups), 'group')}", by_groups)
            return
        self.rerun_queue = failed[1:]
        self.start(failed[0], seed, timeout, rerun=True)

    def action_failures_only(self) -> None:
        """
            `F`: show the failures and errors only, or every row.

            Returns
            ----------
            None
                Nothing.
        """
        self.failures_only = not self.failures_only
        self._render_rows()

    def action_search_tests(self) -> None:
        """
            `/`: focus the filter.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#selftest-filter", Input).focus()

    def action_export_tests(self) -> None:
        """
            `X`: export the report of the last run as text, json or junit (ui/09 section 5.5).

            Returns
            ----------
            None
                Nothing.
        """
        if self.report is None:
            self.jccs.toast("The run was interrupted; no report was written" if self.interrupted else "Run the self-test first.", "information")
            return
        report: dict[str, Any] = self.report

        def chosen(report_format: str | None) -> None:
            if report_format is None:
                return
            text: str = self.jccs.backend.system.test_export(report, report_format)

            def write(value: str) -> None:
                path: Path = Path(value).expanduser()
                path = path if path.is_absolute() else self.export_directory() / path
                argv: tuple[str, ...] = (*[part for part in self.run_argv if part not in ("-f", "json")], "-f", report_format, "-o", str(path))
                self.pane.export(path, text, argv, f"self-test {report_format}")
            ask_path(self, f"Export the self-test as {report_format}", str(self.export_directory() / f"jccs-test.{EXPORT_FORMATS[report_format]}"), write)
        self.jccs.push_screen(ChoiceModal("Export format", [(name, name) for name in EXPORT_FORMATS], "json"), chosen)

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
        if button == "selftest-random":
            self.query_one("#selftest-seed", Input).value = str(random.getrandbits(32))
        elif button == "selftest-run":
            self.action_run_tests()
        elif button == "selftest-cancel":
            self.action_cancel_tests()
        elif button == "selftest-rerun":
            self.action_rerun_failed()
        elif button == "selftest-failures":
            self.action_failures_only()
        elif button == "selftest-export":
            self.action_export_tests()
