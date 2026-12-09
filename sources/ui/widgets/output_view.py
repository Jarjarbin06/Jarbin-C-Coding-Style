from typing import Any

from rich.text import Text
from textual.widgets import RichLog

from sources.ui.jobs import OutputBuffer


class OutputView(RichLog):
    """
        Captured output of a command (ui/03 section 5.22): ANSI colours kept, stderr lines with a `!` gutter,
        follows the end while the user does not scroll up, optional search filter.
        (RichLog -> OutputView)
    """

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
        super().__init__(wrap=False, highlight=False, markup=False, auto_scroll=True, max_lines=5000, **kwargs)
        self._buffer: OutputBuffer | None = None
        self._shown: int = 0
        self._dropped: int = 0
        self._version: int = -1
        self.search: str = ""
        self.lines_text: list[str] = []

    def show_buffer(self, buffer: OutputBuffer | None, *, header: Text | None = None) -> None:
        """
            Follow another buffer (or none), redrawing everything.

            Parameters
            ----------
            buffer : OutputBuffer | None
                Output to show.
            header : Text | None
                Line shown first.

            Returns
            ----------
            None
                Nothing.
        """
        self._buffer = buffer
        self._shown = 0
        self._dropped = buffer.dropped if buffer is not None else 0
        self._version = -1
        self.clear()
        self.lines_text = []
        if header is not None:
            self.write(header)
        self.sync()

    def write_line(self, text: str | Text, stream: str = "stdout") -> None:
        """
            Write one line that is not part of a buffer (console prompts and badges).

            Parameters
            ----------
            text : str | Text
                The line.
            stream : str
                `stdout` or `stderr`.

            Returns
            ----------
            None
                Nothing.
        """
        line: Text = Text.from_ansi(text) if isinstance(text, str) else text
        self.lines_text.append(line.plain)
        if self.search and self.search.lower() not in line.plain.lower():
            return
        if stream == "stderr":
            line = Text("! ", style="bold") + line
        self.write(line)

    def sync(self) -> None:
        """
            Write the lines added to the buffer since the last call.

            Returns
            ----------
            None
                Nothing.
        """
        if self._buffer is None or self._buffer.version == self._version:
            return
        self._version = self._buffer.version
        lines: list[tuple[str, str]] = self._buffer.complete_lines()
        if self._buffer.dropped != self._dropped:
            self._dropped = self._buffer.dropped
            self._shown = 0
            self.clear()
        complete: int = len(lines)
        for stream, line in lines[self._shown:complete]:
            self.write_line(line, stream)
        self._shown = complete

    def set_search(self, text: str) -> None:
        """
            Show only the lines containing a text (ui/01 section 8: output searchable with `/`).

            Parameters
            ----------
            text : str
                Text, empty for every line.

            Returns
            ----------
            None
                Nothing.
        """
        self.search = text
        kept: list[str] = list(self.lines_text)
        self.clear()
        self.lines_text = []
        for line in kept:
            self.write_line(line)
