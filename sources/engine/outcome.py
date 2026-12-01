from collections.abc import Iterable

from sources.diagnostics.model import INTERNAL_ERROR_CODE, SEVERITY_RANK, Diagnostic
from sources.enums import Detection, ExitCode, SeverityLevel


def counts_toward_failure(diagnostic: Diagnostic, fail_on: SeverityLevel, strict_heuristics: bool) -> bool:
    """
        Whether a diagnostic counts toward failure: severity at or above `fail_on`, never for manual review
        items, and for heuristic findings only with `strict_heuristics`.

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
    if diagnostic.detection is Detection.MANUAL:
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
