import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from math import floor
from pathlib import Path
from typing import Any


# Range presets of History (ui/07 section 4.1): `--limit` values, 0 for all.
LIMIT_PRESETS: tuple[int, ...] = (20, 50, 100, 500, 0)

# Since presets of History: `--since` values, "" for any.
SINCE_PRESETS: tuple[tuple[str, str], ...] = (("", "any"), ("1d", "1 day"), ("7d", "7 days"), ("30d", "30 days"), ("90d", "90 days"))

# Default `--limit` of `history` (CLI default).
DEFAULT_LIMIT: int = 20

# Chart metrics, in the order `M` cycles them (`history --metric`).
METRICS: tuple[str, ...] = ("counted", "score", "severity")

# Severity series of the `severity` metric, as the CLI draws them.
SEVERITY_SERIES: tuple[str, ...] = ("fatal", "major", "minor", "info")

# Stats sections in CLI order (`--by` values).
STATS_SECTIONS: tuple[str, ...] = ("rule", "file", "category", "ruleset", "language", "directory", "severity")

# Severity levels, lowest first.
SEVERITY_LEVELS: tuple[str, ...] = ("info", "minor", "major", "fatal")

# Default `--top` of `stats`.
DEFAULT_TOP: int = 10

# Largest score (`--fail-under` bound).
MAXIMUM_SCORE: int = 100

# Copies larger than this turn into a save (ui/07 section 11, ui/06 section 8.9).
COPY_LIMIT: int = 64 * 1024

# Characters of a commit in the table.
SHORT_COMMIT: int = 7


@dataclass(frozen=True, slots=True)
class Column:
    """
        One column of the History run table (ui/07 section 4.3).
        (dataclass)

        Attributes
        ----------
        key : str
            Column id (kept in the UI state).
        title : str
            Header.
        shown : bool
            Shown by default.
        narrow : bool
            Kept at 80 columns.
        right : bool
            Right-aligned.
    """

    key: str
    title: str
    shown: bool = True
    narrow: bool = False
    right: bool = False


# Columns of the run table, in order.
RUN_COLUMNS: tuple[Column, ...] = (
    Column("date", "Date", narrow=True),
    Column("version", "Version"),
    Column("scope", "Scope", narrow=True),
    Column("files", "Files", right=True),
    Column("fatal", "Fatal", right=True),
    Column("major", "Major", right=True),
    Column("minor", "Minor", right=True),
    Column("info", "Info", right=True),
    Column("counted", "Counted", narrow=True, right=True),
    Column("score", "Score", narrow=True, right=True),
    Column("delta", "Delta", narrow=True, right=True),
    Column("result", "Result"),
    Column("commit", "Commit", narrow=True),
    Column("id", "Id", shown=False, right=True),
    Column("lines", "Lines", shown=False, right=True),
    Column("review", "Review", shown=False, right=True),
    Column("hidden", "Hidden", shown=False, right=True),
    Column("duration", "Duration", shown=False, right=True),
    Column("branch", "Branch", shown=False),
    Column("selection", "Selection", shown=False),
)


