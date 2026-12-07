from collections.abc import Iterable
from dataclasses import dataclass

from sources.constants import INTERNAL_ERROR_CODE, NEVER_COUNTED_CODES, SEVERITY_RANK
from sources.diagnostics.model import Diagnostic
from sources.enums import Detection, ExitCode, SeverityLevel


def counts_toward_failure(diagnostic: Diagnostic, fail_on: SeverityLevel, strict_heuristics: bool) -> bool:
    """
        Whether a diagnostic counts toward failure: severity at or above `fail_on`, never for manual review
        items nor informational internal codes, and for heuristic findings only with `strict_heuristics`.

        Parameters
        ----------
        diagnostic : Diagnostic
            The diagnostic.
        fail_on : SeverityLevel
            Lowest failing severity.
        strict_heuristics : bool
            Whether heuristic findings count.

        Returns
        ----------
        bool
            True when it counts.
    """
    if diagnostic.detection is Detection.MANUAL or diagnostic.rule_id in NEVER_COUNTED_CODES:
        return False
    if diagnostic.review and not strict_heuristics:
        return False
    return SEVERITY_RANK[diagnostic.severity] >= SEVERITY_RANK[fail_on]


def evaluate_outcome(diagnostics: Iterable[Diagnostic], *, fail_on: SeverityLevel, max_errors: int, strict_heuristics: bool) -> ExitCode:
    """
        Exit code of a run (plan 01, phase 12): a crashed check always gives INTERNAL (never masked), else
        FINDINGS when more than `max_errors` diagnostics count toward failure, else OK.

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Every diagnostic of the run.
        fail_on : SeverityLevel
            Lowest failing severity.
        max_errors : int
            Tolerated failing diagnostics.
        strict_heuristics : bool
            Whether heuristic findings count.

        Returns
        ----------
        ExitCode
            The exit code.
    """
    failing: int = 0
    for diagnostic in diagnostics:
        if diagnostic.rule_id == INTERNAL_ERROR_CODE:
            return ExitCode.INTERNAL
        if counts_toward_failure(diagnostic, fail_on, strict_heuristics):
            failing += 1
    return ExitCode.FINDINGS if failing > max_errors else ExitCode.OK


@dataclass(frozen=True, slots=True)
class Outcome:
    """
        Exit code of a run and why (plan 06, section 9).
        (dataclass)

        Attributes
        ----------
        exit_code : ExitCode
            The exit code.
        counted : int
            Number of diagnostics that count toward failure.
        reason : str
            Human-readable explanation, e.g. "3 findings >= minor exceeded max_errors 0".
    """

    exit_code: ExitCode
    counted: int
    reason: str


def describe_outcome(diagnostics: Iterable[Diagnostic], *, fail_on: SeverityLevel, max_errors: int, strict_heuristics: bool) -> Outcome:
    """
        Exit code of a run with its explanation (same logic as evaluate_outcome).

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Every diagnostic of the run.
        fail_on : SeverityLevel
            Lowest failing severity.
        max_errors : int
            Tolerated failing diagnostics.
        strict_heuristics : bool
            Whether heuristic findings count.

        Returns
        ----------
        Outcome
            The outcome.
    """
    items: list[Diagnostic] = list(diagnostics)
    crashes: int = sum(1 for diagnostic in items if diagnostic.rule_id == INTERNAL_ERROR_CODE)
    counted: int = sum(1 for diagnostic in items if counts_toward_failure(diagnostic, fail_on, strict_heuristics))
    if crashes:
        return Outcome(ExitCode.INTERNAL, counted, f"{crashes} check(s) crashed")
    comparison: str = "exceeded" if counted > max_errors else "within"
    reviewed: int = sum(1 for diagnostic in items if diagnostic.review and counts_toward_failure(diagnostic, fail_on, strict_heuristics))
    included: str = f" (including {reviewed} heuristic review item(s))" if reviewed else ""
    reason: str = f"{counted} finding(s) >= {fail_on.value}{included} {comparison} max_errors {max_errors}"
    return Outcome(ExitCode.FINDINGS if counted > max_errors else ExitCode.OK, counted, reason)
