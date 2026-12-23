"""
    Primitives of the Python addon: layout and lexical family (plan 23, section 5.2): indentation, continuation lines,
    line length, whitespace, blank lines, comments, string quotes and trailing commas.

    They read the lossless token stream only, never the syntax tree, so they run on broken files too. The checks that
    carry a pycodestyle alias follow the algorithm of pycodestyle (logical lines, muted strings, the same positions), so
    that the alias names exactly the same findings (PYTHON-09). Every detection returns `Issue`s that carry the edits of
    their fix: the fixers of `jccs_python.fixers` run the same detection again and keep the edits of the issue at the
    place of the diagnostic (plan 23, section 6).
"""
import bisect
import keyword
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_python.constants import (CLOSING_BRACKETS, COMPOUND_KEYWORDS, FSTRING_MIDDLE_KINDS, LANGUAGE, LINE_BREAK_KINDS, NAME_KINDS,
                                   NESTED_QUOTES_KEY, OPENING_BRACKETS, STRING_PREFIX_PATTERN)
from jccs_python.frontend import unit_memo
from jccs_python.tokens import PythonToken, line_starts


__all__ = [
    "PRIMITIVES",
    "BlankLines",
    "Comments",
    "Continuation",
    "Edit",
    "FileLayout",
    "Indentation",
    "Issue",
    "LineLength",
    "Quotes",
    "Spacing",
    "TrailingCommas",
    "blank_lines_issues",
    "collapse_hashes_edit",
    "comments_issues",
    "continuation_issues",
    "expand_indent",
    "indentation_issues",
    "line_length_issues",
    "quotes_issues",
    "reindent_edits",
    "requote_edits",
    "spacing_issues",
    "trailing_commas_issues",
    "unescape_quote",
    "with_defaults",
]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Token kinds that are gaps between two tokens (never part of a pycodestyle token stream).
GAP_KINDS: frozenset[str] = frozenset({"whitespace", "continuation"})

# Token kinds that start or end a line without being code (pycodestyle SKIP_TOKENS).
SKIP_KINDS: frozenset[str] = frozenset({"newline", "nl", "indent", "dedent"})

# Token kinds that carry no code (pycodestyle SKIP_COMMENTS, the fallback `unknown` standing for ERRORTOKEN).
NOT_CODE_KINDS: frozenset[str] = SKIP_KINDS | {"comment", "unknown"}

# Token kinds of an operator or a punctuator (tokenize OP).
OP_KINDS: frozenset[str] = frozenset({"operator", "punctuator"})

# Keywords after which a one-element tuple starts (the tuple of `return x,`, `yield x,`, `del x,`).
TUPLE_START_KEYWORDS: frozenset[str] = frozenset({"return", "yield", "del"})

# Token kinds that start an f-string or a t-string.
FSTRING_START_KINDS: frozenset[str] = frozenset({"fstring_start", "tstring_start"})

# Token kinds that end an f-string or a t-string.
FSTRING_END_KINDS: frozenset[str] = frozenset({"fstring_end", "tstring_end"})

# Token kinds of a string literal or of a part of one.
STRING_KINDS: frozenset[str] = frozenset({"string"}) | FSTRING_START_KINDS | FSTRING_END_KINDS | FSTRING_MIDDLE_KINDS

# Whitespace characters of pycodestyle (WHITESPACE).
WHITESPACE_CHARS: frozenset[str] = frozenset(" \t\xa0")

# Keywords of pycodestyle: the keywords and `print`, without the singletons.
SINGLETONS: frozenset[str] = frozenset({"False", "None", "True"})

# Keywords that never take a space before an operand for the unary check (pycodestyle KEYWORDS).
PYCODESTYLE_KEYWORDS: frozenset[str] = frozenset(keyword.kwlist + ["print"]) - SINGLETONS

# Operators that can be unary (pycodestyle UNARY_OPERATORS).
UNARY_OPERATORS: frozenset[str] = frozenset({">>", "**", "*", "+", "-"})

# Arithmetic operators (pycodestyle ARITHMETIC_OP).
ARITHMETIC_OPERATORS: frozenset[str] = frozenset({"**", "*", "/", "//", "+", "-", "@"})

# Operators whose surrounding whitespace is optional but must be balanced (pycodestyle WS_OPTIONAL_OPERATORS).
OPTIONAL_SPACE_OPERATORS: frozenset[str] = ARITHMETIC_OPERATORS | {"^", "&", "|", "<<", ">>", "%"}

# Operators that always take whitespace on both sides (pycodestyle WS_NEEDED_OPERATORS).
NEEDED_SPACE_OPERATORS: frozenset[str] = frozenset({
    "**=", "*=", "/=", "//=", "+=", "-=", "!=", "<", ">", "%=", "^=", "&=", "|=", "==", "<=", ">=", "<<=", ">>=", "=",
    "and", "in", "is", "or", "->", ":=",
})

# Binary operators that are written with symbols (operator_symmetry).
BINARY_OPERATORS: frozenset[str] = NEEDED_SPACE_OPERATORS - {"and", "in", "is", "or", "->"} | OPTIONAL_SPACE_OPERATORS

# Boolean and comparison keywords checked by operator_keywords (PEP 8: in, not in, is, is not, and, or, not).
OPERATOR_KEYWORDS: frozenset[str] = frozenset({"and", "or", "not", "in", "is"})

# Symbolic operators that are not binary operators for the line break checks (pycodestyle _SYMBOLIC_OPS).
SYMBOLIC_OPERATORS: frozenset[str] = frozenset("()[]{},:.;@=%~") | frozenset({"..."})

# Soft keywords that start a compound statement when the line ends with a colon.
COMPOUND_SOFT_KEYWORDS: frozenset[str] = frozenset({"match", "case"})

# Characters of an operator run in a logical line (pycodestyle OPERATOR_REGEX).
OPERATOR_PATTERN: re.Pattern[str] = re.compile(r"(?:[^,\s])(\s*)(?:[-+*/|!<=>%&^]+|:=)(\s*)")

# Whitespace inside brackets or before punctuation in a logical line (pycodestyle EXTRANEOUS_WHITESPACE_REGEX).
EXTRANEOUS_PATTERN: re.Pattern[str] = re.compile(r"[\[({][ \t]|[ \t][\]}),;:](?!=)")

# Logical lines that start a top-level definition (pycodestyle STARTSWITH_TOP_LEVEL_REGEX).
TOP_LEVEL_PATTERN: re.Pattern[str] = re.compile(r"^(async\s+def\s+|def\s+|class\s+|@)")

# Logical lines that start a function definition (pycodestyle STARTSWITH_DEF_REGEX).
DEF_PATTERN: re.Pattern[str] = re.compile(r"^(async\s+def|def)\b")

# Logical lines that are a string, as a docstring (pycodestyle DOCSTRING_REGEX).
DOCSTRING_PATTERN: re.Pattern[str] = re.compile(r"u?r?[\"']")

# A comment that is a pylint directive (Google 3.2 exempts such lines from the length limit).
PYLINT_PATTERN: re.Pattern[str] = re.compile(r"#\s*pylint\s*:")

# A word of a comment that is a URL, a path or a long flag (Google 3.2).
URL_OR_PATH_PATTERN: re.Pattern[str] = re.compile(r"\S*(?:://|/)\S*|--?[A-Za-z][\w-]*(?:=\S*)?")

# A TODO comment: its text starts with the word TODO, in any case.
TODO_PATTERN: re.Pattern[str] = re.compile(r"(?i)todo\b")

# Comment prefixes of tools and editors that are not sentences (pragmas, directives, modelines).
PRAGMA_PATTERN: re.Pattern[str] = re.compile(r"(?i)(noqa|type:|pylint|pragma|fmt:|isort:|mypy:|pyright:|ruff:|flake8|nosec|-\*-|vim?:|coding[:=]|todo\b|"
                                             r"fixme\b|xxx\b|!)")

# A JCCS directive comment body (`jccs: ignore[...]`, `jccs ignore[...]`), as the core claims it: exempt from the comment
# rules like the pragmas of the tools (plan 37, HARDEN-16).
DIRECTIVE_PATTERN: re.Pattern[str] = re.compile(r"jccs(?=[ \t]*:|[ \t]+[A-Za-z][A-Za-z-]*\[)", re.IGNORECASE)

# A decorator that marks an overload signature: `@overload`, `@typing.overload`, `@t.overload`.
OVERLOAD_PATTERN: re.Pattern[str] = re.compile(r"@[ \t]*(?:[A-Za-z_]\w*[ \t]*\.[ \t]*)*overload\b")

# A definition whose body is `...` on the same line (`def f(x: int) -> int: ...`).
STUB_BODY_PATTERN: re.Pattern[str] = re.compile(r":[ \t]*\.\.\.$")

# Text of the logical line of a `...` body written on its own line.
ELLIPSIS_BODY: str = "..."

# First word of a comment.
FIRST_WORD_PATTERN: re.Pattern[str] = re.compile(r"\S+")

# A plain lower-case word (what sentence_case reports), with an optional trailing punctuation mark.
LOWER_WORD_PATTERN: re.Pattern[str] = re.compile(r"[a-z][a-z']*[.,;:!?]?")

# Expected spacing of a block level, as pycodestyle E117 measures it: spaces, or 8 for a tab.
TAB_INDENT_AMOUNT: int = 8

# Expected spacing of a block level with spaces (pycodestyle E117).
SPACE_INDENT_AMOUNT: int = 4

# Width of a tab stop when Python reads indentation.
TAB_STOP: int = 8

# Blank lines around top-level definitions that pycodestyle assumes in its guards (top_level_lines).
TOP_LEVEL_LINES: int = 2

# Doc line length below which a lone word is an exempt URL (pycodestyle MAX_DOC_LENGTH).
DOC_URL_LENGTH: int = 72

# Slack of the URL exemption of the code line length (pycodestyle: line minus the URL shorter than max - 7).
URL_SLACK: int = 7

# Choices of the `side` parameter of python:spacing.
SIDES: tuple[str, ...] = ("both", "before", "after")


# ---------------------------------------------------------------------------
# Issues and edits
# ---------------------------------------------------------------------------

class Edit(NamedTuple):
    """
        Replacement of a span of the decoded text (the shape of `jccs_api.fixers.Edit`).
        (NamedTuple)

        Attributes
        ----------
        start : int
            0-based offset of the first replaced character.
        end : int
            0-based offset just after the replaced span (`start` to insert).
        replacement : str
            New text.
    """

    start: int
    end: int
    replacement: str


class Issue(NamedTuple):
    """
        One problem found by a detection, with the edits that fix it (empty when no mechanical fix exists).
        (NamedTuple)

        Attributes
        ----------
        line : int
            1-based line.
        column : int
            1-based column.
        detail : str
            What is wrong, for the `{detail}` placeholder.
        edits : tuple[Edit, ...]
            Edits of the fix.
        value : Any
            Measured or found value, for `{value}`.
        limit : Any
            Limit, for `{limit}`.
    """

    line: int
    column: int
    detail: str
    edits: tuple[Edit, ...] = ()
    value: Any = None
    limit: Any = None


def expand_indent(line: str) -> int:
    """
        Width of the indentation of a line, tabs expanded to the next multiple of 8 (as Python reads it).

        Parameters
        ----------
        line : str
            Physical line.

        Returns
        ----------
        int
            The width.
    """
    line = line.rstrip("\n\r")
    if "\t" not in line:
        return len(line) - len(line.lstrip())
    result: int = 0
    for char in line:
        if char == "\t":
            result = result // TAB_STOP * TAB_STOP + TAB_STOP
        elif char == " ":
            result += 1
        else:
            break
    return result


def mute_string(text: str) -> str:
    """
        A string literal with its content replaced by `x` (pycodestyle mute_string), so that patterns never match
        inside it.

        Parameters
        ----------
        text : str
            The literal, prefix and quotes included.

        Returns
        ----------
        str
            The muted literal, of the same length.
    """
    if not text or text[-1] not in "'\"":
        return text
    start: int = text.index(text[-1]) + 1
    end: int = len(text) - 1
    if text[-3:] in ('"""', "'''"):
        start += 2
        end -= 2
    if end < start:
        return text
    return text[:start] + "x" * (end - start) + text[end:]


# ---------------------------------------------------------------------------
# File layout: physical and logical lines
# ---------------------------------------------------------------------------

class LogicalLine(NamedTuple):
    """
        One logical line, as pycodestyle builds it: a statement, or a comment on its own line.
        (NamedTuple)

        Attributes
        ----------
        tokens : tuple[PythonToken, ...]
            Every token of the line except the gaps (indentation and dedent markers, comments, line breaks).
        first : PythonToken
            First token that is not a line break, an indentation or a dedent marker.
        indent_level : int
            Width of the indentation of the first token.
        blank_lines : int
            Blank physical lines right before the line.
        text : str
            pycodestyle logical line: strings muted, comments removed (empty for a comment line).
        offsets : tuple[int, ...]
            Offset in `text` just after each token of `positions`.
        positions : tuple[tuple[int, int], ...]
            End position (line, 0-based column) of each token of `text`; the first entry is the start of the line.
        starts : tuple[int, ...]
            Offset in `text` where the text of each token of `members` starts.
        members : tuple[PythonToken, ...]
            The tokens that make `text`, in order.
        newline : bool
            Whether a NEWLINE token ends the line (a statement).
    """

    tokens: tuple[PythonToken, ...]
    first: PythonToken
    indent_level: int
    blank_lines: int
    text: str
    offsets: tuple[int, ...]
    positions: tuple[tuple[int, int], ...]
    starts: tuple[int, ...]
    members: tuple[PythonToken, ...]
    newline: bool

    def position(self, offset: int) -> tuple[int, int]:
        """
            Physical position (line, 0-based column) of an offset of the logical text (pycodestyle mapping).

            Parameters
            ----------
            offset : int
                Offset in `text`.

            Returns
            ----------
            tuple[int, int]
                The position.
        """
        index: int = min(bisect.bisect_left(self.offsets, offset), len(self.offsets) - 1)
        line, column = self.positions[index]
        return line, column + offset - self.offsets[index]

    def member_at(self, offset: int) -> PythonToken | None:
        """
            Token of the logical text whose text starts at or holds an offset.

            Parameters
            ----------
            offset : int
                Offset in `text`.

            Returns
            ----------
            PythonToken | None
                The token, or None.
        """
        index: int = bisect.bisect_right(self.starts, offset) - 1
        return self.members[index] if 0 <= index < len(self.members) else None

    @property
    def code(self) -> tuple[PythonToken, ...]:
        """
            Tokens of the line that are code (no comment, line break, indentation or dedent marker).

            Returns
            ----------
            tuple[PythonToken, ...]
                The tokens.
        """
        return tuple(token for token in self.tokens if token.kind not in NOT_CODE_KINDS)

    @property
    def last_row(self) -> int:
        """
            Last physical line of the logical line.

            Returns
            ----------
            int
                The line.
        """
        return self.tokens[-1].end_line


def _start(token: PythonToken) -> tuple[int, int]:
    """
        Start of a token as tokenize gives it: (line, 0-based column).

        Parameters
        ----------
        token : PythonToken
            The token.

        Returns
        ----------
        tuple[int, int]
            The position.
    """
    return token.line, token.column - 1


def _end(token: PythonToken) -> tuple[int, int]:
    """
        End of a token as tokenize gives it: (line, 0-based column just after it).

        Parameters
        ----------
        token : PythonToken
            The token.

        Returns
        ----------
        tuple[int, int]
            The position.
    """
    return token.end_line, token.end_column - 1


def _is_op(token: PythonToken | None, *texts: str) -> bool:
    """
        Whether a token is an operator or a punctuator, optionally one of some texts.

        Parameters
        ----------
        token : PythonToken | None
            The token.
        *texts : str
            Accepted texts (none: any).

        Returns
        ----------
        bool
            True when it is.
    """
    return token is not None and token.kind in OP_KINDS and (not texts or token.text in texts)


