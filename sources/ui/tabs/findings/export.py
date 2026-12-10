import shlex
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, Input, Label, RadioButton, RadioSet, Select, Static

from sources.ui.widgets.check_tile import PlainText
from sources.ui.backend.check import CLIPBOARD_FORMATS, CLIPBOARD_LIMIT, FORMAT_EXTENSIONS, NO_EXPLAIN_FORMATS, ExportRequest, ExportTarget
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.keymap import keys_of
from sources.ui.modals.dialogs import JccsModal
from sources.ui.run_settings import RunSettings, current
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.findings.keys import KEYS, SCOPE_EXPORT
from sources.ui.tabs.findings.model import current_run, stale_reasons


# Formats of an export target (every `--report` format).
EXPORT_FORMATS: tuple[str, ...] = ("text", "json", "junit", "sarif", "github", "html")

# Key of the last targets of the project (kept for the session).
EXTRA_TARGETS: str = "export.targets"

# Key of the export waiting for the next report (`Run and export`).
EXTRA_PENDING_EXPORT: str = "export.pending"

# Group modes of a text export.
TEXT_GROUPS: tuple[str, ...] = ("file", "rule", "severity")


@dataclass(frozen=True, slots=True)
class PendingExport:
    """
        An export submitted from the dialog: the request and how its rows were chosen.
        (dataclass)

        Attributes
        ----------
        request : ExportRequest
            The request.
        rows : str
            `report`, `shown` or `marked`.
        clipboard : bool
            Whether the text goes to the clipboard.
    """

    request: ExportRequest
    rows: str = "report"
    clipboard: bool = False


def default_path(report_format: str) -> str:
    """
        Default path of a target: `jccs-report.<ext>` in the project root.

        Parameters
        ----------
        report_format : str
            Format.

        Returns
        ----------
        str
            The path.
    """
    return f"jccs-report.{FORMAT_EXTENSIONS[report_format]}"


def target_errors(root: Path | None, targets: list[ExportTarget]) -> dict[int, str]:
    """
        Row errors of the targets (K9): empty path, a path given twice, a directory.

        Parameters
        ----------
        root : Path | None
            Project root.
        targets : list[ExportTarget]
            Targets.

        Returns
        ----------
        dict[int, str]
            Error by target index.
    """
    errors: dict[int, str] = {}
    seen: dict[str, int] = {}
    for index, target in enumerate(targets):
        path: str = target.path.strip()
        if not path:
            errors[index] = "Enter a path."
            continue
        normalized: str = str((root / path).resolve()) if root is not None else path
        if normalized in seen:
            errors[index] = f"Same path as target {seen[normalized] + 1}."
            continue
        seen[normalized] = index
        if root is not None and (root / path).is_dir():
            errors[index] = f"{path} is a directory."
    return errors


def submit_export(app: Any, pending: PendingExport) -> Job | None:
    """
        Submit an `export` job (free group) and report its result: toast `Report written: <path> (<format>, <n>
        findings)` with `Copy path`, `<n> reports written`, or an error toast and an ErrorModal per failed target
        (the other targets are still written).

        Parameters
        ----------
        app : Any
            The JccsApp.
        pending : PendingExport
            The export.

        Returns
        ----------
        Job | None
            The job.
    """
    run: Any = current_run(app)
    if run is None:
        app.toast("No report to export yet: press r to run the check.", "warning")
        return None
    request: ExportRequest = pending.request
    argv: tuple[str, ...] = app.backend.check.export_argv(app.check_argv(), request)
    title: str = "Export report" if pending.rows == "report" else f"Export report ({pending.rows} rows)"

    def done(job: Job) -> None:
        result: Any = job.result
        if result is None:
            app.toast(f"Export failed: {job.error}", "error")
            return
        if pending.clipboard:
            text: str = result.text or ""
            if len(text.encode("utf-8")) > CLIPBOARD_LIMIT:
                app.toast("The report is larger than 1 MB: export it to a file instead.", "error")
                return
            app.copy(text, f"the {request.targets[0].format} report")
            return
        for path, reason in result.failed:
            app.toast(f"Cannot write {path}: {reason}", "error")
            app.show_error(f"Cannot write {path}", f"{reason}.", "Choose another path, or fix the permissions of the directory.")
        if len(result.written) == 1:
            path, report_format, count = result.written[0]
            app.toast(f"Report written: {path} ({report_format}, {count} findings)", "information", lambda: app.copy(path))
        elif result.written:
            app.toast(f"{len(result.written)} reports written")
    return app.submit(JobSpec(JobKind.EXPORT, title, argv, app.backend.check.export_body(run, request, clipboard=pending.clipboard),
                              cwd=app.session.root, on_done=done))


