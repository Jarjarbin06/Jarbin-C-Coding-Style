"""
    Fix suggestions for a pull request review (plan 36, POLISH-06): every fix of a shown finding, proved alone by the
    fix engine, whose edited lines all lie inside the changed lines of `check --changed-lines`. Nothing is written.
"""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.enums import FixApplicability
from sources.errors.environment import ProjectEnvironmentError
from sources.fixers.conflicts import apply_edits
from sources.fixers.session import FileFixes, FixDecision, FixDecisions, FixItemState, FixSession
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


def review_suggestions(report: Any) -> tuple[ReviewSuggestion, ...]:
    """
        Fix suggestions of a report checked with `--changed-lines` (see the module description). A fix that edits
        another file, that the verifier rejects alone, that a later pass only finds, or that edits a line outside the
        changed lines gives no suggestion.

        Parameters
        ----------
        report : CheckReport
            The report, after the baseline and the changed lines.

        Returns
        ----------
        tuple[ReviewSuggestion, ...]
            The suggestions, by path and line.
    """
    changes: Any = report.changed_lines
    if changes is None:
        return ()
    shown: Mapping[str, Any] = {item.fingerprint: item for item in report.result.diagnostics if item.fix is not FixApplicability.NONE}
    if not shown:
        return ()
    paths: list[str] = sorted({item.location.path for item in shown.values()})
    session: FixSession = FixSession.from_report(report, targets=paths, unsafe=True)
    results: dict[str, FileFixes] = session.compute(paths, FixDecisions(default=FixDecision.SKIPPED, unsafe=True))
    prefix: str = _work_tree_prefix(report.root)
    found: list[ReviewSuggestion] = []
    for path, fixes in results.items():
        text: str = report.project.files[path].text
        allowed: frozenset[int] | None = None if path in changes.new_files else frozenset(changes.changed.get(path, ()))
        found.extend(_file_suggestions(prefix + path, text, fixes.items, shown, allowed))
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


def _file_suggestions(path: str, text: str, items: Iterable[Any], shown: Mapping[str, Any], allowed: frozenset[int] | None) -> list[ReviewSuggestion]:
    """
        Suggestions of the fix items of one file.

        Parameters
        ----------
        path : str
            The file.
        text : str
            Its text, as analysed.
        items : Iterable[FixItem]
            Its fix items (every one skipped: each was proved alone).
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
    for item in items:
        fix: Any = item.fix
        diagnostic: Any = fix.diagnostic
        if item.state is FixItemState.REJECTED or item.pass_number != 1 or fix.extra_edits or not fix.edits:
            continue
        if diagnostic.fingerprint not in shown or diagnostic.fingerprint in used:
            continue
        start: int = min(edit.start for edit in fix.edits)
        end: int = max(edit.end for edit in fix.edits)
        first, last, begin, finish = line_span(text, start, end)
        if allowed is not None and any(number not in allowed for number in range(first, last + 1)):
            continue
        fixed: str = apply_edits(text, sorted(fix.edits, key=lambda edit: edit.start))
        replacement: str = fixed[begin:len(fixed) - (len(text) - finish)]
        if replacement == text[begin:finish]:
            continue
        used.add(diagnostic.fingerprint)
        found.append(ReviewSuggestion(
            path, first, last, diagnostic.rule_id, diagnostic.code, diagnostic.severity.value, diagnostic.message,
            fix.applicability.value, fix.description, replacement, diagnostic.fingerprint,
        ))
    return found
