import json
from collections.abc import Callable, Sequence
from datetime import datetime
from math import floor
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import find_project_root
from sources.constants import (
    CONFIRMATIONS,
    DEFAULT_HISTORY_ROWS,
    HISTORY_RESTART_NOTE,
    HISTORY_SCHEMA_VERSION,
    LOCAL_TIME_FORMAT,
)
from sources.enums import ExitCode, HistoryMetric
from sources.errors.environment import HistoryStoreError
from sources.errors.usage import UsageError
from sources.insights.history_view import (
    addons_text,
    comparable,
    deltas,
    forget_result,
    history_payload,
    load_runs,
    local_time,
    parse_since,
    rulesets_text,
)
from sources.insights.store import (
    NO_GLOBAL_DIRECTORY,
    NO_GLOBAL_DIRECTORY_HINT,
    ForgottenProject,
    HistoryStore,
    ProjectEntry,
    RunRecord,
    StoredRun,
    forget_projects,
    global_directory,
    legacy_history_file,
    project_id,
)
from sources.outputs.terminal.layout import ascii_only, terminal_width, text_table
from sources.services import Services


# Levels of the chart, lowest first, and their ASCII fallback (same indexes).
CHART_LEVELS: str = "▁▂▃▄▅▆▇█"
ASCII_CHART_LEVELS: str = "_.-:=+*#"

# Level index used when every value of a series is equal.
FLAT_LEVEL: int = 3

# Width of the row labels of the severity chart ("fatal  ").
SEVERITY_LABEL_WIDTH: int = 7

# Text printed when the project has no recorded run.
NO_HISTORY: str = "no history yet"

# Characters of a commit shown in the table.
SHORT_COMMIT_LENGTH: int = 7

# Note under the table when the listed runs used several rulesets (plan 22, section 9), newest first.
RULESETS_NOTE: str = "Runs are compared only with the same rulesets (Delta -): {sets}."

# Note under the table when the listed runs used other addons or addon versions (plan 18, section 10.5), newest first.
ADDONS_NOTE: str = "Runs used other addons: {sets}."

# Note under the chart when runs with other rulesets than the newest one are left out (plan 22, section 9).
GRAPH_RULESETS_NOTE: str = "{count} run(s) with other rulesets left out; the chart shows the runs with {sets}."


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


