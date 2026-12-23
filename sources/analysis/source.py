from bisect import bisect_right
from collections import OrderedDict
from dataclasses import dataclass, field
from itertools import accumulate, repeat
from typing import Any

from sources.constants import DERIVED_BYTES_PER_SOURCE_BYTE, DERIVED_SOURCE_BYTES, EOL_PATTERN, UTF8_BOM
from sources.languages.kinds import VANILLA_KIND_REGISTRY, assign_kind


def detect_file_kind(path: str) -> str:
    """
        Find the kind of a file from its name, among the vanilla kinds (`sources/languages/kinds.py:assign_kind`
        without `[files]`).

        Parameters
        ----------
        path : str
            Path of the file.

        Returns
        ----------
        str
            The kind (`c`, `h`, `make` or `other` for vanilla files).
    """
    return assign_kind(path)


def visual_width(text: str, tab_width: int) -> int:
    """
        Width of a text on screen, a tab moving to the next multiple of `tab_width`.

        Parameters
        ----------
        text : str
            Text of one physical line (without its end of line).
        tab_width : int
            Number of columns between two tab stops.

        Returns
        ----------
        int
            Number of screen columns used by the text.
    """
    width: int = 0
    for char in text:
        if char == "\t":
            width += tab_width - width % tab_width
        else:
            width += 1
    return width


def visual_overflow_index(text: str, tab_width: int, limit: int) -> int | None:
    """
        Index of the first character that ends past a given screen column.

        Parameters
        ----------
        text : str
            Text of one physical line (without its end of line).
        tab_width : int
            Number of columns between two tab stops.
        limit : int
            Last allowed screen column.

        Returns
        ----------
        int | None
            Index of the first character ending after `limit`, or None when the text fits.
    """
    width: int = 0
    for index, char in enumerate(text):
        width += tab_width - width % tab_width if char == "\t" else 1
        if width > limit:
            return index
    return None


@dataclass(frozen=True, slots=True)
class Line:
    """
        One physical line of a text file.
        (dataclass)

        Attributes
        ----------
        number : int
            1-based line number.
        start : int
            Offset of the first character of the line in the decoded text.
        text : str
            Content of the line, without its end of line.
        eol : str
            End of line of the line ("\\n", "\\r\\n", "\\r"), or "" for a last line without one.
    """

    number: int
    start: int
    text: str
    eol: str

    @property
    def end(self) -> int:
        """
            Offset just after the last character of the line content (before the end of line).

            Returns
            ----------
            int
                The end offset.
        """
        return self.start + len(self.text)

    @property
    def is_blank(self) -> bool:
        """
            Whether the line holds only spaces and tabs (or nothing).

            Returns
            ----------
            bool
                True for a blank line.
        """
        return not self.text.strip(" \t\f\v")


# Slot setters of `Line`: `_new_line` fills a line through them, about twice as fast as the generated frozen
# `__init__` (plan 26, SPEED-06); `Line` has no `__post_init__` to skip.
LINE_SETTERS: tuple[Any, Any, Any, Any] = (Line.number.__set__, Line.start.__set__, Line.text.__set__, Line.eol.__set__)  # type: ignore[attr-defined]

# Derived values (text, lines, line starts) of the lazy files decoded most recently, by `id` of their bytes, with the
# bytes for the identity check (plan 38, MEM-03).
_DERIVED: "OrderedDict[int, tuple[bytes, str, tuple[Line, ...], tuple[int, ...]]]" = OrderedDict()

# Estimated size of `_DERIVED`, in bytes.
_DERIVED_SIZE: int = 0


def _new_line(number: int, start: int, text: str, eol: str) -> Line:
    """
        Build a line like `Line(number, start, text, eol)` does, without the frozen `__init__`.

        Parameters
        ----------
        number : int
            1-based line number.
        start : int
            Offset of the first character of the line.
        text : str
            Content of the line, without its end of line.
        eol : str
            End of line of the line.

        Returns
        ----------
        Line
            The line.
    """
    line: Line = object.__new__(Line)
    set_number, set_start, set_text, set_eol = LINE_SETTERS
    set_number(line, number)
    set_start(line, start)
    set_text(line, text)
    set_eol(line, eol)
    return line


