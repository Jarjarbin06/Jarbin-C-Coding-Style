from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
from math import floor
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from sources.constants import LINES_PER_KLOC, MAXIMUM_SCORE, SCORE_SCHEMA_VERSION, STORE_TIME_FORMAT
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import counts_toward_failure
from sources.enums import SeverityLevel
from sources.errors.environment import HistoryStoreError
from sources.insights.store import HistoryStore, StoredRun

if TYPE_CHECKING:
    from sources.insights.snapshot import Snapshot


# Weight of one counted finding of each severity in the score (plan 13, section 7.1). Fixed so that scores compare
# across projects (INS-11).
SEVERITY_WEIGHTS: MappingProxyType[SeverityLevel, int] = MappingProxyType({
    SeverityLevel.FATAL: 10,
    SeverityLevel.MAJOR: 3,
    SeverityLevel.MINOR: 1,
    SeverityLevel.INFO: 0,
})

# Weight of one counted heuristic review item, whatever its severity (only counted with strict heuristics).
REVIEW_WEIGHT: Fraction = Fraction(1, 2)

# Density that halves the score: score = 100 / (1 + density / DENSITY_SCALE).
DENSITY_SCALE: int = 10

# Format of a local date (trend reference).
LOCAL_DAY_FORMAT: str = "%Y-%m-%d"

# Lowest score of each grade, best grade first; a score below every threshold gets FAILING_GRADE.
GRADE_THRESHOLDS: tuple[tuple[int, str], ...] = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (50, "E"))

# Grade of a score below every threshold.
FAILING_GRADE: str = "F"


@dataclass(frozen=True, slots=True)
class ScoreCounts:
    """
        Counted diagnostics a score is computed from.
        (dataclass)

        Attributes
        ----------
        fatal : int
            Counted fatal findings (review items excluded).
        major : int
            Counted major findings (review items excluded).
        minor : int
            Counted minor findings (review items excluded).
        info : int
            Counted info findings (review items excluded); they weigh 0.
        review : int
            Counted heuristic review items (only with strict heuristics).
    """

    fatal: int = 0
    major: int = 0
    minor: int = 0
    info: int = 0
    review: int = 0


@dataclass(frozen=True, slots=True)
class Score:
    """
        Coding-style score of a run (plan 13, section 7).
        (dataclass)

        Attributes
        ----------
        value : int
            Score from 0 to 100.
        grade : str
            Letter from A (best) to F.
        weighted : Fraction
            Weighted sum of the counted diagnostics.
        lines : int
            Lines of code the density is computed on.
        density : Fraction
            Weighted findings per thousand lines of code.
        counts : ScoreCounts
            The counted diagnostics.
    """

    value: int
    grade: str
    weighted: Fraction
    lines: int
    density: Fraction
    counts: ScoreCounts


def grade_of(value: int) -> str:
    """
        Letter grade of a score.

        Parameters
        ----------
        value : int
            Score from 0 to 100.

        Returns
        ----------
        str
            "A" (90 and more) to "F" (under 50).
    """
    for threshold, grade in GRADE_THRESHOLDS:
        if value >= threshold:
            return grade
    return FAILING_GRADE


def compute_score(counts: ScoreCounts, lines: int) -> Score:
    """
        Score of counted diagnostics over lines of code (plan 13, section 7.1). Exact arithmetic with fractions,
        rounded half up, so the result is the same on every platform.

        Parameters
        ----------
        counts : ScoreCounts
            Counted diagnostics.
        lines : int
            Non-blank lines of the analysed files.

        Returns
        ----------
        Score
            The score.
    """
    weighted: Fraction = Fraction(
        SEVERITY_WEIGHTS[SeverityLevel.FATAL] * counts.fatal
        + SEVERITY_WEIGHTS[SeverityLevel.MAJOR] * counts.major
        + SEVERITY_WEIGHTS[SeverityLevel.MINOR] * counts.minor
        + SEVERITY_WEIGHTS[SeverityLevel.INFO] * counts.info
    ) + REVIEW_WEIGHT * counts.review
    units: Fraction = max(Fraction(1), Fraction(max(lines, 0), LINES_PER_KLOC))
    density: Fraction = weighted / units
    raw: Fraction = Fraction(MAXIMUM_SCORE) / (1 + density / DENSITY_SCALE)
    value: int = floor(raw + Fraction(1, 2))
    return Score(value, grade_of(value), weighted, lines, density, counts)


def count_diagnostics(diagnostics: Iterable[Diagnostic], fail_on: SeverityLevel, strict_heuristics: bool) -> ScoreCounts:
    """
        Counted diagnostics of a run, by severity, with the review items apart (plan 13, section 6.3).

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Every diagnostic of the run.
        fail_on : SeverityLevel
            Lowest failing severity of the run.
        strict_heuristics : bool
            Whether heuristic review items count.

        Returns
        ----------
        ScoreCounts
            The counts.
    """
    by_severity: dict[SeverityLevel, int] = {level: 0 for level in SeverityLevel}
    review: int = 0
    for diagnostic in diagnostics:
        if not counts_toward_failure(diagnostic, fail_on, strict_heuristics):
            continue
        if diagnostic.review:
            review += 1
        else:
            by_severity[diagnostic.severity] += 1
    return ScoreCounts(
        by_severity[SeverityLevel.FATAL], by_severity[SeverityLevel.MAJOR], by_severity[SeverityLevel.MINOR],
        by_severity[SeverityLevel.INFO], review,
    )