@dataclass(frozen=True, slots=True)
class HistoryRange:
    """
        Range flags of History (ui/07 section 4.1).
        (dataclass)

        Attributes
        ----------
        limit : int
            `--limit`, 0 for all.
        since : str
            `--since`, "" for any.
        all_scopes : bool
            `--all-scopes`.
    """

    limit: int = DEFAULT_LIMIT
    since: str = ""
    all_scopes: bool = False

    def flags(self) -> list[str]:
        """
            Flags of the range, as `history` takes them.

            Returns
            ----------
            list[str]
                The flags.
        """
        flags: list[str] = ["--limit", str(self.limit)]
        if self.since:
            flags += ["--since", self.since]
        if self.all_scopes:
            flags.append("--all-scopes")
        return flags

    def label(self) -> str:
        """
            Short text of the range (`last 20, full runs`).

            Returns
            ----------
            str
                The text.
        """
        limit: str = "all" if self.limit == 0 else f"last {self.limit}"
        since: str = "" if not self.since else f", since {since_label(self.since)}"
        return f"{limit}{since}, {'all runs' if self.all_scopes else 'full runs'}"

    def to_state(self) -> dict[str, Any]:
        """
            The range as saved in `state.json`.

            Returns
            ----------
            dict[str, Any]
                The values.
        """
        return {"limit": self.limit, "since": self.since, "all_scopes": self.all_scopes}

    @staticmethod
    def from_state(data: Any) -> "HistoryRange":
        """
            The range saved in `state.json` (defaults for missing or invalid values).

            Parameters
            ----------
            data : Any
                The saved values.

            Returns
            ----------
            HistoryRange
                The range.
        """
        if not isinstance(data, Mapping):
            return HistoryRange()
        limit: Any = data.get("limit", DEFAULT_LIMIT)
        since: Any = data.get("since", "")
        return HistoryRange(limit if isinstance(limit, int) and limit >= 0 else DEFAULT_LIMIT,
                            since if isinstance(since, str) else "", bool(data.get("all_scopes", False)))


@dataclass(frozen=True, slots=True)
class StatsOptions:
    """
        Toolbar of Stats (ui/07 section 5.1).
        (dataclass)

        Attributes
        ----------
        sections : tuple[str, ...]
            Checked sections (`--by`), in CLI order.
        graph : bool
            Bars view (`--graph`).
        top : int
            `--top`.
        all_rows : bool
            `--all-rows`.
        fail_on : str | None
            `--fail-on`, None for the recorded one.
        min_severity : str
            `--min-severity`.
    """

    sections: tuple[str, ...] = STATS_SECTIONS
    graph: bool = False
    top: int = DEFAULT_TOP
    all_rows: bool = False
    fail_on: str | None = None
    min_severity: str = "info"

    def flags(self, *, export: bool = False) -> list[str]:
        """
            Flags of the toolbar, as `stats` takes them; the export leaves out `--graph` and `--all-rows` (ST11).

            Parameters
            ----------
            export : bool
                Whether the flags are those of `--json`.

            Returns
            ----------
            list[str]
                The flags.
        """
        flags: list[str] = []
        if set(self.sections) != set(STATS_SECTIONS):
            for section in STATS_SECTIONS:
                if section in self.sections:
                    flags += ["--by", section]
        if self.top != DEFAULT_TOP:
            flags += ["--top", str(self.top)]
        if self.all_rows and not export:
            flags.append("--all-rows")
        if self.graph and not export:
            flags.append("--graph")
        if self.fail_on is not None:
            flags += ["--fail-on", self.fail_on]
        if self.min_severity != "info":
            flags += ["--min-severity", self.min_severity]
        return flags

    def toggle_section(self, section: str) -> "StatsOptions":
        """
            Check or uncheck a section; the last checked one stays (ui/07 section 5.1).

            Parameters
            ----------
            section : str
                The section.

            Returns
            ----------
            StatsOptions
                The new options (unchanged when it was the last one).
        """
        if section in self.sections:
            if len(self.sections) == 1:
                return self
            return replace(self, sections=tuple(item for item in self.sections if item != section))
        return replace(self, sections=tuple(item for item in STATS_SECTIONS if item in self.sections or item == section))


@dataclass(frozen=True, slots=True)
class ScoreOptions:
    """
        Toolbar of Score (ui/07 section 6).
        (dataclass)

        Attributes
        ----------
        strict : bool
            `--strict`.
        fail_under : int | None
            `--fail-under`, None when not set.
    """

    strict: bool = False
    fail_under: int | None = None

    def flags(self) -> list[str]:
        """
            Flags of the toolbar, as `score` takes them.

            Returns
            ----------
            list[str]
                The flags.
        """
        flags: list[str] = []
        if self.strict:
            flags.append("--strict")
        if self.fail_under is not None:
            flags += ["--fail-under", str(self.fail_under)]
        return flags


