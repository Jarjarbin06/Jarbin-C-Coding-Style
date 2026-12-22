import os
import shutil
from typing import Any, TextIO

from sources.engine.progress import CheckProgress

# jarbin-toolkit-console prints a banner and sleeps one second at import unless this variable is "1".
os.environ.setdefault("JARBIN_CONSOLE_NO_BANNER", "1")

from jarbin_toolkit_console import ColorHEX, ColorRGB, ConsoleJError, Text  # noqa: E402
from jarbin_toolkit_console.ansi.screen import ScreenErase  # noqa: E402


# Width used when the terminal does not tell its own (a stream without a file descriptor).
DEFAULT_WIDTH: int = 80

# Narrowest bar drawn after the label: below it the line falls back to the text alone.
MIN_BAR_WIDTH: int = 10

# Background of the part of the bar still to do.
EMPTY_BACKGROUND: ColorHEX = ColorHEX("#303030")

# Highest value of a colour channel.
CHANNEL_MAX: int = 255


def done_color(fraction: float) -> ColorRGB:
    """
        Background of the done part of the bar: from red at 0% to green at 100%, as the progress bars of IDF.

        Parameters
        ----------
        fraction : float
            Part done, 0 to 1.

        Returns
        ----------
        ColorRGB
            The colour.
    """
    part: float = min(1.0, max(0.0, fraction))
    return ColorRGB(int(CHANNEL_MAX * (1.0 - part)), int(CHANNEL_MAX * part), 0)


def opposite(color: ColorRGB | ColorHEX) -> ColorRGB:
    """
        Opposite of a colour (each channel inverted), so that a character stays readable on it.

        Parameters
        ----------
        color : ColorRGB | ColorHEX
            The colour.

        Returns
        ----------
        ColorRGB
            The opposite colour.
    """
    rgb: ColorRGB = color.to_rgb() if isinstance(color, ColorHEX) else color
    return ColorRGB(CHANNEL_MAX - rgb.r, CHANNEL_MAX - rgb.g, CHANNEL_MAX - rgb.b)


def render_bar(label: str, percent: int, width: int) -> str:
    """
        One progress line as wide as the terminal: the label, then a bar filling the rest of the line, whose done part
        goes from red to green; the percentage sits in the middle of the bar, each character in the opposite colour of
        the cell under it. The last column stays empty, so that the terminal never wraps the line.

        Parameters
        ----------
        label : str
            Text before the bar (`Checking 80/150 files`).
        percent : int
            0 to 100.
        width : int
            Terminal width, in columns.

        Returns
        ----------
        str
            The line with its colour codes, or the label and the percentage alone when the terminal is too narrow.
    """
    bar_width: int = width - 1 - len(label) - 1
    if bar_width < MIN_BAR_WIDTH:
        return f"{label} ({percent}%)"
    fraction: float = min(100, max(0, percent)) / 100
    filled: int = round(bar_width * fraction)
    shown: str = f"{percent}%"
    start: int = (bar_width - len(shown)) // 2
    color: ColorRGB = done_color(fraction)
    parts: list[str] = []
    run: list[str] = []
    run_key: tuple[bool, bool] | None = None
    for column in range(bar_width):
        character: str = shown[column - start] if start <= column < start + len(shown) else " "
        key: tuple[bool, bool] = (column < filled, character != " ")
        if run_key is not None and key != run_key:
            parts.append(_cells("".join(run), run_key, color))
            run = []
        run.append(character)
        run_key = key
    if run_key is not None:
        parts.append(_cells("".join(run), run_key, color))
    return f"{label} " + "".join(parts)


def _cells(text: str, key: tuple[bool, bool], color: ColorRGB) -> str:
    """
        Colour a run of cells of the bar that share a background and a foreground.

        Parameters
        ----------
        text : str
            The characters of the run.
        key : tuple[bool, bool]
            Whether the cells are done, and whether they hold characters of the percentage.
        color : ColorRGB
            Background of the done cells.

        Returns
        ----------
        str
            The run with its colour codes.
    """
    background: ColorRGB | ColorHEX = color if key[0] else EMPTY_BACKGROUND
    cells: Text = Text(text).f_color_background(background)
    if key[1]:
        cells = cells.f_color_foreground(opposite(background)).f_style_bold()
    return str(cells)