class FileLayout:
    """
        Physical lines, logical lines and per-line facts of one Python file, computed once per detection.

        Attributes
        ----------
        text : str
            Decoded text.
        tokens : tuple[PythonToken, ...]
            Lossless token stream.
        starts : tuple[int, ...]
            Offsets where the physical lines start.
        stream : tuple[PythonToken, ...]
            Tokens without the gaps (whitespace and backslash continuations).
    """

    def __init__(self, text: str, tokens: Sequence[PythonToken]) -> None:
        """
            Prepare the layout of a file.

            Parameters
            ----------
            text : str
                Decoded text.
            tokens : Sequence[PythonToken]
                Its tokens.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = text
        self.tokens: tuple[PythonToken, ...] = tuple(tokens)
        self.starts: tuple[int, ...] = line_starts(text)
        self.stream: tuple[PythonToken, ...] = tuple(token for token in self.tokens if token.kind not in GAP_KINDS)
        self._logical: tuple[LogicalLine, ...] | None = None
        self._string_rows: tuple[frozenset[int], frozenset[int]] | None = None
        self._eol: str | None = None
        self._indent_chars: tuple[dict[int, int], list[str | None]] | None = None
        self._brackets: BracketInfo | None = None
        self._shared: dict[tuple[Any, ...], Any] = {}

    # -- physical lines -------------------------------------------------------

    @property
    def row_count(self) -> int:
        """
            Number of physical lines.

            Returns
            ----------
            int
                The count.
        """
        return len(self.starts)

    def row_start(self, row: int) -> int:
        """
            Offset where a physical line starts.

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            int
                The offset (the end of the text after the last line).
        """
        if row < 1:
            return 0
        return self.starts[row - 1] if row <= len(self.starts) else len(self.text)

    def line_full(self, row: int) -> str:
        """
            Text of a physical line with its line break.

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            str
                The text ("" outside the file).
        """
        if row < 1 or row > len(self.starts):
            return ""
        return self.text[self.starts[row - 1]:self.row_start(row + 1)]

    def line_text(self, row: int) -> str:
        """
            Text of a physical line without its line break.

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            str
                The text.
        """
        return self.line_full(row).rstrip("\r\n")

    def offset(self, row: int, column: int) -> int:
        """
            Offset of a (line, 0-based column) position.

            Parameters
            ----------
            row : int
                1-based line.
            column : int
                0-based column.

            Returns
            ----------
            int
                The offset.
        """
        return min(self.row_start(row) + column, len(self.text))

    @property
    def eol(self) -> str:
        """
            Line break of the file: the first one found, else `\\n`.

            Returns
            ----------
            str
                The line break.
        """
        if self._eol is None:
            match: re.Match[str] | None = re.search(r"\r\n|\r|\n", self.text)
            self._eol = match.group() if match is not None else "\n"
        return self._eol

    def indentation(self, row: int) -> str:
        """
            Leading spaces and tabs of a physical line.

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            str
                The indentation.
        """
        line: str = self.line_text(row)
        return line[:len(line) - len(line.lstrip(" \t"))]

    def _strings(self) -> tuple[frozenset[int], frozenset[int]]:
        """
            Lines that start inside a string literal, and lines that pycodestyle checks as part of a multi-line string.

            Returns
            ----------
            tuple[frozenset[int], frozenset[int]]
                (lines whose start is inside a string token, lines of a multi-line string except its last line).
        """
        if self._string_rows is None:
            inside: set[int] = set()
            multiline: set[int] = set()
            fstring_rows: list[int] = []
            for token in self.tokens:
                if token.kind in FSTRING_START_KINDS:
                    fstring_rows.append(token.line)
                if token.end_line > token.line and token.kind in STRING_KINDS:
                    inside.update(range(token.line + 1, token.end_line + 1))
                if token.kind == "string" and token.end_line > token.line:
                    multiline.update(range(token.line, token.end_line))
                elif token.kind in FSTRING_END_KINDS and fstring_rows:
                    first: int = fstring_rows.pop()
                    multiline.update(range(first, token.line))
            self._string_rows = frozenset(inside), frozenset(multiline)
        return self._string_rows

    def in_string(self, row: int) -> bool:
        """
            Whether a physical line starts inside a string literal (its indentation is part of the value).

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            bool
                True when it does.
        """
        return row in self._strings()[0]

    def multiline(self, row: int) -> bool:
        """
            Whether pycodestyle checks a physical line as a line of a multi-line string (every line but the last).

            Parameters
            ----------
            row : int
                1-based line.

            Returns
            ----------
            bool
                True when it does.
        """
        return row in self._strings()[1]

    # -- logical lines --------------------------------------------------------

    @property
    def logical(self) -> tuple[LogicalLine, ...]:
        """
            Logical lines of the file, as pycodestyle builds them.

            Returns
            ----------
            tuple[LogicalLine, ...]
                The lines, in order.
        """
        if self._logical is None:
            self._logical = tuple(self._build_logical())
        return self._logical

    def _build_logical(self) -> Iterator[LogicalLine]:
        """
            Cut the token stream into logical lines (pycodestyle check_all).

            Returns
            ----------
            Iterator[LogicalLine]
                The lines.
        """
        current: list[PythonToken] = []
        parens: int = 0
        blanks: int = 0
        for token in self.stream:
            current.append(token)
            kind: str = token.kind
            if kind in OP_KINDS:
                if token.text in OPENING_BRACKETS:
                    parens += 1
                elif token.text in CLOSING_BRACKETS:
                    parens -= 1
            elif not parens and kind in LINE_BREAK_KINDS:
                if kind == "newline":
                    line: LogicalLine | None = self._logical_line(current, blanks, True)
                elif len(current) == 1:
                    blanks += 1
                    current = []
                    continue
                else:
                    line = self._logical_line(current, blanks, False)
                if line is None:
                    continue
                yield line
                blanks = 0
                current = []
        if current:
            line = self._logical_line(current, blanks, False)
            if line is not None:
                yield line

    def _logical_line(self, tokens: Sequence[PythonToken], blanks: int, newline: bool) -> LogicalLine | None:
        """
            Build one logical line (pycodestyle build_tokens_line).

            Parameters
            ----------
            tokens : Sequence[PythonToken]
                Its tokens.
            blanks : int
                Blank lines before it.
            newline : bool
                Whether a NEWLINE token ends it.

            Returns
            ----------
            LogicalLine | None
                The line, or None when it holds no token but markers.
        """
        parts: list[str] = []
        offsets: list[int] = []
        positions: list[tuple[int, int]] = []
        starts: list[int] = []
        members: list[PythonToken] = []
        first: PythonToken | None = None
        length: int = 0
        previous: tuple[int, int] | None = None
        source: str = self.text
        rows: tuple[int, ...] = self.starts
        row_count: int = len(rows)
        for token in tokens:
            kind: str = token.kind
            if kind in SKIP_KINDS:
                continue
            if first is None:
                first = token
                offsets.append(0)
                positions.append(_start(token))
            if kind == "comment":
                continue
            text: str = token.text
            if kind == "string":
                text = mute_string(text)
            elif kind in FSTRING_MIDDLE_KINDS:
                text = "x" * len(text)
            prefix: str = ""
            if previous is not None:
                row: int = token.line
                column: int = token.column - 1
                if previous[0] != row:
                    previous_char: str = ""
                    if 1 <= previous[0] <= row_count and previous[1] > 0:
                        line_start: int = rows[previous[0] - 1]
                        line_stop: int = rows[previous[0]] if previous[0] < row_count else len(source)
                        if line_start + previous[1] <= line_stop:
                            previous_char = source[line_start + previous[1] - 1]
                    if previous_char == "," or (previous_char not in "{[(" and text not in "}])"):
                        prefix = " "
                elif previous[1] != column and 1 <= row <= row_count:
                    line_start = rows[row - 1]
                    line_stop = rows[row] if row < row_count else len(source)
                    prefix = source[line_start:line_stop][previous[1]:column]
            starts.append(length + len(prefix))
            members.append(token)
            parts.append(prefix + text)
            length += len(prefix) + len(text)
            offsets.append(length)
            previous = (token.end_line, token.end_column - 1)
            positions.append(previous)
        if first is None:
            return None
        indent_level: int = expand_indent(self.line_full(first.line)[:first.column - 1])
        return LogicalLine(tuple(tokens), first, indent_level, blanks, "".join(parts), tuple(offsets), tuple(positions), tuple(starts),
                           tuple(members), newline)

    # -- shared results -------------------------------------------------------

    def shared(self, key: tuple[Any, ...], build: Callable[[], Any]) -> Any:
        """
            Result of a detection step built once per layout and shared by every check that needs it (plan 26,
            SPEED-01). The result is shared: never mutate it.

            Parameters
            ----------
            key : tuple[Any, ...]
                Name of the step and every parameter it depends on.
            build : Callable[[], Any]
                Builds the result.

            Returns
            ----------
            Any
                The result.
        """
        if key not in self._shared:
            self._shared[key] = build()
        return self._shared[key]

    # -- indentation characters -----------------------------------------------

    def indent_chars(self) -> tuple[dict[int, int], list[str | None]]:
        """
            pycodestyle E101 findings and the indentation character after each physical line: the first character of
            the first indented line, replaced by the first character of each line reported by E101.

            Returns
            ----------
            tuple[dict[int, int], list[str | None]]
                (0-based offset of the first mixed character by line, indentation character after each line, index 0
                unused). Built once per layout and shared: never mutate it.
        """
        if self._indent_chars is not None:
            return self._indent_chars
        current: str | None = None
        mixed: dict[int, int] = {}
        after: list[str | None] = [None] * (self.row_count + 1)
        for row in range(1, self.row_count + 1):
            line: str = self.line_full(row)
            if current is None and line[:1] in WHITESPACE_CHARS:
                current = line[0]
            indent: str = line[:len(line) - len(line.lstrip(" \t"))]
            for offset, char in enumerate(indent):
                if char != current:
                    mixed[row] = offset
                    current = line[0]
                    break
            after[row] = current
        self._indent_chars = mixed, after
        return self._indent_chars


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def with_defaults(parameters: Mapping[str, Any], specs: Sequence[ArgumentSpec]) -> dict[str, Any]:
    """
        Parameters of a check with the defaults of a primitive for the keys it does not set.

        Parameters
        ----------
        parameters : Mapping[str, Any]
            Bound values of the check (possibly partial).
        specs : Sequence[ArgumentSpec]
            Parameters of the primitive.

        Returns
        ----------
        dict[str, Any]
            The complete values.
    """
    values: dict[str, Any] = {spec.name: spec.default for spec in specs}
    values.update({key: value for key, value in parameters.items() if value is not None})
    return values


def _gap_before(layout: FileLayout, token: PythonToken) -> PythonToken | None:
    """
        Whitespace token right before a token, on the same line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The token.

        Returns
        ----------
        PythonToken | None
            The whitespace token, or None.
    """
    index: int = token.index - 1
    if index >= 0:
        gap: PythonToken = layout.tokens[index]
        if gap.kind == "whitespace" and gap.line == token.line:
            return gap
    return None


def _gap_after(layout: FileLayout, token: PythonToken) -> PythonToken | None:
    """
        Whitespace token right after a token, on the same line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The token.

        Returns
        ----------
        PythonToken | None
            The whitespace token, or None.
    """
    index: int = token.index + 1
    if index < len(layout.tokens):
        gap: PythonToken = layout.tokens[index]
        if gap.kind == "whitespace" and gap.end_line == token.end_line:
            return gap
    return None


def _neighbour(layout: FileLayout, token: PythonToken, step: int) -> PythonToken | None:
    """
        Closest token before or after a token that is not a gap.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The token.
        step : int
            -1 for the previous token, 1 for the next one.

        Returns
        ----------
        PythonToken | None
            The token, or None at the edge of the file.
    """
    index: int = token.index + step
    while 0 <= index < len(layout.tokens):
        candidate: PythonToken = layout.tokens[index]
        if candidate.kind not in GAP_KINDS:
            return candidate
        index += step
    return None


def _space_edit(layout: FileLayout, left: PythonToken, right: PythonToken, replacement: str) -> tuple[Edit, ...]:
    """
        Edit that sets the text between two tokens of the same line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        left : PythonToken
            Token before the gap.
        right : PythonToken
            Token after the gap.
        replacement : str
            New gap.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or nothing when the gap already holds it or is not whitespace on one line.
    """
    start: int = left.end_offset
    end: int = right.offset
    if end < start or left.end_line != right.line:
        return ()
    current: str = layout.text[start:end]
    if current == replacement or current.strip(" \t\f\v\xa0"):
        return ()
    return (Edit(start, end, replacement),)


def _issue(token_or_position: PythonToken | tuple[int, int], detail: str, edits: tuple[Edit, ...] = (), value: Any = None, limit: Any = None) -> Issue:
    """
        Issue at a token or at a (line, 0-based column) position.

        Parameters
        ----------
        token_or_position : PythonToken | tuple[int, int]
            Where it is.
        detail : str
            What is wrong.
        edits : tuple[Edit, ...]
            Edits of the fix.
        value : Any
            Found value.
        limit : Any
            Limit.

        Returns
        ----------
        Issue
            The issue.
    """
    if isinstance(token_or_position, PythonToken):
        return Issue(token_or_position.line, token_or_position.column, detail, edits, value, limit)
    return Issue(token_or_position[0], token_or_position[1] + 1, detail, edits, value, limit)


# Bracket stack entries of `bracket_info` that count in the bracket depth (brackets and f-string replacement fields).
DEPTH_ENTRIES: frozenset[str] = OPENING_BRACKETS | {"f{"}


class BracketInfo(NamedTuple):
    """
        Matching bracket pairs and the role of every colon of a file.
        (NamedTuple)

        Attributes
        ----------
        pairs : dict[int, int]
            Index of the closing token by index of the opening token (token indexes of the stream).
        depth : dict[int, int]
            Bracket depth before each token, by token index.
        colons : dict[int, str]
            Role of each `:` punctuator by token index: `slice`, `format`, `lambda`, `dict`, `paren`, `statement`.
        field_braces : frozenset[int]
            Indexes of the braces that delimit an f-string replacement field.
    """

    pairs: dict[int, int]
    depth: dict[int, int]
    colons: dict[int, str]
    field_braces: frozenset[int]


def bracket_info(layout: FileLayout) -> BracketInfo:
    """
        Match the brackets of a file and give each colon its role.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        BracketInfo
            The facts, built once per layout and shared: never mutate them.
    """
    if layout._brackets is None:
        layout._brackets = _build_bracket_info(layout)
    return layout._brackets


def _build_bracket_info(layout: FileLayout) -> BracketInfo:
    """
        Match the brackets of a file and give each colon its role (`bracket_info` without the memo).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        BracketInfo
            The facts.
    """
    pairs: dict[int, int] = {}
    depths: dict[int, int] = {}
    colons: dict[int, str] = {}
    fields: set[int] = set()
    stack: list[tuple[str, int]] = []
    depth: int = 0
    for token in layout.stream:
        depths[token.index] = depth
        kind: str = token.kind
        top: str = stack[-1][0] if stack else ""
        if kind in FSTRING_START_KINDS:
            stack.append(("f", token.index))
        elif kind in FSTRING_END_KINDS:
            while stack and stack[-1][0] != "f":
                if stack.pop()[0] in DEPTH_ENTRIES:
                    depth -= 1
            if stack:
                stack.pop()
        elif kind == "keyword" and token.text == "lambda":
            stack.append(("l", token.index))
        elif kind == "newline":
            stack.clear()
            depth = 0
        elif kind in OP_KINDS:
            text: str = token.text
            if text in OPENING_BRACKETS:
                depth += 1
                if text == "{" and top == "f":
                    stack.append(("f{", token.index))
                    fields.add(token.index)
                else:
                    stack.append((text, token.index))
            elif text in CLOSING_BRACKETS:
                while stack and stack[-1][0] not in OPENING_BRACKETS and stack[-1][0] != "f{" and stack[-1][0] != "f":
                    stack.pop()
                if stack and stack[-1][0] != "f":
                    opener: tuple[str, int] = stack.pop()
                    depth -= 1
                    pairs[opener[1]] = token.index
                    if opener[0] == "f{":
                        fields.add(token.index)
            elif text == ":":
                if top == "l":
                    colons[token.index] = "lambda"
                    stack.pop()
                elif top == "[":
                    colons[token.index] = "slice"
                elif top == "f{":
                    colons[token.index] = "format"
                elif top == "{":
                    colons[token.index] = "dict"
                elif top == "(":
                    colons[token.index] = "paren"
                else:
                    colons[token.index] = "statement"
    return BracketInfo(pairs, depths, colons, frozenset(fields))


# ---------------------------------------------------------------------------
# python:indentation
# ---------------------------------------------------------------------------

def indentation_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Indentation problems of one aspect (pycodestyle W191, E101, E111, E114 to E117).

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect` and `indent_size`.

        Returns
        ----------
        list[Issue]
            The issues; their fix is the whole-file reindentation (`reindent_edits`).
    """
    aspect: str = parameters["aspect"]
    size: int = parameters["indent_size"]
    issues: list[Issue] = []
    mixed, chars = layout.indent_chars()
    if aspect == "tabs":
        for row in range(1, layout.row_count + 1):
            indent: str = layout.indentation(row)
            if "\t" in indent:
                issues.append(Issue(row, indent.index("\t") + 1, "indentation contains tabs"))
        return issues
    if aspect == "mixed":
        return [Issue(row, offset + 1, "indentation contains mixed spaces and tabs") for row, offset in sorted(mixed.items())]
    previous_text: str = ""
    previous_level: int = 0
    for line in layout.logical:
        level: int = line.indent_level
        comment: bool = not line.text
        indent_char: str | None = chars[min(line.last_row, layout.row_count)] if layout.row_count else None
        expect: bool = previous_text.endswith(":")
        where: tuple[int, int] = _start(line.first)
        suffix: str = " (comment)" if comment else ""
        if aspect == ("comment_multiple" if comment else "multiple") and level % size:
            issues.append(_issue(where, f"indentation is not a multiple of {size}{suffix}", value=level, limit=size))
        if comment and aspect == "comment_expected" and expect and level <= previous_level:
            issues.append(_issue(where, "expected an indented block (comment)", value=level))
        if comment and aspect == "comment_unexpected" and not expect and level > previous_level:
            issues.append(_issue(where, "unexpected indentation (comment)", value=level))
        if aspect == "over_indented" and expect:
            amount: int = TAB_INDENT_AMOUNT if indent_char == "\t" else SPACE_INDENT_AMOUNT
            if level > previous_level + amount:
                issues.append(_issue(where, f"over-indented{suffix}", value=level, limit=previous_level + amount))
        if line.text:
            previous_level = level
            previous_text = line.text
    return issues