@dataclass
class ChartData:
    """
        What RunChart draws (ui/07 section 4.2).
        (dataclass)

        Attributes
        ----------
        series : dict[str, list[int]]
            Values per series (one for `counted` and `score`, four for `severity`), oldest first.
        labels : list[str]
            Local date of each run, oldest first.
        partial : list[bool]
            Whether each run is partial.
        run_ids : list[int]
            Run id of each column.
        threshold : int | None
            `fail under` line (metric score only).
    """

    series: dict[str, list[int]] = field(default_factory=dict)
    labels: list[str] = field(default_factory=list)
    partial: list[bool] = field(default_factory=list)
    run_ids: list[int] = field(default_factory=list)
    threshold: int | None = None


def since_label(value: str) -> str:
    """
        Text of a `--since` value (`7 days`, `2026-11-01`).

        Parameters
        ----------
        value : str
            The value.

        Returns
        ----------
        str
            The text.
    """
    for preset, label in SINCE_PRESETS:
        if preset == value:
            return label
    return value


def command_text(argv: Sequence[str]) -> str:
    """
        A command line as the user types it (`jccs stats --top 5`).

        Parameters
        ----------
        argv : Sequence[str]
            Arguments after `jccs`.

        Returns
        ----------
        str
            The text.
    """
    return " ".join(["jccs", *(shlex.quote(item) for item in argv)])


def history_argv(root: Path | None, history_range: HistoryRange, *, metric: str = "counted", as_json: bool = False) -> tuple[str, ...]:
    """
        `history` command line of History (`-r` names the session root; None leaves it out for display).

        Parameters
        ----------
        root : Path | None
            Project root, None to leave `-r` out.
        history_range : HistoryRange
            Range.
        metric : str
            Chart metric (`--graph --metric` when not counted).
        as_json : bool
            Whether `--json` is added.

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    argv: list[str] = ["history"]
    if root is not None:
        argv += ["-r", str(root)]
    argv += history_range.flags()
    if as_json:
        argv.append("--json")
    elif metric != METRICS[0]:
        argv += ["--graph", "--metric", metric]
    return tuple(argv)


def stats_argv(root: Path | None, options: StatsOptions, *, as_json: bool = False) -> tuple[str, ...]:
    """
        `stats` command line of the Stats toolbar.

        Parameters
        ----------
        root : Path | None
            Project root, None to leave `-r` out.
        options : StatsOptions
            Toolbar.
        as_json : bool
            Whether `--json` is added (without `--graph` and `--all-rows`).

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    argv: list[str] = ["stats"]
    if root is not None:
        argv += ["-r", str(root)]
    argv += options.flags(export=as_json)
    if as_json:
        argv.append("--json")
    return tuple(argv)


def score_argv(root: Path | None, options: ScoreOptions, *, extra: Sequence[str] = ()) -> tuple[str, ...]:
    """
        `score` command line of the Score toolbar.

        Parameters
        ----------
        root : Path | None
            Project root, None to leave `-r` out.
        options : ScoreOptions
            Toolbar.
        extra : Sequence[str]
            Output flags (`--json`, `--shields`, `--badge <path>`).

        Returns
        ----------
        tuple[str, ...]
            The arguments.
    """
    argv: list[str] = ["score"]
    if root is not None:
        argv += ["-r", str(root)]
    return tuple(argv + options.flags() + list(extra))


def next_metric(metric: str) -> str:
    """
        Metric after another one (`M`).

        Parameters
        ----------
        metric : str
            Current metric.

        Returns
        ----------
        str
            The next one.
    """
    return METRICS[(METRICS.index(metric) + 1) % len(METRICS)] if metric in METRICS else METRICS[0]


def validate_limit(text: str) -> str | None:
    """
        Error of a custom limit (integer >= 0, as `--limit`), None when valid.

        Parameters
        ----------
        text : str
            The value.

        Returns
        ----------
        str | None
            The error.
    """
    value: str = text.strip()
    if not value.isdigit():
        return f"Invalid --limit value '{value}'. Give a whole number, 0 for all runs."
    return None


