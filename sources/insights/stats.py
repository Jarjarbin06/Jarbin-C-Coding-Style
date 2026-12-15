from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from sources.constants import (
    LINES_PER_KLOC,
    PACKAGE_SEPARATOR,
    PROJECT_PACKAGE,
    SEVERITY_ORDER,
    SEVERITY_RANK,
    STATS_DENSITY_SECTIONS,
    STATS_ROOT_DIRECTORY,
    STATS_SCHEMA_VERSION,
)
from sources.engine.api import effective_min_severity
from sources.enums import Detection, SeverityLevel, StatsSection
from sources.insights.snapshot import Snapshot, SnapshotDiagnostic


# Name of the Rulesets row of the internal `jccs/*` codes, which belong to no set.
INTERNAL_RULESET: str = "internal"

# Name of the Languages row of a diagnostic recorded without its language (snapshot of an earlier build).
UNKNOWN_LANGUAGE: str = "unknown"


@dataclass(frozen=True, slots=True)
class StatsRow:
    """
        One row of a stats section.
        (dataclass)

        Attributes
        ----------
        name : str
            Rule code, path, category, qualified ruleset, language, directory or severity.
        counted : int
            Diagnostics that count toward failure.
        total : int
            Diagnostics.
        density : float | None
            Counted per 1000 lines of code (files and directories only; None elsewhere or without lines).
        rule_id : str | None
            Rule ID (rules only).
        title : str
            Rule title (rules only; "" when unknown).
        suppressed : int
            Diagnostics an inline directive suppressed, not in `total` (rules only; plan 25, section 9.3).
    """

    name: str
    counted: int
    total: int
    density: float | None = None
    rule_id: str | None = None
    title: str = ""
    suppressed: int = 0


@dataclass(frozen=True, slots=True)
class SectionStats:
    """
        One section of `jccs stats`, cut to `--top` rows.
        (dataclass)

        Attributes
        ----------
        section : StatsSection
            Which section.
        rows : tuple[StatsRow, ...]
            Rows kept.
        dropped : int
            Rows left out by `--top`.
        clean : int
            Rows left out because none of their findings fails (`failing_only`).
    """

    section: StatsSection
    rows: tuple[StatsRow, ...]
    dropped: int
    clean: int = 0


@dataclass(frozen=True, slots=True)
class ProjectStats:
    """
        Statistics of an analysed project (plan 13, section 8).
        (dataclass)

        Attributes
        ----------
        root : str
            Project root.
        files : int
            Files analysed.
        lines : int
            Lines of code (non-blank lines) of the analysed files.
        diagnostics : int
            Every unsuppressed diagnostic.
        counted : int
            Diagnostics that count toward failure.
        review : int
            Review items that do not count, and manual items.
        severities : dict[SeverityLevel, int]
            Diagnostics by severity.
        fail_on : SeverityLevel
            Failure threshold of the run.
        density : float | None
            Counted per 1000 lines of code (None without lines).
        fixable : int
            Diagnostics with a safe fix.
        sections : tuple[SectionStats, ...]
            Selected sections, in display order.
        run : dict[str, Any]
            The recorded run the statistics come from (started_at, version, scope, score, grade, ...).
        top_rule : str | None
            Code of the rule with most counted findings (None when nothing counts).
        top_file : str | None
            File with most counted findings (None when nothing counts).
        suppressed : int
            Diagnostics an inline directive suppressed, outside every other total (plan 25, section 9.3).
    """

    root: str
    files: int
    lines: int
    diagnostics: int
    counted: int
    review: int
    severities: dict[SeverityLevel, int]
    fail_on: SeverityLevel
    density: float | None
    fixable: int
    sections: tuple[SectionStats, ...] = field(default=())
    run: dict[str, Any] = field(default_factory=dict)
    top_rule: str | None = None
    top_file: str | None = None
    suppressed: int = 0

    @property
    def fixable_share(self) -> float:
        """
            Share of the diagnostics that have a safe fix.

            Returns
            ----------
            float
                Between 0 and 1 (0 without diagnostics).
        """
        return self.fixable / self.diagnostics if self.diagnostics else 0.0