def split_lines(text: str) -> tuple[Line, ...]:
    """
        Split a decoded text into physical lines. A last line without end of line exists only when it is
        not empty, so "a\\n" has one line and "a\\n\\n" has two. A text without CR is split with `str.split`
        (plan 26, SPEED-06); the others go through `EOL_PATTERN`.

        Parameters
        ----------
        text : str
            Decoded content of a file.

        Returns
        ----------
        tuple[Line, ...]
            The lines, in order.
    """
    lines: list[Line]
    if "\r" not in text:
        parts: list[str] = text.split("\n")
        last: str = parts.pop()
        starts: list[int] = [total + index for index, total in enumerate(accumulate(map(len, parts), initial=0))]
        lines = list(map(_new_line, range(1, len(parts) + 1), starts, parts, repeat("\n")))
        if last:
            lines.append(_new_line(len(parts) + 1, starts[-1], last, ""))
        return tuple(lines)
    lines = []
    start: int = 0
    for match in EOL_PATTERN.finditer(text):
        lines.append(_new_line(len(lines) + 1, start, text[start:match.start()], match.group()))
        start = match.end()
    if start < len(text):
        lines.append(_new_line(len(lines) + 1, start, text[start:], ""))
    return tuple(lines)


@dataclass(frozen=True, slots=True)
class SourceFile:
    """
        One file of the project, loaded in memory. C and H files are additionally analysed into a CUnit.
        (dataclass)

        Attributes
        ----------
        path : str
            Path relative to the project root, with POSIX separators.
        raw : bytes
            Exact content of the file (empty when the file was skipped).
        kind : str
            Kind of the file (`c`, `h`, `make`, `other`, or a kind of an addon language, plan 20).
        text : str
            Content decoded as UTF-8 (invalid bytes kept with `surrogateescape`, BOM removed).
        has_bom : bool
            Whether the file starts with a UTF-8 byte order mark.
        decode_error : bool
            Whether some bytes are not valid UTF-8.
        binary : bool
            Whether the file contains NUL bytes (it then has no text and no lines).
        skipped : str | None
            Reason why the content was not loaded (e.g. size cap), or None.
        lines : tuple[Line, ...]
            Physical lines of the text.
        language : str
            Language of the file ("" for `other`).

        A lazy file (`build_source_file(lazy=True)`, plan 38 MEM-03: a file the run does not check) keeps only its
        bytes: `text`, `lines` and the line starts are decoded on use and kept in a side cache bounded in bytes
        (`DERIVED_SOURCE_BYTES`), not in the file.
    """

    path: str
    raw: bytes
    kind: str
    has_bom: bool
    decode_error: bool
    binary: bool
    skipped: str | None
    language: str = ""
    _text: str | None = field(default=None, repr=False, compare=False)
    _lines: tuple[Line, ...] | None = field(default=None, repr=False, compare=False)
    _line_starts: tuple[int, ...] | None = field(default=None, repr=False, compare=False)

    def _derived(self) -> tuple[str, tuple[Line, ...], tuple[int, ...]]:
        """
            Text, lines and line starts of the file: its own, or for a lazy file the side cache, filled on a miss.

            Returns
            ----------
            tuple[str, tuple[Line, ...], tuple[int, ...]]
                The derived values.
        """
        if self._text is not None and self._lines is not None and self._line_starts is not None:
            return self._text, self._lines, self._line_starts
        key: int = id(self.raw)
        entry: tuple[bytes, str, tuple[Line, ...], tuple[int, ...]] | None = _DERIVED.get(key)
        if entry is not None and entry[0] is self.raw:
            _DERIVED.move_to_end(key)
            return entry[1], entry[2], entry[3]
        text: str = _decode(self.raw, self.has_bom, self.binary, self.skipped)[0]
        lines: tuple[Line, ...] = split_lines(text)
        starts: tuple[int, ...] = tuple(line.start for line in lines)
        _remember(key, (self.raw, text, lines, starts))
        return text, lines, starts

    @property
    def text(self) -> str:
        """
            Content decoded as UTF-8 (invalid bytes kept with `surrogateescape`, BOM removed).

            Returns
            ----------
            str
                The text ("" for a binary or skipped file).
        """
        return self._text if self._text is not None else self._derived()[0]

    @property
    def lines(self) -> tuple[Line, ...]:
        """
            Physical lines of the text.

            Returns
            ----------
            tuple[Line, ...]
                The lines.
        """
        return self._lines if self._lines is not None else self._derived()[1]

    @property
    def lazy(self) -> bool:
        """
            Whether the file keeps only its bytes (plan 38, MEM-03).

            Returns
            ----------
            bool
                True for a lazy file.
        """
        return self._text is None

    @property
    def is_c_like(self) -> bool:
        """
            Whether the file is analysed by the C lexer and parser.

            Returns
            ----------
            bool
                True for `.c` and `.h` files that have text.
        """
        return self.language == "c" and not self.binary and self.skipped is None

    def position(self, offset: int) -> tuple[int, int]:
        """
            Line and column of a character offset of the decoded text.

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            tuple[int, int]
                1-based line and 1-based column (in code points).
        """
        starts: tuple[int, ...] = self._line_starts if self._line_starts is not None else self._derived()[2]
        if not starts:
            return 1, 1
        index: int = max(bisect_right(starts, offset) - 1, 0)
        return index + 1, offset - starts[index] + 1

    def char_offset_of_byte(self, byte_offset: int) -> int:
        """
            Convert an offset in the raw bytes into an offset in the decoded text.

            Parameters
            ----------
            byte_offset : int
                0-based offset in `raw`.

            Returns
            ----------
            int
                0-based offset in `text`.
        """
        skip: int = len(UTF8_BOM) if self.has_bom else 0
        if byte_offset <= skip:
            return 0
        return len(self.raw[skip:byte_offset].decode("utf-8", "surrogateescape"))

    def line(self, number: int) -> Line:
        """
            Get a line by its number.

            Parameters
            ----------
            number : int
                1-based line number.

            Returns
            ----------
            Line
                The line.

            Raises
            ----------
            IndexError
                The file has no such line.
        """
        if number < 1:
            raise IndexError(number)
        return self.lines[number - 1]