class ExportModal(JccsModal):
    """
        Export dialog (ui/04 section 5.10, UIK-15): several targets of any `--report` format, rows of the report as
        `jccs check` gives them or the rows the table shows or marks, summary, explanations, text layout, GitHub cap,
        the equivalent command line, and the stale warning with `Run and export`.
        (JccsModal -> ExportModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [*JccsModal.BINDINGS, *textual_bindings(keys_of(SCOPE_EXPORT, KEYS))]

    def __init__(self, shown: list[int], marked: list[int], rows: str = "report") -> None:
        """
            Create the dialog.

            Parameters
            ----------
            shown : list[int]
                Indexes of the rows the table shows.
            marked : list[int]
                Indexes of the marked rows.
            rows : str
                Rows chosen first.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.shown: list[int] = shown
        self.marked: list[int] = marked
        self.rows: str = rows if rows != "marked" or marked else "report"
        self.targets: list[ExportTarget] = []
        self._generation: int = 0

    @property
    def jccs(self) -> Any:
        """
            The JCCS application.

            Returns
            ----------
            Any
                The app.
        """
        return self.app

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        settings: RunSettings = current(self.jccs.session)
        config: Any = self.jccs.backend.check.config_values(self.jccs.session.analysed)
        with Vertical(classes="dialog -wide", id="export-dialog"):
            yield Label("Export report", classes="dialog-title")
            with VerticalScroll(id="export-body"):
                yield PlainText("Targets   Format    Path                                         Exists", classes="export-heading")
                yield Vertical(id="export-targets")
                yield PlainText("a add target  d remove target", classes="export-hint")
                with RadioSet(id="export-rows"):
                    yield RadioButton("Report, as jccs check", value=self.rows == "report", id="rows-report")
                    yield RadioButton(f"Rows shown ({len(self.shown)})", value=self.rows == "shown", id="rows-shown")
                    yield RadioButton(f"Marked rows ({len(self.marked)})", value=self.rows == "marked", id="rows-marked", disabled=not self.marked)
                yield PlainText(f"Applied   min severity {settings.min_severity}, since-last {'on' if settings.since_last else 'off'} (Findings)", id="export-applied")
                with Horizontal(classes="export-line"):
                    yield Checkbox("Summary only", settings.summary_only, id="export-summary")
                    yield Checkbox("Explanations", settings.effective_explain(config), id="export-explain")
                    yield PlainText("", id="export-explain-note")
                with Horizontal(classes="export-line"):
                    group: str = settings.group_by if settings.group_by != "flat" else (config.group_by if config.group_by in TEXT_GROUPS else "file")
                    yield Label("Text layout  group ")
                    yield Select([(mode, mode) for mode in TEXT_GROUPS], value=group, allow_blank=False, id="export-group")
                    yield Label(" top ")
                    yield Input(str(settings.top) if settings.top is not None else "", placeholder="all", id="export-top")
                    yield PlainText("", id="export-text-note")
                with Horizontal(classes="export-line"):
                    yield Label("GitHub  max annotations ")
                    yield Input("", placeholder="unlimited", id="export-annotations")
                    yield PlainText("", id="export-github-note")
                yield PlainText("", id="export-command")
                yield PlainText("", id="export-stale")
                yield PlainText("", id="export-error", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="export-cancel")
                yield Button("Run and export", id="export-run")
                yield Button("Copy to clipboard", id="export-copy")
                yield Button("Export  Ctrl+S", id="export-confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Restore the last targets of the project and draw.

            Returns
            ----------
            None
                Nothing.
        """
        kept: Any = self.jccs.session.extra.get(EXTRA_TARGETS)
        self.targets = list(kept) if kept else [ExportTarget("json", default_path("json"))]
        self._mount_targets()

    # ------------------------------------------------------------------ targets

    def _mount_targets(self) -> None:
        """
            Rebuild the target rows.

            Returns
            ----------
            None
                Nothing.
        """
        container: Vertical = self.query_one("#export-targets", Vertical)
        container.remove_children()
        self._generation += 1
        generation: int = self._generation
        rows: list[Horizontal] = []
        for index, target in enumerate(self.targets):
            rows.append(Horizontal(
                Select([(name, name) for name in EXPORT_FORMATS], value=target.format, allow_blank=False, id=f"format-{generation}-{index}", classes="export-format"),
                Input(target.path, id=f"path-{generation}-{index}", classes="export-path"),
                Button("...", id=f"pick-{generation}-{index}", classes="export-pick"),
                PlainText("", id=f"exists-{generation}-{index}", classes="export-exists"),
                classes="export-target",
            ))
        container.mount_all(rows)
        self.call_after_refresh(self._refresh)

    def _read_targets(self) -> None:
        """
            Read the target rows into `targets`.

            Returns
            ----------
            None
                Nothing.
        """
        targets: list[ExportTarget] = []
        for index, target in enumerate(self.targets):
            try:
                report_format: Any = self.query_one(f"#format-{self._generation}-{index}", Select).value
                path: str = self.query_one(f"#path-{self._generation}-{index}", Input).value
            except Exception:
                targets.append(target)
                continue
            targets.append(ExportTarget(str(report_format) if isinstance(report_format, str) else target.format, path))
        self.targets = targets

    def action_add_target(self) -> None:
        """
            `a`: add a target (the next format not used yet).

            Returns
            ----------
            None
                Nothing.
        """
        self._read_targets()
        used: set[str] = {target.format for target in self.targets}
        report_format: str = next((name for name in EXPORT_FORMATS if name not in used), "text")
        self.targets.append(ExportTarget(report_format, default_path(report_format)))
        self._mount_targets()

    def action_remove_target(self) -> None:
        """
            `d`: remove the focused target (the last one without focus); one target always stays.

            Returns
            ----------
            None
                Nothing.
        """
        self._read_targets()
        if len(self.targets) <= 1:
            self.jccs.toast("An export needs at least one target.", "warning")
            return
        index: int = len(self.targets) - 1
        focused: Any = self.focused
        if focused is not None and focused.id and focused.id.count("-") == 2:
            try:
                index = int(focused.id.rsplit("-", 1)[1])
            except ValueError:
                pass
        del self.targets[index]
        self._mount_targets()

    # ------------------------------------------------------------------ state

    def _request(self) -> ExportRequest:
        """
            The request of the current fields.

            Returns
            ----------
            ExportRequest
                The request.
        """
        self._read_targets()
        settings: RunSettings = current(self.jccs.session)
        top_text: str = self.query_one("#export-top", Input).value.strip()
        annotations: str = self.query_one("#export-annotations", Input).value.strip()
        indexes: tuple[int, ...] | None = None
        if self.rows == "shown":
            indexes = tuple(self.shown)
        elif self.rows == "marked":
            indexes = tuple(self.marked)
        group: Any = self.query_one("#export-group", Select).value
        return ExportRequest(
            targets=tuple(ExportTarget(target.format, target.path.strip()) for target in self.targets),
            indexes=indexes, min_severity=settings.min_severity, since_last=settings.since_last,
            summary_only=self.query_one("#export-summary", Checkbox).value,
            explain=self.query_one("#export-explain", Checkbox).value,
            group_by=str(group) if isinstance(group, str) else None,
            top=int(top_text) if top_text.isdigit() and int(top_text) >= 1 else None,
            max_annotations=int(annotations) if annotations.isdigit() else None,
        )

    def _errors(self) -> list[str]:
        """
            Errors that block the export.

            Returns
            ----------
            list[str]
                The messages.
        """
        problems: list[str] = [f"Target {index + 1}: {message}" for index, message in target_errors(self.jccs.session.root, self.targets).items()]
        top_text: str = self.query_one("#export-top", Input).value.strip()
        if top_text and (not top_text.isdigit() or int(top_text) < 1):
            problems.append("Top: enter an integer >= 1, or nothing for all.")
        annotations: str = self.query_one("#export-annotations", Input).value.strip()
        if annotations and not annotations.isdigit():
            problems.append("Max annotations: enter an integer >= 0, or nothing for unlimited.")
        return problems

    def _refresh(self) -> None:
        """
            Redraw the dependent parts: exists column, enabled options (K20, K21), command line, stale line, errors.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted:
            return
        request: ExportRequest = self._request()
        root: Path | None = self.jccs.session.root
        for index, target in enumerate(self.targets):
            try:
                exists: Static = self.query_one(f"#exists-{self._generation}-{index}", Static)
            except Exception:
                continue
            exists.update("yes" if root is not None and target.path.strip() and (root / target.path.strip()).is_file() else "no")
        formats: set[str] = {target.format for target in self.targets}
        summary: bool = request.summary_only
        text_enabled: bool = "text" in formats and not summary
        self.query_one("#export-group", Select).disabled = not text_enabled
        self.query_one("#export-top", Input).disabled = not text_enabled
        self.query_one("#export-text-note", Static).update("" if text_enabled else ("  disabled: summary only" if summary else "  disabled: no text target"))
        github: bool = "github" in formats
        self.query_one("#export-annotations", Input).disabled = not github
        self.query_one("#export-github-note", Static).update("" if github else "  disabled: no github target")
        explain: Checkbox = self.query_one("#export-explain", Checkbox)
        explain.disabled = summary
        ignored: list[str] = sorted(formats & NO_EXPLAIN_FORMATS)
        self.query_one("#export-explain-note", Static).update(f"  ignored by {', '.join(ignored)}" if ignored else "")
        command: Static = self.query_one("#export-command", Static)
        if self.rows == "report":
            line: str = shlex.join(["jccs", *self.jccs.backend.check.export_argv(self.jccs.check_argv(), request)])
            command.update(line + "   y copy")
        else:
            command.update("Rows shown and Marked rows have no command-line equivalent: the file holds the rows of the table.")
        reasons: list[str] = stale_reasons(self.jccs)
        self.query_one("#export-stale", Static).update(
            f"The report predates {', '.join(reasons)}. F5 runs the check first." if reasons else "The report is current: it matches the last check.")
        self.query_one("#export-run", Button).display = bool(reasons)
        errors: list[str] = self._errors()
        self.query_one("#export-error", Static).update("\n".join(errors))
        self.query_one("#export-confirm", Button).disabled = bool(errors)
        clipboard: bool = len(self.targets) == 1 and self.targets[0].format in CLIPBOARD_FORMATS and not errors
        self.query_one("#export-copy", Button).disabled = not clipboard

    # ------------------------------------------------------------------ events

    @on(Input.Changed)
    @on(Select.Changed)
    @on(Checkbox.Changed)
    def _changed(self, event: Any) -> None:
        """
            Any field change redraws the dependent parts.

            Parameters
            ----------
            event : Any
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self._refresh()

    @on(RadioSet.Changed, "#export-rows")
    def _rows_changed(self, event: RadioSet.Changed) -> None:
        """
            Rows: report, shown or marked.

            Parameters
            ----------
            event : RadioSet.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.rows = {"rows-report": "report", "rows-shown": "shown", "rows-marked": "marked"}.get(event.pressed.id or "", "report")
        self._refresh()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Buttons: Export, Copy to clipboard, Run and export, Cancel, `...` (file picker).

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
        if button == "export-cancel":
            self.dismiss(None)
        elif button == "export-confirm":
            self.action_export()
        elif button == "export-copy":
            self._copy()
        elif button == "export-run":
            self._run_and_export()
        elif button.startswith("pick-"):
            self._pick(int(button.rsplit("-", 1)[1]))

    def _pick(self, index: int) -> None:
        """
            `...`: choose the path of a target with the file picker.

            Parameters
            ----------
            index : int
                Target index.

            Returns
            ----------
            None
                Nothing.
        """
        from sources.ui.modals.tools import FilePickerModal

        root: Path | None = self.jccs.session.root
        if root is None:
            return
        self._read_targets()

        def chosen(path: Any) -> None:
            if path is None:
                return
            chosen_path: Path = Path(path)
            try:
                text: str = chosen_path.resolve().relative_to(root).as_posix()
            except ValueError:
                text = str(chosen_path)
            self.targets[index] = replace(self.targets[index], path=text)
            self._mount_targets()
        self.jccs.push_screen(FilePickerModal("Export path", root, value=self.targets[index].path, confirm="Choose"), chosen)

    def action_copy_command(self) -> None:
        """
            `y`: copy the equivalent command line.

            Returns
            ----------
            None
                Nothing.
        """
        if self.rows != "report":
            self.jccs.toast("Rows shown and Marked rows have no command-line equivalent.", "warning")
            return
        self.jccs.copy(shlex.join(["jccs", *self.jccs.backend.check.export_argv(self.jccs.check_argv(), self._request())]), "the command line")

    def _remember(self) -> None:
        """
            Keep the targets of the project for the session.

            Returns
            ----------
            None
                Nothing.
        """
        self.jccs.session.extra[EXTRA_TARGETS] = list(self.targets)

    def action_export(self) -> None:
        """
            `Ctrl+S`: write every target; existing files ask `Replace N existing file?` first.

            Returns
            ----------
            None
                Nothing.
        """
        self._read_targets()
        errors: list[str] = self._errors()
        if errors:
            self.jccs.toast(errors[0], "warning")
            return
        request: ExportRequest = self._request()
        root: Path | None = self.jccs.session.root
        existing: list[str] = [target.path for target in request.targets if root is not None and (root / target.path).is_file()]
        self._remember()
        pending: PendingExport = PendingExport(request, self.rows)

        def write() -> None:
            self.dismiss(None)
            submit_export(self.jccs, pending)
        if existing:
            count: int = len(existing)
            self.jccs.confirm(f"Replace {count} existing file{'s' if count > 1 else ''}? {', '.join(existing)}",
                              "The files are written again with the current report.", "Replace", write)
            return
        write()

    def _copy(self) -> None:
        """
            `Copy to clipboard`: one text, json or github target, at most 1 MB.

            Returns
            ----------
            None
                Nothing.
        """
        request: ExportRequest = self._request()
        if len(request.targets) != 1 or request.targets[0].format not in CLIPBOARD_FORMATS:
            self.jccs.toast("Copy needs exactly one text, json or github target.", "warning")
            return
        self._remember()
        self.dismiss(None)
        submit_export(self.jccs, PendingExport(request, self.rows, clipboard=True))

    def _run_and_export(self) -> None:
        """
            `Run and export`: run the check with the run settings, then export its report.

            Returns
            ----------
            None
                Nothing.
        """
        self._read_targets()
        if self._errors():
            return
        self._remember()
        self.jccs.session.extra[EXTRA_PENDING_EXPORT] = PendingExport(replace(self._request(), indexes=None), "report")
        self.dismiss(None)
        self.jccs.run_check()