def density(counted: int, lines: int) -> float | None:
    """
        Raw density: counted findings per 1000 lines of code, two decimals.

        Parameters
        ----------
        counted : int
            Counted findings.
        lines : int
            Lines of code.

        Returns
        ----------
        float | None
            The density, or None without lines.
    """
    return round(counted * LINES_PER_KLOC / lines, 2) if lines else None


def directory_of(path: str) -> str:
    """
        First component of a project-relative path, STATS_ROOT_DIRECTORY for a file at the root.

        Parameters
        ----------
        path : str
            Relative POSIX path.

        Returns
        ----------
        str
            The directory.
    """
    parts: tuple[str, ...] = PurePosixPath(path).parts
    return parts[0] if len(parts) > 1 else STATS_ROOT_DIRECTORY


def rule_ruleset(rule_id: str) -> str:
    """
        Set of a recorded rule ID (plan 22, section 4.1): `jccs:epitech` for `jccs:epitech/functions/number_of_lines`,
        `project` for a custom rule, INTERNAL_RULESET for an internal `jccs/*` code.

        Parameters
        ----------
        rule_id : str
            Rule ID as recorded in the snapshot.

        Returns
        ----------
        str
            The qualified set.
    """
    package, separator, rest = rule_id.partition(PACKAGE_SEPARATOR)
    if not separator:
        return INTERNAL_RULESET
    if package == PROJECT_PACKAGE:
        return PROJECT_PACKAGE
    return f"{package}{PACKAGE_SEPARATOR}{rest.partition('/')[0]}"


def rule_category(rule_id: str) -> str:
    """
        Category of a recorded rule ID: the folder after the set (`functions` for
        `jccs:epitech/functions/number_of_lines`, `naming` for `project:naming/no_foo`); the first component of an
        internal `jccs/*` code.

        Parameters
        ----------
        rule_id : str
            Rule ID as recorded in the snapshot.

        Returns
        ----------
        str
            The category.
    """
    package, separator, rest = rule_id.partition(PACKAGE_SEPARATOR)
    if not separator:
        return rule_id.split("/")[0]
    if package != PROJECT_PACKAGE:
        rest = rest.partition("/")[2]
    return rest.split("/")[0]


def default_sections(snapshot: Snapshot) -> tuple[StatsSection, ...]:
    """
        Sections shown without `--by`: every section, the Rulesets one only when the diagnostics of the snapshot come
        from more than one set (plan 22, section 7), the Languages one only for a run with addons whose diagnostics
        belong to more than one language (plan 18, section 11.6; vanilla output unchanged).

        Parameters
        ----------
        snapshot : Snapshot
            The snapshot.

        Returns
        ----------
        tuple[StatsSection, ...]
            The sections.
    """
    several: bool = len({rule_ruleset(item.rule_id) for item in snapshot.diagnostics}) > 1
    languages: bool = bool(snapshot.run.get("addons")) and len({diagnostic_language(item) for item in snapshot.diagnostics}) > 1
    hidden: set[StatsSection] = set()
    if not several:
        hidden.add(StatsSection.RULESET)
    if not languages:
        hidden.add(StatsSection.LANGUAGE)
    return tuple(section for section in StatsSection if section not in hidden)


def diagnostic_language(item: SnapshotDiagnostic) -> str:
    """
        Name of the Languages row of a recorded diagnostic.

        Parameters
        ----------
        item : SnapshotDiagnostic
            The diagnostic.

        Returns
        ----------
        str
            Its language, or UNKNOWN_LANGUAGE when the snapshot does not have it.
    """
    return item.language or UNKNOWN_LANGUAGE


def _rows(
        items: Iterable[tuple[SnapshotDiagnostic, bool]],
        key: Callable[[SnapshotDiagnostic], str],
        lines: dict[str, int] | None = None,
        with_rule: bool = False,
    ) -> list[StatsRow]:
    """
        Rows of a section: diagnostics grouped by a key, sorted by counted, total (descending) then name.

        Parameters
        ----------
        items : Iterable[tuple[SnapshotDiagnostic, bool]]
            Diagnostics with whether each counts.
        key : Callable[[SnapshotDiagnostic], str]
            Group name of a diagnostic.
        lines : dict[str, int] | None
            Lines of code by group name, for the density column (files and directories).
        with_rule : bool
            Whether rows carry the rule ID (rules section).

        Returns
        ----------
        list[StatsRow]
            The sorted rows.
    """
    counted: dict[str, int] = {}
    total: dict[str, int] = {}
    rule_ids: dict[str, str] = {}
    for item, counts in items:
        name: str = key(item)
        total[name] = total.get(name, 0) + 1
        counted[name] = counted.get(name, 0) + int(counts)
        rule_ids.setdefault(name, item.rule_id)
    rows: list[StatsRow] = [
        StatsRow(
            name, counted[name], total[name],
            density(counted[name], lines.get(name, 0)) if lines is not None else None,
            rule_ids[name] if with_rule else None,
        )
        for name in total
    ]
    return sorted(rows, key=lambda row: (-row.counted, -row.total, row.name))


