import re
from dataclasses import dataclass, field

from sources.errors.exceptions import IniSyntaxError


# Section header line: `[name]` (names may contain `:`, `/`, `*`, `.`...).
SECTION_PATTERN: re.Pattern[str] = re.compile(r"\[([^\[\]]+)\]")

# Key line: `key = value`; keys are snake_case words joined by dots, with an optional trailing `+` (append).
KEY_PATTERN: re.Pattern[str] = re.compile(r"([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*\+?)[ \t]*=[ \t]*(.*)")

# Escape sequences accepted in `|` code lines, and the character each one stands for.
CODE_ESCAPES: dict[str, str] = {"t": "\t", "r": "\r", "s": " ", "\\": "\\"}

# Characters starting a comment line.
COMMENT_PREFIXES: tuple[str, ...] = ("#", ";")


def decode_code_line(content: str, path: str | None = None, line: int | None = None) -> str:
    """
        Decode the escapes of the content of a `|` code line (`\\t`, `\\r`, `\\s` for a space, `\\\\`).

        Parameters
        ----------
        content : str
            Text after the `|`.
        path : str | None
            File being read, for error messages.
        line : int | None
            Line being read, for error messages.

        Returns
        ----------
        str
            The decoded text.

        Raises
        ----------
        IniSyntaxError
            The line contains an unknown escape or ends with a lone backslash.
    """
    decoded: list[str] = []
    index: int = 0
    while index < len(content):
        char: str = content[index]
        if char != "\\":
            decoded.append(char)
            index += 1
            continue
        escape: str = content[index + 1:index + 2]
        if escape not in CODE_ESCAPES:
            raise IniSyntaxError(
                f"Unknown escape '\\{escape}' in a code line.",
                "Use \\t, \\r, \\s (space) or \\\\ (backslash).",
                path=path, line=line,
            )
        decoded.append(CODE_ESCAPES[escape])
        index += 2
    return "".join(decoded)


@dataclass(frozen=True, slots=True)
class IniLine:
    """
        One continuation line of a value.
        (dataclass)

        Attributes
        ----------
        text : str
            Plain line: stripped text. Code line: decoded content after the `|`.
        line : int
            1-based line number in the file.
        code : bool
            Whether the line is a `|` code line.
    """

    text: str
    line: int
    code: bool


@dataclass(frozen=True, slots=True)
class IniEntry:
    """
        One `key = value` entry, with its continuation lines.
        (dataclass)

        Attributes
        ----------
        key : str
            The key.
        line : int
            1-based line of the key.
        first : str
            Text after `=` on the key line (stripped).
        continuation : tuple[IniLine, ...]
            Indented lines following the key line.
    """

    key: str
    line: int
    first: str
    continuation: tuple[IniLine, ...]

    @property
    def is_code(self) -> bool:
        """
            Whether the value is made of `|` code lines.

            Returns
            ----------
            bool
                True for a code block.
        """
        return any(item.code for item in self.continuation)

    @property
    def is_empty(self) -> bool:
        """
            Whether the value is empty, which means "not set".

            Returns
            ----------
            bool
                True when nothing follows `=`.
        """
        return not self.first and not self.continuation

    @property
    def value(self) -> str:
        """
            Plain value: first line and continuation lines joined with newlines (code: the decoded code lines).

            Returns
            ----------
            str
                The value.
        """
        if self.is_code:
            return self.code or ""
        parts: list[str] = ([self.first] if self.first else []) + [item.text for item in self.continuation]
        return "\n".join(parts)

    @property
    def code(self) -> str | None:
        """
            Decoded code block (lines joined with "\\n", no final newline), or None for a plain value.

            Returns
            ----------
            str | None
                The code.
        """
        if not self.is_code:
            return None
        return "\n".join(item.text for item in self.continuation)


