"""
    Tolerant reader of JSON with comments (plan 27, section 5.7): the dialect of `tsconfig.json`, which `tsc` reads with
    its own scanner. It accepts `//` and `/* */` comments, trailing commas in objects and arrays, a leading byte order
    mark and single-quoted strings, and gives plain Python values (dict, list, str, int, float, bool, None). It never
    raises on bad input: a text it cannot read gives a `JsoncResult` whose `error` says why and where.
"""
from dataclasses import dataclass
from typing import Any


__all__ = ["JsoncError", "JsoncResult", "read_jsonc"]


# Deepest nesting of objects and arrays read; deeper input is refused instead of exhausting the stack.
MAX_NESTING: int = 128

# Characters skipped between values.
BLANKS: frozenset[str] = frozenset(" \t\r\n﻿   ")

# Cooked value of each single-character escape of a JSON string.
SIMPLE_ESCAPES: dict[str, str] = {'"': '"', "'": "'", "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}

# Characters that may appear in a JSON number.
NUMBER_CHARS: frozenset[str] = frozenset("0123456789+-.eE")


@dataclass(frozen=True, slots=True)
class JsoncError:
    """
        Why a text could not be read, and where.
        (dataclass)

        Attributes
        ----------
        message : str
            What is wrong.
        line : int
            1-based line.
        column : int
            1-based column.
    """

    message: str
    line: int
    column: int

    def __str__(self) -> str:
        """
            `line L, column C: message`.

            Returns
            ----------
            str
                The text.
        """
        return f"line {self.line}, column {self.column}: {self.message}"


@dataclass(frozen=True, slots=True)
class JsoncResult:
    """
        Result of `read_jsonc`: the value, or the error.
        (dataclass)

        Attributes
        ----------
        value : Any
            The value read (None when `error` is set, or for the text `null`).
        error : JsoncError | None
            Why the text could not be read (None on success).
    """

    value: Any = None
    error: JsoncError | None = None

    @property
    def ok(self) -> bool:
        """
            Whether the text was read.

            Returns
            ----------
            bool
                True without error.
        """
        return self.error is None


class _Failure(Exception):
    """
        Internal: the reader stops at an offset with a message (caught by `read_jsonc`, never raised to callers).
        (Exception)

        Attributes
        ----------
        message : str
            What is wrong.
        offset : int
            0-based offset.
    """

    def __init__(self, message: str, offset: int) -> None:
        """
            Build the failure.

            Parameters
            ----------
            message : str
                What is wrong.
            offset : int
                0-based offset.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message)
        self.message: str = message
        self.offset: int = offset


class _Reader:
    """
        Internal recursive-descent reader over one text (nesting bounded by MAX_NESTING).

        Attributes
        ----------
        text : str
            The text.
        position : int
            Current offset.
    """

    def __init__(self, text: str) -> None:
        """
            Start reading a text.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = text
        self.position: int = 0

    def skip(self) -> None:
        """
            Skip blanks and comments.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            _Failure
                An unterminated block comment.
        """
        text: str = self.text
        size: int = len(text)
        while self.position < size:
            char: str = text[self.position]
            if char in BLANKS:
                self.position += 1
            elif text.startswith("//", self.position):
                end: int = self.position
                while end < size and text[end] not in "\r\n  ":
                    end += 1
                self.position = end
            elif text.startswith("/*", self.position):
                end = text.find("*/", self.position + 2)
                if end < 0:
                    raise _Failure("unterminated block comment", self.position)
                self.position = end + 2
            else:
                return

    def value(self, depth: int) -> Any:
        """
            Read one value.

            Parameters
            ----------
            depth : int
                Nesting depth of the value.

            Returns
            ----------
            Any
                The value.

            Raises
            ----------
            _Failure
                The text is not a value.
        """
        self.skip()
        if self.position >= len(self.text):
            raise _Failure("value expected, found the end of the text", self.position)
        char: str = self.text[self.position]
        if char in "{[":
            if depth >= MAX_NESTING:
                raise _Failure(f"nesting deeper than {MAX_NESTING}", self.position)
            return self.object(depth) if char == "{" else self.array(depth)
        if char in "\"'":
            return self.string()
        for word, result in (("true", True), ("false", False), ("null", None)):
            if self.text.startswith(word, self.position):
                self.position += len(word)
                return result
        if char in NUMBER_CHARS:
            return self.number()
        raise _Failure(f"unexpected character {char!r}", self.position)

    def object(self, depth: int) -> dict[str, Any]:
        """
            Read an object (trailing comma accepted; a repeated key keeps its last value).

            Parameters
            ----------
            depth : int
                Nesting depth of the object.

            Returns
            ----------
            dict[str, Any]
                The object.

            Raises
            ----------
            _Failure
                A malformed object.
        """
        self.position += 1
        result: dict[str, Any] = {}
        while True:
            self.skip()
            if self.position >= len(self.text):
                raise _Failure("'}' expected, found the end of the text", self.position)
            if self.text[self.position] == "}":
                self.position += 1
                return result
            if self.text[self.position] not in "\"'":
                raise _Failure("property name expected (a quoted string)", self.position)
            key: str = self.string()
            self.skip()
            if self.position >= len(self.text) or self.text[self.position] != ":":
                raise _Failure("':' expected after a property name", self.position)
            self.position += 1
            result[key] = self.value(depth + 1)
            self.skip()
            if self.position < len(self.text) and self.text[self.position] == ",":
                self.position += 1
            elif self.position >= len(self.text) or self.text[self.position] != "}":
                raise _Failure("',' or '}' expected", self.position)

    def array(self, depth: int) -> list[Any]:
        """
            Read an array (trailing comma accepted).

            Parameters
            ----------
            depth : int
                Nesting depth of the array.

            Returns
            ----------
            list[Any]
                The array.

            Raises
            ----------
            _Failure
                A malformed array.
        """
        self.position += 1
        result: list[Any] = []
        while True:
            self.skip()
            if self.position >= len(self.text):
                raise _Failure("']' expected, found the end of the text", self.position)
            if self.text[self.position] == "]":
                self.position += 1
                return result
            result.append(self.value(depth + 1))
            self.skip()
            if self.position < len(self.text) and self.text[self.position] == ",":
                self.position += 1
            elif self.position >= len(self.text) or self.text[self.position] != "]":
                raise _Failure("',' or ']' expected", self.position)

    def string(self) -> str:
        """
            Read a quoted string (double or single quotes) with the JSON escapes.

            Returns
            ----------
            str
                The cooked string.

            Raises
            ----------
            _Failure
                An unterminated string or a bad escape.
        """
        text: str = self.text
        quote: str = text[self.position]
        start: int = self.position
        self.position += 1
        parts: list[str] = []
        while True:
            if self.position >= len(text) or text[self.position] in "\r\n":
                raise _Failure("unterminated string", start)
            char: str = text[self.position]
            if char == quote:
                self.position += 1
                return "".join(parts)
            if char != "\\":
                parts.append(char)
                self.position += 1
                continue
            escape: str = text[self.position + 1:self.position + 2]
            if escape in SIMPLE_ESCAPES:
                parts.append(SIMPLE_ESCAPES[escape])
                self.position += 2
            elif escape == "u":
                digits: str = text[self.position + 2:self.position + 6]
                if len(digits) != 4 or any(item not in "0123456789abcdefABCDEF" for item in digits):
                    raise _Failure("bad \\u escape", self.position)
                parts.append(chr(int(digits, 16)))
                self.position += 6
            else:
                raise _Failure(f"bad escape \\{escape}", self.position)

    def number(self) -> int | float:
        """
            Read a number.

            Returns
            ----------
            int | float
                The number.

            Raises
            ----------
            _Failure
                Not a number.
        """
        start: int = self.position
        while self.position < len(self.text) and self.text[self.position] in NUMBER_CHARS:
            self.position += 1
        literal: str = self.text[start:self.position]
        try:
            return int(literal) if literal.lstrip("+-").isdigit() else float(literal)
        except ValueError:
            raise _Failure(f"bad number {literal!r}", start) from None


def _position(text: str, offset: int) -> tuple[int, int]:
    """
        1-based line and column of an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        tuple[int, int]
            (line, column).
    """
    before: str = text[:max(offset, 0)]
    line: int = before.count("\n") + 1
    return line, offset - (before.rfind("\n") + 1) + 1


def read_jsonc(text: Any) -> JsoncResult:
    """
        Read a JSON-with-comments text. Never raises.

        Parameters
        ----------
        text : Any
            The text (anything else than a str is an error result).

        Returns
        ----------
        JsoncResult
            The value, or the error with its line and column.
    """
    if not isinstance(text, str):
        return JsoncResult(None, JsoncError("not a text", 1, 1))
    reader: _Reader = _Reader(text[1:] if text.startswith("﻿") else text)
    shift: int = 1 if text.startswith("﻿") else 0
    try:
        value: Any = reader.value(0)
        reader.skip()
        if reader.position < len(reader.text):
            raise _Failure("unexpected text after the value", reader.position)
    except _Failure as failure:
        line, column = _position(text, failure.offset + shift)
        return JsoncResult(None, JsoncError(failure.message, line, column))
    except (RecursionError, MemoryError, ValueError, OverflowError) as error:  # noqa: BLE001 - the reader never raises
        return JsoncResult(None, JsoncError(f"unreadable ({type(error).__name__})", 1, 1))
    return JsoncResult(value, None)
