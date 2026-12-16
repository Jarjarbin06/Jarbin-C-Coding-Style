import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Input, Label, Static

from sources.constants import PROGRAM_NAME
from sources.errors.ui import ConsoleRefused, JobRefused
from sources.ui.console.runner import (
    ConsoleCommand,
    ConsoleCompleter,
    console_spec,
    parse_console_line,
)
from sources.ui.jobs import Job
from sources.ui.modals.dialogs import InputModal, JccsModal
from sources.ui.modals.tools import FilePickerModal
from sources.ui.overlays.console_keys import KEYS
from sources.ui.shell.tab import textual_bindings
from sources.ui.widgets.output_view import OutputView

if TYPE_CHECKING:
    from sources.ui.app import JccsApp


class ConsoleState:
    """
        What the console keeps for the session (ui/01 section 8): the lines of every command shown, the running
        job, the history cursor.

        Attributes
        ----------
        transcript : list[tuple[str, str]]
            (stream, line) pairs shown so far (`prompt`, `stdout`, `stderr`, `badge`).
        job_id : int | None
            Job of the running console command.
    """

    def __init__(self) -> None:
        """
            Create an empty state.

            Returns
            ----------
            None
                Nothing.
        """
        self.transcript: list[tuple[str, str]] = []
        self.job_id: int | None = None
        self.copied: int = 0


