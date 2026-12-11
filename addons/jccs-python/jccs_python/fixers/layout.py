"""
    Layout fixers of the Python addon (plan 23, section 6): whitespace, blank lines, indentation, continuation lines,
    comments, quotes and trailing commas. Each one analyses the file again (`FixContext.unit` is None for an addon
    language), runs the detection of `jccs_python.primitives.layout` with the parameters of the check, and returns the
    edits of the issue found at the place of the diagnostic. They change layout only, so the rules declare them
    `safe`, and the verifier of the frontend proves every application (PYTHON-19).
"""
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.primitives import ArgumentSpec
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.layout import (BlankLines, Comments, Continuation, FileLayout, Indentation, Issue, Spacing, TrailingCommas,
                                           blank_lines_issues, comments_issues, continuation_issues, reindent_edits, spacing_issues,
                                           trailing_commas_issues, with_defaults)
from jccs_python.tokens import PythonToken


__all__ = [
    "FixBlankLines",
    "FixComment",
    "FixContinuation",
    "FixDocstringBlankLines",
    "FixSpacing",
    "LAYOUT_FIXERS",
    "Reindent",
    "RemoveTrailingComma",
    "TripleDoubleQuotes",
    "file_layout",
]


# Language of every fixer of this module.
LANGUAGE: str = "python"

# Prefix and delimiter of a string literal.
STRING_PATTERN: re.Pattern[str] = re.compile(r"(?i)([a-z]*)('''|\"\"\"|'|\")")

# Triple double quotes.
TRIPLE_DOUBLE: str = '"""'

# A line holding only whitespace.
BLANK_PATTERN: re.Pattern[str] = re.compile(r"[ \t\f\v]*")


def file_layout(context: FixContext) -> FileLayout:
    """
        Layout of the file of a fix, analysed again by the frontend with the running interpreter as target (docstring
        flags included; never raises).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        FileLayout
            The layout.
    """
    unit: Any = PythonFrontend().analyse(context.source, {})
    return FileLayout(context.source.text, unit.tokens)


def api_edits(edits: Sequence[Any]) -> tuple[Edit, ...]:
    """
        Edits of the API from the edits of a detection.

        Parameters
        ----------
        edits : Sequence[Any]
            (start, end, replacement) edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    return tuple(Edit(edit[0], edit[1], edit[2]) for edit in edits)


def edits_at(context: FixContext, detect: Callable[[FileLayout, Mapping[str, Any]], list[Issue]], specs: Sequence[ArgumentSpec]) -> tuple[Edit, ...]:
    """
        Edits of the issue a detection finds at the place of the diagnostic.

        Parameters
        ----------
        context : FixContext
            The fix context.
        detect : Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
            The detection of the primitive.
        specs : Sequence[ArgumentSpec]
            Parameters of the primitive (for the defaults).

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or nothing when no fixable issue is there.
    """
    location: Any = context.diagnostic.location
    layout: FileLayout = file_layout(context)
    for issue in detect(layout, with_defaults(context.parameters, specs)):
        if issue.line == location.line and issue.column == location.column and issue.edits:
            return api_edits(issue.edits)
    return ()


class DetectionFixer(Fixer):
    """
        Fixer that applies the edits a layout detection attaches to its issues.
        (Fixer)

        Attributes
        ----------
        languages : tuple[str, ...]
            `python` only.
        detect : Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
            The detection.
        specs : Sequence[ArgumentSpec]
            Parameters of its primitive.
    """

    languages = (LANGUAGE,)
    detect: Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
    specs: Sequence[ArgumentSpec] = ()

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the issue at the place of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing can be fixed).
        """
        return edits_at(context, type(self).detect, self.specs)


class FixSpacing(DetectionFixer):
    """
        Fix the whitespace of every `python:spacing` aspect.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_spacing`.
    """

    kind = "fix_spacing"
    description = "Set the whitespace around the token as the style guide states."
    detect = staticmethod(spacing_issues)
    specs = Spacing.parameters


class FixBlankLines(DetectionFixer):
    """
        Fix the blank lines of every `python:blank_lines` aspect.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_blank_lines`.
    """

    kind = "fix_blank_lines"
    description = "Insert or remove blank lines."
    detect = staticmethod(blank_lines_issues)
    specs = BlankLines.parameters


class FixContinuation(DetectionFixer):
    """
        Fix continuation lines: indent them as the visual or hanging indent wants, remove a backslash inside brackets.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_continuation`.
    """

    kind = "fix_continuation"
    description = "Indent the continuation line, or remove the redundant backslash."
    detect = staticmethod(continuation_issues)
    specs = Continuation.parameters


class FixComment(DetectionFixer):
    """
        Fix the whitespace of comments: the gap before an inline comment, the space after `#`.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_comment`.
    """

    kind = "fix_comment"
    description = "Set the whitespace before and at the start of the comment."
    detect = staticmethod(comments_issues)
    specs = Comments.parameters


