import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sources.constants import HISTORY_SCHEMA_VERSION, STORE_TIME_FORMAT
from sources.errors.usage import UsageError
from sources.insights.store import ForgottenProject, HistoryStore, RunRecord, StoredRun


# Pattern of a duration given to --since: a number and a unit (minutes, hours, days, weeks).
DURATION_PATTERN: re.Pattern[str] = re.compile(r"(\d+)([mhdw])")

# Length of each unit of DURATION_PATTERN.
DURATION_UNITS: dict[str, timedelta] = {"m": timedelta(minutes=1), "h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}

# Scopes listed by `history` without --all-scopes.
FULL_SCOPES: tuple[str, ...] = ("full",)

# Scopes listed by `history --all-scopes`.
ALL_SCOPES: tuple[str, ...] = ("full", "partial")


def local_time(started_at: str) -> datetime:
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


def run_payload(run: StoredRun, delta: int | None) -> dict[str, Any]:
    """
        JSON object of a run (plan 13, section 9.5); `addons` only for a run with addons (plan 18, section 10.5);
        `suppressed` is 0 for a run recorded before plan 25; `rules` is null for a run recorded before 3.9.0 (plan 36,
        POLISH-10).

        Parameters
        ----------
        run : StoredRun
            The run.
        delta : int | None
            Counted findings minus those of the next older listed run, or None (oldest run, or other rulesets).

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
        "suppressed": record.suppressed,
        "score": record.score, "grade": record.grade, "exit_code": record.exit_code, "delta": delta,
        "duration_ms": record.duration_ms, "git": {"branch": record.git_branch, "commit": record.git_commit},
        "selection": record.selection, "rulesets": record.ruleset_map(), "rules": record.rule_map(),
        **({"addons": record.addon_map()} if record.addon_map() else {}),
    }


def comparable(first: StoredRun, second: StoredRun) -> bool:
    """
        Whether two runs can be compared: they used the same set for each language (plan 22, section 9).

        Parameters
        ----------
        first : StoredRun
            A run.
        second : StoredRun
            Another run.

        Returns
        ----------
        bool
            True when their sets match.
    """
    return first.record.ruleset_map() == second.record.ruleset_map()


def rulesets_text(run: StoredRun) -> str:
    """
        Sets of a run as `c=linux` (bare set per language), for the notes of `history`.

        Parameters
        ----------
        run : StoredRun
            The run.

        Returns
        ----------
        str
            The text ("none" for a run without sets).
    """
    sets: dict[str, str] = run.record.ruleset_map()
    return ", ".join(f"{language}={qualified.partition(':')[2] or qualified}" for language, qualified in sorted(sets.items())) or "none"


def addons_text(run: StoredRun) -> str:
    """
        Addons of a run as `python 1.0.0, cpp 1.2.0`, for the notes of `history`.

        Parameters
        ----------
        run : StoredRun
            The run.

        Returns
        ----------
        str
            The text ("none" for a vanilla run).
    """
    return ", ".join(f"{name} {version}" for name, version in sorted(run.record.addon_map().items())) or "none"


def deltas(runs: Sequence[StoredRun]) -> list[int | None]:
    """
        Delta of each listed run (newest first): its counted findings minus those of the next older listed run; None
        for the oldest, and when the two runs used other rulesets (plan 22, section 9).

        Parameters
        ----------
        runs : Sequence[StoredRun]
            The runs, newest first.

        Returns
        ----------
        list[int | None]
            The deltas, in the same order.
    """
    return [
        run.record.counted - runs[index + 1].record.counted if index + 1 < len(runs) and comparable(run, runs[index + 1]) else None
        for index, run in enumerate(runs)
    ]


def load_runs(directory: Path | None, project: str, *, all_scopes: bool, since: str | None, limit: int) -> list[StoredRun]:
    """
        Runs `history` lists: read-only, nothing when there is no global directory or no store yet.

        Parameters
        ----------
        directory : Path | None
            Global directory.
        project : str
            Project id.
        all_scopes : bool
            Whether partial runs are listed (`--all-scopes`).
        since : str | None
            UTC lower bound (`parse_since`), or None.
        limit : int
            Maximum number of runs, 0 for all.

        Returns
        ----------
        list[StoredRun]
            The runs, newest first.

        Raises
        ----------
        HistoryStoreError
            The store is unreadable, corrupt, or written by a newer JCCS.
    """
    store: HistoryStore | None = HistoryStore.open_reader(directory) if directory is not None else None
    if store is None:
        return []
    try:
        return store.runs(project, all_scopes=all_scopes, since=since, limit=limit)
    finally:
        store.close()


def history_payload(project: str, root: Path, runs: Sequence[StoredRun], all_scopes: bool) -> dict[str, Any]:
    """
        JSON object of `jccs history --json` (plan 13, section 9.5).

        Parameters
        ----------
        project : str
            Project id.
        root : Path
            Project root.
        runs : Sequence[StoredRun]
            The listed runs, newest first.
        all_scopes : bool
            Whether partial runs are listed.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    return {
        "schema_version": HISTORY_SCHEMA_VERSION,
        "project": {"id": project, "root": str(root)},
        "scopes": list(ALL_SCOPES if all_scopes else FULL_SCOPES),
        "runs": [run_payload(run, delta) for run, delta in zip(runs, deltas(runs))],
    }


def forget_result(removed: list[ForgottenProject], *, every_project: bool, as_json: bool) -> str:
    """
        Output of `history --forget` once projects were forgotten.

        Parameters
        ----------
        removed : list[ForgottenProject]
            The forgotten projects (not empty).
        every_project : bool
            Whether `--all` was given.
        as_json : bool
            Whether `--json` was given.

        Returns
        ----------
        str
            The text, ending with a newline.
    """
    if as_json:
        return json.dumps({"schema_version": HISTORY_SCHEMA_VERSION, "forgotten": [{"id": item.id, "root": item.root, "runs": item.runs} for item in removed]}) + "\n"
    if not every_project:
        return f"forgot {removed[0].runs} runs of {removed[0].root}\n"
    return f"forgot {len(removed)} projects ({sum(item.runs for item in removed)} runs)\n"
