import json
import re
import shutil
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from math import floor
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root
from sources.enums import ExitCode, HistoryMetric
from sources.errors.exceptions import UsageError
from sources.insights.store import ForgottenProject, HistoryStore, ProjectEntry, RunRecord, StoredRun, global_directory, project_id
from sources.services import Services


# Version of the `history --json` output contract (plan 13, section 9.5).
HISTORY_SCHEMA_VERSION: int = 1

# Rows shown when --limit is not given (without --graph).
DEFAULT_LIMIT: int = 20

# Width of the chart when the terminal width is unknown.
DEFAULT_WIDTH: int = 80

# Levels of the chart, lowest first, and their ASCII fallback (same indexes).
CHART_LEVELS: str = "▁▂▃▄▅▆▇█"
ASCII_CHART_LEVELS: str = "_.-:=+*#"

# Level index used when every value of a series is equal.
FLAT_LEVEL: int = 3

# Width of the row labels of the severity chart ("fatal  ").
SEVERITY_LABEL_WIDTH: int = 7

# Text printed when the project has no recorded run.
NO_HISTORY: str = "no history yet"

# Pattern of a duration given to --since: a number and a unit (minutes, hours, days, weeks).
DURATION_PATTERN: re.Pattern[str] = re.compile(r"(\d+)([mhdw])")

