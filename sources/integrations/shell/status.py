from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from sources.enums import PromptSymbols, RunState


# Path of the status file below a project root (plan 14, section 5.1).
STATUS_RELATIVE_PATH: str = ".JCCS/status"

# Seconds after which the prompt marks a status as stale (plan 14, section 5.2).
STALE_AFTER_SECONDS: int = 3600

# Name around the mark of the segment, so the segment says it comes from JCCS: `JCCS(✘ 12)`.
SEGMENT_LABEL: str = "JCCS"

# Number of fields of a status line read by the prompt; extra fields are ignored.
STATUS_FIELD_COUNT: int = 6


@dataclass(frozen=True, slots=True)
class SymbolSet:
    """
        Marks of the prompt segment for one symbol set (plan 14, section 5.2); the segment is
        `JCCS(<mark><stale>)`.
        (dataclass)

        Attributes
        ----------
        passed : str
            Mark of a passing project.
        failed : str
            Mark of a failing project, followed by a space and the counted findings.
        error : str
            Mark of a project whose last run ended with an error.
        stale : str
            Added after the mark when the status is older than STALE_AFTER_SECONDS.
    """

    passed: str
    failed: str
    error: str
    stale: str


# Segment texts of each symbol set. Nerd glyphs are Font Awesome code points of Nerd Fonts (check, times, warning,
# clock).
SYMBOL_SETS: MappingProxyType[PromptSymbols, SymbolSet] = MappingProxyType({
    PromptSymbols.UNICODE: SymbolSet("✔", "✘", "!", "~"),
    PromptSymbols.ASCII: SymbolSet("+", "x", "!", "~"),
    PromptSymbols.NERD: SymbolSet("\uf00c", "\uf00d", "\uf071", " \uf017"),
})


@dataclass(frozen=True, slots=True)
class PromptStatus:
    """
        Fields of a status line the prompt uses.
        (dataclass)

        Attributes
        ----------
        state : RunState
            pass, fail or error.
        counted : str
            Counted findings as written ("-" for an error).
        epoch : int | None
            End of the run in Unix seconds, or None when the field is not a number.
    """

    state: RunState
    counted: str
    epoch: int | None


def find_status(start: Path) -> Path | None:
    """
        The status file of the project that contains a directory: the first `.JCCS/status` found from the
        directory up to `/` (the walk-up of the shell snippets).

        Parameters
        ----------
        start : Path
            Absolute directory to start from.

        Returns
        ----------
        Path | None
            The readable status file, or None.
    """
    for directory in (start, *start.parents):
        candidate: Path = directory / STATUS_RELATIVE_PATH
        if candidate.is_file():
            return candidate
    return None


def parse_status(line: str) -> PromptStatus | None:
    """
        Read a status line. Only the state, the counted findings and the epoch are used; extra fields are ignored,
        so that later versions can append fields.

        Parameters
        ----------
        line : str
            First line of the status file.

        Returns
        ----------
        PromptStatus | None
            The fields, or None when the state is unknown or the line is empty.
    """
    fields: list[str] = line.split(" ")[:STATUS_FIELD_COUNT]
    try:
        state: RunState = RunState(fields[0].strip())
    except ValueError:
        return None
    counted: str = fields[1].strip() if len(fields) > 1 else ""
    epoch_text: str = fields[4].strip() if len(fields) > 4 else ""
    return PromptStatus(state, counted, int(epoch_text) if epoch_text.isdigit() else None)


def render_segment(status: PromptStatus, symbols: PromptSymbols, now: int) -> str:
    """
        Prompt segment of a status, `JCCS(<mark>)`, with the stale mark when the run is older than
        STALE_AFTER_SECONDS.

        Parameters
        ----------
        status : PromptStatus
            The status.
        symbols : PromptSymbols
            Symbol set.
        now : int
            Current Unix time, in seconds.

        Returns
        ----------
        str
            The segment.
    """
    texts: SymbolSet = SYMBOL_SETS[symbols]
    if status.state is RunState.PASS:
        mark: str = texts.passed
    elif status.state is RunState.FAIL:
        mark = f"{texts.failed} {status.counted}"
    else:
        mark = texts.error
    if status.epoch is not None and now - status.epoch > STALE_AFTER_SECONDS:
        mark += texts.stale
    return f"{SEGMENT_LABEL}({mark})"


def read_segment(start: Path, symbols: PromptSymbols, now: int) -> str | None:
    """
        Prompt segment of the project that contains a directory, computed like the shell snippets
        (`jccs prompt --status`).

        Parameters
        ----------
        start : Path
            Absolute directory to start from.
        symbols : PromptSymbols
            Symbol set.
        now : int
            Current Unix time, in seconds.

        Returns
        ----------
        str | None
            The segment, or None without a readable, valid status file.
    """
    path: Path | None = find_status(start)
    if path is None:
        return None
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            line: str = stream.readline()
    except OSError:
        return None
    status: PromptStatus | None = parse_status(line)
    return None if status is None else render_segment(status, symbols, now)
