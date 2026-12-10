import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from sources.cli.context import ParsedArguments
from sources.cli.parser import ArgumentParser
from sources.constants import BADGE_LABEL, CONFIG_FILE_NAME, GLOBAL_CONFIG_FILE_NAME, HISTORY_FILE_NAME, PROJECT_DIRECTORY_NAME, ROOT_COMMAND
from sources.engine.api import CheckReport
from sources.enums import ExitCode, SeverityLevel, StatsSection
from sources.errors.base import JccsError, error_message
from sources.errors.environment import HistoryStoreError
from sources.services import Services
from sources.ui.backend.core import CoreBackend
from sources.ui.jobs import JobContext, JobResult


# Kinds of store problem (ui/10 E80 to E83).
STORE_BUSY: str = "busy"

# Store written by a newer JCCS (ui/10 E83).
STORE_NEWER: str = "newer"

# Store unreadable or corrupt (ui/10 E82).
STORE_CORRUPT: str = "corrupt"

# No usable global directory (ui/10 E16, relative JCCS_GLOBAL_DIR).
STORE_NO_DIRECTORY: str = "no-directory"

# Text of sqlite busy errors.
BUSY_MARKERS: tuple[str, ...] = ("database is locked", "database is busy")

# Recorded scores the Score sparkline shows (ui/07 section 6.5).
SPARKLINE_RUNS: int = 20

# Grade ranges, best first (plan 13 section 7.1), for the gauge and the formula.
GRADE_RANGES: tuple[tuple[str, int, int], ...] = (("A", 90, 100), ("B", 80, 89), ("C", 70, 79), ("D", 60, 69), ("E", 50, 59), ("F", 0, 49))

# Reason of a missing snapshot when only partial runs are recorded (ui/07 section 7).
ONLY_PARTIAL_RUNS: str = "only partial runs are recorded (paths, --only, --include)"

# Reason of a missing snapshot when nothing is recorded.
NO_RUN_RECORDED: str = "no run recorded"


@dataclass(frozen=True, slots=True)
class StoreProblem:
    """
        Why the history store or the snapshot cannot be read (ui/07 section 7, ui/10 E80 to E86).
        (dataclass)

        Attributes
        ----------
        kind : str
            STORE_BUSY, STORE_NEWER, STORE_CORRUPT or STORE_NO_DIRECTORY.
        message : str
            The message of the error.
        hint : str | None
            Its hint.
    """

    kind: str
    message: str
    hint: str | None = None


@dataclass(frozen=True, slots=True)
class RunRow:
    """
        One recorded run as the History table shows it: the `history --json` run object and its delta.
        (dataclass)

        Attributes
        ----------
        id : int
            Run id.
        payload : dict[str, Any]
            The run object of `history --json` (`run_payload`), delta included.
        local : str
            Local start time, minute precision.
        day : str
            Local start date.
        fail_on : str
            `fail_on` of the run.
        strict : bool
            Strict heuristics of the run.
    """

    id: int
    payload: dict[str, Any]
    local: str
    day: str
    fail_on: str = ""
    strict: bool = False


@dataclass(frozen=True, slots=True)
class HistoryLoad:
    """
        What the History sub-tab shows (ui/07 section 4): the rows of `history` with the range flags.
        (dataclass)

        Attributes
        ----------
        project : str
            Project id.
        rows : tuple[RunRow, ...]
            Listed runs, newest first.
        recorded : int
            Runs of the listed scopes in the store, whatever the range.
        project_runs : int
            Every run of the project (forget count).
        projects : int
            Projects in the store (forget all).
        every_run : int
            Runs of every project (forget all).
        problem : StoreProblem | None
            Why the store cannot be read, None when it can (or does not exist).
        store_exists : bool
            Whether the store file exists.
        snapshot_run : int | None
            Id of the snapshot run, None without a readable snapshot.
        payload : dict[str, Any]
            `history --json` with the same flags.
    """

    project: str
    rows: tuple[RunRow, ...] = ()
    recorded: int = 0
    project_runs: int = 0
    projects: int = 0
    every_run: int = 0
    problem: StoreProblem | None = None
    store_exists: bool = False
    snapshot_run: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SnapshotLoad:
    """
        The snapshot of the project, or why there is none (ui/07 section 7, ui/10 E85, E86).
        (dataclass)

        Attributes
        ----------
        snapshot : Any
            The `Snapshot`, None when missing or unreadable.
        problem : StoreProblem | None
            Why it cannot be read.
        missing_reason : str
            Why there is none (`no run recorded`, `only partial runs are recorded...`).
        described : str
            `describe_run` of its run (`last check 2026-12-04 14:02, jccs 2.2.0`), "" without snapshot.
        started_at : str
            UTC start of its run, "" without snapshot.
    """

    snapshot: Any = None
    problem: StoreProblem | None = None
    missing_reason: str = ""
    described: str = ""
    started_at: str = ""