class ConsoleDrawer(JccsModal):
    """
        Command console (ui/01 section 8, UIN-05): any `jccs` command line, run as a job in process (or in a child for
        `test` and `update`); output with colours; questions answered in the same field; `Ctrl+C` cancels the running
        command (UIE-08), `Ctrl+D` ends its input, `Ctrl+S` saves the output, `Ctrl+F` searches it.
        (JccsModal -> ConsoleDrawer)
    """

    BINDINGS = [Binding("escape", "close", "Close"), *textual_bindings(KEYS, priority=True)]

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
            Build the drawer.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="drawer -bottom -half", id="console-drawer"):
            yield Label("Console", classes="drawer-title")
            yield OutputView(id="console-output")
            yield Static("", id="console-status")
            yield Input(placeholder="check --summary-only", id="console-input")

    def on_mount(self) -> None:
        """
            Show the transcript and focus the field.

            Returns
            ----------
            None
                Nothing.
        """
        self._history_index: int | None = None
        self._streamed: int = 0
        self.state: ConsoleState = self.jccs.console_state
        output: OutputView = self.query_one("#console-output", OutputView)
        for stream, line in self.state.transcript:
            self._draw(output, stream, line)
        self.query_one("#console-input", Input).focus()
        self.set_interval(0.1, self._follow)
        self._follow()

    def _draw(self, output: OutputView, stream: str, line: str) -> None:
        """
            Draw one transcript line.

            Parameters
            ----------
            output : OutputView
                The view.
            stream : str
                `prompt`, `stdout`, `stderr` or `badge`.
            line : str
                The line.

            Returns
            ----------
            None
                Nothing.
        """
        if stream == "prompt":
            output.write_line(Text(line, style="bold"))
        elif stream == "badge":
            output.write_line(Text(line, style="reverse"))
        else:
            output.write_line(line, stream)

    def _add(self, stream: str, line: str) -> None:
        """
            Add a transcript line and draw it.

            Parameters
            ----------
            stream : str
                Stream of the line.
            line : str
                The line.

            Returns
            ----------
            None
                Nothing.
        """
        self.state.transcript.append((stream, line))
        del self.state.transcript[:-5000]
        self._draw(self.query_one("#console-output", OutputView), stream, line)

    def _job(self) -> Job | None:
        """
            Running console job. A command that ended since the last tick of `_follow` is followed first (its last
            lines and its exit badge), so that a line or a `Ctrl+C` typed right after its end never goes to it.

            Returns
            ----------
            Job | None
                The job, None when no command runs.
        """
        job: Job | None = self._followed()
        if job is not None and job.finished:
            self._follow()
            return None
        return job

    def _followed(self) -> Job | None:
        """
            Console job the transcript follows, finished or not.

            Returns
            ----------
            Job | None
                The job, None when the transcript follows none.
        """
        if self.state.job_id is None:
            return None
        job: Job | None = self.jccs.jobs.get(self.state.job_id)
        return job

    def _follow(self) -> None:
        """
            Copy the new output of the running command into the transcript; show its end.

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self._followed()
        status: Static = self.query_one("#console-status", Static)
        if job is None:
            status.update("")
            return
        lines: list[tuple[str, str]] = job.output.complete_lines()
        for stream, line in lines[self.state.copied:]:
            self._add(stream, line)
        self.state.copied = len(lines)
        if job.finished:
            self._add("badge", f" exit {int(job.exit_code) if job.exit_code is not None else 1} ")
            self.state.job_id = None
            self.state.copied = 0
            status.update("")
            return
        status.update(f"{job.title}: running" + ("; waiting for input (Ctrl+D ends it)" if job.stdin.waiting else "") + "; Ctrl+C cancels")

    @on(Input.Submitted, "#console-input")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Enter: answer the running command, or run the line.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        field: Input = self.query_one("#console-input", Input)
        line: str = event.value
        field.value = ""
        self._history_index = None
        job: Job | None = self._job()
        if job is not None:
            self._add("prompt", line)
            job.stdin.feed(line)
            return
        if not line.strip():
            return
        self.jccs.console_history.add(line)
        self._add("prompt", f"{PROGRAM_NAME} {line.strip()}")
        try:
            command: ConsoleCommand = parse_console_line(line)
        except ConsoleRefused as error:
            self._add("stderr", f"{PROGRAM_NAME}: error: {error}")
            return
        self.run_command(command)

    def run_command(self, command: ConsoleCommand) -> None:
        """
            Submit a console command as a job (ui/02 section 3, `console` kind).

            Parameters
            ----------
            command : ConsoleCommand
                The command.

            Returns
            ----------
            None
                Nothing.
        """
        if self.jccs.restart_pending:
            self._add("stderr", f"{PROGRAM_NAME}: error: JCCS was updated; restart jccs ui before running anything else.")
            return
        backend = self.jccs.backend.core
        body = backend.child_body(command.argv) if command.child else backend.command_body(command.argv)
        cwd: Path = self.jccs.session.root or self.jccs.services.cwd
        try:
            job: Job = self.jccs.jobs.submit(console_spec(command, cwd, body, on_done=self.jccs.console_job_done))
        except JobRefused as error:
            self._add("stderr", f"{PROGRAM_NAME}: error: {error}")
            return
        self.state.job_id = job.id
        self.state.copied = 0

    def action_complete(self) -> None:
        """
            `Tab`: complete the line from the command specifications.

            Returns
            ----------
            None
                Nothing.
        """
        field: Input = self.query_one("#console-input", Input)
        completer: ConsoleCompleter = self.jccs.console_completer
        completed: str = completer.complete(field.value)
        if completed == field.value:
            words: list[str] = [word for word, _ in completer.candidates(field.value)][:40]
            if words:
                self._add("stdout", "  ".join(words))
        field.value = completed
        field.cursor_position = len(completed)

    def _recall(self, step: int) -> None:
        """
            Move in the history.

            Parameters
            ----------
            step : int
                -1 for older, +1 for newer.

            Returns
            ----------
            None
                Nothing.
        """
        lines: list[str] = self.jccs.console_history.lines
        if not lines:
            return
        index: int = len(lines) if self._history_index is None else self._history_index
        index = max(0, min(len(lines), index + step))
        self._history_index = index
        field: Input = self.query_one("#console-input", Input)
        field.value = lines[index] if index < len(lines) else ""
        field.cursor_position = len(field.value)

    def action_history_previous(self) -> None:
        """
            `Up`: older line.

            Returns
            ----------
            None
                Nothing.
        """
        self._recall(-1)

    def action_history_next(self) -> None:
        """
            `Down`: newer line.

            Returns
            ----------
            None
                Nothing.
        """
        self._recall(1)

    def action_interrupt(self) -> None:
        """
            `Ctrl+C`: cancel the running command (UIE-08); `watch` gets `q` on its input.

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self._job()
        if job is None:
            self.query_one("#console-input", Input).value = ""
            return
        if job.argv and job.argv[0] == "watch":
            job.stdin.feed("q")
        if not self.jccs.jobs.cancel(job.id):
            self._add("stderr", f"{PROGRAM_NAME}: a write cannot be cancelled once started; it ends soon")

    def action_end_input(self) -> None:
        """
            `Ctrl+D`: end the input of the running command.

            Returns
            ----------
            None
                Nothing.
        """
        job: Job | None = self._job()
        if job is not None:
            job.stdin.close_input()

    def action_save_output(self) -> None:
        """
            `Ctrl+S`: save the transcript to a file.

            Returns
            ----------
            None
                Nothing.
        """
        root: Path = self.jccs.session.root or self.jccs.services.cwd

        def save(path: Path | None) -> None:
            if path is None:
                return
            text: str = "\n".join(Text.from_ansi(line).plain for _, line in self.state.transcript) + "\n"
            try:
                path.write_text(text, encoding="utf-8")
            except OSError as error:
                self.jccs.toast(f"Cannot write {path}: {error.strerror or error}.", "error")
                return
            self.jccs.toast(f"Console output saved to {path}")
        self.app.push_screen(FilePickerModal("Save the console output", root, value=str(root / "jccs-console.txt"), confirm="Save"), save)

    def action_search_output(self) -> None:
        """
            `Ctrl+F`: show only the lines containing a text (empty for all).

            Returns
            ----------
            None
                Nothing.
        """
        output: OutputView = self.query_one("#console-output", OutputView)

        def apply(text: str | None) -> None:
            if text is not None:
                output.set_search(text)
        self.app.push_screen(InputModal("Search the console output", "Text (empty shows every line)", output.search), apply)


def quote_argv(argv: tuple[str, ...]) -> str:
    """
        Command line of an argv, as the console shows it.

        Parameters
        ----------
        argv : tuple[str, ...]
            Arguments.

        Returns
        ----------
        str
            `jccs ...`.
    """
    return f"{PROGRAM_NAME} {shlex.join(argv)}"
