from collections.abc import Iterable
from dataclasses import dataclass

from sources.enums import FixApplicability
from sources.fixers.model import Edit, Fix


# Priority of each applicability: safe fixes win over unsafe ones (plan 07, FIX-04).
APPLICABILITY_RANK: dict[FixApplicability, int] = {FixApplicability.SAFE: 0, FixApplicability.UNSAFE: 1}


@dataclass(frozen=True, slots=True)
class Resolution:
    """
        Outcome of the conflict resolution of one file.
        (dataclass)

        Attributes
        ----------
        kept : tuple[Fix, ...]
            Fixes applied, in priority order.
        edits : tuple[Edit, ...]
            Their edits, de-duplicated, in application order.
        dropped : tuple[Fix, ...]
            Fixes left out because they overlap a fix of higher priority.
    """

    kept: tuple[Fix, ...]
    edits: tuple[Edit, ...]
    dropped: tuple[Fix, ...]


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
        Whether two edits cannot both be applied: overlapping ranges, or an insertion inside or at the edge of
        a replaced range (ambiguous order). Two insertions at the same offset do not conflict.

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
        return False
    if edit.start == edit.end:
        return other.start <= edit.start <= other.end
    if other.start == other.end:
        return edit.start <= other.start <= edit.end
    return edit.start < other.end and other.start < edit.end


def resolve_conflicts(fixes: Iterable[Fix]) -> Resolution:
    """
        Choose the fixes of one file that can be applied together: by priority, a fix is kept when none of its
        edits conflicts with an edit already kept; identical edits are merged; a dropped fix is dropped whole.

        Parameters
        ----------
        fixes : Iterable[Fix]
            Fixes of one file.

        Returns
        ----------
        Resolution
            Kept fixes, their edits in application order, and dropped fixes.
    """
    kept: list[Fix] = []
    dropped: list[Fix] = []
    accepted: list[Edit] = []
    for fix in sorted(fixes, key=priority):
        if any(conflicts(edit, other) for edit in fix.edits for other in accepted):
            dropped.append(fix)
            continue
        kept.append(fix)
        accepted.extend(edit for edit in fix.edits if edit not in accepted)
    order: dict[Edit, int] = {edit: position for position, edit in enumerate(accepted)}
    return Resolution(tuple(kept), tuple(sorted(accepted, key=lambda edit: (edit.start, edit.end, order[edit]))), tuple(dropped))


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
