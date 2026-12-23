"""
    Fix suggestions: every fix of a shown finding, proved alone by the fix engine, as whole replaced lines. A pull
    request review (plan 36, POLISH-06) and the SARIF report (POLISH-11) keep those whose edited lines all lie inside
    the changed lines of `check --changed-lines`. Nothing is written.
"""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sources.constants import SEVERITY_RANK
from sources.enums import FixApplicability
from sources.errors.environment import ProjectEnvironmentError
from sources.fixers.conflicts import apply_edits
from sources.fixers.engine import FixOptions, collect_fixes
from sources.fixers.model import Fix
from sources.integrations.git.repository import repository_root


@dataclass(frozen=True, slots=True)
class ReviewSuggestion:
    """
        One fix suggestion: the lines it replaces and their new text.
        (dataclass)

        Attributes
        ----------
        path : str
            File, relative to the root of the git work tree (the path a review comment names).
        start_line : int
            First replaced line (1-based).
        end_line : int
            Last replaced line.
        rule : str
            Qualified rule ID of the finding.
        code : str
            Code of the finding (`C-L3`).
        severity : str
            Severity of the finding.
        message : str
            Message of the finding.
        fix : str
            `safe` or `unsafe`.
        description : str
            What the fix does.
        replacement : str
            New text of the replaced lines, without the last line break ("" deletes them).
        fingerprint : str
            Fingerprint of the finding (the key that updates a posted comment).
    """

    path: str
    start_line: int
    end_line: int
    rule: str
    code: str
    severity: str
    message: str
    fix: str
    description: str
    replacement: str
    fingerprint: str


def line_span(text: str, start: int, end: int) -> tuple[int, int, int, int]:
    """
        Whole lines that an edited range touches.

        Parameters
        ----------
        text : str
            The text.
        start : int
            Offset of the first edited character.
        end : int
            Offset just after the last edited character (start for an insertion).

        Returns
        ----------
        tuple[int, int, int, int]
            First line, last line (1-based), offset of the first line, offset of the end of the last line (its line
            break excluded).
    """
    first: int = text.rfind("\n", 0, start) + 1
    anchor: int = max(end - 1, start) if end > start else start
    last: int = text.find("\n", anchor)
    if last == -1:
        last = len(text)
    return text.count("\n", 0, first) + 1, text.count("\n", 0, last) + 1, first, last


def review_suggestions(report: Any, suggestions: Iterable[ReviewSuggestion] | None = None) -> tuple[ReviewSuggestion, ...]:
    """
        Fix suggestions of a report checked with `--changed-lines`, inside its changed lines, with paths relative to
        the git work tree (see `fix_suggestions`).

        Parameters
        ----------
        report : CheckReport
            The report, after the baseline and the changed lines.
        suggestions : Iterable[ReviewSuggestion] | None
            Suggestions already made inside the changed lines, by project path (computed when None).

        Returns
        ----------
        tuple[ReviewSuggestion, ...]
            The suggestions, by path and line; none without `--changed-lines`.
    """
    changes: Any = report.changed_lines
    if changes is None:
        return ()
    made: Iterable[ReviewSuggestion] = fix_suggestions(report, changes=changes) if suggestions is None else suggestions
    prefix: str = _work_tree_prefix(report.root)
    return tuple(replace(item, path=prefix + item.path) for item in made)


def fix_suggestions(report: Any, *, changes: Any = None) -> tuple[ReviewSuggestion, ...]:
    """
        Fix suggestions of the shown findings of a report. A fix that edits another file, that the verifier rejects
        alone, that a later pass only finds, or (with `changes`) that edits a line outside the changed lines gives no
        suggestion.

        Parameters
        ----------
        report : CheckReport
            The report, after the baseline.
        changes : ChangedLinesSummary | None
            Changed lines the edited lines must lie in, or None for every line (each fix is proved alone: slow on a
            whole project, plan 36, POLISH-11).

        Returns
        ----------
        tuple[ReviewSuggestion, ...]
            The suggestions, by project path and line.
    """
    shown: Mapping[str, Any] = {item.fingerprint: item for item in report.result.diagnostics if item.fix is not FixApplicability.NONE}
    if not shown:
        return ()
    lines: dict[str, frozenset[int] | None] | None = None
    if changes is not None:
        lines = {path: None for path in changes.new_files}
        lines.update({path: numbers for path, numbers in changes.changed.items() if path not in changes.new_files})
    options: FixOptions = FixOptions(applicability=frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}), changed_lines=lines)
    by_path: dict[str, list[Fix]] = {}
    for fix in collect_fixes(report.plan, report.project, shown.values(), options):
        by_path.setdefault(fix.path, []).append(fix)
    found: list[ReviewSuggestion] = []
    for path, fixes in sorted(by_path.items()):
        text: str = report.project.files[path].text
        allowed: frozenset[int] | None = None
        if changes is not None and path not in changes.new_files:
            allowed = frozenset(changes.changed.get(path, ()))
        found.extend(_file_suggestions(path, text, fixes, shown, allowed))
    return tuple(sorted(found, key=lambda item: (item.path, item.start_line, item.end_line, item.rule)))