class ProgressLine:
    """
        Adapter over jarbin-toolkit-console (plan 01, ARCH-04) for the progress of `jccs check` and of its fixes on
        stderr: one line, rewritten in place (carriage return and `ScreenErase.erase_line`), and erased before anything
        else is printed (`ClearingStream`) and as soon as its step is done. With colours, the line is a bar as wide as
        the terminal (`render_bar`); without, the text of the progress. It writes only when the step, the unit, the
        percentage or the width changes.

        Attributes
        ----------
        stream : TextIO
            Terminal stream (stderr).
        color : bool
            Whether the bar is drawn (colours allowed on the stream).
        width : int | None
            Terminal width forced by the caller (tests), or None to ask the terminal on every update.
        shown : tuple[str, str, int, int] | None
            Step, unit, percentage and width on the line, None when the line is empty.
    """

    def __init__(self, stream: TextIO, color: bool = False, width: int | None = None) -> None:
        """
            Create the line (nothing is written yet).

            Parameters
            ----------
            stream : TextIO
                Terminal stream (stderr).
            color : bool
                Whether the bar is drawn.
            width : int | None
                Terminal width to use, or None to ask the terminal.

            Returns
            ----------
            None
                Nothing.
        """
        self.stream: TextIO = stream
        self.color: bool = color
        self.width: int | None = width
        self.shown: tuple[str, str, int, int] | None = None

    def _terminal_width(self) -> int:
        """
            Width of the terminal of the stream (`DEFAULT_WIDTH` when it cannot be read).

            Returns
            ----------
            int
                Columns.
        """
        if self.width is not None:
            return self.width
        try:
            return os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            return shutil.get_terminal_size((DEFAULT_WIDTH, 24)).columns

    def update(self, progress: CheckProgress) -> None:
        """
            Show a progress, replacing the line.

            Parameters
            ----------
            progress : CheckProgress
                The progress.

            Returns
            ----------
            None
                Nothing.
        """
        width: int = self._terminal_width() if self.color else 0
        state: tuple[str, str, int, int] = (progress.step, progress.unit, progress.percent, width)
        if state == self.shown:
            return
        self.shown = state
        text: str = progress.text()
        if self.color:
            label: str = f"{progress.step} {progress.done}/{progress.total} {progress.unit}{'s' if progress.total != 1 else ''}"
            try:
                text = render_bar(label, progress.percent, width)
            except ConsoleJError:
                text = progress.text()
        self.stream.write("\r" + str(ScreenErase.erase_line()) + text)
        self.stream.flush()
        if progress.total > 0 and progress.done >= progress.total:
            self.clear()

    def clear(self) -> None:
        """
            Erase the line and put the cursor back at its start (nothing when it is empty).

            Returns
            ----------
            None
                Nothing.
        """
        if self.shown is None:
            return
        self.shown = None
        self.stream.write("\r" + str(ScreenErase.erase_line()))
        self.stream.flush()


class ClearingStream:
    """
        Stream of a run that shows a progress line: every write first erases the line, so that nothing printed during a
        step (a warning, a trace, the report) ever lands after the bar. Every other attribute is the wrapped stream's.

        Attributes
        ----------
        stream : TextIO
            The wrapped stream.
        line : ProgressLine
            The progress line to erase.
    """

    def __init__(self, stream: TextIO, line: ProgressLine) -> None:
        """
            Wrap a stream.

            Parameters
            ----------
            stream : TextIO
                The stream (stdout or stderr of the run).
            line : ProgressLine
                The progress line of the run.

            Returns
            ----------
            None
                Nothing.
        """
        self.stream: TextIO = stream
        self.line: ProgressLine = line

    def write(self, text: str) -> int:
        """
            Erase the progress line when it is shown, then write.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            int
                Characters written.
        """
        if text:
            self.line.clear()
        return self.stream.write(text)

    def __getattr__(self, name: str) -> Any:
        """
            Every other attribute of the wrapped stream (`flush`, `isatty`, `fileno`, `buffer`...).

            Parameters
            ----------
            name : str
                Attribute name.

            Returns
            ----------
            Any
                The attribute.
        """
        return getattr(self.stream, name)
