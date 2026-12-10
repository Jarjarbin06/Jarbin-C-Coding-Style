from collections.abc import Callable
from typing import Any

from rich.text import Text
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Label, Static

from sources.ui.modals.dialogs import InputModal, JccsModal
from sources.ui.modals.tools import diff_text
from sources.ui.shell.tab import textual_bindings
from sources.ui.tabs.fixes.keys import KEYS, SCOPE_DIFF


# Text of an empty diff.
EMPTY_DIFF: str = "No change: the diff is empty."


def file_starts(lines: list[str]) -> list[int]:
    """
        Line indexes where a file of a unified diff starts (`--- a/...`).

        Parameters
        ----------
        lines : list[str]
            Lines of the diff.

        Returns
        ----------
        list[int]
            The indexes.
    """
    return [index for index, line in enumerate(lines) if line.startswith("--- ")]


def hunk_at(lines: list[str], index: int) -> str:
    """
        Hunk around a line of a unified diff: from its `@@` line to the next `@@` or file header.

        Parameters
        ----------
        lines : list[str]
            Lines of the diff.
        index : int
            A line of the hunk.

        Returns
        ----------
        str
            The hunk, "" when the line is not in a hunk.
    """
    start: int = index
    while start >= 0 and not lines[start].startswith("@@"):
        if lines[start].startswith(("--- ", "+++ ")):
            start = -1
            break
        start -= 1
    if start < 0:
        following: int = next((position for position in range(index, len(lines)) if lines[position].startswith("@@")), -1)
        if following < 0:
            return ""
        start = following
    end: int = start + 1
    while end < len(lines) and not lines[end].startswith(("@@", "--- ")):
        end += 1
    return "\n".join(lines[start:end]) + "\n"


class DiffScreen(JccsModal):
    """
        Full-screen diff view (ui/04 section 7.3, plan 17 `DiffView`): `/` search and `n` next match, `{` and `}`
        previous and next file, `y` copy the hunk, `Ctrl+S` save the diff, `Escape` closes.
        (JccsModal -> DiffScreen)

        Attributes
        ----------
        text : str
            The diff.
        lines : list[str]
            Its lines.
        line : int
            Line at the top of the view.
        search_text : str
            Last search.
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False
    BINDINGS = [*JccsModal.BINDINGS, *textual_bindings(tuple(binding for binding in KEYS if binding.scope == SCOPE_DIFF))]

    def __init__(self, title: str, text: str, *, command: str | None = None, save: Callable[[str], None] | None = None) -> None:
        """
            Create the view.

            Parameters
            ----------
            title : str
                Title (`Accepted fixes`, `jccs check --fix --diff`).
            text : str
                The diff.
            command : str | None
                Equivalent command line shown under the title.
            save : Callable[[str], None] | None
                Called with the diff on `Ctrl+S` (None: saving is not offered).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="fixes-diff-screen")
        self._title: str = title
        self.text: str = text
        self.lines: list[str] = text.splitlines()
        self._command: str | None = command
        self._save: Callable[[str], None] | None = save
        self.line: int = 0
        self.search_text: str = ""

    def compose(self) -> Any:
        """
            Build the view.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog -full", id="fixes-diff-dialog"):
            yield Label(self._title, classes="dialog-title")
            if self._command:
                yield Static(self._command, id="fixes-diff-command", markup=False)
            with VerticalScroll(id="fixes-diff-scroll"):
                yield Static(diff_text(self.lines) if self.lines else Text(EMPTY_DIFF), id="fixes-diff-text")
            yield Static("/ search  n next match  { } file  y copy hunk" + ("  ^S save" if self._save else "") + "  Esc close",
                         id="fixes-diff-keys", markup=False)

    def on_mount(self) -> None:
        """
            Focus the diff.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#fixes-diff-scroll").focus()

    def _go(self, line: int) -> None:
        """
            Scroll so that a line is at the top.

            Parameters
            ----------
            line : int
                Line index.

            Returns
            ----------
            None
                Nothing.
        """
        self.line = max(0, min(line, max(len(self.lines) - 1, 0)))
        self.query_one("#fixes-diff-scroll", VerticalScroll).scroll_to(y=self.line, animate=False)

    def action_diff_next_file(self) -> None:
        """
            `}`: next file.

            Returns
            ----------
            None
                Nothing.
        """
        following: list[int] = [index for index in file_starts(self.lines) if index > self.line]
        if following:
            self._go(following[0])

    def action_diff_previous_file(self) -> None:
        """
            `{`: previous file.

            Returns
            ----------
            None
                Nothing.
        """
        previous: list[int] = [index for index in file_starts(self.lines) if index < self.line]
        self._go(previous[-1] if previous else 0)

    def action_diff_search(self) -> None:
        """
            `/`: ask a text and go to its first match.

            Returns
            ----------
            None
                Nothing.
        """
        def found(value: str | None) -> None:
            if value:
                self.search_text = value
                self.line = -1
                self.action_diff_next_match()
        self.app.push_screen(InputModal("Search in the diff", "Text", self.search_text, confirm="Search"), found)

    def action_diff_next_match(self) -> None:
        """
            `n`: next line holding the search text, from the top when none follows.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.search_text:
            return
        matches: list[int] = [index for index, line in enumerate(self.lines) if self.search_text in line]
        if not matches:
            self.app.notify(f"No match for {self.search_text}", severity="warning", markup=False)
            return
        following: list[int] = [index for index in matches if index > self.line]
        self._go(following[0] if following else matches[0])

    def action_diff_copy_hunk(self) -> None:
        """
            `y`: copy the hunk at the top of the view.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.lines:
            return
        scroll: VerticalScroll = self.query_one("#fixes-diff-scroll", VerticalScroll)
        hunk: str = hunk_at(self.lines, min(int(scroll.scroll_y), len(self.lines) - 1))
        if hunk:
            self.app.copy(hunk, "the hunk")  # type: ignore[attr-defined]

    def action_diff_save(self) -> None:
        """
            `Ctrl+S`: save the diff (the owner asks the path).

            Returns
            ----------
            None
                Nothing.
        """
        if self._save is not None:
            self._save(self.text)

    def action_diff_close(self) -> None:
        """
            `q`: close the view (like `Escape`; a documented override of the global `q`, as in the Explain viewer).

            Returns
            ----------
            None
                Nothing.
        """
        self.dismiss(None)
