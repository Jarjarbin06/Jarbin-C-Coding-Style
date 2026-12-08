import shutil
from collections.abc import Sequence
from typing import Any

from sources.constants import DEFAULT_TERMINAL_WIDTH
from sources.services import Services


def text_table(headers: Sequence[str], rows: Sequence[Sequence[str]], right: frozenset[int]) -> list[str]:
    """
        Lines of a text table: columns separated by two spaces, the columns of `right` aligned right.

        Parameters
        ----------
        headers : Sequence[str]
            Column titles.
        rows : Sequence[Sequence[str]]
            Cells.
        right : frozenset[int]
            Indexes of the right-aligned columns.

        Returns
        ----------
        list[str]
            The header line and one line per row.
    """
    widths: list[int] = [max(len(cell) for cell in column) for column in zip(headers, *rows)]
    lines: list[str] = []
    for cells in (headers, *rows):
        parts: list[str] = [cell.rjust(widths[index]) if index in right else cell.ljust(widths[index]) for index, cell in enumerate(cells)]
        lines.append("  ".join(parts).rstrip())
    return lines


def terminal_width(services: Services) -> int:
    """
        Terminal width: COLUMNS of the environment, else the size of the terminal, else DEFAULT_TERMINAL_WIDTH.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        int
            Columns.
    """
    columns: str = services.env.get("COLUMNS", "")
    if columns.isdigit() and int(columns) > 0:
        return int(columns)
    return shutil.get_terminal_size((DEFAULT_TERMINAL_WIDTH, 24)).columns


def ascii_only(stream: Any) -> bool:
    """
        Whether a stream cannot take UTF-8 block characters (charts then use ASCII).

        Parameters
        ----------
        stream : Any
            The output stream.

        Returns
        ----------
        bool
            True when its encoding is not UTF-8.
    """
    encoding: str = (getattr(stream, "encoding", None) or "utf-8").lower().replace("-", "")
    return encoding != "utf8"
