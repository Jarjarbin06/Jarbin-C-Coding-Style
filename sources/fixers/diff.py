import difflib
from collections.abc import Iterable

from sources.constants import FIX_CONTEXT_LINES, NO_NEWLINE_MARKER


def _lines(content: bytes) -> list[str]:
    """
        Lines of a file, ends of line kept.

        Parameters
        ----------
        content : bytes
            Content of the file.

        Returns
        ----------
        list[str]
            The lines.
    """
    return content.decode("utf-8", "surrogateescape").splitlines(keepends=True)


def unified_diff(path: str, before: bytes, after: bytes) -> str:
    """
        Unified diff of one file (`a/<path>`, `b/<path>`, 3 context lines), git style for a missing final line
        break.

        Parameters
        ----------
        path : str
            File, relative POSIX path.
        before : bytes
            Original content.
        after : bytes
            Fixed content.

        Returns
        ----------
        str
            The diff ("" when the contents are equal).
    """
    parts: list[str] = []
    for line in difflib.unified_diff(_lines(before), _lines(after), f"a/{path}", f"b/{path}", n=FIX_CONTEXT_LINES):
        if line.startswith(("---", "+++")):
            parts.append(line.rstrip("\r\n") + "\n")
        elif line.endswith(("\n", "\r")):
            parts.append(line)
        else:
            parts.append(line + "\n" + NO_NEWLINE_MARKER)
    return "".join(parts)


def project_diff(changes: Iterable[tuple[str, bytes, bytes]]) -> str:
    """
        Unified diff of several files, in path order (deterministic).

        Parameters
        ----------
        changes : Iterable[tuple[str, bytes, bytes]]
            (path, original content, fixed content) of every file.

        Returns
        ----------
        str
            The diff.
    """
    return "".join(unified_diff(path, before, after) for path, before, after in sorted(changes, key=lambda change: change[0]))