def reindent_edits(layout: FileLayout, size: int) -> tuple[Edit, ...]:
    """
        Edits that indent the whole file with `size` spaces per block level, as Python reads the blocks: every
        statement at its block depth, continuation lines moved with their statement, comments on the closest level,
        lines inside strings and blank lines left alone.

        Parameters
        ----------
        layout : FileLayout
            The file.
        size : int
            Spaces per level.

        Returns
        ----------
        tuple[Edit, ...]
            One edit per line whose indentation changes.
    """
    new_indent: dict[int, int] = {}
    depth: int = 0
    levels: list[tuple[int, int]] = []
    lines: tuple[LogicalLine, ...] = layout.logical
    previous: LogicalLine | None = None
    pending_comments: list[LogicalLine] = []

    def place_comments(following: LogicalLine | None, following_old: int, following_new: int, following_depth: int) -> None:
        """
            Give the waiting comment lines an indentation.

            Parameters
            ----------
            following : LogicalLine | None
                Next statement, or None at the end of the file.
            following_old : int
                Its old indentation.
            following_new : int
                Its new indentation.
            following_depth : int
                Its block depth.

            Returns
            ----------
            None
                Nothing.
        """
        expect: bool = previous is not None and previous.text.endswith(":")
        candidates: list[tuple[int, int]] = list(levels) or [(0, 0)]
        if following is not None:
            candidates.append((following_old, following_new))
        for comment in pending_comments:
            old: int = comment.indent_level
            if expect and previous is not None:
                if following is None or following_old <= previous.indent_level:
                    continue
                target: int = following_new
            else:
                exact: list[int] = [new for candidate_old, new in candidates if candidate_old == old]
                if exact:
                    target = exact[-1]
                elif following is not None and following_old >= old:
                    target = following_new
                else:
                    limit: int = previous.indent_level if previous is not None else 0
                    allowed: list[tuple[int, int]] = [item for item in candidates if item[0] <= max(limit, old)] or candidates
                    target = min(allowed, key=lambda item: (abs(item[0] - old), item[0]))[1]
            for row in range(comment.first.line, comment.last_row + 1):
                new_indent[row] = target
        pending_comments.clear()

    stream_depth: dict[int, int] = {}
    for token in layout.stream:
        if token.kind == "indent":
            depth += 1
        elif token.kind == "dedent":
            depth -= 1
        stream_depth[token.index] = depth
    for line in lines:
        if not line.text:
            pending_comments.append(line)
            continue
        line_depth: int = max(stream_depth.get(line.first.index, 0), 0)
        old_first: int = line.indent_level
        new_first: int = line_depth * size
        place_comments(line, old_first, new_first, line_depth)
        levels[:] = levels[:line_depth] + [(old_first, new_first)]
        delta: int = new_first - old_first
        new_indent[line.first.line] = new_first
        for row in range(line.first.line + 1, line.last_row + 1):
            if layout.in_string(row) or not layout.line_text(row).strip():
                continue
            new_indent[row] = max(expand_indent(layout.line_text(row)) + delta, 0)
        previous = line
    place_comments(None, 0, 0, 0)
    edits: list[Edit] = []
    for row, width in sorted(new_indent.items()):
        if layout.in_string(row):
            continue
        line_text: str = layout.line_text(row)
        if not line_text.strip() or "\f" in line_text[:len(line_text) - len(line_text.lstrip())]:
            continue
        old: str = layout.indentation(row)
        replacement: str = " " * width
        if old != replacement:
            start: int = layout.row_start(row)
            edits.append(Edit(start, start + len(old), replacement))
    return tuple(edits)


# ---------------------------------------------------------------------------
# python:continuation
# ---------------------------------------------------------------------------

class ContinuationError(NamedTuple):
    """
        One continuation line error of pycodestyle continued_indentation.
        (NamedTuple)

        Attributes
        ----------
        code : str
            pycodestyle code (`E121`, `E122`, `E124`, `E125`, `E126`, `E127`, `E128`, `E129`, `E131`).
        line : int
            1-based line.
        column : int
            0-based column.
        expected : int | None
            Column the line should start at (None when unknown).
    """

    code: str
    line: int
    column: int
    expected: int | None


# Messages of the continuation codes.
CONTINUATION_MESSAGES: dict[str, str] = {
    "E121": "continuation line under-indented for hanging indent",
    "E122": "continuation line missing indentation or outdented",
    "E124": "closing bracket does not match visual indentation",
    "E125": "continuation line with same indent as next logical line",
    "E126": "continuation line over-indented for hanging indent",
    "E127": "continuation line over-indented for visual indent",
    "E128": "continuation line under-indented for visual indent",
    "E129": "visually indented line with same indent as next logical line",
    "E131": "continuation line unaligned for hanging indent",
}

# pycodestyle codes of each continuation aspect.
CONTINUATION_CODES: dict[str, frozenset[str]] = {
    "missing": frozenset({"E122"}),
    "closing_bracket": frozenset({"E124"}),
    "same_as_next": frozenset({"E125"}),
    "over_visual": frozenset({"E127"}),
    "under_visual": frozenset({"E128"}),
    "unaligned_hanging": frozenset({"E131"}),
    "aligned_or_hanging": frozenset({"E121", "E122", "E127", "E128", "E131"}),
}


def continued_indentation(layout: FileLayout, line: LogicalLine, indent_char: str | None, size: int) -> list[ContinuationError]:
    """
        Continuation line errors of a logical line (the algorithm of pycodestyle continued_indentation).

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : LogicalLine
            The logical line.
        indent_char : str | None
            Indentation character of the file at the end of the line.
        size : int
            Indentation size.

        Returns
        ----------
        list[ContinuationError]
            The errors, with the column each line should start at.
    """
    tokens: tuple[PythonToken, ...] = line.tokens
    first_row: int = tokens[0].line
    nrows: int = 1 + tokens[-1].line - first_row
    if nrows == 1 or not line.text:
        return []
    errors: list[ContinuationError] = []
    indent_level: int = line.indent_level
    indent_next: bool = line.text.endswith(":")
    row: int = 0
    depth: int = 0
    valid_hangs: tuple[int, ...] = (size,) if indent_char != "\t" else (size, size * 2)
    parens: list[int] = [0] * (nrows + 1)
    rel_indent: list[int] = [0] * (nrows + 1)
    open_rows: list[list[int]] = [[0]]
    hangs: list[int | None] = [None]
    indent_chances: dict[int, Any] = {}
    last_indent: tuple[int, int] = _start(tokens[0])
    visual_indent: Any = None
    last_token_multiline: bool = False
    indent: list[int] = [last_indent[1]]
    hang: int = 0
    start: tuple[int, int] = last_indent
    physical: str = ""
    for token in tokens:
        start = _start(token)
        end: tuple[int, int] = _end(token)
        text: str = token.text
        physical = layout.line_full(token.line)
        newline: bool = row < start[0] - first_row
        if newline:
            row = start[0] - first_row
            newline = not last_token_multiline and token.kind not in LINE_BREAK_KINDS
        if newline:
            last_indent = start
            rel_indent[row] = expand_indent(physical) - indent_level
            close_bracket: bool = token.kind in OP_KINDS and text in "]})"
            hanging_indent: bool = False
            open_row: int = 0
            for open_row in reversed(open_rows[depth]):
                hang = rel_indent[row] - rel_indent[open_row]
                hanging_indent = hang in valid_hangs
                if hanging_indent:
                    break
            if hangs[depth]:
                hanging_indent = hang == hangs[depth]
            visual_indent = (not close_bracket and hang > 0 and indent_chances.get(start[1]))
            hanging_column: int = indent_level + rel_indent[open_rows[depth][-1]] + size
            if close_bracket and indent[depth]:
                if start[1] != indent[depth]:
                    errors.append(ContinuationError("E124", start[0], start[1], indent[depth]))
            elif close_bracket and not hang:
                pass
            elif indent[depth] and start[1] < indent[depth]:
                if visual_indent is not True:
                    errors.append(ContinuationError("E128", start[0], start[1], indent[depth]))
            elif hanging_indent or (indent_next and rel_indent[row] == 2 * size):
                hangs[depth] = hang
            elif visual_indent is True:
                indent[depth] = start[1]
            elif visual_indent in (text, str):
                pass
            else:
                if hang <= 0:
                    errors.append(ContinuationError("E122", start[0], start[1], indent[depth] or hanging_column))
                elif indent[depth]:
                    errors.append(ContinuationError("E127", start[0], start[1], indent[depth]))
                elif not close_bracket and hangs[depth]:
                    errors.append(ContinuationError("E131", start[0], start[1], indent_level + rel_indent[open_rows[depth][-1]] + (hangs[depth] or 0)))
                else:
                    hangs[depth] = hang
                    code: str = "E126" if hang > size else "E121"
                    errors.append(ContinuationError(code, start[0], start[1], hanging_column))
        if parens[row] and token.kind not in ("nl", "comment") and not indent[depth]:
            indent[depth] = start[1]
            indent_chances[start[1]] = True
        elif token.kind in ("string", "comment") or token.kind in FSTRING_START_KINDS:
            indent_chances[start[1]] = str
        elif not row and not depth and text in ("assert", "raise", "with"):
            indent_chances[end[1] + 1] = True
        elif not indent_chances and not row and not depth and text == "if":
            indent_chances[end[1] + 1] = True
        elif text == ":" and token.kind in OP_KINDS and physical[end[1]:].isspace():
            open_rows[depth].append(row)
        if token.kind in OP_KINDS:
            if text in OPENING_BRACKETS:
                depth += 1
                indent.append(0)
                hangs.append(None)
                if len(open_rows) == depth:
                    open_rows.append([])
                open_rows[depth].append(row)
                parens[row] += 1
            elif text in CLOSING_BRACKETS and depth > 0:
                previous_indent: int = indent.pop() or last_indent[1]
                hangs.pop()
                for level in range(depth):
                    if indent[level] > previous_indent:
                        indent[level] = 0
                for chance in list(indent_chances):
                    if chance >= previous_indent:
                        del indent_chances[chance]
                del open_rows[depth + 1:]
                depth -= 1
                if depth:
                    indent_chances[indent[depth]] = True
                for index in range(row, -1, -1):
                    if parens[index]:
                        parens[index] -= 1
                        break
            if start[1] not in indent_chances:
                indent_chances[start[1]] = text
        last_token_multiline = start[0] != end[0]
        if last_token_multiline and 0 <= end[0] - first_row < len(rel_indent):
            rel_indent[end[0] - first_row] = rel_indent[row]
    if indent_next and expand_indent(physical) == indent_level + size:
        code = "E129" if visual_indent else "E125"
        errors.append(ContinuationError(code, start[0], indent[0] + size, indent_level + 2 * size))
    return errors


def _redundant_backslashes(layout: FileLayout) -> Iterator[PythonToken]:
    """
        Backslash continuations inside brackets (pycodestyle E502).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        Iterator[PythonToken]
            The continuation tokens.
    """
    depth: int = 0
    for token in layout.tokens:
        if token.kind in OP_KINDS and token.text in OPENING_BRACKETS:
            depth += 1
        elif token.kind in OP_KINDS and token.text in CLOSING_BRACKETS:
            depth = max(depth - 1, 0)
        elif token.kind == "newline":
            depth = 0
        elif token.kind == "continuation" and depth > 0:
            yield token


def _binary_operator(kind: str | None, text: str | None) -> bool:
    """
        Whether a token is a binary operator for the line break checks (pycodestyle _is_binary_operator).

        Parameters
        ----------
        kind : str | None
            Token kind.
        text : str | None
            Token text.

        Returns
        ----------
        bool
            True when it is.
    """
    return (kind in OP_KINDS or text in ("and", "or")) and text not in SYMBOLIC_OPERATORS


def _breaks_after_operators(line: LogicalLine) -> Iterator[PythonToken]:
    """
        Binary operators followed by a line break (pycodestyle W504).

        Parameters
        ----------
        line : LogicalLine
            The logical line.

        Returns
        ----------
        Iterator[PythonToken]
            The operators.
    """
    line_break: bool = False
    unary_context: bool = True
    previous: PythonToken | None = None
    for token in line.tokens:
        if token.kind == "comment":
            continue
        if ("\n" in token.text or "\r" in token.text) and token.kind != "string":
            line_break = True
            continue
        if (previous is not None and _binary_operator(previous.kind, previous.text) and line_break and not unary_context
                and not _binary_operator(token.kind, token.text)):
            yield previous
        unary_context = token.text in "([{,;"
        line_break = False
        previous = token