class RemoveTrailingComma(DetectionFixer):
    """
        Remove a redundant trailing comma on the line of the closing bracket.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `remove_trailing_comma`.
    """

    kind = "remove_trailing_comma"
    description = "Remove the trailing comma."
    detect = staticmethod(trailing_commas_issues)
    specs = TrailingCommas.parameters


class Reindent(Fixer):
    """
        Indent the whole file with spaces, `indent_size` per block level, as Python reads its blocks (tabs are stops
        of 8): fixes tabs, mixed indentation, sizes that are not a multiple, over-indented blocks and misplaced
        comments at once. Lines inside strings are left alone.
        (Fixer)

        Attributes
        ----------
        kind : str
            `reindent`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "reindent"
    description = "Indent the file with spaces, one level per block."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the reindentation (the same for every diagnostic, so the engine merges them).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the file is already indented so).
        """
        size: int = with_defaults(context.parameters, Indentation.parameters)["indent_size"]
        layout: FileLayout = file_layout(context)
        return api_edits(reindent_edits(layout, size))


def _string_at(layout: FileLayout, line: int, column: int) -> PythonToken | None:
    """
        String token that starts at a position, else the first string token of its line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        PythonToken | None
            The token, or None.
    """
    candidates: list[PythonToken] = [token for token in layout.tokens if token.kind == "string" and token.line <= line <= token.end_line]
    for token in candidates:
        if token.line == line and token.column == column:
            return token
    return candidates[0] if candidates else None


class TripleDoubleQuotes(Fixer):
    """
        Write a string or a docstring with triple double quotes, when its value allows it: it holds no `\"\"\"` and
        does not end with `"`. f-strings are left alone.
        (Fixer)

        Attributes
        ----------
        kind : str
            `triple_double_quotes`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "triple_double_quotes"
    description = "Write the string with triple double quotes."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the delimiters of the string at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing when the value does not allow it.
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = _string_at(layout, location.line, location.column)
        if token is None:
            return ()
        match: re.Match[str] | None = STRING_PATTERN.match(token.text)
        if match is None:
            return ()
        prefix, quote = match.group(1), match.group(2)
        if quote == TRIPLE_DOUBLE or not token.text.endswith(quote) or len(token.text) < match.end() + len(quote):
            return ()
        content: str = token.text[match.end():len(token.text) - len(quote)]
        if TRIPLE_DOUBLE in content or content.endswith('"') or (len(quote) == 1 and content.endswith("\\")):
            return ()
        return (Edit(token.offset, token.end_offset, f"{prefix}{TRIPLE_DOUBLE}{content}{TRIPLE_DOUBLE}"),)


def _blank_row(layout: FileLayout, row: int) -> bool:
    """
        Whether a physical line is blank (outside strings).

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based line.

        Returns
        ----------
        bool
            True when it is.
    """
    return 1 <= row <= layout.row_count and not layout.in_string(row) and BLANK_PATTERN.fullmatch(layout.line_text(row)) is not None


class FixDocstringBlankLines(Fixer):
    """
        Set the blank lines around a docstring: none before a function docstring (PEP 257, pydocstyle D201), and the
        number the diagnostic expects after it (none after a function docstring, D202; one after a class docstring,
        D204). Reads the `aspect` of the `python:docstrings` check and the `expected` value of the diagnostic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_docstring_blank_lines`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "fix_docstring_blank_lines"
    description = "Set the blank lines before or after the docstring."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that remove or add blank lines next to the docstring at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing changes).
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = _string_at(layout, location.line, location.column)
        if token is None or "docstring" not in token.flags:
            return ()
        aspect: Any = context.parameters.get("aspect")
        expected: Any = context.diagnostic.data.get("expected", "0")
        wanted: int = int(expected) if isinstance(expected, int) or (isinstance(expected, str) and expected.isdigit()) else 0
        if aspect == "blank_before":
            row: int = token.line - 1
            while _blank_row(layout, row):
                row -= 1
            if row == token.line - 1:
                return ()
            return (Edit(layout.row_start(row + 1), layout.row_start(token.line), ""),)
        if aspect != "blank_after":
            return ()
        first: int = token.end_line + 1
        row = first
        while _blank_row(layout, row):
            row += 1
        found: int = row - first
        if found > wanted:
            return (Edit(layout.row_start(first), layout.row_start(first + found - wanted), ""),)
        if found < wanted:
            start: int = layout.row_start(first)
            return (Edit(start, start, layout.eol * (wanted - found)),)
        return ()


# Layout fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
LAYOUT_FIXERS: tuple[Fixer, ...] = (FixSpacing(), FixBlankLines(), Reindent(), FixContinuation(), FixComment(), TripleDoubleQuotes(),
                                    RemoveTrailingComma(), FixDocstringBlankLines())
