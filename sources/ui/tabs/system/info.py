import json
import locale
from pathlib import Path
from typing import Any

from textual import on
from textual.containers import Horizontal, VerticalScroll
from textual.widget import Widget
from textual.widgets import Button, DataTable, Static

from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.session import EVENT_CONFIG, EVENT_PROJECT
from sources.ui.tabs.system.common import SystemView, scope_bindings
from sources.ui.tabs.system.viewers import JsonViewerModal, TextViewerModal, ask_path


# Rows of Info: one per `info` query flag in the order of the command, then the UI rows (ui/09 UIS-12).
INFO_ROWS: tuple[tuple[str, str], ...] = (
    ("version", "version"), ("author", "author"), ("contact", "contact"), ("build", "build"), ("rules_count", "rules count"),
    ("config_path", "config path"), ("check_env", "check env"), ("schema", "schema"), ("license", "license"), ("ui", "ui"),
    ("terminal", "terminal"),
)

# Buttons of the detail, by row: (button id, label).
DETAIL_BUTTONS: dict[str, tuple[tuple[str, str], ...]] = {
    "rules_count": (("info-open-rules", "Open Rules"),),
    "config_path": (("info-open-paths", "Open Paths"),),
    "check_env": (("info-run-doctor", "Run doctor"),),
    "schema": (("info-view-schema", "View"),),
    "license": (("info-copy-url", "Copy URL"), ("info-view-license", "View LICENSE")),
}

# Default file of the schema export.
SCHEMA_EXPORT_NAME: str = "jccs-report.schema.json"


