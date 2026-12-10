import re
from typing import Any

from textual.binding import Binding
from textual.widgets import TextArea


# Section header line (`[jccs]`).
SECTION_PATTERN: re.Pattern[str] = re.compile(r"^\s*\[[^\[\]]+\]\s*$")

# Comment line (`#` or `;` first).
COMMENT_PATTERN: re.Pattern[str] = re.compile(r"^\s*[#;]")

# Key line: the key, the separator and the value.
KEY_PATTERN: re.Pattern[str] = re.compile(r"^([A-Za-z0-9_.+-]+)([ \t]*[=:])(.*)$")

# Highlight names of the theme of the text area (textual/_text_area_theme.py).
HIGHLIGHT_SECTION: str = "heading"
HIGHLIGHT_COMMENT: str = "comment"
HIGHLIGHT_KEY: str = "yaml.field"
HIGHLIGHT_SEPARATOR: str = "operator"
HIGHLIGHT_VALUE: str = "string"
HIGHLIGHT_PROBLEM: str = "exception"


def _bytes(text: str, index: int) -> int:
    """
        UTF-8 byte offset of a character index (the text area highlights by byte).

        Parameters
        ----------
        text : str
            The line.
        index : int
            Character index.

        Returns
        ----------
        int
            The byte offset.
    """
    return len(text[:index].encode("utf-8"))


def line_highlights(line: str) -> list[tuple[int, int | None, str]]:
    """
        Highlights of one INI line (ui/08 section 4.8): section headers, comments, keys, values and continuation
        lines.

        Parameters
        ----------
        line : str
            The line.

        Returns
        ----------
        list[tuple[int, int | None, str]]
            (start byte, end byte or None for the end of the line, highlight name).
    """
    if not line.strip():
        return []
    if COMMENT_PATTERN.match(line):
        return [(0, None, HIGHLIGHT_COMMENT)]
    if SECTION_PATTERN.match(line):
        return [(0, None, HIGHLIGHT_SECTION)]
    if line[:1] in (" ", "\t"):
        return [(0, None, HIGHLIGHT_VALUE)]
    match: re.Match[str] | None = KEY_PATTERN.match(line)
    if match is None:
        return []
    key_end: int = match.end(1)
    separator_end: int = match.end(2)
    return [(0, _bytes(line, key_end), HIGHLIGHT_KEY), (_bytes(line, key_end), _bytes(line, separator_end), HIGHLIGHT_SEPARATOR),
            (_bytes(line, separator_end), None, HIGHLIGHT_VALUE)]


class IniTextArea(TextArea):
    """
        Raw INI editor (ui/08 section 4.8, UIP-07): a text area with the INI highlighter, line numbers, no soft wrap,
        the line of the current problem marked, and undo on `Alt+Z` / `Alt+Shift+Z` (`Ctrl+Z` stays the global
        suspend key, ui/01 section 3.1).
        (TextArea -> IniTextArea)

        Attributes
        ----------
        problem_line : int | None
            1-based line of the current problem, None without one.
    """

    BINDINGS = [
        Binding("ctrl+z", "app.suspend", "Suspend", show=False),
        Binding("ctrl+y", "noop", show=False),
        Binding("alt+z", "undo", "Undo", show=False),
        Binding("alt+shift+z,alt+Z", "redo", "Redo", show=False),
    ]

    def __init__(self, text: str = "", **kwargs: Any) -> None:
        """
            Create the editor.

            Parameters
            ----------
            text : str
                Initial text.
            **kwargs : Any
                Widget arguments.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(text, show_line_numbers=True, soft_wrap=False, tab_behavior="indent", **kwargs)
        self.problem_line: int | None = None

    def action_noop(self) -> None:
        """
            Key without an action (`Ctrl+Y` of the text area is not used).

            Returns
            ----------
            None
                Nothing.
        """

    def mark_problem(self, line: int | None) -> None:
        """
            Mark the line of the current problem.

            Parameters
            ----------
            line : int | None
                1-based line, None to clear.

            Returns
            ----------
            None
                Nothing.
        """
        self.problem_line = line
        self._build_highlight_map()
        self.refresh()

    def go_to_line(self, line: int) -> None:
        """
            Move the cursor to a line.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            None
                Nothing.
        """
        row: int = max(0, min(line - 1, self.document.line_count - 1))
        self.move_cursor((row, 0), center=True)

    def _build_highlight_map(self) -> None:
        """
            Highlights of every line from the INI rules (no tree-sitter grammar is needed).

            Returns
            ----------
            None
                Nothing.
        """
        self._line_cache.clear()
        highlights: Any = self._highlights
        highlights.clear()
        for index in range(self.document.line_count):
            line: str = self.document.get_line(index)
            entries: list[tuple[int, int | None, str]] = line_highlights(line)
            problem: int | None = getattr(self, "problem_line", None)
            if problem is not None and index == problem - 1:
                entries = [(0, None, HIGHLIGHT_PROBLEM)]
            highlights[index].extend(entries)
