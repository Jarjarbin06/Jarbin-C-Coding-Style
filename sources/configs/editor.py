import hashlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any


# Section header line: `[name]` at the start of a line.
HEADER_PATTERN: re.Pattern[str] = re.compile(r"\[([^\[\]]+)\]\s*")

# Indentation of the items of a multi-line value.
LIST_INDENT: str = "    "


class IniEditor:
    """
        Surgical editor of INI text (plan 05, CFG-01): changes only the lines of the keys and sections it is asked
        to change, so comments, blank lines and the order of everything else are kept byte for byte.

        Attributes
        ----------
        lines : list[str]
            Lines of the document, without line endings.
    """

    def __init__(self, text: str) -> None:
        """
            Load a document.

            Parameters
            ----------
            text : str
                INI text.

            Returns
            ----------
            None
                Nothing.
        """
        self.lines: list[str] = text.split("\n")
        if self.lines and self.lines[-1] == "":
            self.lines.pop()

    def text(self) -> str:
        """
            The edited document.

            Returns
            ----------
            str
                INI text with a final newline.
        """
        return "\n".join(self.lines) + "\n"

    def _section_span(self, section: str) -> tuple[int, int] | None:
        """
            Lines of a section: its header and everything up to the next header.

            Parameters
            ----------
            section : str
                Section name.

            Returns
            ----------
            tuple[int, int] | None
                (header index, end index exclusive), or None when the section does not exist.
        """
        start: int | None = None
        for index, line in enumerate(self.lines):
            match: re.Match[str] | None = HEADER_PATTERN.fullmatch(line)
            if match is None:
                continue
            if start is not None:
                return start, index
            if match.group(1).strip() == section:
                start = index
        return (start, len(self.lines)) if start is not None else None

    def _key_span(self, section: str, key: str) -> tuple[int, int] | None:
        """
            Lines of an entry: its key line and its indented continuation lines.

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key.

            Returns
            ----------
            tuple[int, int] | None
                (key index, end index exclusive), or None when the entry does not exist.
        """
        span: tuple[int, int] | None = self._section_span(section)
        if span is None:
            return None
        pattern: re.Pattern[str] = re.compile(re.escape(key) + r"[ \t]*=")
        for index in range(span[0] + 1, span[1]):
            if pattern.match(self.lines[index]):
                end: int = index + 1
                while end < span[1] and self.lines[end][:1] in (" ", "\t") and self.lines[end].strip():
                    end += 1
                return index, end
        return None

    def has_section(self, section: str) -> bool:
        """
            Whether a section exists.

            Parameters
            ----------
            section : str
                Section name.

            Returns
            ----------
            bool
                True when the section exists.
        """
        return self._section_span(section) is not None

    def get(self, section: str, key: str) -> str | None:
        """
            Raw value of a key: the text after `=`, with its continuation lines joined by newlines.

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key.

            Returns
            ----------
            str | None
                The value, or None when the key does not exist.
        """
        span: tuple[int, int] | None = self._key_span(section, key)
        if span is None:
            return None
        first: str = self.lines[span[0]].split("=", 1)[1].strip()
        rest: list[str] = [line.strip() for line in self.lines[span[0] + 1:span[1]]]
        return "\n".join(part for part in [first, *rest] if part) if rest else first

    def sections(self) -> list[str]:
        """
            Names of the sections, in document order.

            Returns
            ----------
            list[str]
                The names.
        """
        names: list[str] = []
        for line in self.lines:
            match: re.Match[str] | None = HEADER_PATTERN.fullmatch(line)
            if match is not None:
                names.append(match.group(1).strip())
        return names

    def set(self, section: str, key: str, value: str | list[str]) -> None:
        """
            Set a key, replacing its previous value or adding it at the end of its section (the section is
            appended to the document when missing).

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key.
            value : str | list[str]
                Single-line value, or items written one per indented line.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(value, list):
            entry: list[str] = [f"{key} ="] + [f"{LIST_INDENT}{item}" for item in value]
        else:
            entry = [f"{key} = {value}".rstrip()]
        existing: tuple[int, int] | None = self._key_span(section, key)
        if existing is not None:
            self.lines[existing[0]:existing[1]] = entry
            return
        span: tuple[int, int] | None = self._section_span(section)
        if span is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.extend([f"[{section}]", *entry])
            return
        insert: int = span[0] + 1
        for index in range(span[0] + 1, span[1]):
            stripped: str = self.lines[index].strip()
            if stripped and not stripped.startswith(("#", ";")):
                insert = index + 1
        self.lines[insert:insert] = entry

    def remove_key(self, section: str, key: str) -> bool:
        """
            Remove a key and its continuation lines.

            Parameters
            ----------
            section : str
                Section name.
            key : str
                Key.

            Returns
            ----------
            bool
                True when the key existed.
        """
        existing: tuple[int, int] | None = self._key_span(section, key)
        if existing is None:
            return False
        del self.lines[existing[0]:existing[1]]
        return True

    def remove_section(self, section: str) -> bool:
        """
            Remove a section with every line up to the next section (comments inside it included), without
            leaving two blank lines in a row.

            Parameters
            ----------
            section : str
                Section name.

            Returns
            ----------
            bool
                True when the section existed.
        """
        span: tuple[int, int] | None = self._section_span(section)
        if span is None:
            return False
        start, end = span
        del self.lines[start:end]
        previous_blank: bool = start == 0 or not self.lines[start - 1].strip()
        if start < len(self.lines) and previous_blank and not self.lines[start].strip():
            del self.lines[start]
        elif start == len(self.lines) and start > 0 and not self.lines[start - 1].strip():
            del self.lines[start - 1]
        return True


def text_digest(text: str) -> str:
    """
        SHA-256 of a configuration text (conflict detection of the UI, plan ui/06 section 7.5).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            Hexadecimal digest.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def edit_config_file(path: Path, change: Callable[[IniEditor], Any]) -> str:
    """
        Apply a change to a project config file with the line editor, write it atomically, then reload it; the
        original text is restored when the result is invalid (plan 17 UI-08: every settings write of `jccs rule` and
        of `jccs ui` goes through here).

        Parameters
        ----------
        path : Path
            The config file (`.JCCS/.jccs.ini`, or a `-c` file).
        change : Callable[[IniEditor], Any]
            Callable receiving the IniEditor.

        Returns
        ----------
        str
            The text written.

        Raises
        ----------
        ConfigError
            The edited config is invalid (the file is left unchanged).
        ProjectEnvironmentError
            The config file cannot be read or written.
    """
    from sources.configs.project import load_project_config_file
    from sources.errors.base import JccsError
    from sources.errors.environment import ProjectEnvironmentError
    from sources.outputs.report import write_atomically

    try:
        original: str = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot read '{path}': {error.strerror}.") from None
    editor: IniEditor = IniEditor(original)
    change(editor)
    text: str = editor.text()
    write_atomically(path, text)
    try:
        load_project_config_file(path)
    except JccsError:
        write_atomically(path, original)
        raise
    return text