def _break_before_edits(layout: FileLayout, operator: PythonToken) -> tuple[Edit, ...]:
    """
        Edits that move a binary operator from the end of its line to the start of the next one, inside brackets
        (plan 28, P-06): `(a +` then `b)` becomes `(a` then `+ b)`. Only whitespace and the operator move; the
        indentation of the next line is kept.

        Parameters
        ----------
        layout : FileLayout
            The file.
        operator : PythonToken
            The operator before the line break.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or nothing: a backslash continuation, a comment after the operator or before the next operand,
            or an operator that does not follow an operand on its line.
    """
    tokens: Sequence[PythonToken] = layout.tokens
    before: int = operator.index - 1
    while before >= 0 and tokens[before].kind == "whitespace":
        before -= 1
    if before < 0 or tokens[before].line != operator.line or tokens[before].kind in NOT_CODE_KINDS:
        return ()
    after: int = operator.index + 1
    breaks: int = 0
    while after < len(tokens) and tokens[after].kind in ("whitespace", "nl"):
        breaks += tokens[after].kind == "nl"
        after += 1
    if after >= len(tokens) or breaks != 1 or tokens[after].kind in NOT_CODE_KINDS:
        return ()
    following: PythonToken = tokens[after]
    line_end: int = layout.row_start(operator.line) + len(layout.line_text(operator.line))
    return (Edit(tokens[before].end_offset, line_end, ""), Edit(following.offset, following.offset, operator.text + " "))


def _with_managers(line: LogicalLine) -> int:
    """
        Number of context managers of a `with` statement (0 for another statement).

        Parameters
        ----------
        line : LogicalLine
            The logical line.

        Returns
        ----------
        int
            The count.
    """
    code: tuple[PythonToken, ...] = line.code
    if not code:
        return 0
    words: list[str] = [token.text for token in code[:2]]
    if words[0] != "with" and words != ["async", "with"]:
        return 0
    depth: int = 0
    count: int = 1
    for token in code:
        if token.kind in OP_KINDS and token.text in OPENING_BRACKETS:
            depth += 1
        elif token.kind in OP_KINDS and token.text in CLOSING_BRACKETS:
            depth -= 1
        elif token.kind in OP_KINDS and token.text == "," and depth == 0:
            count += 1
        elif token.kind in OP_KINDS and token.text == ":" and depth == 0:
            break
    return count