@dataclass(frozen=True, slots=True)
class StatsLoad:
    """
        Result of `stats` on the snapshot with the toolbar flags (ui/07 section 5).
        (dataclass)

        Attributes
        ----------
        stats : Any
            The `ProjectStats` shown (rows without failing findings left out unless All rows).
        payload : dict[str, Any]
            `stats --json` with the same flags (every row, ST11).
        recorded_fail_on : str
            `fail_on` of the snapshot run.
        min_severity : str
            Min severity asked.
        effective_min_severity : str
            Min severity applied (lowered to fail on, ST8).
    """

    stats: Any
    payload: dict[str, Any]
    recorded_fail_on: str
    min_severity: str
    effective_min_severity: str


@dataclass(frozen=True, slots=True)
class ScoreLoad:
    """
        Result of `score` on the snapshot (ui/07 section 6).
        (dataclass)

        Attributes
        ----------
        score : Any
            The `Score`.
        strict : bool
            Whether strict is on.
        fail_on : str
            `fail_on` of the snapshot run.
        reference : RunRow | None
            Trend reference (`trend_reference`), None without one.
        reference_problem : str | None
            `history store unavailable` when the store cannot be read.
        sparkline : tuple[RunRow, ...]
            Last full runs with the selection of the snapshot run, oldest first.
        payload : dict[str, Any]
            `score --json` with the same flags.
        shields : dict[str, Any]
            `score --shields`.
        badge : str
            `score --badge` SVG.
        badge_title : str
            `<title>` of the badge.
        badge_width : int
            Width of the badge in pixels.
        badge_colour : tuple[str, str]
            Hex colour and shields.io name of the grade.
    """

    score: Any
    strict: bool
    fail_on: str
    reference: RunRow | None
    reference_problem: str | None
    sparkline: tuple[RunRow, ...]
    payload: dict[str, Any]
    shields: dict[str, Any]
    badge: str
    badge_title: str
    badge_width: int
    badge_colour: tuple[str, str]


@dataclass(frozen=True, slots=True)
class CurrentNumbers:
    """
        Numbers of the session report for Compare and the current score line (ui/07 sections 4.4, 6.8).
        (dataclass)

        Attributes
        ----------
        files : int
            Analysed files.
        lines : int
            Lines of code.
        fatal : int
            Diagnostics of each severity (every diagnostic, as the history counts).
        major : int
            See fatal.
        minor : int
            See fatal.
        info : int
            See fatal.
        counted : int
            Counted findings (the outcome of the report, with its own `fail_on`).
        review : int
            Review items.
        score : int
            Score (`score_files`).
        grade : str
            Grade.
        fail_on : str
            Its `fail_on`.
        strict : bool
            Its strict heuristics.
        selection : str
            Selection signature.
        partial : bool
            Whether the run was partial (paths, `--only`, `--include`, `--changed-only`).
    """

    files: int
    lines: int
    fatal: int
    major: int
    minor: int
    info: int
    counted: int
    review: int
    score: int
    grade: str
    fail_on: str
    strict: bool
    selection: str
    partial: bool


@dataclass(frozen=True, slots=True)
class RecordingState:
    """
        Whether `Record a full check` can record (ui/07 section 2.3).
        (dataclass)

        Attributes
        ----------
        reason : str | None
            Why recording cannot happen, None when it can.
        config_file : Path | None
            Configuration file that turns history off.
    """

    reason: str | None = None
    config_file: Path | None = None