def count_code_lines(text: str) -> int:
    """
        Lines of code of a file: lines with at least one character other than space, tab, form feed, vertical tab
        or carriage return (plan 13, section 6.2). Comment and preprocessor lines count.

        Parameters
        ----------
        text : str
            Decoded file content.

        Returns
        ----------
        int
            The number of non-blank lines.
    """
    return sum(1 for line in text.split("\n") if line.strip(" \t\f\v\r"))


def score_files(diagnostics: Iterable[Diagnostic], texts: Mapping[str, str], *, fail_on: SeverityLevel, strict_heuristics: bool) -> Score:
    """
        Score of a run from its diagnostics and the text of its analysed files.

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Every diagnostic of the run.
        texts : Mapping[str, str]
            Decoded text of each analysed file (skipped files: empty text).
        fail_on : SeverityLevel
            Lowest failing severity of the run.
        strict_heuristics : bool
            Whether heuristic review items count.

        Returns
        ----------
        Score
            The score.
    """
    lines: int = sum(count_code_lines(text) for text in texts.values())
    return compute_score(count_diagnostics(diagnostics, fail_on, strict_heuristics), lines)


def trend_reference(directory: Path, project: str, snapshot: "Snapshot") -> StoredRun | None:
    """
        Run the score is compared with (plan 13, section 7.4; not with --strict, whose score the history does not
        keep): the newest full run with the same selection and the same rulesets (plan 22, section 9) started
        before today (local time), else the oldest full run of today with that selection, never the scored run itself.
        A missing or unusable store gives no reference.

        Parameters
        ----------
        directory : Path
            Global directory.
        project : str
            Project ID.
        snapshot : Snapshot
            The scored snapshot.

        Returns
        ----------
        StoredRun | None
            The reference run, or None.
    """
    try:
        store: HistoryStore | None = HistoryStore.open_reader(directory)
    except HistoryStoreError:
        return None
    if store is None:
        return None
    try:
        runs: list[StoredRun] = [
            run for run in store.runs(project)
            if run.record.selection == snapshot.run.get("selection") and run.id != snapshot.run.get("id")
            and run.record.ruleset_map() == dict(snapshot.run.get("rulesets", {}))
        ]
    except HistoryStoreError:
        return None
    finally:
        store.close()
    today: str = datetime.now().astimezone().strftime(LOCAL_DAY_FORMAT)
    older: list[StoredRun] = [run for run in runs if local_day(run.record.started_at) < today]
    if older:
        return older[0]
    same_day: list[StoredRun] = [run for run in runs if local_day(run.record.started_at) == today]
    return same_day[-1] if same_day else None


def other_rulesets(directory: Path, project: str, snapshot: "Snapshot") -> bool:
    """
        Whether an earlier full run of the project used other rulesets than the scored one: its score is then not
        compared, and `score` says why (plan 22, section 9).

        Parameters
        ----------
        directory : Path
            Global directory.
        project : str
            Project ID.
        snapshot : Snapshot
            The scored snapshot.

        Returns
        ----------
        bool
            True when such a run exists (False when the store is missing or unusable).
    """
    try:
        store: HistoryStore | None = HistoryStore.open_reader(directory)
    except HistoryStoreError:
        return False
    if store is None:
        return False
    try:
        current: dict[str, str] = dict(snapshot.run.get("rulesets", {}))
        return any(run.id != snapshot.run.get("id") and run.record.ruleset_map() != current for run in store.runs(project))
    except HistoryStoreError:
        return False
    finally:
        store.close()


def local_day(started_at: str) -> str:
    """
        Local date of a stored UTC time.

        Parameters
        ----------
        started_at : str
            UTC time as stored.

        Returns
        ----------
        str
            `YYYY-MM-DD`, or "" when the time cannot be read.
    """
    try:
        return datetime.strptime(started_at, STORE_TIME_FORMAT).replace(tzinfo=timezone.utc).astimezone().strftime(LOCAL_DAY_FORMAT)
    except ValueError:
        return ""


def score_payload(score: Score, snapshot: "Snapshot", strict: bool, reference: StoredRun | None, fail_under: int | None) -> dict[str, Any]:
    """
        JSON object of `jccs score --json` (plan 13, section 7.3).

        Parameters
        ----------
        score : Score
            The score.
        snapshot : Snapshot
            The scored snapshot.
        strict : bool
            Whether `--strict` was given.
        reference : StoredRun | None
            Trend reference.
        fail_under : int | None
            `--fail-under`, or None.

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    return {
        "schema_version": SCORE_SCHEMA_VERSION,
        "project": {"id": snapshot.project_id, "root": snapshot.root},
        "source": "last",
        "run": snapshot.run,
        "score": score.value,
        "grade": score.grade,
        "weighted": float(score.weighted),
        "lines": score.lines,
        "density": round(float(score.density), 3),
        "strict": strict,
        "counts": {"fatal": score.counts.fatal, "major": score.counts.major, "minor": score.counts.minor, "review": score.counts.review},
        "trend": None if reference is None else {
            "delta": score.value - reference.record.score, "reference_run": reference.id, "since": reference.record.started_at,
        },
        "fail_under": fail_under,
        "passed": fail_under is None or score.value >= fail_under,
    }
