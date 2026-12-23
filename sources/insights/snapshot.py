import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sources.constants import LOCAL_TIME_FORMAT, NEVER_COUNTED_CODES, OTHER_KIND, SEVERITY_RANK, SNAPSHOT_DIRECTORY_NAME, SNAPSHOT_SCHEMA_VERSION, STORE_TIME_FORMAT
from sources.engine.api import CheckReport
from sources.engine.outcome import counts_toward_failure
from sources.enums import Detection, FixApplicability, SeverityLevel
from sources.errors.environment import HistoryStoreError
from sources.insights.score import Score, ScoreCounts, compute_score, count_code_lines
from sources.insights.store import RunRecord, private_creation


@dataclass(frozen=True, slots=True)
class SnapshotDiagnostic:
    """
        One diagnostic of a snapshot: what `stats` needs, never the message nor the source (plan 13, section 4.4).
        (dataclass)

        Attributes
        ----------
        rule_id : str
            Rule ID (the code itself for an internal code).
        code : str
            Rule code, without check ID.
        check : str | None
            Check ID.
        severity : SeverityLevel
            Severity.
        path : str
            Project-relative path.
        line : int
            1-based line.
        counted : bool
            Whether it counted toward failure in the recorded run.
        detection : Detection
            Detection level.
        review : bool
            Whether it was a review item.
        fixable : bool
            Whether a safe fix exists.
        fingerprint : str
            Fingerprint of the diagnostic, for `check --since-last` ("" when the snapshot has none).
        language : str
            Language of its rule, or of its file for an internal code ("" when the snapshot has none).
        suppressed : str
            Kind of its suppression (`inline`, plan 25, section 7.6), "" when it is not suppressed.
    """

    rule_id: str
    code: str
    check: str | None
    severity: SeverityLevel
    path: str
    line: int
    counted: bool
    detection: Detection
    review: bool
    fixable: bool
    fingerprint: str = ""
    language: str = ""
    suppressed: str = ""

    def counts(self, fail_on: SeverityLevel, strict_heuristics: bool) -> bool:
        """
            Whether the diagnostic counts with another threshold (plan 13, section 6.3), with the rules of
            `sources/engine/outcome.py:counts_toward_failure`: never a suppressed diagnostic, a manual item nor a
            never-counted internal code, a review item only with strict heuristics, else at or above `fail_on`.

            Parameters
            ----------
            fail_on : SeverityLevel
                Failure threshold.
            strict_heuristics : bool
                Whether review items count.

            Returns
            ----------
            bool
                True when it counts.
        """
        if self.suppressed or self.detection is Detection.MANUAL or self.rule_id in NEVER_COUNTED_CODES:
            return False
        if self.review and not strict_heuristics:
            return False
        return SEVERITY_RANK[self.severity] >= SEVERITY_RANK[fail_on]


@dataclass(frozen=True, slots=True)
class Snapshot:
    """
        The last full `check` run of a project, kept in `<global>/projects-3/<id>.json` (plan 13, section 4.4).
        (dataclass)

        Attributes
        ----------
        project_id : str
            Project ID.
        root : str
            Project root.
        run : dict[str, Any]
            The recorded run: id, started_at, version, scope, selection, fail_on, strict, exit_code, score, grade,
            rulesets (qualified set by language, plan 22, section 9), and addons (version by name, only for a run
            with addons, plan 18, section 10.5).
        files : dict[str, int]
            Lines of code of each analysed file, by path.
        diagnostics : tuple[SnapshotDiagnostic, ...]
            Every diagnostic of the run, before `--min-severity`, suppressed ones included (plan 25, section 7.6).
        titles : dict[str, str]
            Title of each rule that has a diagnostic, by rule ID (empty for an older snapshot).
    """

    project_id: str
    root: str
    run: dict[str, Any]
    files: dict[str, int]
    diagnostics: tuple[SnapshotDiagnostic, ...]
    titles: dict[str, str] = field(default_factory=dict)


def snapshot_path(global_directory: Path, project: str) -> Path:
    """
        File of the snapshot of a project.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        project : str
            Project ID.

        Returns
        ----------
        Path
            `<global>/projects-3/<id>.json`.
    """
    return global_directory / SNAPSHOT_DIRECTORY_NAME / f"{project}.json"


def diagnostic_language(report: CheckReport, item: Any) -> str:
    """
        Language of a diagnostic: the language of its rule, else of its file (internal codes); "" for a file that no
        checked language claims (plan 37, HARDEN-20).

        Parameters
        ----------
        report : CheckReport
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The language ("" when unknown).
    """
    source: Any = report.project.files.get(item.location.path)
    if source is not None and source.kind == OTHER_KIND:
        return ""
    rule: Any = report.catalog.rules.get(item.rule_id)
    if rule is not None:
        return str(rule.language)
    return str(source.language) if source is not None else ""


