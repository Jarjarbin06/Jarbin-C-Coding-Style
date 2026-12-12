import os
from typing import TextIO

from sources.engine.progress import CheckProgress

# jarbin-toolkit-console prints a banner and sleeps one second at import unless this variable is "1".
os.environ.setdefault("JARBIN_CONSOLE_NO_BANNER", "1")

from jarbin_toolkit_console.ansi.screen import ScreenErase  # noqa: E402


class ProgressLine:
    """
        Adapter over jarbin-toolkit-console (plan 01, ARCH-04) for the progress of `jccs check` on stderr: one line,
        rewritten in place (carriage return and `ScreenErase.erase_line`), and erased before anything else is
        printed. It writes only when the step or the percentage changes.

        Attributes
        ----------
        stream : TextIO
            Terminal stream (stderr).
        shown : tuple[str, int] | None
            Step and percentage on the line, None when the line is empty.
    """

    def __init__(self, stream: TextIO) -> None:
        """
            Create the line (nothing is written yet).

            Parameters
            ----------
            stream : TextIO
                Terminal stream (stderr).

            Returns
            ----------
            None
                Nothing.
        """
        self.stream: TextIO = stream
        self.shown: tuple[str, int] | None = None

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
        state: tuple[str, int] = (progress.step, progress.percent)
        if state == self.shown:
            return
        self.shown = state
        self.stream.write("\r" + str(ScreenErase.erase_line()) + progress.text())
        self.stream.flush()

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
