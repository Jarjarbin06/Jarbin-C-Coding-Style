"""
    Lossless token stream of a Python file over the standard `tokenize` module (plan 23, sections 4.2 and 4.3).

    `tokenize` is not lossless: it drops the gaps between tokens, its `string` loses characters in f-strings (`{{`),
    its end positions of line breaks and f-string parts are wrong, and since Python 3.12 it raises `TokenError` (or
    `IndentationError`) instead of yielding error tokens. So the text of every token is sliced from the source by
    offsets, the gaps become `whitespace`, `continuation` and `nl` tokens, f-string parts are extended to the next
    token, and after an error the rest of the file goes through a fallback regex lexer.
"""
import io
import keyword
import re
import tokenize
import warnings
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple


__all__ = [
    "FLAG_DOCSTRING",
    "FLAG_ERROR",
    "FLAG_SOFT_KEYWORD",
    "LexError",
    "PythonToken",
    "RawToken",
    "TOKEN_KINDS",
    "TRIVIA_KINDS",
    "build_tokens",
    "lex",
    "fallback_lex",
    "line_starts",
    "row_starts",
    "tokenize_text",
]


# Flag of a soft keyword (`match`, `case`, `type`, `_`): the token stays an identifier.
FLAG_SOFT_KEYWORD: str = "soft_keyword"

# Flag of the first token of the fallback lexer, after a tokenizer error.
FLAG_ERROR: str = "error"

# Flag of the string tokens of a docstring (first statement of a module, class or function).
FLAG_DOCSTRING: str = "docstring"

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "comment", "nl", "continuation"})

# Token kinds of an f-string or a t-string literal part: they own every character up to the next token.
MIDDLE_KINDS: frozenset[str] = frozenset({"fstring_middle", "tstring_middle"})

# Every token kind the frontend produces.
TOKEN_KINDS: frozenset[str] = frozenset({
    "keyword", "identifier", "number", "string", "fstring_start", "fstring_middle", "fstring_end", "tstring_start",
    "tstring_middle", "tstring_end", "punctuator", "operator", "comment", "newline", "nl", "indent", "dedent",
    "whitespace", "continuation", "unknown",
})

# Operators that are punctuators (`@` only at the start of a statement, as a decorator).
PUNCTUATORS: frozenset[str] = frozenset({"(", ")", "[", "]", "{", "}", ",", ";", ":", "."})

# Decorator sign, a punctuator at the start of a statement and the matrix product operator elsewhere.
DECORATOR: str = "@"

# Keywords of the running interpreter.
KEYWORDS: frozenset[str] = frozenset(keyword.kwlist)

# Soft keywords of the running interpreter.
SOFT_KEYWORDS: frozenset[str] = frozenset(keyword.softkwlist)

# Flags of a soft keyword token.
SOFT_KEYWORD_FLAGS: frozenset[str] = frozenset({FLAG_SOFT_KEYWORD})

# Flags of a token where the fallback lexer took over.
ERROR_FLAGS: frozenset[str] = frozenset({FLAG_ERROR})

# Token kinds that do not end the start of a statement (a decorator `@` may still follow them).
STATEMENT_NEUTRAL_KINDS: frozenset[str] = TRIVIA_KINDS | {"indent", "dedent"}

# A run of spaces and tabs (the usual gap between two tokens).
BLANK_PATTERN: re.Pattern[str] = re.compile(r"[ \t\f\v]+")

# A physical line break, as `SourceFile` splits lines.
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\r|\n")

# Kinds of the tokenize types that map one to one (the others are handled by name).
SIMPLE_TYPES: dict[int, str] = {
    tokenize.NUMBER: "number",
    tokenize.STRING: "string",
    tokenize.COMMENT: "comment",
    tokenize.NEWLINE: "newline",
    tokenize.NL: "nl",
    tokenize.INDENT: "indent",
    tokenize.DEDENT: "dedent",
    tokenize.FSTRING_START: "fstring_start",
    tokenize.FSTRING_MIDDLE: "fstring_middle",
    tokenize.FSTRING_END: "fstring_end",
    **{getattr(tokenize, name): kind for name, kind in (("TSTRING_START", "tstring_start"), ("TSTRING_MIDDLE", "tstring_middle"),
                                                         ("TSTRING_END", "tstring_end")) if hasattr(tokenize, name)},
}

