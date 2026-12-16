from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Label, Static, Tree
from textual.widgets.tree import TreeNode

from sources.constants import DOCTOR_LEVEL_CONFIRM, DOCTOR_STATUS_WIDTH, ZCOMPDUMP_COMMAND
from sources.enums import DoctorGroup, DoctorStatus
from sources.ui.backend.system import DoctorRun
from sources.ui.jobs import Job, JobKind, JobSpec, JobState, LockGroup
from sources.ui.tabs.system.common import SystemView, scope_bindings
from sources.ui.tabs.system.viewers import ask_path
from sources.ui.text import clock_time, plural, seconds


# Default file of the doctor export (ui/09 section 3.4).
DOCTOR_EXPORT_NAME: str = "jccs-doctor.json"

# Note shown when the offline switch is off (ui/09 section 3.1).
ONLINE_NOTE: str = "install.update makes one request with a 3 s timeout"

# Support command of plan 12 section 11.
SUPPORT_COMMAND: str = "jccs doctor --offline --json"

# Width of the status word and of the short id in the tree rows.
NAME_WIDTH: int = 18


def detail_lines(result: Any) -> list[str]:
    """
        Lines of the detail of one result: id and status, message, fix hint, repair (`f` for an `auto` repair, a
        terminal for a `confirm` one), details table (ui/09 section 3.1; plan 29, section 5).

        Parameters
        ----------
        result : Any
            A CheckResult.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = [f"{result.id}  {result.status.value}", result.message, ""]
    if result.hint:
        lines.append(f"Fix: {result.hint}")
    if result.fixable:
        lines.append(f"Repairable (f): {result.repair.action}")
    elif result.level == DOCTOR_LEVEL_CONFIRM:
        lines.append(f"Repairable in a terminal (jccs doctor --fix asks first): {result.repair.action}")
    if result.details:
        lines += ["", "Details"]
        width: int = max(len(str(key)) for key in result.details)
        lines += [f"  {str(key):<{width}}  {value}" for key, value in result.details.items()]
    return lines


class DoctorTree(Tree[Any]):
    """
        Results tree of Doctor: `space` toggles the group of the highlighted node (`--only`) instead of folding it.
        (Tree -> DoctorTree)
    """

    BINDINGS = [binding for binding in scope_bindings("system.doctor") if getattr(binding, "action", "") == "toggle_group"]

    def action_toggle_group(self) -> None:
        """
            `space`: toggle the group of the highlighted node.

            Returns
            ----------
            None
                Nothing.
        """
        view: Any = self.parent
        while view is not None and not isinstance(view, DoctorView):
            view = view.parent
        if view is not None:
            view.action_toggle_group()


class DoctorView(SystemView):
    """
        System > Doctor (ui/09 section 3): groups, offline switch, run, repair, export, results tree and detail.
        (SystemView -> DoctorView)

        Attributes
        ----------
        last : DoctorRun | None
            Last finished run.
        last_time : float | None
            Wall time of its end.
        last_duration : float | None
            Its duration.
        running : DoctorRun | None
            Run of the doctor job in progress.
        job_id : int | None
            Id of that job.
    """

    SUB_TAB: str = "doctor"
    BINDINGS = scope_bindings("system.doctor")

    def __init__(self) -> None:
        """
            Create the view.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.last: DoctorRun | None = None
        self.last_time: float | None = None
        self.last_duration: float | None = None
        self.running: DoctorRun | None = None
        self.job_id: int | None = None
        self.queued_startup: bool = False
        self._timer: Timer | None = None

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(classes="system-toolbar"):
            yield Label("Groups:")
            for group in DoctorGroup:
                yield Checkbox(group.value, True, id=f"doctor-group-{group.value}", classes="doctor-group")
            yield Checkbox("offline", True, id="doctor-offline")
            yield Button("Run (c)", id="doctor-run")
            yield Button("Repair (f)", id="doctor-repair", disabled=True)
            yield Button("Export (X)", id="doctor-export", disabled=True)
        yield Static("Doctor has not run yet. c runs it.", id="doctor-summary", markup=False)
        yield Static("", id="doctor-note", markup=False)
        with Horizontal(classes="system-split"):
            tree: Tree[Any] = DoctorTree("doctor", id="doctor-tree", classes="system-list")
            tree.show_root = False
            yield tree
            with VerticalScroll(id="doctor-side", classes="system-detail"):
                yield Static("", id="doctor-detail", markup=False)
                with Horizontal(classes="system-buttons"):
                    yield Button("Copy fix", id="doctor-copy-fix", disabled=True)
                    yield Button("Copy as JSON", id="doctor-copy-json", disabled=True)
                    yield Button("Copy support report", id="doctor-copy-support")
                with Vertical(id="doctor-repairs-box"):
                    yield Static("", id="doctor-repairs", markup=False)
                    with Horizontal(classes="system-buttons"):
                        yield Button("Open (l)", id="doctor-open-log")
                        yield Button(f"Copy {ZCOMPDUMP_COMMAND}", id="doctor-copy-zcompdump")

    def on_mount(self) -> None:
        """
            Hide the repairs box until a repair ran.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#doctor-repairs-box").display = False

    def default_focus(self) -> Widget | None:
        """
            The results tree.

            Returns
            ----------
            Widget | None
                The tree.
        """
        return self.query_one("#doctor-tree", Tree)

    # ------------------------------------------------------------------ choices

    def groups(self) -> tuple[DoctorGroup, ...]:
        """
            Checked groups, in run order.

            Returns
            ----------
            tuple[DoctorGroup, ...]
                The groups (`--only`).
        """
        return tuple(group for group in DoctorGroup if self.query_one(f"#doctor-group-{group.value}", Checkbox).value)

    def offline(self) -> bool:
        """
            Whether the offline switch is on (`--offline`, on by default, UIS-03).

            Returns
            ----------
            bool
                True when offline.
        """
        return self.query_one("#doctor-offline", Checkbox).value

    @on(Checkbox.Changed, "#doctor-offline")
    def _offline_changed(self, event: Checkbox.Changed) -> None:
        """
            Show the note of an online run.

            Parameters
            ----------
            event : Checkbox.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#doctor-note", Static).update("" if event.value else ONLINE_NOTE)

    # ------------------------------------------------------------------ run

    def doctor_running(self) -> bool:
        """
            Whether a doctor job of this view is queued or running.

            Returns
            ----------
            bool
                True while it runs.
        """
        job: Job | None = self.jccs.jobs.get(self.job_id) if self.job_id is not None else None
        return job is not None and not job.finished

    def action_run_doctor(self) -> None:
        """
            `c`: run doctor with the checked groups and the offline switch (ui/09 section 3.2).

            Returns
            ----------
            None
                Nothing.
        """
        self.start(fix=False)

    def start(self, *, fix: bool, startup: bool = False) -> Job | None:
        """
            Submit a doctor job.

            Parameters
            ----------
            fix : bool
                Apply the repairs (`--fix -y --no-install`, `write` group).
            startup : bool
                The start-up doctor (`--offline`, every group, UIS-02).

            Returns
            ----------
            Job | None
                The job, None when refused.
        """
        if self.doctor_running():
            self.jccs.toast("Doctor is already running", "warning")
            return None
        groups: tuple[DoctorGroup, ...] = tuple(DoctorGroup) if startup else self.groups()
        if not groups:
            self.jccs.toast("Choose at least one group", "warning")
            return None
        offline: bool = True if startup else self.offline()
        root: Path | None = self.jccs.session.root
        run: DoctorRun = DoctorRun(groups, offline, fix, root)
        backend = self.jccs.backend.system
        argv: tuple[str, ...] = backend.doctor_argv(root, groups, offline, fix)
        title: str = "Doctor --fix" if fix else ("Doctor --offline" if offline else "Doctor")
        spec: JobSpec = JobSpec(JobKind.DOCTOR, title, argv, backend.doctor_body(run), group=LockGroup.WRITE if fix else LockGroup.FREE,
                                cwd=root, on_done=lambda job: self._done(job, run, startup))
        job: Job | None = self.jccs.submit(spec)
        if job is None:
            return None
        self.job_id = job.id
        self.running = run
        self.queued_startup = startup
        self._show_running()
        if self._timer is None:
            self._timer = self.set_interval(0.2, self._show_running)
        return job

    def _show_running(self) -> None:
        """
            While the job runs: finished rows as they come, `...` for the groups still to run (ui/09 section 3.2).

            Returns
            ----------
            None
                Nothing.
        """
        run: DoctorRun | None = self.running
        if run is None or not self.doctor_running():
            return
        job: Job | None = self.jccs.jobs.get(self.job_id) if self.job_id is not None else None
        state: str = "queued" if job is not None and job.state is JobState.QUEUED else "running"
        self.query_one("#doctor-summary", Static).update(f"Doctor is {state}: {run.done_groups} of {plural(len(run.groups), 'group')} done")
        self._fill_tree(run, pending=True)

    def _done(self, job: Job, run: DoctorRun, startup: bool) -> None:
        """
            End of a doctor job: replace the tree, update the mark, report repairs and errors.

            Parameters
            ----------
            job : Job
                The job.
            run : DoctorRun
                Its run.
            startup : bool
                Whether it was the start-up doctor.

            Returns
            ----------
            None
                Nothing.
        """
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.running = None
        tree: Tree[Any] = self.query_one("#doctor-tree", Tree)
        if job.state is JobState.CANCELLED:
            self._fill_tree(self.last) if self.last is not None else tree.clear()
            self._summary()
            return
        if job.error is not None or run.error is not None:
            tree.add_class("-stale")
            if self.last is not None:
                self._fill_tree(self.last)
            message: str = run.error or f"{type(job.error).__name__}: {job.error}"
            self.jccs.show_error("Doctor stopped", message, "The previous results are kept. Show the log for the details.", log=True)
            self._summary()
            return
        tree.remove_class("-stale")
        self.last = run
        self.last_time = self.jccs.wall_time(job.ended) if job.ended is not None else self.jccs.wall_clock()
        self.last_duration = job.duration(self.jccs.jobs.now())
        self._fill_tree(run)
        self._summary()
        errors: int = run.counts()["error"]
        self.set_mark(errors > 0)
        if startup and errors:
            self.jccs.toast(f"Doctor: {plural(errors, 'error')} (System > Doctor)", "warning", lambda: self.jccs.show_tab("system", "doctor"))
        if run.fix:
            self._show_repairs(run)
            self.pane.after_repair(run)

    # ------------------------------------------------------------------ display

    def _summary(self) -> None:
        """
            Summary line and button states.

            Returns
            ----------
            None
                Nothing.
        """
        run: DoctorRun | None = self.last
        repair: Button = self.query_one("#doctor-repair", Button)
        self.query_one("#doctor-export", Button).disabled = run is None
        if run is None:
            self.query_one("#doctor-summary", Static).update("Doctor has not run yet. c runs it.")
            repair.disabled = True
            repair.tooltip = "Nothing to repair"
            return
        counts: dict[str, int] = run.counts()
        when: str = clock_time(self.last_time) if self.last_time is not None else ""
        mode: str = "offline" if run.offline else "online"
        took: str = f", {seconds(self.last_duration)}" if self.last_duration is not None else ""
        text: str = (f"Last run {when} ({mode}{took})   {counts['ok']} ok  {plural(counts['warning'], 'warning')}  "
                     f"{plural(counts['error'], 'error')}  {counts['skipped']} skipped")
        if counts["fixable"]:
            text += f"   {plural(counts['fixable'], 'problem')} can be repaired"
        self.query_one("#doctor-summary", Static).update(text)
        repair.disabled = counts["fixable"] == 0
        repair.tooltip = None if counts["fixable"] else "Nothing to repair"

    def _fill_tree(self, run: DoctorRun, *, pending: bool = False) -> None:
        """
            Fill the tree: one node per group with its counts (collapsed when it has only `ok` results), one row per
            result with its status word (UI-12), short id and message.

            Parameters
            ----------
            run : DoctorRun
                The run.
            pending : bool
                Whether the groups not run yet show `...`.

            Returns
            ----------
            None
                Nothing.
        """
        tree: Tree[Any] = self.query_one("#doctor-tree", Tree)
        selected: str | None = getattr(tree.cursor_node.data, "id", None) if tree.cursor_node is not None else None
        tree.clear()
        cursor: TreeNode[Any] | None = None
        results: list[Any] = list(run.results)
        for group in run.groups:
            rows: list[Any] = [result for result in results if result.group is group]
            if not rows and pending:
                tree.root.add_leaf(f"{group.value}  ...", data=group)
                continue
            counts: dict[str, int] = {}
            for result in rows:
                counts[result.status.value] = counts.get(result.status.value, 0) + 1
            label: str = f"{group.value}  " + "  ".join(f"{count} {status}" for status, count in counts.items())
            node: TreeNode[Any] = tree.root.add(label, data=group)
            for result in rows:
                name: str = result.id.split(".", 1)[1] if "." in result.id else result.id
                row: Text = Text(f"{result.status.value:<{DOCTOR_STATUS_WIDTH}}{name:<{NAME_WIDTH}} {result.message}")
                leaf: TreeNode[Any] = node.add_leaf(row, data=result)
                if result.id == selected:
                    cursor = leaf
            if any(result.status is not DoctorStatus.OK for result in rows) or not rows:
                node.expand()
        if cursor is not None:
            tree.move_cursor(cursor)
        self._detail(cursor.data if cursor is not None else None)

    @on(Tree.NodeHighlighted, "#doctor-tree")
    def _highlighted(self, event: Tree.NodeHighlighted[Any]) -> None:
        """
            Show the highlighted result.

            Parameters
            ----------
            event : Tree.NodeHighlighted[Any]
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        self._detail(event.node.data)

    def _detail(self, result: Any) -> None:
        """
            Detail of a result: id, status, message, fix hint, repair, details table (ui/09 section 3.1).

            Parameters
            ----------
            result : Any
                A CheckResult, a group or None.

            Returns
            ----------
            None
                Nothing.
        """
        copy_fix: Button = self.query_one("#doctor-copy-fix", Button)
        copy_json: Button = self.query_one("#doctor-copy-json", Button)
        if result is None or not hasattr(result, "status"):
            self.query_one("#doctor-detail", Static).update("" if result is None else f"Group {result.value}: space toggles it.")
            copy_fix.disabled = True
            copy_json.disabled = True
            return
        self.query_one("#doctor-detail", Static).update("\n".join(detail_lines(result)))
        copy_fix.disabled = not result.hint
        copy_json.disabled = False

    def selected_result(self) -> Any:
        """
            The highlighted result.

            Returns
            ----------
            Any
                A CheckResult, or None.
        """
        node: TreeNode[Any] | None = self.query_one("#doctor-tree", Tree).cursor_node
        return node.data if node is not None and hasattr(node.data, "status") else None

    def _show_repairs(self, run: DoctorRun) -> None:
        """
            The `Repairs` box: each repair `done` or `failed`, the log path, the zsh step (ui/09 section 3.3).

            Parameters
            ----------
            run : DoctorRun
                The run with repairs.

            Returns
            ----------
            None
                Nothing.
        """
        box: Widget = self.query_one("#doctor-repairs-box")
        box.display = True
        lines: list[str] = ["Repairs"]
        lines += [f"  {item['result']:<7} {item['action']}" + (f": {item['message']}" if item["message"] else "") for item in run.repairs]
        if not run.repairs:
            lines.append("  Nothing to repair.")
        if run.log is not None:
            lines.append(f"Log: {run.log}")
        zsh: bool = any(item["id"] == "shell.completion.zsh" and item["result"] == "done" for item in run.repairs)
        if zsh:
            lines.append(f"Then run: {ZCOMPDUMP_COMMAND}")
        self.query_one("#doctor-repairs", Static).update("\n".join(lines))
        self.query_one("#doctor-open-log", Button).display = run.log is not None
        self.query_one("#doctor-copy-zcompdump", Button).display = zsh

    # ------------------------------------------------------------------ actions

    def action_toggle_offline(self) -> None:
        """
            `o`: toggle the offline switch.

            Returns
            ----------
            None
                Nothing.
        """
        box: Checkbox = self.query_one("#doctor-offline", Checkbox)
        box.value = not box.value

    def action_toggle_group(self) -> None:
        """
            `space`: toggle the group of the highlighted node.

            Returns
            ----------
            None
                Nothing.
        """
        node: TreeNode[Any] | None = self.query_one("#doctor-tree", Tree).cursor_node
        if node is None:
            return
        group: Any = node.data if isinstance(node.data, DoctorGroup) else getattr(node.data, "group", None)
        if isinstance(group, DoctorGroup):
            box: Checkbox = self.query_one(f"#doctor-group-{group.value}", Checkbox)
            box.value = not box.value

    def action_repair(self) -> None:
        """
            `f`: confirm, then run `doctor --fix -y --no-install` with the same groups and offline switch (ui/09
            section 3.3); a `confirm` repair needs `jccs doctor --fix` in a terminal.

            Returns
            ----------
            None
                Nothing.
        """
        run: DoctorRun | None = self.last
        todo: list[Any] = [result for result in run.results if result.fixable] if run is not None else []
        if not todo:
            self.jccs.toast("Nothing to repair", "information")
            return
        body: str = "\n".join(f"repair: {result.repair.action}" for result in todo)
        body += ("\n\nRepairs are local; files are moved aside or backed up, never deleted; shell rc files are never "
                 "changed. Repairs that run an installer or edit a committed file run only from jccs doctor --fix in a "
                 "terminal, after a question each (DOCTOR-04).")
        if any(result.id == "shell.completion.zsh" for result in todo):
            body += f"\nAfter a zsh repair, run {ZCOMPDUMP_COMMAND} (doctor never deletes it)."
        self.jccs.confirm(f"Apply {plural(len(todo), 'repair')}?", body, f"Apply {plural(len(todo), 'repair')}", lambda: self.start(fix=True))

    def action_export_doctor(self) -> None:
        """
            `X`: write the `doctor --json` object of the last run to a file (ui/09 section 3.4).

            Returns
            ----------
            None
                Nothing.
        """
        run: DoctorRun | None = self.last
        if run is None:
            self.jccs.toast("Doctor has not run yet. c runs it.", "information")
            return
        text: str = self.jccs.backend.system.doctor_json(run)
        argv: tuple[str, ...] = self.jccs.backend.system.doctor_argv(run.root, run.groups, run.offline, as_json=True)

        def write(value: str) -> None:
            path: Path = Path(value).expanduser()
            path = path if path.is_absolute() else self.export_directory() / path
            self.pane.export(path, text, argv, "Doctor JSON")
        ask_path(self, "Export doctor JSON", str(self.export_directory() / DOCTOR_EXPORT_NAME), write)

    def action_open_repair_log(self) -> None:
        """
            `l`: open the repair log of the last repair in Logs.

            Returns
            ----------
            None
                Nothing.
        """
        run: DoctorRun | None = self.last
        if run is None or run.log is None:
            self.jccs.toast("No repair log in this session", "information")
            return
        self.pane.open_log(run.log)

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
        result: Any = self.selected_result()
        if button == "doctor-run":
            self.action_run_doctor()
        elif button == "doctor-repair":
            self.action_repair()
        elif button == "doctor-export":
            self.action_export_doctor()
        elif button == "doctor-copy-fix" and result is not None and result.hint:
            self.jccs.copy(result.hint, "fix")
        elif button == "doctor-copy-json" and result is not None:
            self.jccs.copy(self.jccs.backend.system.doctor_entry_json(result), result.id)
        elif button == "doctor-copy-support":
            last: DoctorRun | None = self.last
            if last is not None and last.offline and set(last.groups) == set(DoctorGroup):
                self.jccs.copy(self.jccs.backend.system.doctor_json(last), f"support report ({SUPPORT_COMMAND})")
            else:
                self.jccs.copy(SUPPORT_COMMAND, "support command")
        elif button == "doctor-open-log":
            self.action_open_repair_log()
        elif button == "doctor-copy-zcompdump":
            self.jccs.copy(ZCOMPDUMP_COMMAND, "command")