def continuation_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Continuation line problems of one aspect.

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`, `indent_size`, `with_backslash_min`.

        Returns
        ----------
        list[Issue]
            The issues, with their fix when one exists.
    """
    aspect: str = parameters["aspect"]
    size: int = parameters["indent_size"]
    issues: list[Issue] = []
    if aspect == "redundant_backslash":
        for token in _redundant_backslashes(layout):
            start: int = token.offset
            while start > 0 and layout.text[start - 1] in " \t":
                start -= 1
            issues.append(_issue(token, "the backslash is redundant between brackets", (Edit(start, token.offset + 1, ""),)))
        return issues
    if aspect == "backslash":
        minimum: int = parameters["with_backslash_min"]
        for line in layout.logical:
            if not line.text:
                continue
            exempt: bool = _with_managers(line) >= minimum
            for token in layout.tokens[line.tokens[0].index:line.tokens[-1].index + 1]:
                if token.kind == "continuation" and not exempt:
                    issues.append(_issue(token, "backslash line continuation"))
        return issues
    if aspect == "break_after_operator":
        for line in layout.logical:
            for token in _breaks_after_operators(line):
                issues.append(_issue(token, f"line break after binary operator '{token.text}'", _break_before_edits(layout, token)))
        return issues
    codes: frozenset[str] = CONTINUATION_CODES[aspect]
    for error in continuation_errors(layout, size):
        if error.code in codes:
            edits: tuple[Edit, ...] = _continuation_edits(layout, error)
            issues.append(Issue(error.line, error.column + 1, CONTINUATION_MESSAGES[error.code], edits, value=error.code))
    return issues


def continuation_errors(layout: FileLayout, size: int) -> tuple[ContinuationError, ...]:
    """
        Continuation line errors of every logical line of a file, computed once per layout and indentation size and
        shared by every aspect (plan 26, SPEED-01).

        Parameters
        ----------
        layout : FileLayout
            The file.
        size : int
            Indentation size.

        Returns
        ----------
        tuple[ContinuationError, ...]
            The errors, in file order.
    """
    return layout.shared(("continuation", size), lambda: tuple(_iter_continuation_errors(layout, size)))


def _iter_continuation_errors(layout: FileLayout, size: int) -> Iterator[ContinuationError]:
    """
        Continuation line errors of every logical line of a file (`continuation_errors` without the memo).

        Parameters
        ----------
        layout : FileLayout
            The file.
        size : int
            Indentation size.

        Returns
        ----------
        Iterator[ContinuationError]
            The errors, in file order.
    """
    _, chars = layout.indent_chars()
    for line in layout.logical:
        indent_char: str | None = chars[min(line.last_row, layout.row_count)] if layout.row_count else None
        yield from continued_indentation(layout, line, indent_char, size)


def _continuation_edits(layout: FileLayout, error: ContinuationError) -> tuple[Edit, ...]:
    """
        Fix of a continuation line error: the line re-indented to the expected column. A comment line also takes along
        the next lines of its logical line that start at its column, up to the first line that starts elsewhere:
        pycodestyle lets a comment open a visual indent at its column, so those lines were aligned on the comment and
        would be over-indented once it moves (fuzz case of plan 31, FIXQ-02).

        Parameters
        ----------
        layout : FileLayout
            The file.
        error : ContinuationError
            The error.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or nothing when the column is unknown, the line starts inside a string or is already right.
    """
    if error.expected is None or layout.in_string(error.line):
        return ()
    old: str = layout.indentation(error.line)
    replacement: str = " " * error.expected
    if old == replacement:
        return ()
    row_start: int = layout.row_start(error.line)
    edits: list[Edit] = [Edit(row_start, row_start + len(old), replacement)]
    if layout.line_full(error.line).lstrip(" \t").startswith("#"):
        last: int = next((line.tokens[-1].line for line in layout.logical if line.tokens and line.tokens[0].line <= error.line <= line.tokens[-1].line), error.line)
        for row in range(error.line + 1, last + 1):
            indentation: str = layout.indentation(row)
            if layout.in_string(row) or indentation != old or not layout.line_full(row).strip():
                break
            start: int = layout.row_start(row)
            edits.append(Edit(start, start + len(indentation), replacement))
    return tuple(edits)


# ---------------------------------------------------------------------------
# python:line_length
# ---------------------------------------------------------------------------

def _google_exempt_rows(layout: FileLayout, exempt: frozenset[str], maximum: int) -> set[int]:
    """
        Lines the Google exemptions of 3.2 lift from the limit: imports, URLs, paths and flags in comments, long
        module-level string constants without whitespace, pylint comments.

        Parameters
        ----------
        layout : FileLayout
            The file.
        exempt : frozenset[str]
            Exemptions in force.
        maximum : int
            Limit.

        Returns
        ----------
        set[int]
            The exempt lines.
    """
    rows: set[int] = set()
    for line in layout.logical:
        code: tuple[PythonToken, ...] = line.code
        span: range = range(line.tokens[0].line, line.last_row + 1)
        if "import" in exempt and code and code[0].text in ("import", "from") and any(token.text == "import" for token in code):
            rows.update(span)
        if "long_string" in exempt and code and line.indent_level == 0 and code[0].kind == "identifier":
            equals: int = next((index for index, token in enumerate(code) if _is_op(token, "=")), -1)
            value: tuple[PythonToken, ...] = tuple(token for token in code[equals + 1:] if not _is_op(token, "(", ")")) if equals > 0 else ()
            if value and all(token.kind == "string" for token in value):
                for token in value:
                    if not any(char.isspace() for char in token.text):
                        rows.update(range(token.line, token.end_line + 1))
    for token in layout.tokens:
        if token.kind != "comment":
            continue
        if "pylint_comment" in exempt and PYLINT_PATTERN.search(token.text):
            rows.add(token.line)
        if "url_or_path_comment" in exempt:
            base: int = token.column - 1
            for match in URL_OR_PATH_PATTERN.finditer(token.text):
                if base + match.end() > maximum:
                    rows.add(token.line)
                    break
    return rows


def _doc_length_issues(layout: FileLayout, maximum: int) -> list[Issue]:
    """
        Comment and docstring lines longer than the limit (pycodestyle maximum_doc_length, W505).

        Parameters
        ----------
        layout : FileLayout
            The file.
        maximum : int
            Limit.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for line in layout.logical:
        skip: bool = any(token.kind not in NOT_CODE_KINDS and token.kind != "string" for token in line.tokens)
        previous: str | None = None
        for token in line.tokens:
            if token.kind == "string" and skip:
                previous = token.kind
                continue
            if token.kind in ("string", "comment") and (previous is None or previous in SKIP_KINDS):
                physical: list[str] = [layout.line_text(row) for row in range(token.line, token.end_line + 1)]
                stop: bool = False
                for number, text in enumerate(physical):
                    if token.line + number == 1 and physical[0].startswith("#!"):
                        stop = True
                        break
                    length: int = len(text)
                    chunks: list[str] = text.split()
                    if token.kind == "comment" and len(chunks) == 2 and length - len(chunks[-1]) < DOC_URL_LENGTH:
                        continue
                    if len(chunks) == 1 and number + 1 < len(physical) and length - len(chunks[-1]) < DOC_URL_LENGTH:
                        continue
                    if length > maximum:
                        issues.append(Issue(token.line + number, maximum + 1, f"doc line too long ({length} > {maximum} characters)",
                                            value=length, limit=maximum))
                if stop:
                    break
            previous = token.kind
    return issues


def line_length_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Lines longer than the limit: code lines (pycodestyle E501 with exemptions) or comment and docstring lines
        (pycodestyle W505).

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `max`, `scope`, `exempt`.

        Returns
        ----------
        list[Issue]
            The issues (no fix: breaking a line is a human choice).
    """
    maximum: int = parameters["max"]
    if parameters["scope"] == "doc":
        return _doc_length_issues(layout, maximum)
    exempt: frozenset[str] = frozenset(parameters["exempt"] or ())
    google: set[int] = _google_exempt_rows(layout, exempt, maximum) if exempt - {"url_comment", "shebang"} else set()
    issues: list[Issue] = []
    for row in range(1, layout.row_count + 1):
        text: str = layout.line_text(row).rstrip()
        length: int = len(text)
        if length <= maximum or row in google:
            continue
        if "shebang" in exempt and row == 1 and text.startswith("#!"):
            continue
        if "url_comment" in exempt:
            chunks: list[str] = text.split()
            if ((len(chunks) == 1 and layout.multiline(row)) or (len(chunks) == 2 and chunks[0] == "#")) and length - len(chunks[-1]) < maximum - URL_SLACK:
                continue
        issues.append(Issue(row, maximum + 1, f"line too long ({length} > {maximum} characters)", value=length, limit=maximum))
    return issues


# ---------------------------------------------------------------------------
# python:spacing
# ---------------------------------------------------------------------------

def _wanted(side: str, which: str) -> bool:
    """
        Whether a side of the `side` parameter is checked.

        Parameters
        ----------
        side : str
            Value of `side`: `both`, `before` or `after`.
        which : str
            `before` or `after`.

        Returns
        ----------
        bool
            True when it is.
    """
    return side in ("both", which)


def _extraneous(layout: FileLayout, side: str, punctuation: bool, info: BracketInfo) -> list[Issue]:
    """
        Whitespace inside brackets (pycodestyle E201, E202) or before `,`, `;`, `:` (E203 with the slice exception of
        PEP 8), on the logical lines.

        Parameters
        ----------
        layout : FileLayout
            The file.
        side : str
            For brackets: `after` (after an opening bracket), `before` (before a closing one) or `both`.
        punctuation : bool
            True for the punctuation check, False for the bracket check.
        info : BracketInfo
            Bracket facts of the file.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for line in layout.logical:
        text: str = line.text
        for match in EXTRANEOUS_PATTERN.finditer(text):
            matched: str = match.group()
            char: str = matched.strip()
            found: int = match.start()
            if matched[-1].isspace():
                if punctuation or not _wanted(side, "after"):
                    continue
                opener: PythonToken | None = line.member_at(found)
                follower: PythonToken | None = line.member_at(found + 2)
                edits: tuple[Edit, ...] = _space_edit(layout, opener, follower, "") if opener is not None and follower is not None else ()
                issues.append(_issue(line.position(found + 1), f"whitespace after '{char}'", edits))
                continue
            if found > 0 and text[found - 1] == ",":
                continue
            closer: PythonToken | None = line.member_at(found + 1)
            if char in "}])":
                if punctuation or not _wanted(side, "before"):
                    continue
            else:
                if not punctuation:
                    continue
                if closer is not None and char == ":" and info.colons.get(closer.index) in ("slice", "format"):
                    continue
            before: PythonToken | None = _neighbour(layout, closer, -1) if closer is not None else None
            edits = _space_edit(layout, before, closer, "") if before is not None and closer is not None else ()
            issues.append(_issue(line.position(found), f"whitespace before '{char}'", edits))
    return issues


def _operator_runs(layout: FileLayout, side: str, tabs: bool, operators: frozenset[str], allow_alignment: bool) -> list[Issue]:
    """
        Several spaces or a tab around an operator (pycodestyle E221 to E224, on the logical lines).

        Parameters
        ----------
        layout : FileLayout
            The file.
        side : str
            `before`, `after` or `both`.
        tabs : bool
            True for tabs (E223, E224), False for several spaces (E221, E222).
        operators : frozenset[str]
            Operators checked (empty: every operator).
        allow_alignment : bool
            Whether several spaces that align an operator with the same operator on the line above or below are
            accepted.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for run in _operator_gaps(layout):
        if operators and run.operator.text not in operators:
            continue
        for which, gap, offset in (("before", run.before, run.before_offset), ("after", run.after, run.after_offset)):
            if not _wanted(side, which) or not gap:
                continue
            has_tab: bool = "\t" in gap
            if tabs != has_tab or (not tabs and len(gap) <= 1):
                continue
            if allow_alignment and which == "before" and _aligned(layout, run.operator):
                continue
            neighbour: PythonToken | None = _neighbour(layout, run.operator, -1 if which == "before" else 1)
            edits: tuple[Edit, ...] = ()
            if neighbour is not None:
                edits = _space_edit(layout, neighbour, run.operator, " ") if which == "before" else _space_edit(layout, run.operator, neighbour, " ")
            kind: str = "tab" if tabs else "multiple spaces"
            issues.append(_issue(run.line.position(offset), f"{kind} {which} operator", edits))
    return issues


class OperatorGap(NamedTuple):
    """
        Whitespace around one operator of a logical line (a match of `OPERATOR_PATTERN`).
        (NamedTuple)

        Attributes
        ----------
        line : LogicalLine
            The logical line.
        operator : PythonToken
            The operator token.
        before : str
            Whitespace before the operator.
        after : str
            Whitespace after the operator.
        before_offset : int
            Offset of the whitespace before, in the logical line text.
        after_offset : int
            Offset of the whitespace after, in the logical line text.
    """

    line: LogicalLine
    operator: PythonToken
    before: str
    after: str
    before_offset: int
    after_offset: int


def _operator_gaps(layout: FileLayout) -> tuple[OperatorGap, ...]:
    """
        Whitespace around every operator of the logical lines, computed once per layout and shared by the operator
        aspects.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        tuple[OperatorGap, ...]
            The gaps, in file order (operators that are not a token of the line left out).
    """
    return layout.shared(("operator_gaps",), lambda: tuple(_iter_operator_gaps(layout)))


def _iter_operator_gaps(layout: FileLayout) -> Iterator[OperatorGap]:
    """
        Whitespace around every operator of the logical lines (`_operator_gaps` without the memo).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        Iterator[OperatorGap]
            The gaps, in file order.
    """
    for line in layout.logical:
        for match in OPERATOR_PATTERN.finditer(line.text):
            operator: PythonToken | None = line.member_at(match.end(1))
            if operator is not None:
                yield OperatorGap(line, operator, match.group(1), match.group(2), match.start(1), match.start(2))


def _aligned(layout: FileLayout, operator: PythonToken) -> bool:
    """
        Whether an operator lines up with the same operator on the line above or below.

        Parameters
        ----------
        layout : FileLayout
            The file.
        operator : PythonToken
            The operator.

        Returns
        ----------
        bool
            True when it does.
    """
    for row in (operator.line - 1, operator.line + 1):
        text: str = layout.line_text(row)
        start: int = operator.column - 1
        if text[start:start + len(operator.text)] == operator.text and (start == 0 or text[start - 1] == " "):
            return True
    return False


def _missing_around_operator(layout: FileLayout, operators: frozenset[str]) -> list[Issue]:
    """
        Operators without the whitespace they need (pycodestyle E225 of missing_whitespace).

        Parameters
        ----------
        layout : FileLayout
            The file.
        operators : frozenset[str]
            Operators checked (empty: every operator).

        Returns
        ----------
        list[Issue]
            The issues; the fix inserts one space at the reported place.
    """
    issues: list[Issue] = []

    def report(position: tuple[int, int], operator: str, token: PythonToken | None = None) -> None:
        """
            Add an issue at a position; its fix inserts a space there, and also after the operator when the issue is
            on its left side and its right side lacks a space too (one fix then removes the finding).

            Parameters
            ----------
            position : tuple[int, int]
                (line, 0-based column).
            operator : str
                The operator.
            token : PythonToken | None
                The operator token, when the issue is on its left side.

            Returns
            ----------
            None
                Nothing.
        """
        if operators and operator not in operators:
            return
        offset: int = layout.offset(position[0], position[1])
        edits: list[Edit] = [Edit(offset, offset, " ")]
        if token is not None:
            following: PythonToken | None = _neighbour(layout, token, 1)
            if following is not None and following.offset == token.end_offset and following.kind not in NOT_CODE_KINDS:
                edits.append(Edit(token.end_offset, token.end_offset, " "))
        issues.append(_issue(position, f"missing whitespace around operator '{operator}'", tuple(edits)))

    for line in layout.logical:
        need_space: Any = False
        need_operator: str = ""
        previous_kind: str = "operator"
        previous_text: str | None = None
        previous_end: tuple[int, int] | None = None
        braces: list[str] = []
        for token in line.tokens:
            kind: str = token.kind
            text: str = token.text
            start: tuple[int, int] = _start(token)
            end: tuple[int, int] = _end(token)
            if kind in OP_KINDS and text in OPENING_BRACKETS:
                braces.append(text)
            elif kind in FSTRING_START_KINDS:
                braces.append("f")
            elif kind == "keyword" and text == "lambda":
                braces.append("l")
            elif braces:
                if kind in OP_KINDS and text in CLOSING_BRACKETS:
                    braces.pop()
                elif kind in FSTRING_END_KINDS:
                    braces.pop()
                elif braces[-1] == "l" and kind in OP_KINDS and text == ":":
                    braces.pop()
            if kind in NOT_CODE_KINDS:
                continue
            if need_space:
                if start != previous_end:
                    if need_space is not True and not need_space[1]:
                        report(need_space[0], need_operator)
                    need_space = False
                elif (previous_text == "/" and text in (",", ")", ":")) or (previous_text == ")" and text == ":"):
                    pass
                else:
                    if need_space is True or need_space[1]:
                        if previous_end is not None:
                            report(previous_end, need_operator)
                    need_space = False
            elif (kind in OP_KINDS or kind in NAME_KINDS) and previous_end is not None:
                if text == "=" and (braces[-1:] == ["l"] or braces[-1:] == ["("] or braces[-2:] == ["f", "{"]):
                    pass
                elif text in NEEDED_SPACE_OPERATORS:
                    need_space = True
                    need_operator = text
                elif text in UNARY_OPERATORS:
                    if (previous_kind in OP_KINDS and previous_text is not None and previous_text in "}])") or (
                            previous_kind not in OP_KINDS and previous_text not in PYCODESTYLE_KEYWORDS
                            and not keyword.issoftkeyword(previous_text or "")):
                        need_space = None
                elif text in OPTIONAL_SPACE_OPERATORS:
                    need_space = None
                if need_space is None:
                    need_space = (previous_end, start != previous_end)
                    need_operator = text
                elif need_space and start == previous_end:
                    report(previous_end, text, token)
                    need_space = False
            previous_kind = kind
            previous_text = text
            previous_end = end
    return issues


def _before_call_paren(layout: FileLayout) -> list[Issue]:
    """
        Whitespace before the parenthesis of a call or the bracket of a subscript (pycodestyle E211).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for line in layout.logical:
        tokens: tuple[PythonToken, ...] = line.tokens
        for index in range(1, len(tokens)):
            token: PythonToken = tokens[index]
            previous: PythonToken = tokens[index - 1]
            if not (_is_op(token) and token.text in "([" and _start(token) != _end(previous)):
                continue
            if not (previous.kind in NAME_KINDS or previous.text in "}])"):
                continue
            if index >= 2 and tokens[index - 2].text == "class":
                continue
            if keyword.iskeyword(previous.text) or (previous.text != "type" and keyword.issoftkeyword(previous.text)):
                continue
            issues.append(_issue(_end(previous), f"whitespace before '{token.text}'", _space_edit(layout, previous, token, "")))
    return issues


def _parameter_equals(layout: FileLayout, annotated: bool) -> list[Issue]:
    """
        Spaces around the `=` of a keyword argument or a default value (pycodestyle E251), or missing spaces around
        the `=` of an annotated parameter (E252). Both are found in one pass, shared by the two aspects.

        Parameters
        ----------
        layout : FileLayout
            The file.
        annotated : bool
            True for E252, False for E251.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    both: tuple[tuple[Issue, ...], tuple[Issue, ...]] = layout.shared(("parameter_equals",), lambda: _parameter_equals_both(layout))
    return list(both[1] if annotated else both[0])


def _parameter_equals_both(layout: FileLayout) -> tuple[tuple[Issue, ...], tuple[Issue, ...]]:
    """
        Issues of `_parameter_equals`, for E251 and E252 at once.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        tuple[tuple[Issue, ...], tuple[Issue, ...]]
            The E251 issues, then the E252 issues.
    """
    keyword_issues: list[Issue] = []
    annotated_issues: list[Issue] = []
    for line in layout.logical:
        parens: int = 0
        no_space: bool = False
        require_space: bool = False
        previous_end: tuple[int, int] | None = None
        previous: PythonToken | None = None
        equals: PythonToken | None = None
        annotated_argument: bool = False
        in_def: bool = bool(DEF_PATTERN.match(line.text))
        for token in line.tokens:
            if token.kind == "nl":
                continue
            start: tuple[int, int] = _start(token)
            if no_space:
                no_space = False
                if start != previous_end and equals is not None and previous_end is not None:
                    keyword_issues.append(_issue(previous_end, "unexpected spaces around keyword / parameter equals", _space_edit(layout, equals, token, "")))
            if require_space:
                require_space = False
                if start == previous_end and previous_end is not None:
                    offset: int = layout.offset(*previous_end)
                    annotated_issues.append(_issue(previous_end, "missing whitespace around parameter equals", (Edit(offset, offset, " "),)))
            if token.kind in OP_KINDS:
                text: str = token.text
                if text in "([":
                    parens += 1
                elif text in ")]":
                    parens -= 1
                elif in_def and text == ":" and parens == 1:
                    annotated_argument = True
                elif parens == 1 and text == ",":
                    annotated_argument = False
                elif parens and text == "=":
                    if annotated_argument and parens == 1:
                        require_space = True
                        if start == previous_end and previous_end is not None:
                            offset = layout.offset(*previous_end)
                            annotated_issues.append(_issue(previous_end, "missing whitespace around parameter equals", (Edit(offset, offset, " "),)))
                    else:
                        no_space = True
                        equals = token
                        if start != previous_end and previous_end is not None and previous is not None:
                            keyword_issues.append(_issue(previous_end, "unexpected spaces around keyword / parameter equals", _space_edit(layout, previous, token, "")))
                if not parens:
                    annotated_argument = False
            previous_end = _end(token)
            previous = token
    return tuple(keyword_issues), tuple(annotated_issues)


def _after_punctuation(layout: FileLayout, info: BracketInfo) -> list[Issue]:
    """
        Missing whitespace after a comma, a semicolon or a colon (Google 3.6), except at the end of a line, before a
        closing bracket after a comma, in a slice and in an f-string format specification.

        Parameters
        ----------
        layout : FileLayout
            The file.
        info : BracketInfo
            Bracket facts.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for token in layout.stream:
        if not _is_op(token, ",", ";", ":"):
            continue
        if token.text == ":" and info.colons.get(token.index) in ("slice", "format"):
            continue
        following: PythonToken | None = _neighbour(layout, token, 1)
        if following is None or following.offset != token.end_offset or following.kind in NOT_CODE_KINDS:
            continue
        if token.text == "," and _is_op(following) and following.text in CLOSING_BRACKETS:
            continue
        if token.text == ":" and _is_op(following, "="):
            continue
        issues.append(_issue(token, f"missing whitespace after '{token.text}'", (Edit(token.end_offset, token.end_offset, " "),)))
    return issues


def _single_space(layout: FileLayout, token: PythonToken, check_before: bool, check_after: bool, label: str) -> Iterator[Issue]:
    """
        Exactly one space before and after a token, when a token of the same line is on that side.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The token.
        check_before : bool
            Whether the space before is checked.
        check_after : bool
            Whether the space after is checked.
        label : str
            Name of the token in the detail.

        Returns
        ----------
        Iterator[Issue]
            At most one issue, with the edits of both sides.
    """
    edits: list[Edit] = []
    problems: list[str] = []
    for which, active, step in (("before", check_before, -1), ("after", check_after, 1)):
        if not active:
            continue
        other: PythonToken | None = _neighbour(layout, token, step)
        if other is None or other.kind in NOT_CODE_KINDS or (other.line != token.line if step < 0 else other.line != token.end_line):
            continue
        left, right = (other, token) if step < 0 else (token, other)
        gap: str = layout.text[left.end_offset:right.offset]
        if gap != " ":
            problems.append(which)
            edits.extend(_space_edit(layout, left, right, " "))
    if problems:
        yield _issue(token, f"use exactly one space {' and '.join(problems)} {label}", tuple(edits))


def _operator_keywords(layout: FileLayout) -> list[Issue]:
    """
        The keyword operators `in`, `is`, `and`, `or`, `not` surrounded by exactly one space (PEP 8, Other
        Recommendations); `not` may follow an opening bracket, and the `in` of a `for` is not an operator.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    for line in layout.logical:
        pending_for: list[int] = []
        depth: int = 0
        for token in line.code:
            if _is_op(token) and token.text in OPENING_BRACKETS:
                depth += 1
                continue
            if _is_op(token) and token.text in CLOSING_BRACKETS:
                depth -= 1
                continue
            if token.kind != "keyword" or token.text not in OPERATOR_KEYWORDS | {"for"}:
                continue
            if token.text == "for":
                pending_for.append(depth)
                continue
            if token.text == "in" and pending_for and pending_for[-1] == depth:
                pending_for.pop()
                continue
            previous: PythonToken | None = _neighbour(layout, token, -1)
            check_before: bool = not (token.text == "not" and (previous is None or (_is_op(previous) and previous.text in OPENING_BRACKETS)))
            issues.extend(_single_space(layout, token, check_before, True, f"around '{token.text}'"))
    return issues


def _annotation_colons(layout: FileLayout, info: BracketInfo) -> Iterator[PythonToken]:
    """
        Colons of annotations: parameters of a `def` and annotated assignments.

        Parameters
        ----------
        layout : FileLayout
            The file.
        info : BracketInfo
            Bracket facts.

        Returns
        ----------
        Iterator[PythonToken]
            The colon tokens.
    """
    for line in layout.logical:
        code: tuple[PythonToken, ...] = line.code
        if not code:
            continue
        if DEF_PATTERN.match(line.text):
            depth: int = 0
            inside: bool = False
            for token in code:
                if _is_op(token) and token.text in OPENING_BRACKETS:
                    depth += 1
                    if depth == 1 and token.text == "(":
                        inside = True
                elif _is_op(token) and token.text in CLOSING_BRACKETS:
                    depth -= 1
                    if depth == 0 and inside:
                        break
                elif inside and depth == 1 and _is_op(token, ":") and info.colons.get(token.index) == "paren":
                    yield token
            continue
        ends_with_colon: bool = line.text.endswith(":")
        statement_start: int = 0
        compound: bool = (code[0].text in COMPOUND_KEYWORDS and code[0].kind == "keyword") or (
            code[0].text in COMPOUND_SOFT_KEYWORDS and ends_with_colon)
        found: bool = False
        for index, token in enumerate(code):
            if _is_op(token, ";") and info.depth.get(token.index, 0) == 0:
                statement_start = index + 1
                compound = False
                found = False
                continue
            if not _is_op(token, ":") or info.colons.get(token.index) != "statement":
                continue
            if compound:
                compound = False
                statement_start = index + 1
                continue
            if not found and index > statement_start and code[statement_start].kind != "keyword":
                found = True
                yield token


def _spacing_around(layout: FileLayout, token: PythonToken, before: str | None, after: str | None, label: str) -> Iterator[Issue]:
    """
        Issue when the whitespace around a token differs from what is expected on the same line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The token.
        before : str | None
            Expected text before (None: not checked).
        after : str | None
            Expected text after (None: not checked).
        label : str
            Name of the token in the detail.

        Returns
        ----------
        Iterator[Issue]
            At most one issue.
    """
    edits: list[Edit] = []
    problems: list[str] = []
    previous: PythonToken | None = _neighbour(layout, token, -1)
    following: PythonToken | None = _neighbour(layout, token, 1)
    if before is not None and previous is not None and previous.end_line == token.line and previous.kind not in NOT_CODE_KINDS:
        if layout.text[previous.end_offset:token.offset] != before:
            problems.append("no space before" if before == "" else "one space before")
            edits.extend(_space_edit(layout, previous, token, before))
    if after is not None and following is not None and following.line == token.end_line and following.kind not in NOT_CODE_KINDS:
        if layout.text[token.end_offset:following.offset] != after:
            problems.append("one space after" if after == " " else "no space after")
            edits.extend(_space_edit(layout, token, following, after))
    if problems:
        yield _issue(token, f"{label}: {' and '.join(problems)}", tuple(edits))


def _is_unary(previous: PythonToken | None) -> bool:
    """
        Whether an operator after a token is unary (no left operand).

        Parameters
        ----------
        previous : PythonToken | None
            Token before the operator.

        Returns
        ----------
        bool
            True when it is.
    """
    if previous is None or previous.kind in NOT_CODE_KINDS:
        return True
    if previous.kind in OP_KINDS:
        return previous.text not in CLOSING_BRACKETS
    if previous.kind == "keyword":
        return previous.text not in SINGLETONS
    return False


def _operator_symmetry(layout: FileLayout, operators: frozenset[str]) -> list[Issue]:
    """
        Binary operators with different amounts of whitespace on their two sides, both not empty (PEP 8: always the
        same amount of whitespace on both sides of a binary operator).

        Parameters
        ----------
        layout : FileLayout
            The file.
        operators : frozenset[str]
            Operators checked (empty: every binary operator).

        Returns
        ----------
        list[Issue]
            The issues; the fix keeps the smaller amount on both sides.
    """
    issues: list[Issue] = []
    for token in layout.stream:
        if token.kind != "operator" or token.text not in BINARY_OPERATORS or (operators and token.text not in operators):
            continue
        previous: PythonToken | None = _neighbour(layout, token, -1)
        following: PythonToken | None = _neighbour(layout, token, 1)
        if _is_unary(previous) or following is None or previous is None:
            continue
        if previous.end_line != token.line or following.line != token.end_line or following.kind in NOT_CODE_KINDS:
            continue
        before: str = layout.text[previous.end_offset:token.offset]
        after: str = layout.text[token.end_offset:following.offset]
        if not before or not after or before == after:
            continue
        width: str = " " * min(len(before), len(after))
        edits: tuple[Edit, ...] = _space_edit(layout, previous, token, width) + _space_edit(layout, token, following, width)
        issues.append(_issue(token, f"{len(before)} whitespace character(s) before '{token.text}' and {len(after)} after", edits))
    return issues


def _slice_colons(layout: FileLayout, info: BracketInfo) -> list[Issue]:
    """
        Spacing of slice colons (PEP 8, Pet Peeves): the same amount on both sides, none on the side of an omitted
        parameter, and spaces when an adjacent parameter is spaced like an expression.

        Parameters
        ----------
        layout : FileLayout
            The file.
        info : BracketInfo
            Bracket facts.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    stream: tuple[PythonToken, ...] = layout.stream
    position: dict[int, int] = {token.index: number for number, token in enumerate(stream)}
    for token in stream:
        if info.colons.get(token.index) != "slice" or not _is_op(token, ":"):
            continue
        previous: PythonToken | None = _neighbour(layout, token, -1)
        following: PythonToken | None = _neighbour(layout, token, 1)
        if previous is None or following is None or previous.end_line != token.line or following.line != token.line:
            continue
        before: str = layout.text[previous.end_offset:token.offset]
        after: str = layout.text[token.end_offset:following.offset]
        omitted_before: bool = _is_op(previous) and previous.text in ("[", ":", ",")
        omitted_after: bool = _is_op(following) and following.text in ("]", ":", ",")
        wanted_before: str = before
        wanted_after: str = after
        if omitted_before:
            wanted_before = ""
        if omitted_after:
            wanted_after = ""
        if not omitted_before and not omitted_after:
            spaced: bool = bool(before or after) or _spaced_operand(layout, stream, position[token.index], info)
            wanted_before = wanted_after = " " if spaced else ""
        if (before, after) == (wanted_before, wanted_after):
            continue
        edits: tuple[Edit, ...] = _space_edit(layout, previous, token, wanted_before) + _space_edit(layout, token, following, wanted_after)
        issues.append(_issue(token, "slice colon: use the same whitespace on both sides, none next to an omitted parameter", edits))
    return issues


def _spaced_operand(layout: FileLayout, stream: Sequence[PythonToken], number: int, info: BracketInfo) -> bool:
    """
        Whether a parameter next to a slice colon holds a binary operator written with spaces.

        Parameters
        ----------
        layout : FileLayout
            The file.
        stream : Sequence[PythonToken]
            Tokens without gaps.
        number : int
            Position of the colon in `stream`.
        info : BracketInfo
            Bracket facts.

        Returns
        ----------
        bool
            True when one does.
    """
    depth: int = info.depth.get(stream[number].index, 0)
    for step in (-1, 1):
        index: int = number + step
        while 0 <= index < len(stream):
            token: PythonToken = stream[index]
            token_depth: int = info.depth.get(token.index, 0)
            if token_depth < depth or (token_depth == depth and _is_op(token) and token.text in (":", ",", "[", "]")):
                break
            if token_depth == depth and token.kind == "operator" and token.text in BINARY_OPERATORS:
                if layout.text[token.offset - 1:token.offset] == " " and layout.text[token.end_offset:token.end_offset + 1] == " ":
                    return True
            index += step
    return False


def spacing_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Whitespace problems of one aspect.

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`, `side`, `operators`, `allow_alignment`.

        Returns
        ----------
        list[Issue]
            The issues, with their fix.
    """
    aspect: str = parameters["aspect"]
    side: str = parameters["side"]
    operators: frozenset[str] = frozenset(parameters["operators"] or ())
    if aspect in ("inside_brackets", "before_punctuation"):
        return _extraneous(layout, side, aspect == "before_punctuation", bracket_info(layout))
    if aspect == "after_punctuation":
        return _after_punctuation(layout, bracket_info(layout))
    if aspect == "before_call_paren":
        return _before_call_paren(layout)
    if aspect == "around_operator":
        return _missing_around_operator(layout, operators)
    if aspect == "multiple_around_operator":
        return _operator_runs(layout, side, False, operators, parameters["allow_alignment"])
    if aspect == "tab_around_operator":
        return _operator_runs(layout, side, True, operators, False)
    if aspect == "operator_symmetry":
        return _operator_symmetry(layout, operators)
    if aspect == "operator_keywords":
        return _operator_keywords(layout)
    if aspect == "keyword_equals":
        return _parameter_equals(layout, False)
    if aspect == "annotated_equals":
        return _parameter_equals(layout, True)
    if aspect == "annotation_colon":
        info: BracketInfo = bracket_info(layout)
        return [issue for colon in _annotation_colons(layout, info) for issue in _spacing_around(layout, colon, "", " ", "annotation colon")]
    if aspect == "return_arrow":
        return [issue for token in layout.stream if token.kind == "operator" and token.text == "->"
                for issue in _spacing_around(layout, token, " ", " ", "return arrow '->'")]
    if aspect == "slice_colon":
        return _slice_colons(layout, bracket_info(layout))
    return []


# ---------------------------------------------------------------------------
# python:blank_lines
# ---------------------------------------------------------------------------

def _is_one_liner(layout: FileLayout, line: LogicalLine) -> bool:
    """
        Whether a definition belongs to a group of one-liners (pycodestyle _is_one_liner).

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : LogicalLine
            The definition.

        Returns
        ----------
        bool
            True when it does.
    """
    if not TOP_LEVEL_PATTERN.match(line.text):
        return False
    index: int = line.first.line - 1
    previous_indent: int = expand_indent(layout.line_full(index)) if index >= 1 else 0
    if previous_indent > line.indent_level:
        return False
    count: int = layout.row_count
    while index < count:
        text: str = layout.line_full(index + 1).strip()
        if not text.startswith("@") and TOP_LEVEL_PATTERN.match(text):
            break
        index += 1
    else:
        return False
    following: int = index + 1
    while following < count:
        if layout.line_full(following + 1).strip():
            break
        following += 1
    else:
        return True
    return expand_indent(layout.line_full(following + 1)) <= line.indent_level


class BlankFinding(NamedTuple):
    """
        A blank line problem of pycodestyle blank_lines, or of Google 3.5.
        (NamedTuple)

        Attributes
        ----------
        aspect : str
            `top_level`, `after_top_level`, `method`, `consecutive` or `after_def_line`.
        line : LogicalLine
            The logical line it is reported on.
        number : int
            Position of the line in the logical lines.
        found : int
            Blank lines found.
        expected : int
            Blank lines expected (the most allowed for `consecutive`).
    """

    aspect: str
    line: LogicalLine
    number: int
    found: int
    expected: int


def _blank_findings(layout: FileLayout, parameters: Mapping[str, Any]) -> tuple[BlankFinding, ...]:
    """
        Blank line problems of every aspect, following pycodestyle blank_lines (E301, E302, E303, E305) and Google 3.5
        (no blank line after a `def` line), computed once per layout and parameter values and shared by every aspect.

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `count`, `max`, `nested_max`.

        Returns
        ----------
        tuple[BlankFinding, ...]
            The problems.
    """
    count: int = parameters["count"]
    maximum: int = parameters["max"]
    nested_maximum: int = parameters["nested_max"]
    key: tuple[Any, ...] = ("blank_lines", count, maximum, nested_maximum)
    return layout.shared(key, lambda: tuple(_build_blank_findings(layout, count, maximum, nested_maximum)))


def _build_blank_findings(layout: FileLayout, count: int, maximum: int, nested_maximum: int) -> list[BlankFinding]:
    """
        Blank line problems of every aspect (`_blank_findings` without the memo).

        Parameters
        ----------
        layout : FileLayout
            The file.
        count : int
            Blank lines expected (top_level, after_top_level, method).
        maximum : int
            Most consecutive blank lines at the top level.
        nested_maximum : int
            Most consecutive blank lines inside a block.

        Returns
        ----------
        list[BlankFinding]
            The problems.
    """
    findings: list[BlankFinding] = []
    lines: tuple[LogicalLine, ...] = layout.logical
    blank_before: int = 0
    previous_logical: str = ""
    previous_unindented: str = ""
    previous_indent: int = 0
    previous_line: LogicalLine | None = None
    for number, line in enumerate(lines):
        blank_lines: int = line.blank_lines
        blank_before = max(blank_before, blank_lines)
        text: str = line.text
        level: int = line.indent_level
        if previous_line is not None and blank_lines and DEF_PATTERN.match(previous_line.text) and previous_line.text.endswith(":"):
            findings.append(BlankFinding("after_def_line", line, number, blank_lines, 0))
        if previous_logical or blank_before >= TOP_LEVEL_LINES:
            if previous_logical.startswith("@"):
                pass
            elif blank_lines > maximum or (level and blank_lines > nested_maximum):
                findings.append(BlankFinding("consecutive", line, number, blank_lines, nested_maximum if level else maximum))
            elif TOP_LEVEL_PATTERN.match(text):
                if not (blank_before == 0 and (_is_one_liner(layout, line) or _between_overloads(lines, number))):
                    if level:
                        if not (blank_before == count or previous_indent < level or DOCSTRING_PATTERN.match(previous_logical)):
                            if not _nested_definition(layout, line):
                                findings.append(BlankFinding("method", line, number, blank_before, count))
                    elif blank_before != count:
                        findings.append(BlankFinding("top_level", line, number, blank_before, count))
            elif text and not level and blank_before != count and previous_unindented.startswith(("def ", "class ")):
                findings.append(BlankFinding("after_top_level", line, number, blank_before, count))
        if text:
            previous_indent = level
            previous_logical = text
            previous_line = line
            if not level:
                previous_unindented = text
        else:
            previous_line = None if previous_line is None else previous_line
        if line.newline:
            blank_before = 0
    return findings


def _overload_stub(lines: tuple[LogicalLine, ...], start: int) -> int | None:
    """
        End of an `@overload` stub that starts at a logical line: its decorators (one of them `@overload`), then a
        definition whose body is `...`, on its line or on the next one.

        Parameters
        ----------
        lines : tuple[LogicalLine, ...]
            Logical lines of the file.
        start : int
            Index of the first decorator.

        Returns
        ----------
        int | None
            Index of the last logical line of the stub, or None when the lines there are not an overload stub.
    """
    index: int = start
    overload: bool = False
    while index < len(lines) and lines[index].text.startswith("@"):
        overload = overload or OVERLOAD_PATTERN.match(lines[index].text) is not None
        index += 1
    if not overload or index >= len(lines) or not DEF_PATTERN.match(lines[index].text):
        return None
    definition: LogicalLine = lines[index]
    if STUB_BODY_PATTERN.search(definition.text):
        return index
    following: int = _next_statement(lines, index + 1)
    if not definition.text.endswith(":") or following >= len(lines) or lines[following].text != ELLIPSIS_BODY \
            or lines[following].indent_level <= definition.indent_level:
        return None
    after: int = _next_statement(lines, following + 1)
    return following if after >= len(lines) or lines[after].indent_level <= definition.indent_level else None


def _next_statement(lines: tuple[LogicalLine, ...], index: int) -> int:
    """
        Index of the first logical line from an index that is a statement (not a comment line).

        Parameters
        ----------
        lines : tuple[LogicalLine, ...]
            Logical lines of the file.
        index : int
            First index read.

        Returns
        ----------
        int
            The index, or the number of lines when none is left.
    """
    while index < len(lines) and not lines[index].text:
        index += 1
    return index


def _between_overloads(lines: tuple[LogicalLine, ...], number: int) -> bool:
    """
        Whether a definition is an `@overload` stub that follows another one at the same level (plan 37, HARDEN-24):
        typing stubs of one function are grouped without blank lines between them.

        Parameters
        ----------
        lines : tuple[LogicalLine, ...]
            Logical lines of the file.
        number : int
            Index of the first line (decorator) of the definition.

        Returns
        ----------
        bool
            True when the definition and the one before it are both overload stubs.
    """
    if _overload_stub(lines, number) is None:
        return False
    previous: int = number - 1
    while previous >= 0 and not lines[previous].text:
        previous -= 1
    if previous < 0:
        return False
    if lines[previous].text == ELLIPSIS_BODY:
        previous -= 1
        while previous >= 0 and not lines[previous].text:
            previous -= 1
    if previous < 0 or not DEF_PATTERN.match(lines[previous].text) or lines[previous].indent_level != lines[number].indent_level:
        return False
    start: int = previous
    while start > 0 and lines[start - 1].text.startswith("@") and lines[start - 1].indent_level == lines[number].indent_level:
        start -= 1
    end: int | None = _overload_stub(lines, start)
    return end is not None and end < number


def _nested_definition(layout: FileLayout, line: LogicalLine) -> bool:
    """
        Whether a definition is nested in a function (pycodestyle E306, which PEP 8 does not state).

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : LogicalLine
            The definition.

        Returns
        ----------
        bool
            True when its closest less indented ancestor line is a `def` (computed once per layout and line).
    """
    return layout.shared(("nested_definition", line.first.line, line.indent_level), lambda: _find_nested_definition(layout, line))


def _find_nested_definition(layout: FileLayout, line: LogicalLine) -> bool:
    """
        Whether a definition is nested in a function (`_nested_definition` without the memo).

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : LogicalLine
            The definition.

        Returns
        ----------
        bool
            True when its closest less indented ancestor line is a `def`.
    """
    ancestor: int = line.indent_level
    nested: bool = False
    indents: tuple[int, ...] = layout.shared(("row_indents",), lambda: _row_indents(layout))
    row: int = min(line.first.line - TOP_LEVEL_LINES + 1, len(indents))
    while row >= 1:
        indent: int = indents[row - 1]
        if 0 <= indent < ancestor:
            ancestor = indent
            nested = bool(DEF_PATTERN.match(layout.line_full(row).lstrip()))
            if nested or ancestor == 0:
                break
        row -= 1
    return nested


def _row_indents(layout: FileLayout) -> tuple[int, ...]:
    """
        Indentation of every physical line (`expand_indent`), -1 for a blank line.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        tuple[int, ...]
            The indentations, by 0-based line index.
    """
    indents: list[int] = []
    for row in range(1, layout.row_count + 1):
        text: str = layout.line_full(row)
        indents.append(expand_indent(text) if text.strip() else -1)
    return tuple(indents)


def _blank_rows_before(line: LogicalLine) -> range:
    """
        Blank physical lines right before a logical line.

        Parameters
        ----------
        line : LogicalLine
            The line.

        Returns
        ----------
        range
            Their 1-based numbers.
    """
    first: int = line.tokens[0].line
    return range(first - line.blank_lines, first)


def _set_blank_rows(layout: FileLayout, line: LogicalLine, wanted: int) -> list[Edit]:
    """
        Edits that leave exactly `wanted` blank lines right before a logical line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : LogicalLine
            The line.
        wanted : int
            Blank lines wanted.

        Returns
        ----------
        list[Edit]
            The edits.
    """
    rows: range = _blank_rows_before(line)
    first: int = line.tokens[0].line
    if len(rows) < wanted:
        start: int = layout.row_start(first)
        return [Edit(start, start, layout.eol * (wanted - len(rows)))]
    if len(rows) > wanted:
        return [Edit(layout.row_start(rows[0]), layout.row_start(rows[0] + len(rows) - wanted), "")]
    return []


def _blank_edits(layout: FileLayout, finding: BlankFinding) -> tuple[Edit, ...]:
    """
        Edits that fix a blank line problem.

        Parameters
        ----------
        layout : FileLayout
            The file.
        finding : BlankFinding
            The problem.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    if finding.aspect in ("consecutive", "after_def_line"):
        return tuple(_set_blank_rows(layout, finding.line, finding.expected))
    lines: tuple[LogicalLine, ...] = layout.logical
    group: list[LogicalLine] = []
    index: int = finding.number
    while index >= 0:
        group.insert(0, lines[index])
        if index == 0 or lines[index - 1].text:
            break
        index -= 1
    if finding.found < finding.expected:
        attached: int = len(group) - 1
        while attached > 0 and group[attached].blank_lines == 0 and not group[attached - 1].text:
            attached -= 1
        return tuple(_set_blank_rows(layout, group[attached], finding.expected))
    edits: list[Edit] = []
    for member in group:
        if member.blank_lines > finding.expected:
            edits.extend(_set_blank_rows(layout, member, finding.expected))
    return tuple(edits)