# tokenize types that are dropped (zero-width markers of the stream).
DROPPED_TYPES: frozenset[int] = frozenset({tokenize.ENDMARKER, tokenize.ENCODING})

# Fallback lexer: (kind, pattern), tried in order at each position; the last pattern matches any character.
FALLBACK_PATTERNS: re.Pattern[str] = re.compile(
    r"(?P<continuation>\\(?:\r\n|\r|\n))"
    r"|(?P<nl>\r\n|\r|\n)"
    r"|(?P<whitespace>[ \t\f\v]+)"
    r"|(?P<comment>#[^\r\n]*)"
    r"|(?P<string>(?i:[rbuft]{0,2})(?:'''(?:\\.|[^\\])*?(?:'''|\Z)|\"\"\"(?:\\.|[^\\])*?(?:\"\"\"|\Z)"
    r"|'(?:\\(?:\r\n|.)|[^\\'\r\n])*'?|\"(?:\\(?:\r\n|.)|[^\\\"\r\n])*\"?))"
    r"|(?P<number>\d[\w.]*|\.\d[\w.]*)"
    r"|(?P<identifier>[^\W\d]\w*)"
    r"|(?P<operator>\*\*=|//=|>>=|<<=|\.\.\.|->|:=|\*\*|//|<<|>>|<=|>=|==|!=|[-+*/%@&|^]=|[-+*/%@&|^~<>=!.,:;()\[\]{}])"
    r"|(?P<unknown>.)",
    re.DOTALL,
)


class PythonToken(NamedTuple):
    """
        One token of a Python file (the generic token shape of `jccs_api.analysis.Token`, plus flags). A named tuple:
        immutable and cheap to create (a file has about ten tokens per line).
        (NamedTuple)

        Attributes
        ----------
        kind : str
            Kind (`keyword`, `identifier`, `string`, `fstring_middle`, `comment`, `whitespace`, `newline`, ...).
        text : str
            Exact text, sliced from the source; joining every token gives the file back.
        index : int
            Position in the token stream.
        offset : int
            0-based character offset of the first character.
        line : int
            1-based line of the first character.
        column : int
            1-based column of the first character.
        end_line : int
            1-based line of the last character (the first line for an empty token).
        end_column : int
            1-based column just after the last character.
        flags : frozenset[str]
            `soft_keyword`, `error` (first token of the fallback lexer), `docstring`.
    """

    kind: str
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int
    flags: frozenset[str] = frozenset()

    @property
    def end_offset(self) -> int:
        """
            0-based character offset just after the token.

            Returns
            ----------
            int
                The offset.
        """
        return self.offset + len(self.text)


class RawToken(NamedTuple):
    """
        A token before positions and flags: kind and character offsets in the text.
        (NamedTuple)

        Attributes
        ----------
        kind : str
            Kind.
        start : int
            0-based offset of the first character.
        end : int
            0-based offset just after the last character.
        flags : frozenset[str]
            Flags known while lexing.
    """

    kind: str
    start: int
    end: int
    flags: frozenset[str]


@dataclass(frozen=True, slots=True)
class LexError:
    """
        A tokenizer error: where the fallback lexer took over.
        (dataclass)

        Attributes
        ----------
        message : str
            Message of the `TokenError` or `IndentationError`.
        offset : int
            0-based offset of the error position, clamped to the text.
    """

    message: str
    offset: int


