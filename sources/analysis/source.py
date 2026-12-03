import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from sources.enums import FileKind


# End of a physical line: CRLF, LF or a lone CR (never `str.splitlines`, which also splits on form feeds).
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\n|\r")

# UTF-8 byte order mark.
UTF8_BOM: bytes = b"\xef\xbb\xbf"

# File names recognised as Makefiles (besides the `.mk` extension).
MAKEFILE_NAMES: frozenset[str] = frozenset({"Makefile", "makefile", "GNUmakefile"})

# Extensions mapped to a file kind (lower-case, with the dot).
EXTENSION_KINDS: dict[str, FileKind] = {
    ".c": FileKind.C,
    ".h": FileKind.H,
    ".mk": FileKind.MAKE,
}


def detect_file_kind(path: str) -> FileKind:
    """
        Find the kind of a file from its name.

        Parameters
        ----------
        path : str
            Path of the file (only the last component is used).

        Returns
        ----------
        FileKind
            The kind of the file.
    """
    name: PurePosixPath = PurePosixPath(path)
    if name.name in MAKEFILE_NAMES:
        return FileKind.MAKE
    return EXTENSION_KINDS.get(name.suffix.lower(), FileKind.OTHER)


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


def split_lines(text: str) -> tuple[Line, ...]:
    """
        Split a decoded text into physical lines. A last line without end of line exists only when it is
        not empty, so "a\\n" has one line and "a\\n\\n" has two.

        Parameters
        ----------
        text : str
            Decoded content of a file.

        Returns
        ----------
        tuple[Line, ...]
            The lines, in order.
    """
    lines: list[Line] = []
    start: int = 0
    for match in EOL_PATTERN.finditer(text):
        lines.append(Line(len(lines) + 1, start, text[start:match.start()], match.group()))
        start = match.end()
    if start < len(text):
        lines.append(Line(len(lines) + 1, start, text[start:], ""))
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
        kind : FileKind
            Kind of the file, from its name.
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
    """

    path: str
    raw: bytes
    kind: FileKind
    text: str
    has_bom: bool
    decode_error: bool
    binary: bool
    skipped: str | None
    lines: tuple[Line, ...]
    _line_starts: tuple[int, ...] = field(repr=False, compare=False)

    @property
    def is_c_like(self) -> bool:
        """
            Whether the file is analysed by the C lexer and parser.

            Returns
            ----------
            bool
                True for `.c` and `.h` files that have text.
        """
        return self.kind in (FileKind.C, FileKind.H) and not self.binary and self.skipped is None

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
        if not self._line_starts:
            return 1, 1
        index: int = max(bisect_right(self._line_starts, offset) - 1, 0)
        return index + 1, offset - self._line_starts[index] + 1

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


def build_source_file(path: str, raw: bytes, *, skipped: str | None = None) -> SourceFile:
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

        Returns
        ----------
        SourceFile
            The loaded file.
    """
    kind: FileKind = detect_file_kind(path)
    binary: bool = b"\0" in raw
    has_bom: bool = raw.startswith(UTF8_BOM)
    text: str = ""
    decode_error: bool = False
    if not binary and skipped is None:
        body: bytes = raw[len(UTF8_BOM):] if has_bom else raw
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            text = body.decode("utf-8", "surrogateescape")
            decode_error = True
    lines: tuple[Line, ...] = split_lines(text)
    return SourceFile(
        path=path,
        raw=raw,
        kind=kind,
        text=text,
        has_bom=has_bom,
        decode_error=decode_error,
        binary=binary,
        skipped=skipped,
        lines=lines,
        _line_starts=tuple(line.start for line in lines),
    )