def _work_tree_prefix(root: Path) -> str:
    """
        Folder of the project inside its git work tree (`sub/dir/`), "" at its root or outside git.

        Parameters
        ----------
        root : Path
            Project root.

        Returns
        ----------
        str
            The prefix, with a trailing `/` when not empty.
    """
    try:
        relative: str = root.resolve().relative_to(repository_root(root).resolve()).as_posix()
    except (ProjectEnvironmentError, ValueError, OSError):
        return ""
    return "" if relative in ("", ".") else relative + "/"


def _file_suggestions(path: str, text: str, items: Iterable[Fix], shown: Mapping[str, Any], allowed: frozenset[int] | None) -> list[ReviewSuggestion]:
    """
        Suggestions of the fix items of one file.

        Parameters
        ----------
        path : str
            The file.
        text : str
            Its text, as analysed.
        items : Iterable[Fix]
            Its fixes from `collect_fixes` (the proofs its fixers require); overlapping fixes are combined
            (`_overlapping`), not proved again together.
        shown : Mapping[str, Diagnostic]
            Shown findings with a fix, by fingerprint.
        allowed : frozenset[int] | None
            Changed lines of the file, None for a new file (every line).

        Returns
        ----------
        list[ReviewSuggestion]
            The suggestions of the file.
    """
    found: list[ReviewSuggestion] = []
    used: set[str] = set()
    candidates: list[tuple[Any, int, int, int, int]] = []
    for fix in items:
        diagnostic: Any = fix.diagnostic
        if fix.extra_edits or not fix.edits:
            continue
        if diagnostic.fingerprint not in shown or diagnostic.fingerprint in used:
            continue
        start: int = min(edit.start for edit in fix.edits)
        end: int = max(edit.end for edit in fix.edits)
        first, last, begin, finish = line_span(text, start, end)
        if allowed is not None and any(number not in allowed for number in range(first, last + 1)):
            continue
        used.add(diagnostic.fingerprint)
        candidates.append((fix, first, last, begin, finish))
    for group in _overlapping(candidates):
        edits: list[Any] = sorted((edit for fix, _, _, _, _ in group for edit in fix.edits), key=lambda edit: (edit.start, edit.end))
        if any(later.start < earlier.end for earlier, later in zip(edits, edits[1:])):
            group = [min(group, key=lambda entry: (-SEVERITY_RANK[entry[0].diagnostic.severity], entry[1], entry[0].diagnostic.code))]
            edits = sorted(group[0][0].edits, key=lambda edit: edit.start)
        first: int = min(entry[1] for entry in group)
        last: int = max(entry[2] for entry in group)
        begin: int = min(entry[3] for entry in group)
        finish: int = max(entry[4] for entry in group)
        fixed: str = apply_edits(text, edits)
        replacement: str = fixed[begin:len(fixed) - (len(text) - finish)]
        if replacement == text[begin:finish]:
            continue
        lead: Any = min(group, key=lambda entry: (-SEVERITY_RANK[entry[0].diagnostic.severity], entry[1], entry[0].diagnostic.code))[0]
        diagnostic = lead.diagnostic
        found.append(ReviewSuggestion(
            path, first, last, diagnostic.rule_id, diagnostic.code, diagnostic.severity.value,
            diagnostic.message if len(group) == 1 else f"{diagnostic.message} (and {len(group) - 1} more fix(es) on these lines)",
            lead.applicability.value if len(group) == 1 else max((entry[0].applicability.value for entry in group), key=lambda value: value == "unsafe"),
            "; ".join(dict.fromkeys(entry[0].description for entry in group)), replacement, diagnostic.fingerprint,
        ))
    return found


def _overlapping(candidates: list[tuple[Any, int, int, int, int]]) -> list[list[tuple[Any, int, int, int, int]]]:
    """
        Candidates grouped by overlapping line ranges, so that one range of lines gets one suggestion (plan 37,
        HARDEN-17).

        Parameters
        ----------
        candidates : list[tuple[Fix, int, int, int, int]]
            (fix, first line, last line, start offset, end offset) of each candidate.

        Returns
        ----------
        list[list[tuple[Fix, int, int, int, int]]]
            The groups, by first line.
    """
    groups: list[list[tuple[Any, int, int, int, int]]] = []
    for entry in sorted(candidates, key=lambda item: (item[1], item[2])):
        if groups and entry[1] <= max(item[2] for item in groups[-1]):
            groups[-1].append(entry)
        else:
            groups.append([entry])
    return groups
