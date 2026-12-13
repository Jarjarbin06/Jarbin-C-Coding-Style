from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from sources.enums import FixApplicability
from sources.fixers.model import Edit, Fix


# Priority of each applicability: safe fixes win over unsafe ones (plan 07, FIX-04).
APPLICABILITY_RANK: dict[FixApplicability, int] = {FixApplicability.SAFE: 0, FixApplicability.UNSAFE: 1}


@dataclass(frozen=True, slots=True)
class Resolution:
    """
        Outcome of the conflict resolution of one file, or of the files of multi-file fixes (plan 28, C6).
        (dataclass)

        Attributes
        ----------
        kept : tuple[Fix, ...]
            Fixes applied, in priority order.
        edits : tuple[Edit, ...]
            Their edits in the resolved file, de-duplicated, in application order.
        dropped : tuple[Fix, ...]
            Fixes left out because they overlap a fix of higher priority (in any of their files).
        files : Mapping[str, tuple[Edit, ...]]
            Edits of every file the kept fixes edit, by path, in application order.
    """

    kept: tuple[Fix, ...]
    edits: tuple[Edit, ...]
    dropped: tuple[Fix, ...]
    files: Mapping[str, tuple[Edit, ...]] = field(default_factory=lambda: MappingProxyType({}))


def priority(fix: Fix) -> tuple[int, str, int, str, str]:
    """
        Deterministic priority of a fix: applicability, then rule, then earliest offset (plan 07, FIX-04).

        Parameters
        ----------
        fix : Fix
            The fix.

        Returns
        ----------
        tuple[int, str, int, str, str]
            Sort key (smaller first).
    """
    return (APPLICABILITY_RANK.get(fix.applicability, len(APPLICABILITY_RANK)), fix.rule_id, fix.start, fix.check_id or "", fix.kind)


def conflicts(edit: Edit, other: Edit) -> bool:
    """
        Whether two edits cannot both be applied: overlapping ranges, an insertion inside or at the edge of a
        replaced range, or two different insertions at the same offset (ambiguous order: the second one would glue
        its text to the first). Identical edits do not conflict (they are merged).

        Parameters
        ----------
        edit : Edit
            An edit.
        other : Edit
            Another edit.

        Returns
        ----------
        bool
            True on conflict.
    """
    if edit == other:
        return False
    if edit.start == edit.end and other.start == other.end:
        return edit.start == other.start
    if edit.start == edit.end:
        return other.start <= edit.start <= other.end
    if other.start == other.end:
        return edit.start <= other.start <= edit.end
    return edit.start < other.end and other.start < edit.end


def resolve_conflicts(fixes: Iterable[Fix], path: str | None = None) -> Resolution:
    """
        Choose the fixes that can be applied together: by priority, a fix is kept when none of its edits conflicts
        with an edit already kept in the same file; identical edits are merged; a dropped fix is dropped whole, in
        every file it edits (a multi-file fix, plan 28 C6, conflicts when any of its files does).

        Parameters
        ----------
        fixes : Iterable[Fix]
            Fixes of one file, or fixes of several files with multi-file fixes among them.
        path : str | None
            File whose edits `Resolution.edits` holds (None: the file of the first fix).

        Returns
        ----------
        Resolution
            Kept fixes, their edits in application order, and dropped fixes.
    """
    candidates: list[Fix] = list(fixes)
    kept: list[Fix] = []
    dropped: list[Fix] = []
    accepted: dict[str, list[Edit]] = {}
    for fix in sorted(candidates, key=priority):
        groups: dict[str, tuple[Edit, ...]] = fix.files
        if any(conflicts(edit, other) for name, edits in groups.items() for edit in edits for other in accepted.get(name, ())):
            dropped.append(fix)
            continue
        kept.append(fix)
        for name, edits in groups.items():
            known: list[Edit] = accepted.setdefault(name, [])
            known.extend(edit for edit in edits if edit not in known)
    files: dict[str, tuple[Edit, ...]] = {}
    for name, edits in sorted(accepted.items()):
        order: dict[Edit, int] = {edit: position for position, edit in enumerate(edits)}
        files[name] = tuple(sorted(edits, key=lambda edit: (edit.start, edit.end, order[edit])))
    target: str | None = path if path is not None else (candidates[0].path if candidates else None)
    return Resolution(tuple(kept), files.get(target, ()) if target is not None else (), tuple(dropped), MappingProxyType(files))


def apply_edits(text: str, edits: Iterable[Edit]) -> str:
    """
        Apply non-conflicting edits, given in application order (insertions at one offset keep their order).

        Parameters
        ----------
        text : str
            Original text.
        edits : Iterable[Edit]
            The edits, sorted by start offset.

        Returns
        ----------
        str
            The new text.
    """
    parts: list[str] = []
    position: int = 0
    for edit in edits:
        parts.append(text[position:edit.start])
        parts.append(edit.replacement)
        position = max(position, edit.end)
    parts.append(text[position:])
    return "".join(parts)