def line_starts(text: str) -> tuple[int, ...]:
    """
        Offsets where the physical lines of a text start, as `SourceFile` splits them: a last line exists only when it
        is not empty.

        Parameters
        ----------
        text : str
            Decoded text.

        Returns
        ----------
        tuple[int, ...]
            The offsets (empty for an empty text).
    """
    starts: list[int] = [0] + [match.end() for match in EOL_PATTERN.finditer(text)]
    if starts[-1] == len(text):
        starts.pop()
    return tuple(starts)


def row_starts(text: str) -> list[int]:
    """
        Offsets where the rows of `tokenize` start: every line, plus the empty row after a final line break.

        Parameters
        ----------
        text : str
            Decoded text.

        Returns
        ----------
        list[int]
            The offsets.
    """
    return [0] + [match.end() for match in EOL_PATTERN.finditer(text)]


def _offset(rows: Sequence[int], size: int, row: int, column: int) -> int:
    """
        Character offset of a `tokenize` position, clamped to the text.

        Parameters
        ----------
        rows : Sequence[int]
            Row starts.
        size : int
            Length of the text.
        row : int
            1-based row.
        column : int
            0-based column in characters.

        Returns
        ----------
        int
            The offset.
    """
    if row < 1:
        return 0
    if row > len(rows):
        return size
    return min(rows[row - 1] + max(column, 0), size)


def fallback_lex(text: str, start: int, end: int) -> list[RawToken]:
    """
        Lex a part of a text with the fallback regex lexer. Never fails: any character is at least `unknown`.

        Parameters
        ----------
        text : str
            Decoded text.
        start : int
            First offset.
        end : int
            Offset just after the part.

        Returns
        ----------
        list[RawToken]
            The tokens, covering the part exactly.
    """
    tokens: list[RawToken] = []
    position: int = start
    statement_start: bool = True
    while position < end:
        match: re.Match[str] | None = FALLBACK_PATTERNS.match(text, position, end)
        assert match is not None and match.end() > position
        kind: str = match.lastgroup or "unknown"
        value: str = match.group()
        flags: frozenset[str] = frozenset()
        if kind == "identifier":
            kind, flags = _name_kind(value)
        elif kind == "operator":
            kind = "punctuator" if value in PUNCTUATORS or (value == DECORATOR and statement_start) else "operator"
        if kind == "nl":
            statement_start = True
        elif kind not in TRIVIA_KINDS:
            statement_start = False
        tokens.append(RawToken(kind, position, match.end(), flags))
        position = match.end()
    return tokens


def _name_kind(value: str) -> tuple[str, frozenset[str]]:
    """
        Kind and flags of a name.

        Parameters
        ----------
        value : str
            The name.

        Returns
        ----------
        tuple[str, frozenset[str]]
            `keyword`, or `identifier` with the flag `soft_keyword` for a soft keyword.
    """
    if value in KEYWORDS:
        return "keyword", frozenset()
    if value in SOFT_KEYWORDS:
        return "identifier", frozenset({FLAG_SOFT_KEYWORD})
    return "identifier", frozenset()


def _error_offset(error: BaseException, rows: Sequence[int], size: int, fallback: int) -> int:
    """
        Offset of the position a tokenizer error reports.

        Parameters
        ----------
        error : BaseException
            The error (`TokenError` carries `(row, column)` as its second argument, `SyntaxError` has `lineno`).
        rows : Sequence[int]
            Row starts.
        size : int
            Length of the text.
        fallback : int
            Offset used when the error has no position.

        Returns
        ----------
        int
            The offset.
    """
    if isinstance(error, SyntaxError) and error.lineno:
        return _offset(rows, size, error.lineno, (error.offset or 1) - 1)
    arguments: tuple[Any, ...] = error.args
    if len(arguments) > 1 and isinstance(arguments[1], tuple) and len(arguments[1]) == 2 and all(isinstance(item, int) for item in arguments[1]):
        return _offset(rows, size, arguments[1][0], arguments[1][1])
    return fallback