# Details of the blank line aspects.
BLANK_DETAILS: dict[str, str] = {
    "top_level": "expected {expected} blank lines, found {found}",
    "after_top_level": "expected {expected} blank lines after class or function definition, found {found}",
    "method": "expected {expected} blank line, found {found}",
    "consecutive": "too many blank lines ({found})",
    "after_def_line": "blank line after a def line",
}


def blank_lines_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Blank line problems of one aspect.

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`, `count`, `max`, `nested_max`.

        Returns
        ----------
        list[Issue]
            The issues, with their fix.
    """
    aspect: str = parameters["aspect"]
    issues: list[Issue] = []
    for finding in _blank_findings(layout, parameters):
        if finding.aspect != aspect:
            continue
        detail: str = BLANK_DETAILS[aspect].format(expected=finding.expected, found=finding.found)
        if aspect == "after_def_line":
            rows: range = _blank_rows_before(finding.line)
            issues.append(Issue(rows[0], 1, detail, _blank_edits(layout, finding), finding.found, 0))
            continue
        issues.append(_issue(finding.line.first, detail, _blank_edits(layout, finding), finding.found, finding.expected))
    return issues


# ---------------------------------------------------------------------------
# python:comments
# ---------------------------------------------------------------------------

def _comment_parts(text: str) -> tuple[str, str, str | bool]:
    """
        Parts of a comment as pycodestyle whitespace_before_comment reads them.

        Parameters
        ----------
        text : str
            The comment.

        Returns
        ----------
        tuple[str, str, str | bool]
            (text before the first space, text after it, bad prefix or False).
    """
    symbol, _, comment = text.partition(" ")
    bad_prefix: str | bool = symbol not in "#:" and (symbol.lstrip("#")[:1] or "#")
    return symbol, comment, bad_prefix


def _comment_start_edit(token: PythonToken, inline: bool) -> tuple[Edit, ...]:
    """
        Edit that writes a comment as `# text` (its `#` kept, one space after them), when only whitespace changes.

        Parameters
        ----------
        token : PythonToken
            The comment.
        inline : bool
            Whether it is an inline comment: then several `#` cannot be fixed by whitespace, and nothing is proposed.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or nothing.
    """
    text: str = token.text
    hashes: int = len(text) - len(text.lstrip("#"))
    if inline and hashes != 1:
        return ()
    rest: str = text[hashes:].lstrip(" \t\xa0")
    wanted: str = "#" * hashes + (" " + rest if rest else "")
    if wanted == text:
        return ()
    return (Edit(token.offset, token.end_offset, wanted),)


def collapse_hashes_edit(token: PythonToken) -> tuple[Edit, ...]:
    """
        Edit that writes a comment that starts with several `#` as `# text` (plan 28, P-09): the run of `#` becomes one,
        followed by one space. The comment text changes, so the fix is unsafe and proven by `comments_only`.

        Parameters
        ----------
        token : PythonToken
            The comment.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or nothing when the comment starts with one `#`.
    """
    text: str = token.text
    hashes: int = len(text) - len(text.lstrip("#"))
    if hashes < 2:
        return ()
    rest: str = text[hashes:].lstrip(" \t\xa0")
    return (Edit(token.offset, token.end_offset, "#" + (" " + rest if rest else "")),)


def _sentence_comments(layout: FileLayout) -> list[Issue]:
    """
        Comments that do not start like a sentence: a lower-case plain word that is not an identifier of the file
        (PEP 8, Comments). The first comment of a block and inline comments are read; pragmas, tool directives and
        JCCS directives are skipped (plan 37, HARDEN-16).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    names: set[str] = {token.text for token in layout.tokens if token.kind in NAME_KINDS}
    issues: list[Issue] = []
    previous_comment_row: int = -1
    for token in layout.tokens:
        if token.kind != "comment":
            continue
        own_line: bool = not layout.line_text(token.line)[:token.column - 1].strip()
        continues_block: bool = own_line and previous_comment_row == token.line - 1
        body: str = token.text.lstrip("#").strip()
        directive: bool = bool(PRAGMA_PATTERN.match(body) or DIRECTIVE_PATTERN.match(body))
        previous_comment_row = token.line if own_line else -1
        if continues_block or (token.line == 1 and token.text.startswith("#!")):
            continue
        if not body or directive or token.text.startswith("#:"):
            continue
        word_match: re.Match[str] | None = FIRST_WORD_PATTERN.match(body)
        if word_match is None:
            continue
        word: str = word_match.group()
        if not LOWER_WORD_PATTERN.fullmatch(word) or word.rstrip(".,;:!?") in names:
            continue
        issues.append(_issue(token, f"comment should start with a capital letter ('{word}')"))
    return issues