def _decode(raw: bytes, has_bom: bool, binary: bool, skipped: str | None) -> tuple[str, bool]:
    """
        Decode the bytes of a file.

        Parameters
        ----------
        raw : bytes
            Exact content.
        has_bom : bool
            Whether it starts with a UTF-8 byte order mark (removed).
        binary : bool
            Whether it holds NUL bytes (no text).
        skipped : str | None
            Reason why the content was not loaded (no text).

        Returns
        ----------
        tuple[str, bool]
            The text and whether some bytes were not valid UTF-8.
    """
    if binary or skipped is not None:
        return "", False
    body: bytes = raw[len(UTF8_BOM):] if has_bom else raw
    try:
        return body.decode("utf-8"), False
    except UnicodeDecodeError:
        return body.decode("utf-8", "surrogateescape"), True


def _remember(key: int, entry: tuple[bytes, str, tuple[Line, ...], tuple[int, ...]]) -> None:
    """
        Keep the derived values of a lazy file, dropping the oldest past `DERIVED_SOURCE_BYTES` (estimated from the
        size of the bytes).

        Parameters
        ----------
        key : int
            `id` of the bytes of the file.
        entry : tuple[bytes, str, tuple[Line, ...], tuple[int, ...]]
            The bytes (kept for the identity check) and the derived values.

        Returns
        ----------
        None
            Nothing.
    """
    global _DERIVED_SIZE
    cost: int = len(entry[0]) * DERIVED_BYTES_PER_SOURCE_BYTE
    if cost > DERIVED_SOURCE_BYTES:
        return
    old: tuple[bytes, str, tuple[Line, ...], tuple[int, ...]] | None = _DERIVED.pop(key, None)
    if old is not None:
        _DERIVED_SIZE -= len(old[0]) * DERIVED_BYTES_PER_SOURCE_BYTE
    _DERIVED[key] = entry
    _DERIVED_SIZE += cost
    while _DERIVED_SIZE > DERIVED_SOURCE_BYTES:
        _, dropped = _DERIVED.popitem(last=False)
        _DERIVED_SIZE -= len(dropped[0]) * DERIVED_BYTES_PER_SOURCE_BYTE


def build_source_file(path: str, raw: bytes, *, skipped: str | None = None, kind: str | None = None, language: str | None = None,
                      lazy: bool = False) -> SourceFile:
    """
        Decode a file and split it into lines. Never fails: invalid UTF-8 is kept with `surrogateescape`
        and flagged, binary files get no text.

        Parameters
        ----------
        path : str
            Path relative to the project root, with POSIX separators.
        raw : bytes
            Exact content of the file.
        skipped : str | None
            Reason why the content was not loaded, or None.
        kind : str | None
            Kind assigned by the caller (`[files]`, addon languages), or None to detect a vanilla kind.
        language : str | None
            Language of that kind, or None to take it from the vanilla kinds.
        lazy : bool
            Whether the file keeps only its bytes, its text and lines being decoded on use (plan 38, MEM-03).

        Returns
        ----------
        SourceFile
            The loaded file.
    """
    kind = detect_file_kind(path) if kind is None else kind
    language = VANILLA_KIND_REGISTRY.language_of(kind) if language is None else language
    binary: bool = b"\0" in raw
    has_bom: bool = raw.startswith(UTF8_BOM)
    text: str
    decode_error: bool
    text, decode_error = _decode(raw, has_bom, binary, skipped)
    if lazy:
        return SourceFile(path=path, raw=raw, kind=kind, has_bom=has_bom, decode_error=decode_error, binary=binary, skipped=skipped, language=language)
    lines: tuple[Line, ...] = split_lines(text)
    return SourceFile(
        path=path,
        raw=raw,
        kind=kind,
        has_bom=has_bom,
        decode_error=decode_error,
        binary=binary,
        skipped=skipped,
        language=language,
        _text=text,
        _lines=lines,
        _line_starts=tuple(line.start for line in lines),
    )