def _error_message(error: BaseException) -> str:
    """
        Message of a tokenizer error, without its position.

        Parameters
        ----------
        error : BaseException
            The error.

        Returns
        ----------
        str
            The message.
    """
    if isinstance(error, SyntaxError):
        return str(error.msg)
    return str(error.args[0]) if error.args else type(error).__name__


def _line_start(rows: Sequence[int], offset: int) -> int:
    """
        Start of the row holding an offset.

        Parameters
        ----------
        rows : Sequence[int]
            Row starts.
        offset : int
            The offset.

        Returns
        ----------
        int
            The start offset of its row.
    """
    return rows[max(bisect_right(rows, offset) - 1, 0)]


def _append_gap(tokens: list[RawToken], text: str, start: int, end: int) -> None:
    """
        Add the text between two `tokenize` tokens: the rest of an f-string literal part, or layout.

        Parameters
        ----------
        tokens : list[RawToken]
            Tokens so far (changed in place).
        text : str
            Decoded text.
        start : int
            End of the previous token.
        end : int
            Start of the next token.

        Returns
        ----------
        None
            Nothing.
    """
    if start >= end:
        return
    if end - start == 1 and text[start] == " " or BLANK_PATTERN.fullmatch(text, start, end):
        if tokens and tokens[-1].kind in MIDDLE_KINDS:
            tokens[-1] = tokens[-1]._replace(end=end)
        else:
            tokens.append(RawToken("whitespace", start, end, frozenset()))
        return
    if tokens and tokens[-1].kind in MIDDLE_KINDS:
        tokens[-1] = tokens[-1]._replace(end=end)
        return
    if tokens and tokens[-1].kind in ("fstring_start", "tstring_start") and not text[start:end].isspace():
        tokens.append(RawToken(tokens[-1].kind.replace("_start", "_middle"), start, end, frozenset()))
        return
    tokens.extend(fallback_lex(text, start, end))


def lex(text: str) -> tuple[list[RawToken], list[LexError]]:
    """
        Lossless raw tokens of a Python text: `tokenize` while it works, the fallback lexer after an error. Never
        raises.

        Parameters
        ----------
        text : str
            Decoded text.

        Returns
        ----------
        tuple[list[RawToken], list[LexError]]
            The tokens, covering the text exactly and in order, and the tokenizer error if any.
    """
    size: int = len(text)
    rows: list[int] = row_starts(text)
    row_count: int = len(rows)
    tokens: list[RawToken] = []
    append = tokens.append
    errors: list[LexError] = []
    cursor: int = 0
    statement_start: bool = True
    no_flags: frozenset[str] = frozenset()
    new = tuple.__new__
    name_type: int = tokenize.NAME
    op_type: int = tokenize.OP
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for item in tokenize.generate_tokens(io.StringIO(text, newline="").readline):
                kind_type: int = item.type
                if kind_type in DROPPED_TYPES:
                    continue
                row, column = item.start
                start: int = (rows[row - 1] + column if row <= row_count else size) if row >= 1 else 0
                if start > size:
                    start = size
                if start < cursor:
                    start = cursor
                flags: frozenset[str] = no_flags
                if kind_type == name_type:
                    value: str = item.string
                    if value in KEYWORDS:
                        kind: str = "keyword"
                    else:
                        kind = "identifier"
                        if value in SOFT_KEYWORDS:
                            flags = SOFT_KEYWORD_FLAGS
                elif kind_type == op_type:
                    kind = "punctuator" if item.string in PUNCTUATORS or (statement_start and item.string == DECORATOR) else "operator"
                else:
                    kind = SIMPLE_TYPES.get(kind_type, "unknown")
                    if kind == "unknown":
                        flags = ERROR_FLAGS
                if kind == "newline" or kind == "nl":
                    match: re.Match[str] | None = EOL_PATTERN.match(text, start)
                    end: int = match.end() if match is not None else start
                    if end == start and kind == "nl":
                        continue
                elif kind == "dedent":
                    end = start
                else:
                    row, column = item.end
                    end = (rows[row - 1] + column if row <= row_count else size) if row >= 1 else 0
                    if end > size:
                        end = size
                    if end < start:
                        end = start
                if start > cursor:
                    if start - cursor == 1 and text[cursor] == " " and tokens and tokens[-1][0] not in MIDDLE_KINDS:
                        append(new(RawToken, ("whitespace", cursor, start, no_flags)))
                    else:
                        _append_gap(tokens, text, cursor, start)
                append(new(RawToken, (kind, start, end, flags)))
                cursor = end
                if kind == "newline":
                    statement_start = True
                elif kind not in STATEMENT_NEUTRAL_KINDS:
                    statement_start = False
    except Exception as error:  # noqa: BLE001 - TokenError, IndentationError, and any failure of the C tokenizer
        position: int = min(_error_offset(error, rows, size, cursor), size)
        cut: int = _line_start(rows, position)
        errors.append(LexError(_error_message(error), position))
        while tokens and tokens[-1].end > cut:
            tokens.pop()
        cursor = tokens[-1].end if tokens else 0
        rest: list[RawToken] = fallback_lex(text, cursor, size)
        flagged: int = next((index for index, token in enumerate(rest) if token.start >= cut and token.kind != "whitespace"),
                            next((index for index, token in enumerate(rest) if token.start >= cut), -1))
        if flagged >= 0:
            rest[flagged] = rest[flagged]._replace(flags=rest[flagged].flags | ERROR_FLAGS)
        tokens.extend(rest)
        return tokens, errors
    if size > cursor:
        _append_gap(tokens, text, cursor, size)
    return tokens, errors