@dataclass(slots=True)
class IniSection:
    """
        One `[section]` and its entries.
        (dataclass)

        Attributes
        ----------
        name : str
            Section name.
        line : int
            1-based line of the header.
        entries : dict[str, IniEntry]
            Entries by key, in file order.
    """

    name: str
    line: int
    entries: dict[str, IniEntry] = field(default_factory=dict)

    def get(self, key: str) -> IniEntry | None:
        """
            Get an entry.

            Parameters
            ----------
            key : str
                The key.

            Returns
            ----------
            IniEntry | None
                The entry, or None when absent.
        """
        return self.entries.get(key)

    def text(self, key: str) -> str | None:
        """
            Value of an entry, None when absent or empty ("not set").

            Parameters
            ----------
            key : str
                The key.

            Returns
            ----------
            str | None
                The value.
        """
        entry: IniEntry | None = self.entries.get(key)
        if entry is None or entry.is_empty:
            return None
        return entry.value


@dataclass(slots=True)
class IniDocument:
    """
        A parsed strict-INI file.
        (dataclass)

        Attributes
        ----------
        path : str
            File the document was read from (for messages).
        sections : dict[str, IniSection]
            Sections by name, in file order.
    """

    path: str
    sections: dict[str, IniSection] = field(default_factory=dict)


def parse_ini(text: str, path: str) -> IniDocument:
    """
        Parse a strict-INI text (plan 05, section 3, with the code-line extension of plan 03, section 5.1):
        no interpolation, no inline comments, duplicates are errors, values continue on indented lines, and
        indented lines starting with `|` are code lines kept byte for byte (then unescaped).

        Parameters
        ----------
        text : str
            Content of the file.
        path : str
            File name used in error messages.

        Returns
        ----------
        IniDocument
            The parsed document.

        Raises
        ----------
        IniSyntaxError
            The text breaks the dialect.
    """
    document: IniDocument = IniDocument(path)
    section: IniSection | None = None
    key: str | None = None
    key_line: int = 0
    first: str = ""
    continuation: list[IniLine] = []

    def close_entry() -> None:
        """
            Store the entry being read, if any.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            IniSyntaxError
                The value mixes code lines and plain lines.
        """
        nonlocal key, continuation
        if key is None or section is None:
            return
        codes: set[bool] = {item.code for item in continuation}
        if len(codes) > 1 or (True in codes and first):
            raise IniSyntaxError(f"Value of '{key}' mixes code lines ('|') and plain text.", path=path, line=key_line)
        section.entries[key] = IniEntry(key, key_line, first, tuple(continuation))
        key = None
        continuation = []

    lines: list[str] = text.lstrip("﻿").split("\n")
    for number, raw in enumerate(lines, start=1):
        line: str = raw[:-1] if raw.endswith("\r") else raw
        stripped: str = line.strip()
        indented: bool = line[:1] in (" ", "\t")
        if indented and stripped and key is not None:
            if stripped.startswith("|"):
                content: str = line[line.index("|") + 1:]
                continuation.append(IniLine(decode_code_line(content, path, number), number, True))
            elif not stripped.startswith(COMMENT_PREFIXES):
                continuation.append(IniLine(stripped, number, False))
            continue
        if not stripped:
            continue
        if stripped.startswith(COMMENT_PREFIXES):
            continue
        if indented:
            raise IniSyntaxError("Indented line outside of a value.", "Remove the indentation or put it under a key.", path=path, line=number)
        close_entry()
        header: re.Match[str] | None = SECTION_PATTERN.fullmatch(stripped)
        if header is not None:
            name: str = header.group(1).strip()
            if name in document.sections:
                raise IniSyntaxError(f"Duplicate section [{name}].", path=path, line=number)
            section = IniSection(name, number)
            document.sections[name] = section
            continue
        match: re.Match[str] | None = KEY_PATTERN.fullmatch(line.rstrip())
        if match is None:
            raise IniSyntaxError(f"Invalid line '{stripped}'.", "Expected '[section]', 'key = value' or a comment.", path=path, line=number)
        if section is None:
            raise IniSyntaxError(f"Key '{match.group(1)}' outside of any section.", path=path, line=number)
        if match.group(1) in section.entries:
            raise IniSyntaxError(f"Duplicate key '{match.group(1)}' in [{section.name}].", path=path, line=number)
        key = match.group(1)
        key_line = number
        first = match.group(2).strip()
    close_entry()
    return document