def comments_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Comment problems of one aspect (pycodestyle E261, E262, E265, E266; PEP 8 sentences; Google TODO format).

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`, `min_gap`, `todo_pattern`.

        Returns
        ----------
        list[Issue]
            The issues, with their fix when only whitespace changes.
    """
    aspect: str = parameters["aspect"]
    if aspect == "sentence_case":
        return _sentence_comments(layout)
    issues: list[Issue] = []
    if aspect == "todo_format":
        pattern: re.Pattern[str] = parameters["todo_pattern"]
        if isinstance(pattern, str):
            pattern = re.compile(pattern)
        for token in layout.tokens:
            if token.kind != "comment":
                continue
            body: str = token.text.lstrip("#").lstrip()
            if TODO_PATTERN.match(body) and not pattern.match(body):
                issues.append(_issue(token, "TODO comment does not follow the expected format"))
        return issues
    gap: int = parameters["min_gap"]
    for line in layout.logical:
        previous_end: tuple[int, int] = (0, 0)
        previous: PythonToken | None = None
        for token in line.tokens:
            if token.kind == "comment":
                start: tuple[int, int] = _start(token)
                inline: bool = bool(layout.line_full(token.line)[:start[1]].strip())
                _, comment, bad_prefix = _comment_parts(token.text)
                if inline and aspect == "inline_gap" and previous_end[0] == start[0] and start[1] < previous_end[1] + gap and previous is not None:
                    edits: tuple[Edit, ...] = (Edit(previous.end_offset, token.offset, " " * gap),)
                    issues.append(_issue(previous_end, f"at least {gap} spaces before inline comment", edits))
                if inline and aspect == "inline_start" and (bad_prefix or comment[:1] in WHITESPACE_CHARS):
                    issues.append(_issue(token, "inline comment should start with '# '", _comment_start_edit(token, True)))
                elif not inline and bad_prefix and (bad_prefix != "!" or start[0] > 1):
                    if bad_prefix != "#" and aspect == "block_start":
                        issues.append(_issue(token, "block comment should start with '# '", _comment_start_edit(token, False)))
                    elif bad_prefix == "#" and comment and aspect == "block_hashes":
                        issues.append(_issue(token, "too many leading '#' for block comment", collapse_hashes_edit(token)))
            elif token.kind != "nl":
                previous_end = _end(token)
                previous = token
    return issues


# ---------------------------------------------------------------------------
# python:quotes
# ---------------------------------------------------------------------------

class Literal(NamedTuple):
    """
        One string literal of a file: a string token or a whole f-string or t-string.
        (NamedTuple)

        Attributes
        ----------
        first : PythonToken
            Its first token.
        prefix : str
            Its prefix (`r`, `b`, `f`...).
        quote : str
            Its delimiter (`'`, `"`, `'''`, `\"\"\"`).
        content : str
            Its source text between the delimiters.
        start : int
            Offset of its first character.
        end : int
            Offset just after it.
        docstring : bool
            Whether it is a docstring.
        formatted : bool
            Whether it is an f-string or a t-string.
        enclosing : str
            Delimiters of the f-strings or t-strings whose replacement fields hold it, outermost first (empty at the
            top level).
    """

    first: PythonToken
    prefix: str
    quote: str
    content: str
    start: int
    end: int
    docstring: bool
    formatted: bool
    enclosing: str = ""


def literals(layout: FileLayout) -> list[Literal]:
    """
        String literals of a file, found once per layout (`FileLayout.shared`).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        list[Literal]
            The literals, in order (unterminated ones skipped; a new list each call).
    """
    return list(layout.shared(("literals",), lambda: tuple(_literals(layout))))


def _literals(layout: FileLayout) -> list[Literal]:
    """
        String literals of a file (see `literals`).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        list[Literal]
            The literals, in order.
    """
    found: list[Literal] = []
    opened: list[tuple[PythonToken, str, str, str]] = []
    for token in layout.tokens:
        enclosing: str = "".join(item[2] for item in opened)
        if token.kind == "string":
            match: re.Match[str] | None = STRING_PREFIX_PATTERN.match(token.text)
            if match is None:
                continue
            quote: str = match.group(2)
            body_start: int = match.end()
            if not token.text.endswith(quote) or len(token.text) < body_start + len(quote):
                continue
            found.append(Literal(token, match.group(1), quote, token.text[body_start:len(token.text) - len(quote)], token.offset,
                                 token.end_offset, "docstring" in token.flags, False, enclosing))
        elif token.kind in FSTRING_START_KINDS:
            match = STRING_PREFIX_PATTERN.match(token.text)
            if match is not None:
                opened.append((token, match.group(1), match.group(2), enclosing))
        elif token.kind in FSTRING_END_KINDS and opened:
            start_token, prefix, quote, outer = opened.pop()
            found.append(Literal(start_token, prefix, quote, layout.text[start_token.end_offset:token.offset], start_token.offset, token.end_offset,
                                 False, True, outer))
    return found


def unescape_quote(text: str, quote: str) -> str:
    """
        Text of a string body with the backslash escapes of a quote character removed: `\\q` becomes `q` only when
        the backslash is not itself escaped (an odd run of backslashes before `q`).

        Parameters
        ----------
        text : str
            Source text of the body.
        quote : str
            The quote character.

        Returns
        ----------
        str
            The new text.
    """
    parts: list[str] = []
    index: int = 0
    while index < len(text):
        if text[index] != "\\":
            parts.append(text[index])
            index += 1
            continue
        stop: int = index
        while stop < len(text) and text[stop] == "\\":
            stop += 1
        run: int = stop - index
        if run % 2 == 1 and stop < len(text) and text[stop] == quote:
            parts.append("\\" * (run - 1) + quote)
            stop += 1
        else:
            parts.append("\\" * run)
        index = stop
    return "".join(parts)


def _commented_concatenation(layout: FileLayout, item: Literal) -> bool:
    """
        Whether a literal is part of an implicit concatenation continued across lines with a comment between two of
        its strings.

        Parameters
        ----------
        layout : FileLayout
            The file.
        item : Literal
            The literal.

        Returns
        ----------
        bool
            True when it is.
    """
    for step, token in ((-1, item.first), (1, _literal_end(layout, item))):
        if token is None:
            return False
        position: int = token.index + step
        comment: bool = False
        while 0 <= position < len(layout.tokens):
            neighbour: PythonToken = layout.tokens[position]
            if neighbour.kind == "comment":
                comment = True
            elif neighbour.kind not in GAP_KINDS and neighbour.kind not in ("nl",):
                if comment and (neighbour.kind == "string" or neighbour.kind in FSTRING_START_KINDS or neighbour.kind in FSTRING_END_KINDS):
                    return True
                break
            position += step
    return False


def _literal_end(layout: FileLayout, item: Literal) -> PythonToken | None:
    """
        Last token of a literal (the string token, or the end token of an f-string).

        Parameters
        ----------
        layout : FileLayout
            The file.
        item : Literal
            The literal.

        Returns
        ----------
        PythonToken | None
            The token.
    """
    if not item.formatted:
        return item.first
    return next((token for token in layout.tokens[item.first.index:] if token.end_offset == item.end and token.kind in FSTRING_END_KINDS), None)


def requote_edits(layout: FileLayout, item: Literal, quote: str, unescape: bool, nested: bool = False) -> tuple[Edit, ...]:
    """
        Edits that write a one-quote literal with another quote character, and remove the escapes of its old quote
        when asked. Nothing is proposed for a literal inside a replacement field of an f-string delimited by the new
        quote (valid from Python 3.12 only) unless `nested` says the project targets 3.12 or later, for one in an
        implicit concatenation with a comment, or, when unescaping, for an f-string whose replacement fields hold a
        backslash, an f-string, or a string (a string is accepted with `nested`).

        Parameters
        ----------
        layout : FileLayout
            The file.
        item : Literal
            The literal (one-quote delimiters).
        quote : str
            The new quote character.
        unescape : bool
            Whether `\\<old quote>` escapes are removed.
        nested : bool
            Whether the target version reads strings of the f-string quote inside its replacement fields (3.12+,
            PEP 701).

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or nothing.
    """
    if len(item.quote) != 1 or quote in item.content or (quote in item.enclosing and not nested) or _commented_concatenation(layout, item):
        return ()
    opening: int = item.start + len(item.prefix)
    closing: int = item.end - 1
    if not unescape:
        return (Edit(opening, opening + 1, quote), Edit(closing, closing + 1, quote))
    if not item.formatted:
        return (Edit(opening, item.end, quote + unescape_quote(item.content, item.quote) + quote),)
    edits: list[Edit] = [Edit(opening, opening + 1, quote)]
    for token in layout.tokens[item.first.index + 1:]:
        if token.offset >= closing:
            break
        if token.kind in FSTRING_START_KINDS or (token.kind == "string" and not nested):
            return ()
        text: str = layout.text[token.offset:token.end_offset]
        if token.kind == "string":
            continue
        if token.kind in FSTRING_MIDDLE_KINDS:
            new: str = unescape_quote(text, item.quote)
            if new != text:
                edits.append(Edit(token.offset, token.end_offset, new))
        elif "\\" in text:
            return ()
    edits.append(Edit(closing, closing + 1, quote))
    return tuple(edits)


def quotes_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        String quote problems of one aspect (PEP 8 String Quotes, Google 3.10).

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`, `prefer`, and `nested_quotes` (NESTED_QUOTES_KEY, set by `fix_quotes` only).

        Returns
        ----------
        list[Issue]
            The issues, with the fix of `triple_double` when the string allows it.
    """
    aspect: str = parameters["aspect"]
    prefer: str = parameters["prefer"]
    nested: bool = bool(parameters.get(NESTED_QUOTES_KEY, False))
    items: list[Literal] = literals(layout)
    regular: list[Literal] = [item for item in items if len(item.quote) == 1]
    singles: int = sum(1 for item in regular if item.quote == "'")
    doubles: int = len(regular) - singles
    if prefer == "single":
        preferred: str = "'"
    elif prefer == "double":
        preferred = '"'
    elif singles != doubles:
        preferred = "'" if singles > doubles else '"'
    else:
        preferred = regular[0].quote if regular else '"'
    issues: list[Issue] = []
    if aspect == "consistent":
        for item in regular:
            if item.quote != preferred and preferred not in item.content:
                issues.append(_issue(item.first, f"use {preferred} quotes, like the other strings of the file", requote_edits(layout, item, preferred, False, nested),
                                     value=item.quote))
        return issues
    if aspect == "avoid_escape":
        for item in regular:
            other: str = '"' if item.quote == "'" else "'"
            if "r" in item.prefix.lower():
                continue
            if "\\" + item.quote in item.content and other not in item.content:
                issues.append(_issue(item.first, f"use {other} quotes instead of escaping {item.quote}", requote_edits(layout, item, other, True, nested),
                                     value=item.quote))
        return issues
    if aspect == "triple_double":
        allow_single: bool = prefer == "consistent" and singles > 0 and doubles == 0
        for item in items:
            if item.quote != "'''" or (allow_single and not item.docstring):
                continue
            edits: tuple[Edit, ...] = ()
            if not item.formatted and '"""' not in item.content and not item.content.endswith('"'):
                edits = (Edit(item.start, item.end, f'{item.prefix}"""{item.content}"""'),)
            issues.append(_issue(item.first, "use \"\"\" for triple-quoted strings", edits, value=item.quote))
    return issues


