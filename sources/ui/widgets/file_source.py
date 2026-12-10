from collections.abc import Callable
from typing import Any

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.strip import Strip


# Longest line drawn; the rest is replaced by `…[+<n>]` (ui/10 E32, UIE-14).
LINE_CUT: int = 2000

# Width of the line number column.
NUMBER_WIDTH: int = 5


class FileSource(ScrollView, can_focus=True):
    """
        Read-only source of the File screen (ui/04 section 6.1, plan 17 `SourceView`): only the visible lines are
        rendered; the gutter has the line number, the highest severity of the line (`F`, `M`, `m`, `i`, `?`), `+` for a
        safe fix and `*` for a line new since the last full run. The selected diagnostic is underlined.
        (ScrollView -> FileSource)

        Attributes
        ----------
        lines : list[str]
            Source lines.
        markers : dict[int, tuple[str, bool, bool]]
            (severity letter, safe fix, new) by line number.
        cursor_line : int
            Selected line (1-based).
        span : tuple[int, int, int | None] | None
            (line, column, end column) of the selected diagnostic.
        stale : bool
            Whether the markers come from an older version of the file (dimmed, tagged `stale`).
        on_line_click : Callable[[int], Any] | None
            Called with the line number of a click.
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
        super().__init__(**kwargs)
        self.lines: list[str] = []
        self.markers: dict[int, tuple[str, bool, bool]] = {}
        self.cursor_line: int = 1
        self.span: tuple[int, int, int | None] | None = None
        self.stale: bool = False
        self.on_line_click: Callable[[int], Any] | None = None
        self.message: str | None = None

    def show_source(self, text: str | None, markers: dict[int, tuple[str, bool, bool]], *, message: str | None = None, stale: bool = False) -> None:
        """
            Show a text (or a message instead of it) with its gutter markers.

            Parameters
            ----------
            text : str | None
                Source, None to show only the message.
            markers : dict[int, tuple[str, bool, bool]]
                Gutter markers by line.
            message : str | None
                Line shown instead of the source (binary file, too large).
            stale : bool
                Whether the markers are stale.

            Returns
            ----------
            None
                Nothing.
        """
        self.lines = text.splitlines() if text is not None else []
        self.markers = markers
        self.message = message if text is None else None
        self.stale = stale
        width: int = min(LINE_CUT + 12, max((len(line) for line in self.lines), default=0)) + NUMBER_WIDTH + 6
        self.virtual_size = Size(width, max(1, len(self.lines)))
        self.refresh()

    def select(self, line: int, column: int | None = None, end_column: int | None = None) -> None:
        """
            Select a line (and a span) and scroll it into view.

            Parameters
            ----------
            line : int
                1-based line.
            column : int | None
                Start column of the span.
            end_column : int | None
                End column of the span (None: end of the line).

            Returns
            ----------
            None
                Nothing.
        """
        self.cursor_line = max(1, min(line, max(1, len(self.lines))))
        self.span = (line, column, end_column) if column is not None else None
        top: int = int(self.scroll_offset.y)
        height: int = max(1, self.size.height)
        if not top <= self.cursor_line - 1 < top + height:
            self.scroll_to(y=max(0, self.cursor_line - 1 - height // 3), animate=False)
        self.refresh()

    def line_text(self, line: int) -> str:
        """
            Whole text of a line (never cut).

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            str
                The text, empty outside the file.
        """
        return self.lines[line - 1] if 1 <= line <= len(self.lines) else ""

    def render_line(self, y: int) -> Strip:
        """
            Render one visible line (lazy rendering).

            Parameters
            ----------
            y : int
                Row of the widget.

            Returns
            ----------
            Strip
                The line.
        """
        scroll_x, scroll_y = self.scroll_offset
        width: int = self.size.width
        if not self.lines:
            if y == 0 and self.message:
                return Strip([Segment(self.message[:width].ljust(width))])
            return Strip.blank(width)
        number: int = int(scroll_y) + y + 1
        if number > len(self.lines):
            return Strip.blank(width)
        marker: tuple[str, bool, bool] | None = self.markers.get(number)
        gutter: str = f"{number:>{NUMBER_WIDTH}} "
        gutter += (marker[0] if marker else " ") + ("+" if marker and marker[1] else " ") + ("*" if marker and marker[2] else " ") + " "
        source: str = self.lines[number - 1].expandtabs(4)
        if len(source) > LINE_CUT:
            source = source[:LINE_CUT] + f"…[+{len(source) - LINE_CUT}]"
        text: Text = Text(gutter, style=Style(dim=self.stale))
        start: int = len(text)
        text.append(source)
        if self.stale and marker:
            text.append("  stale", style=Style(dim=True, italic=True))
        if self.span is not None and self.span[0] == number and self.span[1] is not None:
            begin: int = start + max(0, self.span[1] - 1)
            end: int = start + (self.span[2] - 1 if self.span[2] and self.span[2] > self.span[1] else len(source))
            text.stylize(Style(underline=True), begin, max(begin + 1, end))
        if number == self.cursor_line:
            text.stylize(Style(reverse=self.has_focus, bold=True))
        segments: list[Segment] = list(text.render(self.app.console, end=""))
        strip: Strip = Strip(segments)
        return strip.crop(int(scroll_x), int(scroll_x) + width).extend_cell_length(width)

    def on_click(self, event: events.Click) -> None:
        """
            A click selects its line (gutter markers select the diagnostics of the line).

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        line: int = int(self.scroll_offset.y) + event.y + 1
        if 1 <= line <= len(self.lines):
            self.cursor_line = line
            self.refresh()
            if self.on_line_click is not None:
                self.on_line_click(line)

    def on_focus(self) -> None:
        """
            Redraw the cursor line when focused.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh()

    def on_blur(self) -> None:
        """
            Redraw the cursor line when blurred.

            Returns
            ----------
            None
                Nothing.
        """
        self.refresh()