def build_tokens(text: str, raw: Sequence[RawToken], flagged: Iterable[tuple[int, str]] = ()) -> tuple[PythonToken, ...]:
    """
        Final tokens: text sliced from the source, positions of `SourceFile`, flags.

        Parameters
        ----------
        text : str
            Decoded text.
        raw : Sequence[RawToken]
            Raw tokens, lossless and in order.
        flagged : Iterable[tuple[int, str]]
            (raw token index, flag) pairs added to the lexer flags (`docstring`).

        Returns
        ----------
        tuple[PythonToken, ...]
            The tokens.
    """
    extra: dict[int, set[str]] = {}
    for index, flag in flagged:
        extra.setdefault(index, set()).add(flag)
    starts: tuple[int, ...] = line_starts(text)
    count: int = len(starts)
    tokens: list[PythonToken] = []
    append = tokens.append
    new = tuple.__new__
    line: int = 0
    end_line: int = 0
    base: int = 0
    end_base: int = 0
    size: int = len(text)
    next_start: int = starts[1] if count > 1 else size + 1
    for index, (kind, start, end, flags) in enumerate(raw):
        while start >= next_start and line + 1 < count:
            line += 1
            base = starts[line]
            next_start = starts[line + 1] if line + 1 < count else size + 1
        if extra and index in extra:
            flags = flags | extra[index]
        if end > start:
            last: int = end - 1
            if last < next_start:
                end_line, end_base = line, base
            else:
                end_line = max(bisect_right(starts, last) - 1, 0)
                end_base = starts[end_line]
            append(new(PythonToken, (kind, text[start:end], index, start, line + 1, start - base + 1, end_line + 1, last - end_base + 2, flags)))
        else:
            append(new(PythonToken, (kind, "", index, start, line + 1, start - base + 1, line + 1, start - base + 1, flags)))
    return tuple(tokens)


def tokenize_text(text: str) -> tuple[PythonToken, ...]:
    """
        Tokens of a Python text, without the flags that need the syntax tree (`docstring`). Never raises.

        Parameters
        ----------
        text : str
            Decoded text.

        Returns
        ----------
        tuple[PythonToken, ...]
            The tokens, lossless.
    """
    raw, _ = lex(text)
    return build_tokens(text, raw)