def validate_top(text: str) -> str | None:
    """
        Error of a Top value (integer >= 1, as `--top`), None when valid.

        Parameters
        ----------
        text : str
            The value.

        Returns
        ----------
        str | None
            The error.
    """
    value: str = text.strip()
    if not value.isdigit() or int(value) < 1:
        return f"Invalid --top value '{value}'. Give a whole number of 1 or more."
    return None


def validate_fail_under(text: str) -> str | None:
    """
        Error of a fail-under value (0 to 100, empty clears it), None when valid (SC2).

        Parameters
        ----------
        text : str
            The value.

        Returns
        ----------
        str | None
            The error.
    """
    value: str = text.strip()
    if not value:
        return None
    if not value.isdigit():
        return f"Invalid --fail-under value '{value}'. Give a whole number from 0 to {MAXIMUM_SCORE}."
    if int(value) > MAXIMUM_SCORE:
        return f"--fail-under must be between 0 and {MAXIMUM_SCORE} (got {int(value)})."
    return None


def lower_min_severity(min_severity: str, fail_on: str) -> str:
    """
        Min severity as `stats` applies it: lowered to fail on (ST8).

        Parameters
        ----------
        min_severity : str
            Asked value.
        fail_on : str
            Effective fail on.

        Returns
        ----------
        str
            Applied value.
    """
    if SEVERITY_LEVELS.index(min_severity) > SEVERITY_LEVELS.index(fail_on):
        return fail_on
    return min_severity


def step_severity(level: str, step: int) -> str:
    """
        Severity one step lower or higher, clamped.

        Parameters
        ----------
        level : str
            Current level.
        step : int
            -1 or +1.

        Returns
        ----------
        str
            The new level.
    """
    index: int = max(0, min(len(SEVERITY_LEVELS) - 1, SEVERITY_LEVELS.index(level) + step))
    return SEVERITY_LEVELS[index]


def chart_data(rows: Sequence[Any], metric: str, threshold: int | None = None) -> ChartData:
    """
        Series of the chart from the History rows (newest first), oldest left.

        Parameters
        ----------
        rows : Sequence[Any]
            RunRow objects, newest first.
        metric : str
            `counted`, `score` or `severity`.
        threshold : int | None
            Fail under value (drawn for the score metric).

        Returns
        ----------
        ChartData
            The data.
    """
    ordered: list[Any] = list(reversed(rows))
    series: dict[str, list[int]]
    if metric == "severity":
        series = {name: [int(row.payload[name]) for row in ordered] for name in SEVERITY_SERIES}
    else:
        series = {metric: [int(row.payload[metric]) for row in ordered]}
    return ChartData(series, [row.day for row in ordered], [row.payload["scope"] != "full" for row in ordered],
                     [row.id for row in ordered], threshold if metric == "score" else None)