def build_snapshot(report: CheckReport, project: str, run_id: int, run: RunRecord, selection: str) -> dict[str, Any]:
    """
        JSON document of the snapshot of a run (plan 13, section 4.4). It keeps the title, the code and the
        language of every rule with a diagnostic, so that `stats` still shows the rules of an addon uninstalled since
        (plan 18, section 11.6); `run.addons` is written only for a run with addons. Suppressed diagnostics are kept
        with `suppressed` set to the kind of their suppression (plan 25, section 7.6); reasons and directive texts are
        never stored.

        Parameters
        ----------
        report : CheckReport
            The report, before the display filters.
        project : str
            Project ID.
        run_id : int
            ID of the run row in the history.
        run : RunRecord
            The recorded row.
        selection : str
            Selection signature of the run.

        Returns
        ----------
        dict[str, Any]
            The document.
    """
    recorded: dict[str, Any] = {
        "id": run_id, "started_at": run.started_at, "version": run.version, "scope": run.scope, "selection": selection,
        "fail_on": run.fail_on, "strict": bool(run.strict), "exit_code": run.exit_code, "score": run.score, "grade": run.grade,
        "rulesets": run.ruleset_map(),
    }
    if run.addon_map():
        recorded["addons"] = run.addon_map()
    files: dict[str, int] = {
        path: count_code_lines(report.project.files[path].text) for path in report.result.files_analyzed if path in report.project.files
    }
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "project": {"id": project, "root": str(report.root.resolve())},
        "run": recorded,
        "totals": {
            "files": run.files, "lines": run.lines, "counted": run.counted, "review": run.review,
            "fatal": run.fatal, "major": run.major, "minor": run.minor, "info": run.info, "suppressed": run.suppressed,
        },
        "files": files,
        "rules": {
            rule_id: report.catalog.rules[rule_id].title
            for rule_id in sorted({item.rule_id for item in (*report.result.diagnostics, *report.result.suppressed)})
            if rule_id in report.catalog.rules
        },
        "diagnostics": [snapshot_entry(report, item) for item in (*report.result.diagnostics, *report.result.suppressed)],
    }


def snapshot_entry(report: CheckReport, item: Any) -> dict[str, Any]:
    """
        One diagnostic of a snapshot document; a suppressed one gets `suppressed` (its kind), the others have no
        such key.

        Parameters
        ----------
        report : CheckReport
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        dict[str, Any]
            The entry.
    """
    entry: dict[str, Any] = {
        "fingerprint": item.fingerprint, "rule_id": item.rule_id, "code": item.code, "check": item.check_id,
        "severity": item.severity.value, "path": item.location.path, "line": item.location.line,
        "counted": counts_toward_failure(item, report.fail_on, report.strict_heuristics),
        "detection": item.detection.value, "review": item.review, "fixable": item.fix is FixApplicability.SAFE,
        "language": diagnostic_language(report, item),
    }
    if item.suppressed is not None:
        entry["suppressed"] = item.suppressed.kind
    return entry


def write_snapshot(global_directory: Path, project: str, document: dict[str, Any]) -> None:
    """
        Write the snapshot of a project atomically, private to the user (0700 folder, 0600 file).

        Parameters
        ----------
        global_directory : Path
            Global directory.
        project : str
            Project ID.
        document : dict[str, Any]
            The snapshot document.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        HistoryStoreError
            The file cannot be written.
    """
    path: Path = snapshot_path(global_directory, project)
    try:
        with private_creation():
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                # `json.dumps` uses the C encoder; `json.dump` streams through the Python one, 4 s slower on 130 000
                # findings (plan 36, POLISH-01).
                handle.write(json.dumps(document, separators=(",", ":")))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
    except OSError as error:
        raise HistoryStoreError(f"Cannot write the snapshot '{path}': {error.strerror or error}.") from None


