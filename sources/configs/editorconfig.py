"""
    Reader of `.editorconfig` files (plan 36, POLISH-04; plan 32, TEAM-05): the properties that apply to one project
    file, from the files of its folder up to the project root (a file with `root = true` stops the search). Nearer
    files win, and in one file the later sections win. Only reading: JCCS never writes an `.editorconfig`.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from sources.constants import EDITORCONFIG_FILE_NAME


@dataclass(frozen=True, slots=True)
class EditorconfigSection:
    """
        One `[glob]` section of an `.editorconfig` file.
        (dataclass)

        Attributes
        ----------
        glob : str
            The glob as written.
        pattern : re.Pattern[str]
            Compiled glob, matched against the path relative to the folder of the file.
        properties : dict[str, str]
            Property names and values, both in lower case.
    """

    glob: str
    pattern: re.Pattern[str]
    properties: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EditorconfigFile:
    """
        A parsed `.editorconfig` file.
        (dataclass)

        Attributes
        ----------
        root : bool
            `root = true` before the first section: the search for files stops here.
        sections : tuple[EditorconfigSection, ...]
            Sections in file order.
    """

    root: bool = False
    sections: tuple[EditorconfigSection, ...] = ()


def _range(low: str, high: str) -> str:
    """
        Regular expression of a `{low..high}` integer range.

        Parameters
        ----------
        low : str
            First integer.
        high : str
            Last integer.

        Returns
        ----------
        str
            An alternation of the integers, or an integer pattern when the range is wide.
    """
    first, last = sorted((int(low), int(high)))
    if last - first > 1000:
        return r"-?\d+"
    return "(?:" + "|".join(str(value) for value in range(first, last + 1)) + ")"


def glob_pattern(glob: str) -> re.Pattern[str]:
    """
        Compile an editorconfig glob: `*` (not `/`), `**` (any text), `?`, `[name]`, `[!name]`, `{a,b}`,
        `{1..9}`. A glob without `/` matches a file name at any depth; a glob with `/` is relative to the folder of
        the `.editorconfig` file (a leading `/` is dropped).

        Parameters
        ----------
        glob : str
            The glob.

        Returns
        ----------
        re.Pattern[str]
            The compiled pattern, matched with `fullmatch` against a relative POSIX path.
    """
    text: str = glob
    anywhere: bool = "/" not in text
    text = text.lstrip("/")
    parts: list[str] = []
    index: int = 0
    depth: int = 0
    while index < len(text):
        char: str = text[index]
        if char == "\\" and index + 1 < len(text):
            parts.append(re.escape(text[index + 1]))
            index += 2
            continue
        if char == "*":
            if text.startswith("**", index):
                parts.append(".*")
                index += 2
                continue
            parts.append("[^/]*")
        elif char == "?":
            parts.append("[^/]")
        elif char == "[":
            closing: int = text.find("]", index + 1)
            if closing == -1:
                parts.append(re.escape(char))
            else:
                inside: str = text[index + 1:closing]
                negated: bool = inside.startswith("!")
                body: str = inside[1:] if negated else inside
                parts.append("[" + ("^" if negated else "") + body.replace("\\", "\\\\") + "]")
                index = closing + 1
                continue
        elif char == "{":
            closing = text.find("}", index + 1)
            found: re.Match[str] | None = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", text[index + 1:closing]) if closing != -1 else None
            if found is not None:
                parts.append(_range(found.group(1), found.group(2)))
                index = closing + 1
                continue
            if closing == -1 or "," not in text[index + 1:closing]:
                parts.append(re.escape(char))
            else:
                parts.append("(?:")
                depth += 1
        elif char == "," and depth:
            parts.append("|")
        elif char == "}" and depth:
            parts.append(")")
            depth -= 1
        else:
            parts.append(re.escape(char))
        index += 1
    body_pattern: str = "".join(parts) + ")" * depth
    return re.compile(("(?:.*/)?" if anywhere else "") + body_pattern)


def parse_editorconfig(text: str) -> EditorconfigFile:
    """
        Parse the text of an `.editorconfig` file. Comments start with `#` or `;`; lines that are neither a section
        nor `key = value` are ignored, as editors do.

        Parameters
        ----------
        text : str
            The file content.

        Returns
        ----------
        EditorconfigFile
            The file.
    """
    root: bool = False
    sections: list[EditorconfigSection] = []
    current: EditorconfigSection | None = None
    for raw in text.splitlines():
        line: str = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            glob: str = line[1:-1]
            current = EditorconfigSection(glob, glob_pattern(glob))
            sections.append(current)
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        name: str = key.strip().lower()
        value = value.strip()
        if current is None:
            if name == "root":
                root = value.lower() == "true"
            continue
        current.properties[name] = value.lower()
    return EditorconfigFile(root, tuple(sections))


class EditorconfigReader:
    """
        Properties of the files of one project, from its `.editorconfig` files (read once each).
        (class)

        Attributes
        ----------
        root : Path
            Project root; files above it are not read.
    """

    def __init__(self, root: Path) -> None:
        """
            Prepare a reader.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            None
                Nothing.
        """
        self.root: Path = root
        self._files: dict[str, EditorconfigFile | None] = {}

    def _file(self, folder: str) -> EditorconfigFile | None:
        """
            The `.editorconfig` of a project folder, parsed once.

            Parameters
            ----------
            folder : str
                Relative POSIX folder ("" for the root).

            Returns
            ----------
            EditorconfigFile | None
                The file, or None when the folder has none or it cannot be read.
        """
        if folder not in self._files:
            path: Path = self.root / folder / EDITORCONFIG_FILE_NAME if folder else self.root / EDITORCONFIG_FILE_NAME
            try:
                self._files[folder] = parse_editorconfig(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else None
            except OSError:
                self._files[folder] = None
        return self._files[folder]

    def properties(self, path: str) -> dict[str, str]:
        """
            Properties of one project file.

            Parameters
            ----------
            path : str
                Relative POSIX path of the file.

            Returns
            ----------
            dict[str, str]
                Property names and values (lower case); empty without `.editorconfig`.
        """
        parts: list[str] = path.split("/")[:-1]
        folders: list[str] = ["/".join(parts[:count]) for count in range(len(parts), -1, -1)]
        chain: list[tuple[str, EditorconfigFile]] = []
        for folder in folders:
            found: EditorconfigFile | None = self._file(folder)
            if found is None:
                continue
            chain.append((folder, found))
            if found.root:
                break
        values: dict[str, str] = {}
        for folder, found in reversed(chain):
            relative: str = path[len(folder) + 1:] if folder else path
            for section in found.sections:
                if section.pattern.fullmatch(relative):
                    values.update(section.properties)
        return values

    @property
    def found(self) -> bool:
        """
            Whether the project root holds an `.editorconfig` (the cheap test before reading every folder).

            Returns
            ----------
            bool
                True when it does.
        """
        return (self.root / EDITORCONFIG_FILE_NAME).is_file()
