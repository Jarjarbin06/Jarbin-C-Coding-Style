import os
from typing import TextIO

# jarbin-toolkit-console prints a banner and sleeps one second at import unless this variable is "1".
os.environ.setdefault("JARBIN_CONSOLE_NO_BANNER", "1")

from jarbin_toolkit_console.ansi.cursor import CursorMode, CursorPosition  # noqa: E402
from jarbin_toolkit_console.ansi.screen import ScreenBuffer, ScreenErase  # noqa: E402


class Screen:
    """
        Terminal output of `jccs watch` (plan 14, section 2.7), through the ANSI sequences of jarbin-toolkit-console
        (plan 01, ARCH-04). In redraw mode, watch switches to the alternate screen at start, erases it completely and
        redraws the whole frame after each run, and restores the normal screen when it stops; the scrollback of the
        user is never touched. Otherwise each frame is printed below the previous one.

        Attributes
        ----------
        stream : TextIO
            Standard output.
        redraw : bool
            Whether frames replace each other on the alternate screen.
        active : bool
            Whether the alternate screen is in use.
        last_frame : str
            Text of the last frame drawn.
    """

    def __init__(self, stream: TextIO, redraw: bool) -> None:
        """
            Create the screen (nothing is written yet).

            Parameters
            ----------
            stream : TextIO
                Standard output.
            redraw : bool
                Whether frames replace each other on the alternate screen.

            Returns
            ----------
            None
                Nothing.
        """
        self.stream: TextIO = stream
        self.redraw: bool = redraw
        self.active: bool = False
        self.last_frame: str = ""

    def start(self) -> None:
        """
            Switch to the alternate screen (redraw mode only).

            Returns
            ----------
            None
                Nothing.
        """
        if self.redraw and not self.active:
            self.stream.write(str(ScreenBuffer.xterm_alternate_with_cursor()) + str(CursorMode.hide()))
            self.stream.flush()
            self.active = True

    def draw(self, frame: str) -> None:
        """
            Show one frame: in redraw mode, erase the whole screen and write the frame from the top-left corner;
            otherwise append it.

            Parameters
            ----------
            frame : str
                The frame, ending with a newline.

            Returns
            ----------
            None
                Nothing.
        """
        self.last_frame = frame
        if self.active:
            self.stream.write(str(CursorPosition.home()) + str(ScreenErase.erase_display()) + frame)
        else:
            self.stream.write(frame)
        self.stream.flush()

    def stop(self, final: str | None = None) -> None:
        """
            Restore the normal screen and the cursor, then print the last frame there (or `final`), so the last result
            stays visible after watch stops.

            Parameters
            ----------
            final : str | None
                Text printed on the normal screen, or None for the last frame.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.active:
            return
        self.stream.write(str(CursorMode.show()) + str(ScreenBuffer.xterm_normal_with_cursor()) + (self.last_frame if final is None else final))
        self.stream.flush()
        self.active = False