# Length of each unit of DURATION_PATTERN.
DURATION_UNITS: dict[str, timedelta] = {"m": timedelta(minutes=1), "h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}

# Format of a UTC time in the store.
STORE_TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"

# Characters of a commit shown in the table.
SHORT_COMMIT_LENGTH: int = 7

# Answers that confirm --forget.
CONFIRMATIONS: frozenset[str] = frozenset({"y", "yes"})


def _local(started_at: str) -> datetime:
    """
        Local time of a stored UTC time.

        Parameters
        ----------
        started_at : str
            UTC ISO 8601 time with Z.

        Returns
        ----------
        datetime
            The local time.
    """
    return datetime.strptime(started_at, STORE_TIME_FORMAT).replace(tzinfo=timezone.utc).astimezone()


def parse_since(text: str, now: datetime) -> str:
    """
        UTC lower bound of `--since`: a local date (`2026-11-01`, local midnight) or a duration back from now
        (`30m`, `12h`, `7d`, `2w`).

        Parameters
        ----------
        text : str
            Value of --since.
        now : datetime
            Current time (aware).

        Returns
        ----------
        str
            UTC ISO 8601 time with Z.

        Raises
        ----------
        UsageError
            The value is neither a date nor a duration.
    """
    duration: re.Match[str] | None = DURATION_PATTERN.fullmatch(text)
    if duration is not None:
        moment: datetime = now - int(duration.group(1)) * DURATION_UNITS[duration.group(2)]
    else:
        try:
            moment = datetime.strptime(text, "%Y-%m-%d").astimezone()
        except ValueError:
            raise UsageError(f"Invalid --since value '{text}'.", "Give a date (2026-11-01) or a duration (30m, 12h, 7d, 2w).") from None
    return moment.astimezone(timezone.utc).strftime(STORE_TIME_FORMAT)


def _signed(value: int) -> str:
    """
        Signed text of a number: `+3`, `-2`, `+0`.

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


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]], right: frozenset[int]) -> list[str]:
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


def run_payload(run: StoredRun, delta: int | None) -> dict[str, Any]:
    """
        JSON object of a run (plan 13, section 9.5).

        Parameters
        ----------
        run : StoredRun
            The run.
        delta : int | None
            Counted findings minus those of the next older listed run, or None.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    record: RunRecord = run.record
    return {
        "id": run.id, "started_at": record.started_at, "version": record.version, "scope": record.scope,
        "files": record.files, "lines": record.lines, "fatal": record.fatal, "major": record.major, "minor": record.minor,
        "info": record.info, "counted": record.counted, "review": record.review, "hidden": record.hidden,
        "score": record.score, "grade": record.grade, "exit_code": record.exit_code, "delta": delta,
        "duration_ms": record.duration_ms, "git": {"branch": record.git_branch, "commit": record.git_commit},
        "selection": record.selection,
    }


def _deltas(runs: Sequence[StoredRun]) -> list[int | None]:
    """
        Delta of each listed run (newest first): its counted findings minus those of the next older listed run; None
        for the oldest.

        Parameters
        ----------
        runs : Sequence[StoredRun]
            The runs, newest first.

        Returns
        ----------
        list[int | None]
            The deltas, in the same order.
    """
    return [run.record.counted - runs[index + 1].record.counted if index + 1 < len(runs) else None for index, run in enumerate(runs)]


def render_runs(root: Path, runs: Sequence[StoredRun], all_scopes: bool) -> str:
    """
        Text table of the runs (plan 13, section 9.1).

        Parameters
        ----------
        root : Path
            Project root.
        runs : Sequence[StoredRun]
            The runs, newest first.
        all_scopes : bool
            Whether partial runs are listed.

        Returns
        ----------
        str
            The text.
    """
    headers: tuple[str, ...] = ("Date", "Version", "Scope", "Files", "Fatal", "Major", "Minor", "Info", "Counted", "Score", "Delta", "Commit")
    rows: list[list[str]] = []
    for run, delta in zip(runs, _deltas(runs)):
        record: RunRecord = run.record
        commit: str = record.git_commit[:SHORT_COMMIT_LENGTH] if record.git_commit != "-" else "-"
        rows.append([
            _local(record.started_at).strftime("%Y-%m-%d %H:%M"), record.version, record.scope, str(record.files),
            str(record.fatal), str(record.major), str(record.minor), str(record.info), str(record.counted),
            f"{record.score} {record.grade}", "-" if delta is None else _signed(delta), commit,
        ])
    kind: str = "all runs" if all_scopes else "full runs"
    lines: list[str] = [f"jccs history  {root}  ({kind}, newest first)", ""]
    lines.extend(_table(headers, rows, frozenset({3, 4, 5, 6, 7, 8, 10})))
    return "\n".join(lines) + "\n"


def _levels(values: Sequence[int], low: int, high: int, levels: str) -> str:
    """
        One chart row: one level character per value (plan 13, section 9.2).

        Parameters
        ----------
        values : Sequence[int]
            Values, oldest first.
        low : int
            Lowest value of the scale.
        high : int
            Highest value of the scale.
        levels : str
            The eight level characters.

        Returns
        ----------
        str
            The row.
    """
    if high == low:
        return levels[FLAT_LEVEL] * len(values)
    return "".join(levels[floor((value - low) * 7 / (high - low) + 0.5)] for value in values)


def render_graph(runs: Sequence[StoredRun], metric: HistoryMetric, width: int, *, ascii_only: bool, all_scopes: bool) -> str:
    """
        Terminal chart of the runs, oldest left (plan 13, section 9.2): counted findings, score, or one row per
        severity sharing one scale. When there are more runs than columns, the newest runs that fit are shown.

        Parameters
        ----------
        runs : Sequence[StoredRun]
            The runs, newest first.
        metric : HistoryMetric
            Value drawn.
        width : int
            Terminal width.
        ascii_only : bool
            Whether the ASCII levels are used (output not UTF-8).
        all_scopes : bool
            Whether partial runs are drawn.

        Returns
        ----------
        str
            The text.
    """
    levels: str = ASCII_CHART_LEVELS if ascii_only else CHART_LEVELS
    label_width: int = SEVERITY_LABEL_WIDTH if metric is HistoryMetric.SEVERITY else 0
    shown: list[StoredRun] = list(runs[:max(1, width - label_width)])[::-1]
    kind: str = "runs" if all_scopes else "full runs"
    lines: list[str]
    if metric is HistoryMetric.SEVERITY:
        series: dict[str, list[int]] = {name: [getattr(run.record, name) for run in shown] for name in ("fatal", "major", "minor", "info")}
        every: list[int] = [value for values in series.values() for value in values]
        low, high = min(every), max(every)
        lines = [f"severity  {len(shown)} {kind}  max {high}  min {low}"]
        lines.extend(f"{name:<{label_width}}{_levels(values, low, high, levels)}" for name, values in series.items())
    else:
        values: list[int] = [run.record.counted if metric is HistoryMetric.COUNTED else run.record.score for run in shown]
        low, high = min(values), max(values)
        lines = [f"{metric.value}  {len(shown)} {kind}  max {high}  min {low}  last {values[-1]}", _levels(values, low, high, levels)]
    first: str = _local(shown[0].record.started_at).strftime("%Y-%m-%d")
    last: str = _local(shown[-1].record.started_at).strftime("%Y-%m-%d")
    columns: int = len(shown)
    axis: str = first + last.rjust(columns - len(first)) if columns >= len(first) + 1 + len(last) else last
    lines.append(" " * label_width + axis)
    return "\n".join(lines) + "\n"


def render_projects(entries: Sequence[ProjectEntry]) -> str:
    """
        Text table of the project registry (plan 13, section 9.3).

        Parameters
        ----------
        entries : Sequence[ProjectEntry]
            The projects, most recent run first.

        Returns
        ----------
        str
            The text.
    """
    rows: list[list[str]] = []
    for entry in entries:
        path: str = entry.root if Path(entry.root).is_dir() else f"{entry.root} (missing)"
        last: StoredRun | None = entry.last_full
        result: str = "-" if last is None else ("PASSED" if last.record.exit_code == 0 else "FAILED")
        score: str = "-" if last is None else f"{last.record.score} {last.record.grade}"
        rows.append([path, _local(entry.last_run).strftime("%Y-%m-%d %H:%M"), result, score, str(entry.runs)])
    return "\n".join(_table(("Path", "Last run", "Result", "Score", "Runs"), rows, frozenset({4}))) + "\n"


def _projects_payload(entries: Sequence[ProjectEntry]) -> list[dict[str, Any]]:
    """
        JSON objects of the project registry.

        Parameters
        ----------
        entries : Sequence[ProjectEntry]
            The projects.

        Returns
        ----------
        list[dict[str, Any]]
            The objects.
    """
    payload: list[dict[str, Any]] = []
    for entry in entries:
        last: StoredRun | None = entry.last_full
        payload.append({
            "id": entry.id, "root": entry.root, "missing": not Path(entry.root).is_dir(), "last_run": entry.last_run,
            "result": None if last is None else ("passed" if last.record.exit_code == 0 else "failed"),
            "score": None if last is None else last.record.score, "grade": None if last is None else last.record.grade,
            "runs": entry.runs,
        })
    return payload


def _project_root(flags: CommandArguments, services: Services) -> Path:
    """
        Root of the project named by -r: the project that contains it, or the path itself when it does not exist
        (a removed project can still be forgotten).

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.

        Returns
        ----------
        Path
            Absolute root.
    """
    start: Path = services.cwd / Path(flags["root"].value)
    return find_project_root(start).resolve() if start.is_dir() else start.resolve()


def _terminal_width(services: Services) -> int:
    """
        Terminal width: COLUMNS of the environment, else the size of the terminal, else DEFAULT_WIDTH.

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
    return shutil.get_terminal_size((DEFAULT_WIDTH, 24)).columns


def _is_terminal(stream: Any) -> bool:
    """
        Whether a stream is a terminal.

        Parameters
        ----------
        stream : Any
            The stream.

        Returns
        ----------
        bool
            True for a TTY.
    """
    check: Callable[[], bool] | None = getattr(stream, "isatty", None)
    return bool(check and check())


def _forget(flags: CommandArguments, services: Services, directory: Path | None, root: Path) -> ExitCode:
    """
        `history --forget`: remove the runs of the project, or of every project with --all, after a confirmation on
        a terminal (plan 13, section 9.4). Never creates the store.

        Parameters
        ----------
        flags : CommandArguments
            Flags of the command.
        services : Services
            Process seams.
        directory : Path | None
            Global directory.
        root : Path
            Project root.

        Returns
        ----------
        ExitCode
            OK.

        Raises
        ----------
        UsageError
            --all with -r, or no terminal to confirm without -y.
        HistoryStoreError
            The store cannot be used.
    """
    every: bool = flags["all"].is_called
    if every and flags["root"].is_called:
        raise UsageError("--forget --all forgets every project; it cannot be combined with -r.", "Drop -r, or drop --all to forget one project.")
    as_json: bool = flags["json"].is_called
    store: HistoryStore | None = HistoryStore.open_writer(directory, create=False) if directory is not None else None
    if store is None:
        services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "forgotten": []}) + "\n" if as_json else "nothing to forget\n")
        return ExitCode.OK
    try:
        target: str | None = None if every else project_id(root)
        entries: list[ProjectEntry] = [entry for entry in store.projects() if target is None or entry.id == target]
        if not entries:
            services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "forgotten": []}) + "\n" if as_json else "nothing to forget\n")
            return ExitCode.OK
        runs: int = sum(entry.runs for entry in entries)
        if not flags["yes"].is_called:
            if not (_is_terminal(services.stdin) and _is_terminal(services.stdout)):
                raise UsageError("--forget asks for a confirmation and needs a terminal.", "Add -y to forget without confirmation.")
            question: str = f"Forget {runs} runs of {entries[0].root}? [y/N] " if target is not None else f"Forget {len(entries)} projects ({runs} runs)? [y/N] "
            services.stdout.write(question)
            services.stdout.flush()
            if services.stdin.readline().strip().lower() not in CONFIRMATIONS:
                services.stdout.write("nothing forgotten\n")
                return ExitCode.OK
        removed: list[ForgottenProject] = store.forget(target)
    finally:
        store.close()
    if as_json:
        services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "forgotten": [{"id": item.id, "root": item.root, "runs": item.runs} for item in removed]}) + "\n")
    elif target is not None:
        services.stdout.write(f"forgot {removed[0].runs} runs of {removed[0].root}\n")
    else:
        services.stdout.write(f"forgot {len(removed)} projects ({sum(item.runs for item in removed)} runs)\n")
    return ExitCode.OK


def run_history(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs history`: list, chart or forget the recorded check runs of the project, or list every recorded
        project (plan 13, section 9). Reads the store of the global directory; never analyses and never creates
        `.JCCS/` nor the global directory.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, also when there is no history yet.

        Raises
        ----------
        UsageError
            Invalid --since, --forget without confirmation, --forget --all with -r.
        HistoryStoreError
            The store is unreadable, corrupt, or written by a newer JCCS.
    """
    flags: CommandArguments = arguments.command
    directory: Path | None = global_directory(services.env)
    root: Path = _project_root(flags, services)
    if flags["forget"].is_called:
        return _forget(flags, services, directory, root)
    as_json: bool = flags["json"].is_called
    since: str | None = parse_since(str(flags["since"].value), datetime.now().astimezone()) if flags["since"].is_called else None
    store: HistoryStore | None = HistoryStore.open_reader(directory) if directory is not None else None
    if flags["projects"].is_called:
        limit: int = int(flags["limit"].value) if flags["limit"].is_called else DEFAULT_LIMIT
        entries: list[ProjectEntry] = store.projects(limit) if store is not None else []
        if store is not None:
            store.close()
        if as_json:
            services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "projects": _projects_payload(entries)}, indent=2) + "\n")
        else:
            services.stdout.write(render_projects(entries) if entries else NO_HISTORY + "\n")
        return ExitCode.OK
    graph: bool = flags["graph"].is_called
    width: int = _terminal_width(services)
    default_limit: int = width if graph else DEFAULT_LIMIT
    limit = int(flags["limit"].value) if flags["limit"].is_called else default_limit
    all_scopes: bool = flags["all_scopes"].is_called
    identifier: str = project_id(root)
    runs: list[StoredRun] = []
    if store is not None:
        try:
            runs = store.runs(identifier, all_scopes=all_scopes, since=since, limit=limit)
        finally:
            store.close()
    if as_json:
        payload: dict[str, Any] = {
            "schema_version": HISTORY_SCHEMA_VERSION,
            "project": {"id": identifier, "root": str(root)},
            "scopes": ["full", "partial"] if all_scopes else ["full"],
            "runs": [run_payload(run, delta) for run, delta in zip(runs, _deltas(runs))],
        }
        services.stdout.write(json.dumps(payload, indent=2) + "\n")
        return ExitCode.OK
    if not runs:
        services.stdout.write(NO_HISTORY + "\n")
        return ExitCode.OK
    if graph:
        encoding: str = (getattr(services.stdout, "encoding", None) or "utf-8").lower().replace("-", "")
        metric: HistoryMetric = HistoryMetric(flags["metric"].value)
        services.stdout.write(render_graph(runs, metric, width, ascii_only=encoding != "utf8", all_scopes=all_scopes))
    else:
        services.stdout.write(render_runs(root, runs, all_scopes))
    return ExitCode.OK