def read_snapshot(global_directory: Path, project: str) -> Snapshot | None:
    """
        Read the snapshot of a project.

        Parameters
        ----------
        global_directory : Path
            Global directory.
        project : str
            Project ID.

        Returns
        ----------
        Snapshot | None
            The snapshot, or None when the project has none.

        Raises
        ----------
        HistoryStoreError
            The file is unreadable, not a snapshot, or written by a newer JCCS.
    """
    path: Path = snapshot_path(global_directory, project)
    if not path.is_file():
        return None
    try:
        document: Any = json.loads(path.read_text(encoding="utf-8"))
        if document["schema_version"] > SNAPSHOT_SCHEMA_VERSION:
            raise HistoryStoreError(f"Snapshot '{path}' written by a newer jccs.", "Update JCCS.")
        diagnostics: tuple[SnapshotDiagnostic, ...] = tuple(
            SnapshotDiagnostic(
                rule_id=item["rule_id"], code=item["code"], check=item["check"], severity=SeverityLevel(item["severity"]),
                path=item["path"], line=int(item["line"]), counted=bool(item["counted"]), detection=Detection(item["detection"]),
                review=bool(item["review"]), fixable=bool(item["fixable"]), fingerprint=str(item.get("fingerprint", "")),
                language=str(item.get("language", "")), suppressed=str(item.get("suppressed") or ""),
            )
            for item in document["diagnostics"]
        )
        titles: dict[str, str] = {str(key): str(value) for key, value in document.get("rules", {}).items()}
        return Snapshot(project, document["project"]["root"], dict(document["run"]), {str(key): int(value) for key, value in document["files"].items()}, diagnostics, titles)
    except HistoryStoreError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise HistoryStoreError(f"Cannot read the snapshot '{path}': {error}.", "Run jccs check again to rewrite it.") from None


def delete_snapshots(global_directory: Path, projects: list[str] | None) -> None:
    """
        Remove the snapshots of some projects, or every snapshot (`history --forget`).

        Parameters
        ----------
        global_directory : Path
            Global directory.
        projects : list[str] | None
            Project IDs, or None for every project.

        Returns
        ----------
        None
            Nothing.
    """
    folder: Path = global_directory / SNAPSHOT_DIRECTORY_NAME
    if not folder.is_dir():
        return
    paths: list[Path] = list(folder.glob("*.json")) if projects is None else [snapshot_path(global_directory, item) for item in projects]
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue


def snapshot_counts(snapshot: Snapshot, fail_on: SeverityLevel, strict_heuristics: bool) -> ScoreCounts:
    """
        Counted diagnostics of a snapshot for the score (plan 13, sections 6.3 and 7.1): with the recorded threshold
        the recorded `counted` flags are used, else they are recomputed; counted review items weigh as reviews.

        Parameters
        ----------
        snapshot : Snapshot
            The snapshot.
        fail_on : SeverityLevel
            Failure threshold.
        strict_heuristics : bool
            Whether review items count.

        Returns
        ----------
        ScoreCounts
            The counts.
    """
    recorded: bool = fail_on.value == snapshot.run.get("fail_on") and strict_heuristics == bool(snapshot.run.get("strict", False))
    by_severity: dict[SeverityLevel, int] = {level: 0 for level in SeverityLevel}
    review: int = 0
    for item in snapshot.diagnostics:
        if not (item.counted if recorded else item.counts(fail_on, strict_heuristics)):
            continue
        if item.review:
            review += 1
        else:
            by_severity[item.severity] += 1
    return ScoreCounts(
        by_severity[SeverityLevel.FATAL], by_severity[SeverityLevel.MAJOR], by_severity[SeverityLevel.MINOR],
        by_severity[SeverityLevel.INFO], review,
    )


def snapshot_score(snapshot: Snapshot, strict: bool) -> Score:
    """
        Score of a snapshot as `jccs score` computes it (plan 13, section 7): the recorded threshold and heuristics,
        or with `--strict` every severity and the review items.

        Parameters
        ----------
        snapshot : Snapshot
            The snapshot.
        strict : bool
            Whether `--strict` is given.

        Returns
        ----------
        Score
            The score.
    """
    fail_on: SeverityLevel = SeverityLevel.INFO if strict else SeverityLevel(snapshot.run.get("fail_on", SeverityLevel.MINOR.value))
    strict_heuristics: bool = True if strict else bool(snapshot.run.get("strict", False))
    return compute_score(snapshot_counts(snapshot, fail_on, strict_heuristics), sum(snapshot.files.values()))


def describe_run(run: dict[str, Any]) -> str:
    """
        Which recorded check a `stats` or `score` output comes from: its local start time and the JCCS version that
        recorded it.

        Parameters
        ----------
        run : dict[str, Any]
            The `run` object of a snapshot.

        Returns
        ----------
        str
            E.g. "last check 2026-12-04 14:02, jccs 3.0.0".
    """
    started: str = str(run.get("started_at", ""))
    try:
        local: str = datetime.strptime(started, STORE_TIME_FORMAT).replace(tzinfo=timezone.utc).astimezone().strftime(LOCAL_TIME_FORMAT)
    except ValueError:
        local = started or "unknown time"
    return f"last check {local}, jccs {run.get('version', '?')}"
