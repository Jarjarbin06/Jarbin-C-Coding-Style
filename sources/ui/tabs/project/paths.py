import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.containers import Horizontal, Vertical
from textual.widget import Widget
from textual.widgets import Button, DataTable

from sources.ui.backend.project import PathRow, PathsResult
from sources.ui.jobs import Job, JobKind, JobSpec
from sources.ui.shell.bars import Banner
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.project.common import plain
from sources.ui.tabs.project.keys import PATHS_KEYS
from sources.ui.text import home_relative

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


# Directories that open a screen of the UI (ui/08 section 8): row name, tab, sub-tab.
DIRECTORY_SCREENS: dict[str, tuple[str, str | None]] = {
    "logs": ("system", "logs"), "fix_journal": ("fixes", None), "presets": ("project", "presets"),
    "backups": ("project", "maintenance"), "global_logs": ("system", "logs"),
}

# Environment variables that mark a desktop session (UIP-18).
DESKTOP_VARIABLES: tuple[str, ...] = ("DISPLAY", "WAYLAND_DISPLAY")


class PathsView(Vertical):
    """
        Project > Paths (ui/08 section 8, UIP-17): the rows of `jccs --paths` in their order, then the global
        locations; copy, open, reveal.
        (Vertical -> PathsView)

        Attributes
        ----------
        result : PathsResult | None
            Rows read.
    """

    BINDINGS = textual_bindings(PATHS_KEYS)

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
        super().__init__(id="project-paths", **kwargs)
        self.result: PathsResult | None = None
        self._rows: list[PathRow | None] = []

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

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Horizontal(id="paths-banner-bar"):
            yield Banner("", "error", id="paths-banner")
            yield Button("Open in Configuration", id="paths-configuration", compact=True)
        yield DataTable(id="paths-table", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        """
            Prepare the table.

            Returns
            ----------
            None
                Nothing.
        """
        table: DataTable[Any] = self.query_one("#paths-table", DataTable)
        for title in ("Name", "Path", "State"):
            table.add_column(title)
        self.query_one("#paths-banner-bar", Horizontal).display = False

    def default_focus(self) -> Widget:
        """
            The table.

            Returns
            ----------
            Widget
                The table.
        """
        return self.query_one("#paths-table", DataTable)

    def load(self) -> None:
        """
            Read the rows in a `read` job (`jccs --paths`).

            Returns
            ----------
            None
                Nothing.
        """
        backend: Any = self.jccs.backend.project
        root: Path | None = self.jccs.session.root

        def done(job: Job) -> None:
            if isinstance(job.result, PathsResult):
                self.result = job.result
                self.render_all()
        self.jccs.submit(JobSpec(JobKind.READ, "Paths", ("--paths",), backend.body(lambda context: backend.paths(root)), cwd=root, on_done=done))

    def render_all(self) -> None:
        """
            Fill the table: project rows, then `-- global`.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.is_mounted or self.result is None:
            return
        env: Any = self.jccs.services.env
        table: DataTable[Any] = self.query_one("#paths-table", DataTable)
        cursor: int = table.cursor_row
        table.clear()
        self._rows = []
        group: str = ""
        for row in self.result.rows:
            if row.group == "global" and group != "global":
                table.add_row(*plain("-- global", "", ""))
                self._rows.append(None)
            group = row.group
            table.add_row(*plain(row.name, home_relative(row.path, env) if row.path is not None else row.text, row.state))
            self._rows.append(row)
        if self._rows:
            table.move_cursor(row=min(max(cursor, 0), len(self._rows) - 1))
        bar: Horizontal = self.query_one("#paths-banner-bar", Horizontal)
        bar.display = bool(self.result.error)
        self.query_one("#paths-banner", Banner).show_text(f"--paths exits 3: {self.result.error}" if self.result.error else None, "error")

    def selected(self) -> PathRow | None:
        """
            Row under the cursor.

            Returns
            ----------
            PathRow | None
                The row, None on the separator.
        """
        index: int = self.query_one("#paths-table", DataTable).cursor_row
        return self._rows[index] if 0 <= index < len(self._rows) else None

    @on(Button.Pressed, "#paths-configuration")
    def _configuration(self, event: Button.Pressed) -> None:
        """
            `Open in Configuration`.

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
        self.jccs.show_tab("project", "configuration")

    @on(DataTable.RowSelected, "#paths-table")
    def _selected(self, event: DataTable.RowSelected) -> None:
        """
            `Enter`: open.

            Parameters
            ----------
            event : DataTable.RowSelected
                The event.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.action_open_path()

    def action_copy_path(self) -> None:
        """
            `y`: copy the path.

            Returns
            ----------
            None
                Nothing.
        """
        row: PathRow | None = self.selected()
        if row is not None:
            self.jccs.copy(row.text, "the path")

    def action_copy_all(self) -> None:
        """
            `P`: the whole table as `jccs --paths` prints it.

            Returns
            ----------
            None
                Nothing.
        """
        if self.result is None:
            return
        text: str = self.result.text or "\n".join(f"{row.name}: {row.text}" for row in self.result.rows if row.group == "project")
        self.jccs.copy(text, "the --paths text")

    def action_open_path(self) -> None:
        """
            `o`: a file in `$VISUAL` or `$EDITOR` (UI-16), then reload; a directory opens its screen.

            Returns
            ----------
            None
                Nothing.
        """
        row: PathRow | None = self.selected()
        if row is None or row.path is None:
            return
        if row.path.is_dir() or row.name in DIRECTORY_SCREENS and not row.path.is_file():
            screen: tuple[str, str | None] | None = DIRECTORY_SCREENS.get(row.name)
            if screen is None:
                self.jccs.toast("No screen shows this directory: reveal it with v.", "warning")
                return
            self.jccs.show_tab(screen[0], screen[1])
            return
        if not row.path.is_file():
            self.jccs.toast(f"{row.text} does not exist.", "warning")
            return
        env: Any = self.jccs.services.env
        editor: str = env.get("VISUAL") or env.get("EDITOR") or ""
        if not editor:
            self.jccs.toast("Set $VISUAL or $EDITOR to open files in your editor.", "warning")
            return
        with self.jccs.suspend():
            subprocess.run([*editor.split(), str(row.path)], check=False)
        self.jccs.reload_project()
        self.load()

    def action_reveal(self) -> None:
        """
            `v`: `xdg-open <directory>` with an argument list, detached, only in a desktop session (UIP-18).

            Returns
            ----------
            None
                Nothing.
        """
        row: PathRow | None = self.selected()
        if row is None or row.path is None:
            return
        env: Any = self.jccs.services.env
        if not any(env.get(name) for name in DESKTOP_VARIABLES):
            self.jccs.toast("No desktop session: reveal needs DISPLAY or WAYLAND_DISPLAY.", "warning")
            return
        directory: Path = row.path if row.path.is_dir() else row.path.parent
        try:
            subprocess.Popen(["xdg-open", str(directory)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env={**os.environ, **dict(env)})
        except OSError as error:
            self.jccs.toast(f"Cannot run xdg-open: {error.strerror or error}.", "error")