# ---------------------------------------------------------------------------
# python:trailing_commas
# ---------------------------------------------------------------------------

def _bracket_role(layout: FileLayout, opener: PythonToken) -> str:
    """
        Role of an opening bracket: `call` (call, definition, class bases), `subscript`, `paren` (tuple or grouping),
        `list` or `brace`.

        Parameters
        ----------
        layout : FileLayout
            The file.
        opener : PythonToken
            The bracket.

        Returns
        ----------
        str
            The role.
    """
    previous: PythonToken | None = _neighbour(layout, opener, -1)
    after_value: bool = previous is not None and (
        (previous.kind == "identifier") or (previous.kind == "keyword" and previous.text in SINGLETONS)
        or previous.kind == "string" or previous.kind in FSTRING_END_KINDS or (_is_op(previous) and previous.text in CLOSING_BRACKETS))
    if opener.text == "(":
        return "call" if after_value else "paren"
    if opener.text == "[":
        return "subscript" if after_value else "list"
    return "brace"


def _bracket_contents(layout: FileLayout, info: BracketInfo, opener: PythonToken) -> tuple[list[PythonToken], bool]:
    """
        Top-level commas of a bracket pair and whether it holds a comprehension.

        Parameters
        ----------
        layout : FileLayout
            The file.
        info : BracketInfo
            Bracket facts.
        opener : PythonToken
            The opening bracket.

        Returns
        ----------
        tuple[list[PythonToken], bool]
            (commas at depth one, whether a `for` is at depth one).
    """
    closer_index: int = info.pairs[opener.index]
    inner: int = info.depth.get(opener.index, 0) + 1
    commas: list[PythonToken] = []
    comprehension: bool = False
    for token in layout.tokens[opener.index + 1:closer_index]:
        if token.kind in GAP_KINDS or info.depth.get(token.index, -1) != inner:
            continue
        if _is_op(token, ","):
            commas.append(token)
        elif token.kind == "keyword" and token.text == "for":
            comprehension = True
    return commas, comprehension


def _singleton_tuples(layout: FileLayout, info: BracketInfo) -> list[Issue]:
    """
        One-element tuples written without parentheses (PEP 8, When to Use Trailing Commas).

        Parameters
        ----------
        layout : FileLayout
            The file.
        info : BracketInfo
            Bracket facts.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    boundaries: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", ">>=", "<<=", "&=", "^=", "|=", "@=", ":="})
    for line in layout.logical:
        code: tuple[PythonToken, ...] = line.code
        commas: int = 0
        start: int = 0
        lambdas: int = 0
        for index, token in enumerate(code):
            depth: int = info.depth.get(token.index, 0)
            if depth:
                continue
            if token.kind == "keyword" and token.text == "lambda":
                lambdas += 1
            elif _is_op(token, ":") and lambdas:
                lambdas -= 1
            elif _is_op(token, ";") or (token.kind in OP_KINDS and token.text in boundaries) or _is_op(token, ":") or (
                    token.kind == "keyword" and token.text in TUPLE_START_KEYWORDS):
                start, lambdas = index + 1, 0
            if _is_op(token, ";") or (token.kind in OP_KINDS and token.text in boundaries) or _is_op(token, ":") or (
                    token.kind == "keyword" and token.text in ("return", "yield", "in", "else", "del")):
                commas = 0
                continue
            if _is_op(token, ","):
                commas += 1
                following: PythonToken | None = code[index + 1] if index + 1 < len(code) else None
                if commas == 1 and (following is None or _is_op(following, ";")) and code[0].text not in ("import", "from", "global", "nonlocal", "print"):
                    issues.append(_issue(token, "surround a one-element tuple with parentheses", _parenthesize_edits(layout, code, start, token)))
    return issues


def _parenthesize_edits(layout: FileLayout, code: Sequence[PythonToken], start: int, comma: PythonToken) -> tuple[Edit, ...]:
    """
        Edits that write a one-element tuple in parentheses (plan 28, P-04): `(` before its first token (the token
        after `=`, `return`, `yield`, `del`, `;`, a block colon, or the start of the statement), `)` after its comma.

        Parameters
        ----------
        layout : FileLayout
            The file.
        code : Sequence[PythonToken]
            Code tokens of the logical line.
        start : int
            Index in `code` of the first token of the tuple.
        comma : PythonToken
            Its comma.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or nothing when the statement is continued with a backslash or the tuple holds a comment.
    """
    if start >= len(code) or code[start].index >= comma.index:
        return ()
    first: PythonToken = code[start]
    if any(token.kind == "comment" for token in layout.tokens[first.index:comma.index]) or any(
            token.kind == "continuation" for token in layout.tokens[code[0].index:code[-1].index]):
        return ()
    return (Edit(first.offset, first.offset, "("), Edit(comma.end_offset, comma.end_offset, ")"))


def trailing_commas_issues(layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Trailing comma problems of one aspect (PEP 8 When to Use Trailing Commas, Google 3.4.1).

        Parameters
        ----------
        layout : FileLayout
            The file.
        parameters : Mapping[str, Any]
            `aspect`.

        Returns
        ----------
        list[Issue]
            The issues, with the fix of `same_line_redundant`.
    """
    aspect: str = parameters["aspect"]
    info: BracketInfo = bracket_info(layout)
    if aspect == "singleton_parens":
        return _singleton_tuples(layout, info)
    issues: list[Issue] = []
    by_index: dict[int, PythonToken] = {token.index: token for token in layout.stream}
    for opener_index, closer_index in sorted(info.pairs.items()):
        opener: PythonToken = by_index[opener_index]
        closer: PythonToken = by_index[closer_index]
        if opener_index in info.field_braces:
            continue
        role: str = _bracket_role(layout, opener)
        commas, comprehension = _bracket_contents(layout, info, opener)
        last: PythonToken | None = _neighbour(layout, closer, -1)
        while last is not None and last.kind in ("comment", "nl"):
            last = _neighbour(layout, last, -1)
        if last is None or last.index == opener_index:
            continue
        if aspect == "multiline_missing":
            if closer.line == opener.line or layout.line_text(closer.line)[:closer.column - 1].strip() or _is_op(last, ","):
                continue
            if comprehension or (role in ("subscript", "paren") and not commas):
                continue
            if _is_op(last) and last.text in ("*", "**", "/"):
                continue
            issues.append(_issue(closer, "add a trailing comma after the last item when the closing bracket is on its own line",
                                 (Edit(last.end_offset, last.end_offset, ","),)))
        elif aspect == "same_line_redundant":
            if not _is_op(last, ",") or last.line != closer.line:
                continue
            if role in ("subscript", "paren") and len(commas) == 1:
                continue
            edits: tuple[Edit, ...] = (Edit(last.offset, closer.offset, ""),)
            issues.append(_issue(last, "trailing comma on the line of the closing bracket", edits))
    return issues


# ---------------------------------------------------------------------------
# Primitives
# ---------------------------------------------------------------------------

def _unit_layout(view: Any, path: str) -> FileLayout | None:
    """
        Layout of a Python file of the project, built once per unit and shared by every check of the run (plan 26,
        SPEED-01): its logical lines, strings, brackets and continuation errors are computed once.

        Parameters
        ----------
        view : Any
            ProjectView of the run.
        path : str
            Relative path.

        Returns
        ----------
        FileLayout | None
            The layout, or None when the file has no Python unit.
    """
    unit: Any = view.unit(path)
    tokens: Any = getattr(unit, "tokens", None)
    source: Any = getattr(unit, "source", None)
    if tokens is None or source is None:
        return None
    return unit_memo(unit, "layout", lambda: FileLayout(source.text, tokens))


class LayoutPrimitive(Primitive):
    """
        Base of the primitives of this module: run a detection on every file and turn its issues into findings.
        (Primitive)

        Attributes
        ----------
        layer : Layer
            TOKENS.
        languages : tuple[str, ...]
            `python` only.
        data_keys : frozenset[str]
            `detail`: what is wrong.
        detect : Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
            The detection.
    """

    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"
    detect: Callable[[FileLayout, Mapping[str, Any]], list[Issue]]

    def issues(self, layout: FileLayout, parameters: Mapping[str, Any]) -> list[Issue]:
        """
            Issues of a file with the parameters of a check (defaults completed).

            Parameters
            ----------
            layout : FileLayout
                The file.
            parameters : Mapping[str, Any]
                Values of the check.

            Returns
            ----------
            list[Issue]
                The issues.
        """
        return type(self).detect(layout, with_defaults(parameters, self.parameters))

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every issue of every file.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per issue.
        """
        view: Any = project_view(run)
        values: dict[str, Any] = with_defaults(run.parameters, self.parameters)
        for source in run.files:
            layout: FileLayout | None = _unit_layout(view, source.path)
            if layout is None:
                continue
            for issue in type(self).detect(layout, values):
                yield Finding(source.path, issue.line, issue.column, value=issue.value, limit=issue.limit, data={"detail": issue.detail})


def _aspect(choices: tuple[str, ...]) -> ArgumentSpec:
    """
        The `aspect` parameter of a primitive.

        Parameters
        ----------
        choices : tuple[str, ...]
            Aspects, the first is the default.

        Returns
        ----------
        ArgumentSpec
            The parameter.
    """
    return ArgumentSpec("aspect", ArgumentType.ENUM, default=choices[0], choices=choices, description="Check of the family to run.")


class Indentation(LayoutPrimitive):
    """
        Indentation of statements and comments (PEP 8 Indentation, Tabs or Spaces; Google 3.4).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `indentation`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `indent_size`.
    """

    kind = "indentation"
    parameters = (
        _aspect(("multiple", "comment_multiple", "comment_expected", "comment_unexpected", "over_indented", "tabs", "mixed")),
        ArgumentSpec("indent_size", ArgumentType.INT, default=4, minimum=1, description="Spaces per indentation level."),
    )
    detect = staticmethod(indentation_issues)


class Continuation(LayoutPrimitive):
    """
        Continuation lines: hanging and visual indents, backslashes, line breaks around operators (PEP 8 Indentation,
        Maximum Line Length; Google 3.2, 3.4).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `continuation`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `indent_size`, `with_backslash_min`.
    """

    kind = "continuation"
    parameters = (
        _aspect(("missing", "closing_bracket", "same_as_next", "over_visual", "under_visual", "unaligned_hanging", "aligned_or_hanging", "backslash",
                 "redundant_backslash", "break_after_operator")),
        ArgumentSpec("indent_size", ArgumentType.INT, default=4, minimum=1, description="Spaces per indentation level."),
        ArgumentSpec("with_backslash_min", ArgumentType.INT, default=3, minimum=1,
                     description="Context managers from which a with statement may use backslashes (backslash aspect)."),
    )
    detect = staticmethod(continuation_issues)


class LineLength(LayoutPrimitive):
    """
        Length of code lines, or of comment and docstring lines (PEP 8 Maximum Line Length; Google 3.2).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `line_length`.
        parameters : tuple[ArgumentSpec, ...]
            `max`, `scope`, `exempt`.
    """

    kind = "line_length"
    parameters = (
        ArgumentSpec("max", ArgumentType.INT, default=79, minimum=1, description="Longest line, in characters."),
        ArgumentSpec("scope", ArgumentType.ENUM, default="code", choices=("code", "doc"),
                     description="Every line (code), or comment and docstring lines (doc)."),
        ArgumentSpec("exempt", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM,
                     choices=("shebang", "url_comment", "import", "url_or_path_comment", "long_string", "pylint_comment"),
                     description="Lines lifted from the limit (code scope)."),
    )
    default_message = "{code}: {detail}"
    detect = staticmethod(line_length_issues)


class Spacing(LayoutPrimitive):
    """
        Whitespace around brackets, punctuation, operators, keywords, annotations and slices (PEP 8 Whitespace in
        Expressions and Statements; Google 3.6, 3.19.4).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `spacing`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `side`, `operators`, `allow_alignment`.
    """

    kind = "spacing"
    parameters = (
        _aspect(("inside_brackets", "before_punctuation", "after_punctuation", "before_call_paren", "around_operator", "multiple_around_operator",
                 "tab_around_operator", "operator_symmetry", "operator_keywords", "keyword_equals", "annotated_equals", "annotation_colon",
                 "return_arrow", "slice_colon")),
        ArgumentSpec("side", ArgumentType.ENUM, default="both", choices=SIDES,
                     description="Side checked: before or after the operator; for brackets, after an opening or before a closing one."),
        ArgumentSpec("operators", ArgumentType.LIST, default=(), description="Operators checked (empty: every operator)."),
        ArgumentSpec("allow_alignment", ArgumentType.BOOL, default=False,
                     description="Accept several spaces that align an operator with the same operator on the line above or below."),
    )
    detect = staticmethod(spacing_issues)


class BlankLines(LayoutPrimitive):
    """
        Blank lines around definitions and inside code (PEP 8 Blank Lines; Google 3.5).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `blank_lines`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `count`, `max`, `nested_max`.
    """

    kind = "blank_lines"
    parameters = (
        _aspect(("top_level", "after_top_level", "method", "consecutive", "after_def_line")),
        ArgumentSpec("count", ArgumentType.INT, default=2, minimum=0, description="Blank lines expected (top_level, after_top_level, method)."),
        ArgumentSpec("max", ArgumentType.INT, default=2, minimum=0, description="Most consecutive blank lines at the top level (consecutive)."),
        ArgumentSpec("nested_max", ArgumentType.INT, default=1, minimum=0, description="Most consecutive blank lines inside a block (consecutive)."),
    )
    detect = staticmethod(blank_lines_issues)


class Comments(LayoutPrimitive):
    """
        Comment layout: gap and start of inline comments, start of block comments, sentences, TODO format (PEP 8
        Comments; Google 3.8.5, 3.12).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `comments`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `min_gap`, `todo_pattern`.
    """

    kind = "comments"
    parameters = (
        _aspect(("inline_gap", "inline_start", "block_start", "block_hashes", "sentence_case", "todo_format")),
        ArgumentSpec("min_gap", ArgumentType.INT, default=2, minimum=1, description="Fewest spaces before an inline comment."),
        ArgumentSpec("todo_pattern", ArgumentType.REGEX, default=re.compile(r"TODO: \S+ - \S|TODO\([^)]+\): \S"),
                     description="Form of a TODO comment, matched after the '#' and its spaces."),
    )
    detect = staticmethod(comments_issues)


class Quotes(LayoutPrimitive):
    """
        String quote characters (PEP 8 String Quotes; Google 3.10).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `quotes`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `prefer`.
    """

    kind = "quotes"
    parameters = (
        _aspect(("consistent", "avoid_escape", "triple_double")),
        ArgumentSpec("prefer", ArgumentType.ENUM, default="consistent", choices=("consistent", "single", "double"),
                     description="Quote character of regular strings: the one most strings of the file use, or a fixed one."),
    )
    detect = staticmethod(quotes_issues)


class TrailingCommas(LayoutPrimitive):
    """
        Trailing commas (PEP 8 When to Use Trailing Commas; Google 3.4.1).
        (LayoutPrimitive)

        Attributes
        ----------
        kind : str
            `trailing_commas`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`.
    """

    kind = "trailing_commas"
    parameters = (_aspect(("singleton_parens", "multiline_missing", "same_line_redundant")),)
    detect = staticmethod(trailing_commas_issues)


# Primitive instances of this family, registered by `jccs_python.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Primitive, ...] = (Indentation(), Continuation(), LineLength(), Spacing(), BlankLines(), Comments(), Quotes(), TrailingCommas())