def build_stats(
        snapshot: Snapshot,
        *,
        sections: Iterable[StatsSection],
        top: int,
        min_severity: SeverityLevel,
        fail_on: SeverityLevel | None = None,
        failing_only: bool = False,
    ) -> ProjectStats:
    """
        Statistics of the last recorded full run of a project (plan 13, sections 6 and 8): totals over every
        unsuppressed diagnostic of its snapshot, section tables over the diagnostics at or above the effective
        `--min-severity`. Suppressed diagnostics only feed the `suppressed` total and the `suppressed` column of the
        rule rows (plan 25, section 9.3). No analysis is run: `stats` only reads what `jccs check` recorded.

        Parameters
        ----------
        snapshot : Snapshot
            The snapshot of the run.
        sections : Iterable[StatsSection]
            Sections to build (any order, repeats allowed).
        top : int
            Rows kept per section (the Severities section is never cut).
        min_severity : SeverityLevel
            Lowest severity entering the tables (lowered to the failure threshold).
        fail_on : SeverityLevel | None
            Failure threshold that decides what counts (`--fail-on`), or None for the one of the recorded run.
        failing_only : bool
            Whether the rule, file, category and directory sections keep only the rows that have a counted finding.

        Returns
        ----------
        ProjectStats
            The statistics.
    """
    recorded: SeverityLevel = SeverityLevel(snapshot.run["fail_on"])
    threshold: SeverityLevel = fail_on or recorded
    strict: bool = bool(snapshot.run.get("strict", False))
    diagnostics: tuple[SnapshotDiagnostic, ...] = tuple(item for item in snapshot.diagnostics if not item.suppressed)
    suppressed: tuple[SnapshotDiagnostic, ...] = tuple(item for item in snapshot.diagnostics if item.suppressed)
    marked: list[tuple[SnapshotDiagnostic, bool]] = [
        (item, item.counted if threshold is recorded else item.counts(threshold, strict)) for item in diagnostics
    ]
    directory_lines: dict[str, int] = {}
    for path, count in snapshot.files.items():
        directory_lines[directory_of(path)] = directory_lines.get(directory_of(path), 0) + count
    lowest: SeverityLevel = effective_min_severity(min_severity, threshold)
    shown: list[tuple[SnapshotDiagnostic, bool]] = [pair for pair in marked if SEVERITY_RANK[pair[0].severity] >= SEVERITY_RANK[lowest]]
    lines: int = sum(snapshot.files.values())
    counted: int = sum(1 for _, counts in marked if counts)
    chosen: set[StatsSection] = set(sections)
    built: list[SectionStats] = []
    for section in StatsSection:
        if section not in chosen:
            continue
        if section is StatsSection.SEVERITY:
            by_severity: dict[str, StatsRow] = {row.name: row for row in _rows(shown, lambda item: item.severity.value)}
            rows: list[StatsRow] = [by_severity.get(level.value, StatsRow(level.value, 0, 0)) for level in SEVERITY_ORDER]
            built.append(SectionStats(section, tuple(rows), 0))
            continue
        if section is StatsSection.RULE:
            rows = _rule_rows(shown, [item for item in suppressed if SEVERITY_RANK[item.severity] >= SEVERITY_RANK[lowest]], snapshot.titles)
        elif section is StatsSection.FILE:
            rows = _rows(shown, lambda item: item.path, snapshot.files)
        elif section is StatsSection.CATEGORY:
            rows = _rows(shown, lambda item: rule_category(item.rule_id))
        elif section is StatsSection.RULESET:
            rows = _rows(shown, lambda item: rule_ruleset(item.rule_id))
        elif section is StatsSection.LANGUAGE:
            rows = _rows(shown, diagnostic_language)
        else:
            rows = _rows(shown, lambda item: directory_of(item.path), directory_lines)
        clean: int = 0
        if failing_only:
            clean = sum(1 for row in rows if not row.counted)
            rows = [row for row in rows if row.counted]
        built.append(SectionStats(section, tuple(rows[:top]), max(len(rows) - top, 0), clean))
    return ProjectStats(
        root=snapshot.root,
        files=len(snapshot.files),
        lines=lines,
        diagnostics=len(diagnostics),
        counted=counted,
        review=sum(1 for item, counts in marked if (item.review and not counts) or item.detection is Detection.MANUAL),
        severities={level: sum(1 for item in diagnostics if item.severity is level) for level in SEVERITY_ORDER},
        fail_on=threshold,
        density=density(counted, lines),
        fixable=sum(1 for item in diagnostics if item.fixable),
        sections=tuple(built),
        run=snapshot.run,
        top_rule=next((row.name for row in _rows(marked, lambda item: item.code) if row.counted), None),
        top_file=next((row.name for row in _rows(marked, lambda item: item.path) if row.counted), None),
        suppressed=len(suppressed),
    )