def render_runs(root: Path, runs: Sequence[StoredRun], all_scopes: bool) -> str:
    """
        Text table of the runs (plan 13, section 9.1); `Supp.` is the number of findings inline directives suppressed
        (plan 25, section 9.3).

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
    headers: tuple[str, ...] = ("Date", "Version", "Scope", "Files", "Fatal", "Major", "Minor", "Info", "Counted", "Supp.", "Score", "Delta", "Commit")
    rows: list[list[str]] = []
    for run, delta in zip(runs, deltas(runs)):
        record: RunRecord = run.record
        commit: str = record.git_commit[:SHORT_COMMIT_LENGTH] if record.git_commit != "-" else "-"
        rows.append([
            local_time(record.started_at).strftime(LOCAL_TIME_FORMAT), record.version, record.scope, str(record.files),
            str(record.fatal), str(record.major), str(record.minor), str(record.info), str(record.counted),
            str(record.suppressed), f"{record.score} {record.grade}", "-" if delta is None else _signed(delta), commit,
        ])
    kind: str = "all runs" if all_scopes else "full runs"
    lines: list[str] = [f"jccs history  {root}  ({kind}, newest first)", ""]
    lines.extend(text_table(headers, rows, frozenset({3, 4, 5, 6, 7, 8, 9, 11})))
    sets: list[str] = list(dict.fromkeys(rulesets_text(run) for run in runs))
    if len(sets) > 1:
        lines.extend(["", RULESETS_NOTE.format(sets="; ".join(sets))])
    addons: list[str] = list(dict.fromkeys(addons_text(run) for run in runs))
    if len(addons) > 1:
        lines.extend(["", ADDONS_NOTE.format(sets="; ".join(addons))])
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
    first: str = local_time(shown[0].record.started_at).strftime("%Y-%m-%d")
    last: str = local_time(shown[-1].record.started_at).strftime("%Y-%m-%d")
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
        rows.append([path, local_time(entry.last_run).strftime(LOCAL_TIME_FORMAT), result, score, str(entry.runs)])
    return "\n".join(text_table(("Path", "Last run", "Result", "Score", "Runs"), rows, frozenset({4}))) + "\n"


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
    target: str | None = None if every else project_id(root)

    def confirm(entries: list[ProjectEntry]) -> bool:
        if flags["yes"].is_called:
            return True
        if not (_is_terminal(services.stdin) and _is_terminal(services.stdout)):
            raise UsageError("--forget asks for a confirmation and needs a terminal.", "Add -y to forget without confirmation.")
        runs: int = sum(entry.runs for entry in entries)
        question: str = f"Forget {runs} runs of {entries[0].root}? [y/N] " if target is not None else f"Forget {len(entries)} projects ({runs} runs)? [y/N] "
        services.stdout.write(question)
        services.stdout.flush()
        return services.stdin.readline().strip().lower() in CONFIRMATIONS

    removed: list[ForgottenProject] | None = forget_projects(directory, target, confirm)
    if removed is None:
        services.stdout.write("nothing forgotten\n")
        return ExitCode.OK
    if not removed:
        services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "forgotten": []}) + "\n" if as_json else "nothing to forget\n")
        return ExitCode.OK
    services.stdout.write(forget_result(removed, every_project=target is None, as_json=as_json))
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
            The store is unreadable, corrupt, or written by a newer JCCS; or there is no global directory (no HOME, no
            JCCS_GLOBAL_DIR; plan 37, HARDEN-36).
    """
    flags: CommandArguments = arguments.command
    directory: Path | None = global_directory(services.env)
    if directory is None:
        raise HistoryStoreError(f"No history: {NO_GLOBAL_DIRECTORY}.", NO_GLOBAL_DIRECTORY_HINT)
    root: Path = _project_root(flags, services)
    if flags["forget"].is_called:
        return _forget(flags, services, directory, root)
    as_json: bool = flags["json"].is_called
    since: str | None = parse_since(str(flags["since"].value), datetime.now().astimezone()) if flags["since"].is_called else None
    if flags["projects"].is_called:
        store: HistoryStore | None = HistoryStore.open_reader(directory) if directory is not None else None
        limit: int = int(flags["limit"].value) if flags["limit"].is_called else DEFAULT_HISTORY_ROWS
        entries: list[ProjectEntry] = store.projects(limit) if store is not None else []
        if store is not None:
            store.close()
        legacy_store: Path | None = legacy_history_file(directory)
        if legacy_store is not None and not entries and not as_json:
            services.stdout.write(HISTORY_RESTART_NOTE.format(path=legacy_store) + "\n")
        if as_json:
            services.stdout.write(json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "projects": _projects_payload(entries)}, indent=2) + "\n")
        else:
            services.stdout.write(render_projects(entries) if entries else NO_HISTORY + "\n")
        return ExitCode.OK
    graph: bool = flags["graph"].is_called
    width: int = terminal_width(services)
    legacy: Path | None = legacy_history_file(directory)
    default_limit: int = width if graph else DEFAULT_HISTORY_ROWS
    limit = int(flags["limit"].value) if flags["limit"].is_called else default_limit
    all_scopes: bool = flags["all_scopes"].is_called
    identifier: str = project_id(root)
    runs: list[StoredRun] = load_runs(directory, identifier, all_scopes=all_scopes, since=since, limit=limit)
    if as_json:
        services.stdout.write(json.dumps(history_payload(identifier, root, runs, all_scopes), indent=2) + "\n")
        return ExitCode.OK
    if legacy is not None and not load_runs(directory, identifier, all_scopes=True, since=None, limit=1):
        services.stdout.write(HISTORY_RESTART_NOTE.format(path=legacy) + "\n")
    if not runs:
        services.stdout.write(NO_HISTORY + "\n")
        return ExitCode.OK
    if graph:
        metric: HistoryMetric = HistoryMetric(flags["metric"].value)
        same: list[StoredRun] = [run for run in runs if comparable(run, runs[0])]
        services.stdout.write(render_graph(same, metric, width, ascii_only=ascii_only(services.stdout), all_scopes=all_scopes))
        if len(same) < len(runs):
            services.stdout.write(GRAPH_RULESETS_NOTE.format(count=len(runs) - len(same), sets=rulesets_text(runs[0])) + "\n")
    else:
        services.stdout.write(render_runs(root, runs, all_scopes))
    return ExitCode.OK
