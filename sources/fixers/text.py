from sources.analysis.source import Line
from sources.analysis.tokens import Token
from sources.constants import INDENT_WIDTH
from sources.fixers.base import Fixer, delete_line, leading_whitespace
from sources.fixers.model import Edit, FixContext
from sources.rules.primitives.indentation import _Layout
from sources.rules.primitives.layout import first_code_of_line


# Line endings rewritten by `normalize_line_endings` (C-G6: UNIX style only).
CARRIAGE_RETURN_ENDINGS: frozenset[str] = frozenset({"\r\n", "\r"})

# UNIX end of line.
UNIX_EOL: str = "\n"


def expand_tabs(whitespace: str, width: int) -> str:
    """
        Replace the tabulations of leading whitespace by spaces, up to the next tab stop.

        Parameters
        ----------
        whitespace : str
            Spaces and tabs.
        width : int
            Columns between two tab stops.

        Returns
        ----------
        str
            The same visual width, in spaces only.
    """
    column: int = 0
    for character in whitespace:
        column = (column // width + 1) * width if character == "\t" else column + 1
    return " " * column


def nearest_multiple(value: int, width: int, low: int = 0, high: int | None = None) -> int:
    """
        Multiple of `width` nearest to `value` within [low, high] (ties go to the deeper level).

        Parameters
        ----------
        value : int
            Current indentation, in spaces.
        width : int
            Spaces per level.
        low : int
            Smallest accepted indentation, in spaces.
        high : int | None
            Largest accepted indentation, or None for no limit.

        Returns
        ----------
        int
            The indentation to use.
    """
    lower: int = max(value // width * width, low)
    upper: int = max(lower + width if value % width else lower, low)
    if high is not None:
        lower, upper = min(lower, high), min(upper, high)
    return upper if value - lower >= upper - value else lower


class StripTrailingWhitespace(Fixer):
    """
        C-G7: remove the spaces and tabs at the end of the line.
        (Fixer)
    """

    kind = "strip_trailing_whitespace"
    languages = ("*",)
    description = "remove trailing whitespace"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        kept: int = len(line.text.rstrip(" \t"))
        return (Edit(line.start + kept, line.end, ""),) if kept != len(line.text) else ()


class RemoveLeadingBlankLines(Fixer):
    """
        C-G8: remove the empty lines at the start of the file.
        (Fixer)
    """

    kind = "remove_leading_blank_lines"
    languages = ("*",)
    description = "remove leading empty lines"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        lines: tuple[Line, ...] = context.source.lines
        count: int = 0
        while count < len(lines) and lines[count].is_blank:
            count += 1
        if count == 0:
            return ()
        end: int = lines[count].start if count < len(lines) else len(context.source.text)
        return (Edit(0, end, ""),)


class TrimTrailingBlankLines(Fixer):
    """
        C-G8: keep at most the tolerated number of empty lines at the end of the file (the line break of the
        last line of content is kept, C-A3).
        (Fixer)
    """

    kind = "trim_trailing_blank_lines"
    languages = ("*",)
    description = "remove extra trailing empty lines"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        lines: tuple[Line, ...] = context.source.lines
        limit: int = int(context.diagnostic.data.get("limit", context.parameters.get("max") or 0))
        content: int = len(lines)
        while content > 0 and lines[content - 1].is_blank:
            content -= 1
        first_removed: int = content + limit
        if first_removed >= len(lines):
            return ()
        return (Edit(lines[first_removed].start, len(context.source.text), ""),)


class EnsureFinalNewline(Fixer):
    """
        C-A3: add a line break at the end of the file.
        (Fixer)
    """

    kind = "ensure_final_newline"
    languages = ("*",)
    description = "add the final line break"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        text: str = context.source.text
        if not text or text.endswith(("\n", "\r")):
            return ()
        return (Edit(len(text), len(text), context.eol),)


class NormalizeLineEndings(Fixer):
    """
        C-G6: turn the `\\r\\n` or `\\r` ending of the line into `\\n`. A `\\r` that is not part of a line ending
        is left alone (it may be inside a string).
        (Fixer)
    """

    kind = "normalize_line_endings"
    languages = ("*",)
    description = "use UNIX line endings"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None or line.eol not in CARRIAGE_RETURN_ENDINGS:
            return ()
        return (Edit(line.end, line.end + len(line.eol), UNIX_EOL),)


class IndentWithSpaces(Fixer):
    """
        C-L2: replace the tabulations of the indentation by spaces (tab stops every 4 columns).
        (Fixer)
    """

    kind = "indent_with_spaces"
    languages = ("*",)
    description = "indent with spaces"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        leading: str = leading_whitespace(line)
        if "\t" not in leading:
            return ()
        return (Edit(line.start, line.start + len(leading), expand_tabs(leading, INDENT_WIDTH)),)


class RoundIndentation(Fixer):
    """
        C-L2: make the indentation a whole number of levels, choosing the nearest level the syntax tree
        accepts for the line (the deeper one on a tie).
        (Fixer)
    """

    kind = "round_indentation"
    languages = ("*",)
    description = "indent by whole levels"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        leading: str = leading_whitespace(line)
        width: int = int(context.diagnostic.data.get("limit") or context.parameters.get("unit") or INDENT_WIDTH)
        if "\t" in leading or len(leading) % width == 0:
            return ()
        low: int = 0
        high: int | None = None
        if context.unit is not None:
            token: Token | None = first_code_of_line(context.unit, line.number)
            if token is not None:
                level_low, level_high, _ = _Layout(context.unit, width).expected(token)
                low, high = level_low * width, None if level_high is None else level_high * width
        return (Edit(line.start, line.start + len(leading), " " * nearest_multiple(len(leading), width, low, high)),)


class IndentDirective(Fixer):
    """
        C-G3: indent a preprocessor directive by its conditional nesting depth (4 spaces per level).
        (Fixer)
    """

    kind = "indent_directive"
    languages = ("c",)
    description = "indent the preprocessor directive"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        expected: object = context.diagnostic.data.get("limit")
        if line is None or not isinstance(expected, int):
            return ()
        leading: str = leading_whitespace(line)
        wanted: str = " " * expected
        return (Edit(line.start, line.start + len(leading), wanted),) if leading != wanted else ()


class RemoveBlankLine(Fixer):
    """
        C-L6: remove a blank line inside a function.
        (Fixer)
    """

    kind = "remove_blank_line"
    languages = ("*",)
    description = "remove the blank line"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None or not line.is_blank or not line.eol:
            return ()
        return (delete_line(line),)