def _rule_rows(shown: list[tuple[SnapshotDiagnostic, bool]], suppressed: list[SnapshotDiagnostic], titles: dict[str, str]) -> list[StatsRow]:
    """
        Rows of the Rules section: the rows of the shown diagnostics with the suppressed count of each rule, then the
        rules whose shown findings are all suppressed (plan 25, section 9.3).

        Parameters
        ----------
        shown : list[tuple[SnapshotDiagnostic, bool]]
            Unsuppressed diagnostics at or above the lowest shown severity, with whether each counts.
        suppressed : list[SnapshotDiagnostic]
            Suppressed diagnostics at or above the lowest shown severity.
        titles : dict[str, str]
            Rule titles by rule ID.

        Returns
        ----------
        list[StatsRow]
            The sorted rows.
    """
    hidden: dict[str, int] = {}
    hidden_ids: dict[str, str] = {}
    for item in suppressed:
        hidden[item.code] = hidden.get(item.code, 0) + 1
        hidden_ids.setdefault(item.code, item.rule_id)
    rows: list[StatsRow] = [
        StatsRow(row.name, row.counted, row.total, row.density, row.rule_id, titles.get(row.rule_id or "", ""), hidden.pop(row.name, 0))
        for row in _rows(shown, lambda item: item.code, with_rule=True)
    ]
    rows.extend(
        StatsRow(code, 0, 0, None, hidden_ids[code], titles.get(hidden_ids[code], ""), count)
        for code, count in sorted(hidden.items(), key=lambda pair: (-pair[1], pair[0]))
    )
    return rows


def stats_payload(stats: ProjectStats, project_id: str) -> dict[str, Any]:
    """
        JSON object of `jccs stats --json` (plan 13, section 8.3).

        Parameters
        ----------
        stats : ProjectStats
            The statistics.
        project_id : str
            Project ID (as in the history).

        Returns
        ----------
        dict[str, Any]
            The object.
    """
    def row(item: StatsRow, section: StatsSection) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": item.name}
        if section is StatsSection.RULE:
            payload["rule_id"] = item.rule_id
            payload["title"] = item.title
        payload.update({"counted": item.counted, "total": item.total})
        if section is StatsSection.RULE:
            payload["suppressed"] = item.suppressed
        if section in STATS_DENSITY_SECTIONS:
            payload["density"] = item.density
        return payload

    return {
        "schema_version": STATS_SCHEMA_VERSION,
        "project": {"id": project_id, "root": stats.root},
        "source": "last",
        "run": stats.run,
        "fail_on": stats.fail_on.value,
        "totals": {
            "files": stats.files, "lines": stats.lines, "diagnostics": stats.diagnostics, "counted": stats.counted,
            "review": stats.review, **{level.value: count for level, count in stats.severities.items()},
            "suppressed": stats.suppressed,
        },
        "density": stats.density,
        "fixable": {"count": stats.fixable, "share": round(stats.fixable_share, 4)},
        "sections": {section.section.value: [row(item, section.section) for item in section.rows] for section in stats.sections},
        "truncated": {section.section.value: section.dropped for section in stats.sections},
    }