def column_units(value: int, low: int, high: int, height: int) -> int:
    """
        Height of a bar in eighths of a cell: the CLI levels scaled to the chart height; every bar shows at least
        one eighth, a flat series sits at half height.

        Parameters
        ----------
        value : int
            The value.
        low : int
            Lowest value of the scale.
        high : int
            Highest value of the scale.
        height : int
            Lines of the chart.

        Returns
        ----------
        int
            Eighths, 1 to height * 8.
    """
    top: int = height * 8
    if high == low:
        return max(1, top // 2)
    return floor((value - low) * (top - 1) / (high - low) + 0.5) + 1


def bar_cells(units: int, height: int, levels: str) -> list[str]:
    """
        Characters of one bar, top line first.

        Parameters
        ----------
        units : int
            Height in eighths.
        height : int
            Lines.
        levels : str
            The eight level characters, lowest first (the last one is full).

        Returns
        ----------
        list[str]
            One character per line.
    """
    cells: list[str] = []
    for line in range(height - 1, -1, -1):
        fill: int = max(0, min(8, units - line * 8))
        cells.append(" " if fill == 0 else levels[fill - 1])
    return cells


def visible_runs(count: int, width: int, bar_width: int, gap: int) -> int:
    """
        Runs that fit in a width (the newest ones are kept).

        Parameters
        ----------
        count : int
            Runs.
        width : int
            Columns for the bars.
        bar_width : int
            Cells per bar.
        gap : int
            Cells between bars.

        Returns
        ----------
        int
            Runs shown.
    """
    return max(0, min(count, (width + gap) // (bar_width + gap)))


def bar_layout(count: int, width: int) -> tuple[int, int]:
    """
        Bar width (1 to 4 cells) and gap (0 or 1) for a number of runs (ui/07 section 4.2).

        Parameters
        ----------
        count : int
            Runs.
        width : int
            Columns for the bars.

        Returns
        ----------
        tuple[int, int]
            Bar width, gap.
    """
    for bar_width in (4, 3, 2):
        if count * (bar_width + 1) - 1 <= width:
            return bar_width, 1
    if count * 2 - 1 <= width:
        return 1, 1
    return 1, 0


def cell(row: Any, key: str) -> str:
    """
        Text of a run table cell.

        Parameters
        ----------
        row : Any
            RunRow.
        key : str
            Column key.

        Returns
        ----------
        str
            The text.
    """
    payload: dict[str, Any] = row.payload
    if key == "date":
        return row.local
    if key == "score":
        return f"{payload['score']} {payload['grade']}"
    if key == "delta":
        delta: Any = payload["delta"]
        return "-" if delta is None else f"{delta:+d}"
    if key == "result":
        return "PASSED" if payload["exit_code"] == 0 else "FAILED"
    if key == "commit":
        commit: str = payload["git"]["commit"]
        return commit[:SHORT_COMMIT] if commit != "-" else "-"
    if key == "branch":
        return str(payload["git"]["branch"])
    if key == "duration":
        return f"{payload['duration_ms'] / 1000:.2f} s"
    return str(payload.get(key, ""))


def detail_line(row: Any, snapshot_run: int | None) -> str:
    """
        Detail line of the selected run: every field, hidden columns included (ui/07 section 4.3).

        Parameters
        ----------
        row : Any
            RunRow.
        snapshot_run : int | None
            Id of the snapshot run.

        Returns
        ----------
        str
            The text.
    """
    payload: dict[str, Any] = row.payload
    commit: str = payload["git"]["commit"]
    parts: list[str] = [
        f"#{row.id}", row.local, payload["scope"], f"version {payload['version']}", f"files {payload['files']}",
        f"lines {payload['lines']}", f"counted {payload['counted']}", f"review {payload['review']}", f"hidden {payload['hidden']}",
        f"score {payload['score']} {payload['grade']}", "PASSED" if payload["exit_code"] == 0 else "FAILED",
        f"{payload['duration_ms'] / 1000:.2f} s", f"{payload['git']['branch']} {commit[:SHORT_COMMIT] if commit != '-' else '-'}",
        f"selection {payload['selection'][:8]}", "snapshot" if row.id == snapshot_run else "no snapshot",
    ]
    return "  ".join(parts)


def run_text(row: Any) -> str:
    """
        A run as one line of text (`Y`).

        Parameters
        ----------
        row : Any
            RunRow.

        Returns
        ----------
        str
            The text.
    """
    return "  ".join(f"{column.title} {cell(row, column.key)}" for column in RUN_COLUMNS) + "\n"


def signed(value: int) -> str:
    """
        Signed number (`+3`, `-2`, `+0`).

        Parameters
        ----------
        value : int
            The number.

        Returns
        ----------
        str
            The text.
    """
    return f"{value:+d}"


def compare_rows(left: Mapping[str, Any], right: Mapping[str, Any]) -> list[tuple[str, str, str, str]]:
    """
        Lines of the Compare modal: label, left, right, change (ui/07 section 4.4).

        Parameters
        ----------
        left : Mapping[str, Any]
            Numbers of the run (files, lines, fatal, major, minor, info, counted, review, score, grade).
        right : Mapping[str, Any]
            Numbers of the other side.

        Returns
        ----------
        list[tuple[str, str, str, str]]
            The lines.
    """
    lines: list[tuple[str, str, str, str]] = []
    for key in ("files", "lines", "fatal", "major", "minor", "info", "counted", "review"):
        lines.append((key.capitalize(), str(left[key]), str(right[key]), signed(int(right[key]) - int(left[key]))))
    lines.append(("Score", f"{left['score']} {left['grade']}", f"{right['score']} {right['grade']}", signed(int(right["score"]) - int(left["score"]))))
    return lines


def gauge_bar(score: int, width: int, fill: str, rest: str) -> str:
    """
        0 to 100 bar of the gauge, filled up to the score.

        Parameters
        ----------
        score : int
            Score.
        width : int
            Cells.
        fill : str
            Filled character.
        rest : str
            Empty character.

        Returns
        ----------
        str
            The bar.
    """
    filled: int = round(score * width / MAXIMUM_SCORE)
    return fill * filled + rest * (width - filled)


def gauge_scale(width: int) -> tuple[str, str]:
    """
        Scale lines of the gauge: the boundaries 50 to 100 and the grade letters between them.

        Parameters
        ----------
        width : int
            Cells of the bar.

        Returns
        ----------
        tuple[str, str]
            Numbers line, letters line.
    """
    numbers: list[str] = [" "] * (width + 4)
    letters: list[str] = [" "] * (width + 1)
    for value in (0, 50, 60, 70, 80, 90, 100):
        position: int = round(value * width / MAXIMUM_SCORE)
        text: str = str(value)
        for index, char in enumerate(text):
            if position + index < len(numbers):
                numbers[position + index] = char
        if position < len(letters):
            letters[position] = "|"
    for letter, low, high in (("F", 0, 50), ("E", 50, 60), ("D", 60, 70), ("C", 70, 80), ("B", 80, 90), ("A", 90, 100)):
        middle: int = round((low + high) / 2 * width / MAXIMUM_SCORE)
        if 0 <= middle < len(letters) and letters[middle] == " ":
            letters[middle] = letter
    return "".join(numbers).rstrip(), "".join(letters).rstrip()


def marker_line(width: int, score: int, fail_under: int | None, cursor: str = "^", threshold: str = "|") -> str:
    """
        Marker line under the gauge bar: `^` under the score, `|` under the fail under value.

        Parameters
        ----------
        width : int
            Cells of the bar.
        score : int
            Score.
        fail_under : int | None
            Fail under value.
        cursor : str
            Score marker.
        threshold : str
            Fail under marker.

        Returns
        ----------
        str
            The line.
    """
    line: list[str] = [" "] * (width + 1)
    if fail_under is not None:
        line[min(width, round(fail_under * width / MAXIMUM_SCORE))] = threshold
    line[min(width, max(0, round(score * width / MAXIMUM_SCORE) - 1))] = cursor
    return "".join(line).rstrip()


def sparkline(values: Sequence[int], levels: str) -> str:
    """
        One line of levels, oldest left (`Sparkline` of ui/03 section 5.16), scaled as `history --graph`.

        Parameters
        ----------
        values : Sequence[int]
            Values.
        levels : str
            The eight level characters.

        Returns
        ----------
        str
            The line.
    """
    if not values:
        return ""
    low, high = min(values), max(values)
    if high == low:
        return levels[3] * len(values)
    return "".join(levels[floor((value - low) * 7 / (high - low) + 0.5)] for value in values)


def stats_bar(counted: int, total: int, largest: int, width: int, fill: str, rest: str) -> str:
    """
        Bar of a Stats row (`stats --graph`, plan 13 section 8.5): the failing part then the rest of the total,
        scaled on the largest total of the section; a non-zero part shows at least one cell.

        Parameters
        ----------
        counted : int
            Failing findings.
        total : int
            Findings.
        largest : int
            Largest total of the section.
        width : int
            Cells of the largest bar.
        fill : str
            Failing cell.
        rest : str
            Not failing cell.

        Returns
        ----------
        str
            The bar, padded to the width.
    """
    total_cells: int = round(total * width / largest) if largest else 0
    counted_cells: int = round(counted * width / largest) if largest else 0
    if total and not total_cells:
        total_cells = 1
    if counted and not counted_cells:
        counted_cells = 1
    return (fill * counted_cells + rest * (total_cells - counted_cells)).ljust(width)
