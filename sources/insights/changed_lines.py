from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.diagnostics.model import Diagnostic
from sources.engine.api import ChangedLinesSummary, CheckReport
from sources.engine.outcome import describe_outcome
from sources.integrations.git.repository import ChangedLines
from sources.insights.baseline import RECOMPUTED_EXITS


def project_changes(report: CheckReport, changes: ChangedLines) -> tuple[dict[str, frozenset[int]], frozenset[str]]:
    """
        The changed lines and new files of a diff, with paths relative to the project root (the work tree may hold
        the project in a subfolder); files outside the project are left out.

        Parameters
        ----------
        report : CheckReport
            The report of the run.
        changes : ChangedLines
            Changed lines, relative to the work tree root.

        Returns
        ----------
        tuple[dict[str, frozenset[int]], frozenset[str]]
            Lines by project path, and the new files.
    """
    root: Path = report.root.resolve()
    base: Path = changes.root.resolve()

    def local(path: str) -> str | None:
        try:
            return (base / path).relative_to(root).as_posix()
        except ValueError:
            return None
    lines: dict[str, frozenset[int]] = {}
    for path, numbers in changes.lines.items():
        name: str | None = local(path)
        if name is not None:
            lines[name] = numbers
    new_files: frozenset[str] = frozenset(name for name in (local(path) for path in changes.new_files) if name is not None)
    return lines, new_files


def touches_change(item: Diagnostic, lines: dict[str, frozenset[int]], new_files: frozenset[str]) -> bool:
    """
        Whether a finding counts as changed (plan 32, TEAM-02): its file is new, or its span (`line` to `end_line`)
        overlaps a changed line.

        Parameters
        ----------
        item : Diagnostic
            The finding.
        lines : dict[str, frozenset[int]]
            Changed lines by project path.
        new_files : frozenset[str]
            New files (project paths).

        Returns
        ----------
        bool
            True when the finding is kept.
    """
    path: str = item.location.path
    if path in new_files:
        return True
    changed: frozenset[int] = lines.get(path, frozenset())
    if not changed:
        return False
    first: int = item.location.line
    last: int = max(first, item.location.end_line or first)
    if last - first < len(changed):
        return any(number in changed for number in range(first, last + 1))
    return any(first <= number <= last for number in changed)


def apply_changed_lines(report: CheckReport, changes: ChangedLines, ref: str) -> CheckReport:
    """
        Keep only the findings on changed lines (plan 32, TEAM-02); the exit code and the outcome are computed again on
        the kept findings (a crash or a time budget cut keeps its exit code).

        Parameters
        ----------
        report : CheckReport
            The report of the run (after the baseline).
        changes : ChangedLines
            Changed lines since the ref.
        ref : str
            The ref, as given.

        Returns
        ----------
        CheckReport
            The report with `changed_lines` set.
    """
    lines, new_files = project_changes(report, changes)
    kept: tuple[Diagnostic, ...] = tuple(item for item in report.result.diagnostics if touches_change(item, lines, new_files))
    hidden: int = len(report.result.diagnostics) - len(kept)
    analysed: set[str] = set(report.result.files_analyzed)
    files: list[str] = [path for path in analysed if path in new_files or lines.get(path)]
    count: int = sum(len(lines.get(path, ())) if path not in new_files else _line_count(report, path) for path in files)
    outcome: Any = report.outcome
    if hidden and outcome.exit_code in RECOMPUTED_EXITS:
        outcome = describe_outcome(kept, fail_on=report.fail_on, max_errors=report.max_errors, strict_heuristics=report.strict_heuristics,
                                   limits=report.config.limits)
    return replace(report, result=replace(report.result, diagnostics=kept), outcome=outcome,
                   changed_lines=ChangedLinesSummary(ref, len(files), count, hidden, MappingProxyType(lines), new_files))


def _line_count(report: CheckReport, path: str) -> int:
    """
        Number of lines of an analysed file (every line of a new file is changed).

        Parameters
        ----------
        report : CheckReport
            The report of the run.
        path : str
            Project path of the file.

        Returns
        ----------
        int
            The line count, 0 when the file is not loaded.
    """
    source: Any = report.project.files.get(path)
    lines: Any = getattr(source, "lines", None)
    return len(lines) if lines is not None else 0