def classify(error: JccsError) -> StoreProblem:
    """
        Kind of a store or snapshot error (ui/10 E80 to E86).

        Parameters
        ----------
        error : JccsError
            The error.

        Returns
        ----------
        StoreProblem
            The problem.
    """
    message: str = error_message(error)
    lowered: str = message.lower()
    if any(marker in lowered for marker in BUSY_MARKERS):
        kind: str = STORE_BUSY
    elif "newer jccs" in lowered:
        kind = STORE_NEWER
    elif "jccs_global_dir" in lowered:
        kind = STORE_NO_DIRECTORY
    else:
        kind = STORE_CORRUPT
    return StoreProblem(kind, message, error.hint)


def grade_range(grade: str) -> str:
    """
        Range of a grade (`E (50 to 59)`).

        Parameters
        ----------
        grade : str
            Grade letter.

        Returns
        ----------
        str
            The text.
    """
    for letter, low, high in GRADE_RANGES:
        if letter == grade:
            return f"{letter} ({low} to {high})"
    return grade


class InsightsBackend:
    """
        Calls of the insights screens to JCCS code (ui/07-insights.md, ui/02 section 10). Every method that reads a
        file runs in a job body; the store is only opened read-only, except by the forget jobs.

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
    """

    def __init__(self, services: Services, core: CoreBackend) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core

    # ------------------------------------------------------------------ paths

    def directory(self) -> Path | None:
        """
            Global directory of the UI process (`global_directory`), None without one or with a relative
            `JCCS_GLOBAL_DIR`.

            Returns
            ----------
            Path | None
                The directory.
        """
        from sources.insights.store import global_directory

        try:
            return global_directory(self.services.env)
        except HistoryStoreError:
            return None

    def directory_problem(self) -> StoreProblem | None:
        """
            Why there is no global directory (ui/07 section 7), None when there is one.

            Returns
            ----------
            StoreProblem | None
                The problem.
        """
        from sources.insights.store import global_directory

        try:
            directory: Path | None = global_directory(self.services.env)
        except HistoryStoreError as error:
            return StoreProblem(STORE_NO_DIRECTORY, error_message(error), "Run doctor.")
        if directory is None:
            return StoreProblem(STORE_NO_DIRECTORY, "No history: no global directory. Set HOME or JCCS_GLOBAL_DIR.")
        return None

    def project_id(self, root: Path) -> str:
        """
            Id of a project (in memory: a hash of the path).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            str
                The id.
        """
        from sources.insights.store import project_id

        return project_id(root)

    def watched_files(self, root: Path) -> tuple[Path, ...]:
        """
            Files whose size and modification time tell that the history changed (ui/07 section 2.4).

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            tuple[Path, ...]
                The store, its WAL and the snapshot of the project.
        """
        from sources.insights.snapshot import snapshot_path

        directory: Path | None = self.directory()
        if directory is None:
            return ()
        store: Path = directory / HISTORY_FILE_NAME
        return store, store.with_name(store.name + "-wal"), snapshot_path(directory, self.project_id(root))

    def check_since(self, text: str) -> str | None:
        """
            Error of a `--since` value, None when valid (same check as `history --since`).

            Parameters
            ----------
            text : str
                The value.

            Returns
            ----------
            str | None
                The CLI message and hint.
        """
        from sources.errors.usage import UsageError
        from sources.insights.history_view import parse_since

        try:
            parse_since(text, datetime.now().astimezone())
        except UsageError as error:
            return error_message(error) + (f" {error.hint}" if error.hint else "")
        return None

    # ------------------------------------------------------------------ history

    def _row(self, run: Any, delta: int | None) -> RunRow:
        """
            Table row of a stored run.

            Parameters
            ----------
            run : Any
                The StoredRun.
            delta : int | None
                Its delta.

            Returns
            ----------
            RunRow
                The row.
        """
        from sources.constants import LOCAL_TIME_FORMAT
        from sources.insights.history_view import local_time, run_payload

        try:
            moment: datetime = local_time(run.record.started_at)
            local, day = moment.strftime(LOCAL_TIME_FORMAT), moment.strftime("%Y-%m-%d")
        except ValueError:
            local = day = run.record.started_at
        return RunRow(run.id, run_payload(run, delta), local, day, run.record.fail_on, bool(run.record.strict))

    def load_history(self, root: Path, *, limit: int, since: str, all_scopes: bool) -> HistoryLoad:
        """
            Rows of `history -r <root> --limit <limit> [--since <since>] [--all-scopes]` (job body; read-only).

            Parameters
            ----------
            root : Path
                Project root.
            limit : int
                `--limit`, 0 for all.
            since : str
                `--since` value, "" for none.
            all_scopes : bool
                `--all-scopes`.

            Returns
            ----------
            HistoryLoad
                The rows, or the problem.
        """
        from sources.insights.history_view import deltas, history_payload, parse_since
        from sources.insights.snapshot import read_snapshot
        from sources.insights.store import HistoryStore, StoredRun

        project: str = self.project_id(root)
        problem: StoreProblem | None = self.directory_problem()
        directory: Path | None = self.directory()
        if problem is not None or directory is None:
            return HistoryLoad(project, problem=problem)
        bound: str | None = parse_since(since, datetime.now().astimezone()) if since else None
        exists: bool = (directory / HISTORY_FILE_NAME).is_file()
        snapshot_run: int | None = None
        try:
            snapshot: Any = read_snapshot(directory, project)
            snapshot_run = int(snapshot.run["id"]) if snapshot is not None and "id" in snapshot.run else None
        except (JccsError, ValueError):
            snapshot_run = None
        try:
            store: HistoryStore | None = HistoryStore.open_reader(directory)
        except JccsError as error:
            return HistoryLoad(project, problem=classify(error), store_exists=exists, snapshot_run=snapshot_run)
        if store is None:
            return HistoryLoad(project, store_exists=False, snapshot_run=snapshot_run,
                               payload=history_payload(project, root, [], all_scopes))
        try:
            runs: list[StoredRun] = store.runs(project, all_scopes=all_scopes, since=bound, limit=limit)
            recorded: int = len(store.runs(project, all_scopes=all_scopes))
            entries: list[Any] = store.projects()
        except JccsError as error:
            return HistoryLoad(project, problem=classify(error), store_exists=True, snapshot_run=snapshot_run)
        finally:
            store.close()
        mine: Any = next((entry for entry in entries if entry.id == project), None)
        rows: tuple[RunRow, ...] = tuple(self._row(run, delta) for run, delta in zip(runs, deltas(runs)))
        return HistoryLoad(project, rows, recorded, mine.runs if mine is not None else 0, len(entries),
                           sum(entry.runs for entry in entries), None, True, snapshot_run,
                           history_payload(project, root, runs, all_scopes))

    def load_snapshot(self, root: Path) -> SnapshotLoad:
        """
            The snapshot of the project (job body; read-only), or why there is none.

            Parameters
            ----------
            root : Path
                Project root.

            Returns
            ----------
            SnapshotLoad
                The snapshot or the problem.
        """
        from sources.insights.snapshot import describe_run, read_snapshot
        from sources.insights.store import HistoryStore

        problem: StoreProblem | None = self.directory_problem()
        directory: Path | None = self.directory()
        if problem is not None or directory is None:
            return SnapshotLoad(problem=problem)
        project: str = self.project_id(root)
        try:
            snapshot: Any = read_snapshot(directory, project)
        except JccsError as error:
            return SnapshotLoad(problem=StoreProblem(STORE_CORRUPT, error_message(error), error.hint))
        if snapshot is not None:
            return SnapshotLoad(snapshot, described=describe_run(snapshot.run), started_at=str(snapshot.run.get("started_at", "")))
        reason: str = NO_RUN_RECORDED
        try:
            store: HistoryStore | None = HistoryStore.open_reader(directory)
            if store is not None:
                try:
                    if store.runs(project, all_scopes=True, limit=1):
                        reason = ONLY_PARTIAL_RUNS
                finally:
                    store.close()
        except JccsError:
            pass
        return SnapshotLoad(missing_reason=reason)

    def recording_state(self, root: Path, config_file: Path | None, global_history: bool, global_config_file: Path | None,
                        report: CheckReport | None) -> RecordingState:
        """
            Whether a plain `jccs check` records (plan 13 section 4.1): global directory, `[jccs] history` of the
            global and project configurations (job body: it may read the project configuration).

            Parameters
            ----------
            root : Path
                Project root.
            config_file : Path | None
                Configuration given with `-c`.
            global_history : bool
                `[jccs] history` of the global configuration.
            global_config_file : Path | None
                The global configuration file.
            report : CheckReport | None
                Session report (its configuration is used when given).

            Returns
            ----------
            RecordingState
                The state.
        """
        from sources.configs.project import load_project_config, load_project_config_file

        problem: StoreProblem | None = self.directory_problem()
        if problem is not None:
            return RecordingState("No global directory: history cannot be recorded. Set HOME or JCCS_GLOBAL_DIR.")
        if not global_history:
            return RecordingState(f"Recording is off in {global_config_file}", global_config_file)
        project_file: Path = config_file if config_file is not None else root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
        enabled: bool = True
        if report is not None:
            enabled = report.config.history
        else:
            try:
                config: Any = load_project_config_file(config_file) if config_file is not None else load_project_config(root / PROJECT_DIRECTORY_NAME)
                enabled = config.history
            except JccsError:
                enabled = True
        if not enabled:
            return RecordingState(f"Recording is off in {project_file}", project_file)
        return RecordingState()

    def global_config_file(self) -> Path | None:
        """
            `<global>/config.ini`, None without a global directory.

            Returns
            ----------
            Path | None
                The file.
        """
        directory: Path | None = self.directory()
        return directory / GLOBAL_CONFIG_FILE_NAME if directory is not None else None

    # ------------------------------------------------------------------ stats

    def build_stats(self, snapshot: Any, *, sections: Sequence[str], top: int, all_rows: bool, fail_on: str | None,
                    min_severity: str) -> StatsLoad:
        """
            `stats` on a snapshot already read (job body): the shown statistics and the `--json` payload of the
            same flags, as `run_stats` builds them.

            Parameters
            ----------
            snapshot : Any
                The Snapshot.
            sections : Sequence[str]
                `--by` values (every section when all are given).
            top : int
                `--top`.
            all_rows : bool
                `--all-rows`.
            fail_on : str | None
                `--fail-on`, None for the recorded one.
            min_severity : str
                `--min-severity`.

            Returns
            ----------
            StatsLoad
                The statistics.
        """
        from sources.engine.api import effective_min_severity
        from sources.insights.stats import build_stats, default_sections, stats_payload

        chosen: tuple[StatsSection, ...] = tuple(StatsSection(value) for value in sections)
        if not chosen or set(chosen) == set(StatsSection):
            chosen = default_sections(snapshot)
        level: SeverityLevel | None = SeverityLevel(fail_on) if fail_on else None
        lowest: SeverityLevel = SeverityLevel(min_severity)
        shown: Any = build_stats(snapshot, sections=chosen, top=top, min_severity=lowest, fail_on=level, failing_only=not all_rows)
        every: Any = build_stats(snapshot, sections=chosen, top=top, min_severity=lowest, fail_on=level, failing_only=False)
        recorded: str = str(snapshot.run.get("fail_on", SeverityLevel.MINOR.value))
        effective: SeverityLevel = effective_min_severity(lowest, level or SeverityLevel(recorded))
        return StatsLoad(shown, stats_payload(every, snapshot.project_id), recorded, lowest.value, effective.value)

    # ------------------------------------------------------------------ score

    def build_score(self, root: Path, snapshot: Any, *, strict: bool, fail_under: int | None) -> ScoreLoad:
        """
            `score` on a snapshot already read (job body): score, trend reference (read-only store), sparkline,
            payloads and badge, as `run_score` builds them.

            Parameters
            ----------
            root : Path
                Project root.
            snapshot : Any
                The Snapshot.
            strict : bool
                `--strict`.
            fail_under : int | None
                `--fail-under`.

            Returns
            ----------
            ScoreLoad
                The score.
        """
        from sources.insights.badge import GRADE_COLOURS, render_badge, shields_payload
        from sources.insights.score import score_payload, trend_reference
        from sources.insights.snapshot import snapshot_score
        from sources.insights.store import HistoryStore, StoredRun

        score: Any = snapshot_score(snapshot, strict)
        directory: Path | None = self.directory()
        reference: StoredRun | None = None
        sparkline: list[RunRow] = []
        problem: str | None = None
        if directory is not None:
            reference = trend_reference(directory, snapshot.project_id, snapshot)
            try:
                store: HistoryStore | None = HistoryStore.open_reader(directory)
                if store is not None:
                    try:
                        runs: list[StoredRun] = [run for run in store.runs(snapshot.project_id) if run.record.selection == snapshot.run.get("selection")]
                    finally:
                        store.close()
                    sparkline = [self._row(run, None) for run in reversed(runs[:SPARKLINE_RUNS])]
            except JccsError:
                problem = "history store unavailable"
        exported: StoredRun | None = None if strict else reference
        badge: str = render_badge(score.value, score.grade)
        title: re.Match[str] | None = re.search(r"<title>(.*?)</title>", badge)
        width: re.Match[str] | None = re.search(r'width="(\d+)"', badge)
        return ScoreLoad(
            score, strict, str(snapshot.run.get("fail_on", SeverityLevel.MINOR.value)),
            self._row(reference, None) if reference is not None else None, problem, tuple(sparkline),
            score_payload(score, snapshot, strict, exported, fail_under), dict(shields_payload(score.value, score.grade)),
            badge, title.group(1) if title else f"{BADGE_LABEL}", int(width.group(1)) if width else 0,
            GRADE_COLOURS.get(score.grade, GRADE_COLOURS["F"]),
        )

    def formula(self, score: Any) -> dict[str, str]:
        """
            Numbers of the formula pane (ui/07 section 6.3), formatted from the exact fractions of `compute_score`.

            Parameters
            ----------
            score : Any
                The Score.

            Returns
            ----------
            dict[str, str]
                `weighted`, `kloc`, `density`, `score`, `grade`.
        """
        from sources.constants import LINES_PER_KLOC

        def number(value: Fraction, decimals: int) -> str:
            return str(value.numerator) if value.denominator == 1 else f"{float(value):.{decimals}f}"
        kloc: Fraction = max(Fraction(1), Fraction(max(score.lines, 0), LINES_PER_KLOC))
        return {"weighted": number(score.weighted, 1), "kloc": number(kloc, 3), "density": f"{float(score.density):.3f}",
                "score": str(score.value), "grade": grade_range(score.grade)}

    # ------------------------------------------------------------------ current report

    def current_numbers(self, analysed: CheckReport, argv: Sequence[str]) -> CurrentNumbers:
        """
            Numbers of the session report (Compare, current score line): counts, `score_files` as the recorder, the
            selection signature and whether the run was partial (job body: it counts the lines of the texts).

            Parameters
            ----------
            analysed : CheckReport
                The report before the display filters.
            argv : Sequence[str]
                Command line of the check that built it.

            Returns
            ----------
            CurrentNumbers
                The numbers.
        """
        from sources.insights.recorder import selection_signature
        from sources.insights.score import score_files

        texts: dict[str, str] = {path: analysed.project.files[path].text for path in analysed.result.files_analyzed if path in analysed.project.files}
        score: Any = score_files(analysed.result.diagnostics, texts, fail_on=analysed.fail_on, strict_heuristics=analysed.strict_heuristics)
        only: tuple[str, ...] = ()
        include: tuple[str, ...] = ()
        exclude: tuple[str, ...] = ()
        partial: bool = False
        try:
            arguments: ParsedArguments = ArgumentParser(ROOT_COMMAND).parse(list(argv))
            flags: Any = arguments.command
            only = tuple(str(selector) for selector in flags["only"].value)
            include = tuple(str(pattern) for pattern in flags["include"].value)
            exclude = tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value)
            partial = bool(arguments.operands) or bool(only) or bool(include) or flags["changed_only"].is_called
        except (JccsError, KeyError, TypeError, IndexError):
            partial = False
        selection: str = selection_signature(analysed, only, tuple(analysed.config.include) + include, tuple(analysed.config.exclude) + exclude)
        severities: dict[SeverityLevel, int] = {level: 0 for level in SeverityLevel}
        for item in analysed.result.diagnostics:
            severities[item.severity] += 1
        counted: int = analysed.outcome.counted
        review: int = sum(1 for item in analysed.result.diagnostics if item.review)
        return CurrentNumbers(len(analysed.result.files_analyzed), score.lines, severities[SeverityLevel.FATAL], severities[SeverityLevel.MAJOR],
                              severities[SeverityLevel.MINOR], severities[SeverityLevel.INFO], counted, review, score.value, score.grade,
                              analysed.fail_on.value, analysed.strict_heuristics, selection, partial)

    def compare_since_last(self, root: Path, report: CheckReport, analysed: CheckReport, snapshot: Any, partial: bool, selection: str) -> tuple[int, int]:
        """
            New and fixed findings of the session report against the snapshot run (`compare_since_last`).

            Parameters
            ----------
            root : Path
                Project root.
            report : CheckReport
                Shown report.
            analysed : CheckReport
                Analysed report.
            snapshot : Any
                The Snapshot.
            partial : bool
                Whether the current run is partial.
            selection : str
                Selection signature of the current run.

            Returns
            ----------
            tuple[int, int]
                New, fixed.
        """
        from sources.insights.since_last import compare_since_last

        compared: CheckReport = compare_since_last(report, analysed, snapshot, partial, selection)
        since: Any = compared.since_last
        return (int(since.new), int(since.fixed)) if since is not None else (0, 0)

    # ------------------------------------------------------------------ jobs

    def forget_body(self, root: Path | None) -> Callable[[JobContext], JobResult]:
        """
            Body of `history [-r <root>] --forget [--all] -y` (ui/07 section 4.5): `forget_projects`, then the CLI
            result line on the job output.

            Parameters
            ----------
            root : Path | None
                Project root, None for every project (`--all`).

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is the list of ForgottenProject (empty: nothing to forget).
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.insights.history_view import forget_result
            from sources.insights.store import ForgottenProject, forget_projects, global_directory

            try:
                directory: Path | None = global_directory(context.services.env)
                removed: list[ForgottenProject] | None = forget_projects(directory, None if root is None else self.project_id(root))
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, error)
            if not removed:
                context.services.stdout.write("nothing to forget\n")
                return JobResult(ExitCode.OK, [])
            context.services.stdout.write(forget_result(removed, every_project=root is None, as_json=False))
            return JobResult(ExitCode.OK, removed)
        return body

    def write_body(self, path: Path, content: str) -> Callable[[JobContext], JobResult]:
        """
            Body of an export job: write a text file atomically, creating the missing folders (as `--badge`).

            Parameters
            ----------
            path : Path
                Destination.
            content : str
                Text.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is the path, or the error message.
        """
        def body(context: JobContext) -> JobResult:
            from sources.application import report_error
            from sources.outputs.report import write_atomically

            try:
                write_atomically(path, content)
            except JccsError as error:
                report_error(context.services, error)
                return JobResult(error.exit_code, error_message(error) + (f" ({error.hint})" if error.hint else ""))
            except OSError as error:
                context.services.stderr.write(f"jccs: error: Cannot write '{path}': {error.strerror or error}.\n")
                return JobResult(ExitCode.ENVIRONMENT, f"Cannot write '{path}': {error.strerror or error}.")
            context.services.stdout.write(f"wrote {path}\n")
            return JobResult(ExitCode.OK, path)
        return body

    def read_body(self, load: Callable[[], Any]) -> Callable[[JobContext], JobResult]:
        """
            Body of a `read` job that calls one of the load methods.

            Parameters
            ----------
            load : Callable[[], Any]
                The call.

            Returns
            ----------
            Callable[[JobContext], JobResult]
                The body; its result is what the call returns.
        """
        def body(context: JobContext) -> JobResult:
            context.progress("read")
            return JobResult(ExitCode.OK, load())
        return body

    @staticmethod
    def to_json(payload: Any, *, indent: int | None = 2) -> str:
        """
            JSON text of a payload as the command prints it (`indent=2`, newline at the end; `--shields` has no
            indent).

            Parameters
            ----------
            payload : Any
                The payload.
            indent : int | None
                Indent.

            Returns
            ----------
            str
                The text.
        """
        return json.dumps(payload, indent=indent) + "\n"
