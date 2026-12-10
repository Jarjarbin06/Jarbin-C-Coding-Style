import time
from collections.abc import Mapping, Sequence
from pathlib import Path


def plural(count: int, word: str, plural_word: str | None = None) -> str:
    """
        Count with its word, in agreement (ui/03 section 7.1): `1 finding`, `2 findings`, `0 findings`.

        Parameters
        ----------
        count : int
            The count.
        word : str
            Singular word.
        plural_word : str | None
            Plural word (default: word + "s").

        Returns
        ----------
        str
            The text.
    """
    return f"{count} {word if count == 1 else (plural_word or word + 's')}"


def percent(value: float) -> str:
    """
        Percentage as an integer and `%` (ui/03 section 7.2).

        Parameters
        ----------
        value : float
            Between 0 and 100.

        Returns
        ----------
        str
            The text (`57%`).
    """
    return f"{round(value)}%"


def density(value: float) -> str:
    """
        Findings per kLOC with one decimal (ui/03 section 7.2).

        Parameters
        ----------
        value : float
            The density.

        Returns
        ----------
        str
            The text (`1.5 per kLOC`).
    """
    return f"{value:.1f} per kLOC"


def size(value: int) -> str:
    """
        Size in base 1024, one decimal above 1 KiB (ui/03 section 7.2).

        Parameters
        ----------
        value : int
            Bytes.

        Returns
        ----------
        str
            The text (`812 B`, `12.4 KiB`).
    """
    amount: float = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            return f"{int(amount)} B" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GiB"


def date_time(timestamp: float) -> str:
    """
        Local date and time `YYYY-MM-DD HH:MM` (ui/03 section 7.2).

        Parameters
        ----------
        timestamp : float
            Seconds since the epoch.

        Returns
        ----------
        str
            The text.
    """
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(timestamp))


def clock_time(timestamp: float) -> str:
    """
        Local time `HH:MM:SS` (header and jobs panel only, ui/03 section 7.2).

        Parameters
        ----------
        timestamp : float
            Seconds since the epoch.

        Returns
        ----------
        str
            The text.
    """
    return time.strftime("%H:%M:%S", time.localtime(timestamp))


def seconds(value: float) -> str:
    """
        Duration (ui/03 section 7.2): `0.42 s`, `3.1 s`, `42 s`, `2 min 05 s`, `1 h 02 min`.

        Parameters
        ----------
        value : float
            Seconds.

        Returns
        ----------
        str
            The text.
    """
    if value < 10:
        return f"{value:.2g} s" if value < 1 else f"{value:.1f} s"
    if value < 60:
        return f"{int(value)} s"
    if value < 3600:
        return f"{int(value // 60)} min {int(value % 60):02d} s"
    return f"{int(value // 3600)} h {int(value % 3600 // 60):02d} min"


def running_clock(value: float) -> str:
    """
        Running clock `m:ss`, `h:mm:ss` from one hour (jobs panel).

        Parameters
        ----------
        value : float
            Seconds.

        Returns
        ----------
        str
            The text.
    """
    total: int = int(value)
    if total < 3600:
        return f"{total // 60}:{total % 60:02d}"
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def delta(value: int | float, symbols: Mapping[str, str]) -> str:
    """
        Signed change with its arrow (ui/03 section 7.2): `↑ 4`, `↓ 2`, `→ 0`.

        Parameters
        ----------
        value : int | float
            The change.
        symbols : Mapping[str, str]
            Symbol set.

        Returns
        ----------
        str
            The text.
    """
    if value > 0:
        return f"{symbols['trend_up']} {value:g}"
    if value < 0:
        return f"{symbols['trend_down']} {-value:g}"
    return f"{symbols['trend_flat']} 0"


def relative_age(timestamp: float, now: float) -> str:
    """
        Relative date for tooltips (`2 min ago`).

        Parameters
        ----------
        timestamp : float
            Seconds since the epoch.
        now : float
            Current time.

        Returns
        ----------
        str
            The text.
    """
    age: float = max(0.0, now - timestamp)
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{int(age // 60)} min ago"
    if age < 86400:
        return plural(int(age // 3600), "hour") + " ago"
    return plural(int(age // 86400), "day") + " ago"


def home_relative(path: Path, env: Mapping[str, str]) -> str:
    """
        Path outside the project: under the home directory it starts with `~/` (ui/03 section 7.3).

        Parameters
        ----------
        path : Path
            Absolute path.
        env : Mapping[str, str]
            Environment (HOME).

        Returns
        ----------
        str
            The text.
    """
    home: str = env.get("HOME", "")
    if home:
        try:
            relative: Path = path.relative_to(home)
        except ValueError:
            return str(path)
        return "~" if str(relative) == "." else f"~/{relative}"
    return str(path)


def project_relative(path: Path, root: Path | None, env: Mapping[str, str]) -> str:
    """
        Path for display: relative inside the project, `~/...` or absolute outside (ui/03 section 7.3).

        Parameters
        ----------
        path : Path
            The path.
        root : Path | None
            Project root.
        env : Mapping[str, str]
            Environment.

        Returns
        ----------
        str
            The text.
    """
    if root is not None:
        try:
            return str(path.relative_to(root)) if path.is_absolute() else str(path)
        except ValueError:
            pass
    return home_relative(path, env)


def truncate(text: str, width: int, ellipsis: str = "…") -> str:
    """
        Cut a text to a width with an ellipsis (ui/03 section 4.7).

        Parameters
        ----------
        text : str
            Text.
        width : int
            Cells.
        ellipsis : str
            Ellipsis of the symbol set.

        Returns
        ----------
        str
            The text, at most `width` characters.
    """
    if len(text) <= width:
        return text
    if width <= len(ellipsis):
        return ellipsis[:width]
    return text[:width - len(ellipsis)] + ellipsis


def list_names(names: Sequence[str], limit: int = 10) -> str:
    """
        Items of a confirmation: at most `limit` names, then `and N more` (ui/03 section 7.6).

        Parameters
        ----------
        names : Sequence[str]
            Names.
        limit : int
            Names shown.

        Returns
        ----------
        str
            One name per line.
    """
    shown: list[str] = list(names[:limit])
    if len(names) > limit:
        shown.append(f"and {len(names) - limit} more")
    return "\n".join(shown)