class InfoView(SystemView):
    """
        System > Info (ui/09 section 6): one row per `info` query flag, `ui` and `terminal`; details, copies.
        (SystemView -> InfoView)

        Attributes
        ----------
        data : dict[str, Any] | None
            Result of the info job (`summary`, `checks`, `problem`).
        values : dict[str, str]
            Text of each row.
    """

    SUB_TAB: str = "info"
    BINDINGS = scope_bindings("system.info")

    def __init__(self) -> None:
        """
            Create the view.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self.data: dict[str, Any] | None = None
        self.values: dict[str, str] = {}
        self.stale: bool = True
        self.detail_row: str | None = None

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        yield DataTable(id="info-table", cursor_type="row", classes="system-list")
        with VerticalScroll(id="info-detail-box", classes="system-detail"):
            yield Static("Enter shows the details of a row.", id="info-detail", markup=False)
        with Horizontal(classes="system-buttons", id="info-buttons"):
            for buttons in DETAIL_BUTTONS.values():
                for button_id, label in buttons:
                    yield Button(label, id=button_id)
            yield Button("Open in Configuration", id="info-open-config")
            yield Button("Copy plain (p)", id="info-copy-plain")
            yield Button("Copy JSON (o)", id="info-copy-json")

    def on_mount(self) -> None:
        """
            Columns and rows.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#info-table", DataTable)
        table.add_column("Key", key="key", width=14)
        table.add_column("Value", key="value")
        for key, label in INFO_ROWS:
            table.add_row(label, "...", key=key)
        self._detail_buttons(None)

    def default_focus(self) -> Widget | None:
        """
            The info list.

            Returns
            ----------
            Widget | None
                The table.
        """
        return self.query_one("#info-table", DataTable)

    def on_shown(self) -> None:
        """
            Read the values when stale.

            Returns
            ----------
            None
                Nothing.
        """
        if self.stale:
            self.load()

    def on_session_event(self, event: str) -> None:
        """
            A new project or configuration makes the values stale.

            Parameters
            ----------
            event : str
                Event.

            Returns
            ----------
            None
                Nothing.
        """
        if event in (EVENT_PROJECT, EVENT_CONFIG):
            self.stale = True
            if self.jccs.active_tab == "system" and self.pane.sub_tab == "info":
                self.load()

    def load(self) -> None:
        """
            One `read` job fills the list (`info --json`, `--check-env` building blocks).

            Returns
            ----------
            None
                Nothing.
        """
        self.stale = False
        root: Path | None = self.jccs.session.root
        self.jccs.submit(JobSpec(JobKind.READ, "Info", ("info", "--json"), self.jccs.backend.system.info_body(root), cwd=root,
                                 on_done=self._loaded))

    def _loaded(self, job: Job) -> None:
        """
            Fill the rows.

            Parameters
            ----------
            job : Job
                The job.

            Returns
            ----------
            None
                Nothing.
        """
        if not isinstance(job.result, dict):
            self.query_one("#info-detail", Static).update(f"Cannot read the information: {job.error}")
            return
        self.data = job.result
        summary: dict[str, Any] = job.result["summary"]
        checks: list[Any] = job.result["checks"]
        problem: str | None = job.result.get("problem")
        unavailable: str = f"unavailable: {problem}" if problem else "unavailable"
        build: dict[str, Any] | None = summary.get("build")
        rules: dict[str, int] | None = summary.get("rules_count")
        paths: dict[str, str] | None = summary.get("config_path")
        license_value: dict[str, Any] = summary.get("license") or {}
        counts: dict[str, int] = {status: sum(1 for check in checks if check.status == status) for status in ("ok", "warn", "fail")}
        state_file: Path | None = self.jccs.state.path
        self.values = {
            "version": f"{summary['version']}    {summary['name']} {summary['version']}, Author: {summary['author']}",
            "author": str(summary["author"]),
            "contact": str(summary["contact"]),
            "build": (f"{build['source']} {build['version']}, commit {str(build['commit'])[:7]}, Python {build['runtime']['python']}"
                      if build else "unknown"),
            "rules_count": (f"{rules['rules']} rules ({rules['builtin']} built-in, {rules['custom']} custom), {rules['categories']} categories"
                            if rules else unavailable),
            "config_path": (f"{paths.get('config', paths.get('root', ''))}  ({len(paths)} paths)" if paths else unavailable),
            "check_env": f"{counts['ok']} ok, {counts['warn']} warning, {counts['fail']} fail",
            "schema": f"check report JSON schema (versions {', '.join(str(item) for item in summary.get('report_schema_versions', []))})",
            "license": f"{license_value.get('spdx', '')}  {license_value.get('url', '')}" + ("  LICENSE" if license_value.get("file") else ""),
            "ui": f"{self.jccs.backend.system.textual_line()}, state {state_file if state_file is not None else 'not kept (no global directory)'}",
            "terminal": self._terminal(),
        }
        table: DataTable[Any] = self.query_one("#info-table", DataTable)
        for key, _ in INFO_ROWS:
            table.update_cell(key, "value", self.values[key], update_width=True)
        self.query_one("#info-open-config").display = problem is not None
        if self.detail_row is not None:
            self.show_detail(self.detail_row)

    def _terminal(self) -> str:
        """
            Size, colour depth, mouse and encoding of the terminal (bug reports).

            Returns
            ----------
            str
                The text.
        """
        size: Any = self.jccs.size
        colors: str = str(getattr(self.jccs.console, "color_system", None) or "no colour")
        mouse: str = "on" if getattr(self.jccs.options, "mouse", True) else "off"
        encoding: str = getattr(self.jccs.services.stdout, "encoding", None) or locale.getpreferredencoding(False)
        return f"{size.width}x{size.height}, {colors}, mouse {mouse}, {encoding}"

    # ------------------------------------------------------------------ detail

    def selected_key(self) -> str | None:
        """
            Key of the highlighted row.

            Returns
            ----------
            str | None
                The key.
        """
        table: DataTable[Any] = self.query_one("#info-table", DataTable)
        if not table.row_count:
            return None
        return str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)

    @on(DataTable.RowSelected, "#info-table")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        """
            Enter on a row opens its detail.

            Parameters
            ----------
            event : DataTable.RowSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        self.show_detail(str(event.row_key.value))

    def action_show_detail(self) -> None:
        """
            `Enter`: detail of the highlighted row.

            Returns
            ----------
            None
                Nothing.
        """
        key: str | None = self.selected_key()
        if key is not None:
            self.show_detail(key)

    def show_detail(self, key: str) -> None:
        """
            Detail of a row (ui/09 section 6).

            Parameters
            ----------
            key : str
                Row key.

            Returns
            ----------
            None
                Nothing.
        """
        self.detail_row = key
        data: dict[str, Any] | None = self.data
        if data is None:
            return
        summary: dict[str, Any] = data["summary"]
        lines: list[str] = []
        if key == "build" and summary.get("build"):
            from sources.setup.info import flatten

            lines = [f"{name:<20} {text}" for name, text in flatten("", summary["build"])]
        elif key == "rules_count":
            counts: dict[str, int] | None = summary.get("rules_count")
            lines = [f"{name:<16} {value}" for name, value in counts.items()] if counts else [self.values.get(key, "")]
        elif key == "config_path":
            paths: dict[str, str] | None = summary.get("config_path")
            lines = [f"{name:<16} {value}" for name, value in paths.items()] if paths else [self.values.get(key, "")]
        elif key == "check_env":
            lines = [f"{check.status:<5} {check.name:<22} {check.detail}" for check in data["checks"]]
            lines.append("Doctor checks the same and more (Run doctor).")
        elif key == "license":
            value: dict[str, Any] = summary.get("license") or {}
            lines = [f"SPDX   {value.get('spdx')}", f"URL    {value.get('url')}", f"File   {value.get('file') or 'none'}"]
        else:
            lines = [self.values.get(key, "")]
        self.query_one("#info-detail", Static).update("\n".join(lines))
        self._detail_buttons(key)

    def _detail_buttons(self, key: str | None) -> None:
        """
            Show the buttons of a row's detail only.

            Parameters
            ----------
            key : str | None
                Row key.

            Returns
            ----------
            None
                Nothing.
        """
        for row, buttons in DETAIL_BUTTONS.items():
            for button_id, _ in buttons:
                self.query_one(f"#{button_id}").display = row == key
        if key is None:
            self.query_one("#info-open-config").display = False

    # ------------------------------------------------------------------ copies

    def action_copy_info_value(self) -> None:
        """
            `y`: copy the value of the highlighted row.

            Returns
            ----------
            None
                Nothing.
        """
        key: str | None = self.selected_key()
        if key is not None and key in self.values:
            self.jccs.copy(self.values[key], key.replace("_", " "))

    def action_copy_plain(self) -> None:
        """
            `p`: copy the `info --plain` text (`render_plain` of the command).

            Returns
            ----------
            None
                Nothing.
        """
        if self.data is not None:
            self.jccs.copy(self.jccs.backend.system.info_plain(self.data["summary"]), "info --plain")

    def action_copy_json(self) -> None:
        """
            `o`: copy the `info --json` object.

            Returns
            ----------
            None
                Nothing.
        """
        if self.data is not None:
            self.jccs.copy(self.jccs.backend.system.info_json(self.data["summary"]), "info --json")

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
        summary: dict[str, Any] = self.data["summary"] if self.data is not None else {}
        if button == "info-open-rules":
            self.jccs.show_tab("rules")
        elif button == "info-open-paths":
            self.jccs.show_tab("project", "paths")
        elif button == "info-open-config":
            self.jccs.show_tab("project", "configuration")
        elif button == "info-run-doctor":
            self.jccs.show_tab("system", "doctor")
            self.pane.view("doctor").action_run_doctor()
        elif button == "info-view-schema":
            self._view_schema()
        elif button == "info-copy-url":
            self.jccs.copy(str((summary.get("license") or {}).get("url", "")), "license URL")
        elif button == "info-view-license":
            text: str | None = self.data.get("license_text") if self.data is not None else None
            if text is None:
                self.jccs.toast("No local LICENSE file", "information")
            else:
                self.jccs.push_screen(TextViewerModal("LICENSE", text))
        elif button == "info-copy-plain":
            self.action_copy_plain()
        elif button == "info-copy-json":
            self.action_copy_json()

    def _view_schema(self) -> None:
        """
            The JSON schema of `check --format json` in the JSON viewer, with `Save as`.

            Returns
            ----------
            None
                Nothing.
        """
        if self.data is None:
            return
        text: str = str(self.data["schema"])

        def answer(result: str | None) -> None:
            if result == "save":
                def write(value: str) -> None:
                    path: Path = Path(value).expanduser()
                    path = path if path.is_absolute() else self.export_directory() / path
                    self.pane.export(path, text, ("info", "--schema"), "schema")
                ask_path(self, "Save the schema", str(self.export_directory() / SCHEMA_EXPORT_NAME), write)
        self.jccs.push_screen(JsonViewerModal("check --format json schema", json.loads(text), text), answer)
