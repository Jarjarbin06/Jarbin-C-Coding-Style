from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from sources.configs.project import SeverityLimits
from sources.constants import ANALYSIS_ERROR_CODE, CRASH_CODES, DEFAULT_LIMITS_NAME, INTERNAL_ERROR_CODE, NEVER_COUNTED_CODES, SEVERITY_RANK
from sources.diagnostics.model import Diagnostic
from sources.enums import Detection, ExitCode, SeverityLevel


def counts_toward_failure(diagnostic: Diagnostic, fail_on: SeverityLevel, strict_heuristics: bool) -> bool:
    """
        Whether a diagnostic counts toward failure: severity at or above `fail_on`, never for suppressed
        diagnostics (plan 25, SUP-13), manual review items nor informational internal codes, and for heuristic
        findings only with `strict_heuristics`.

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
    if diagnostic.suppressed is not None or diagnostic.detection is Detection.MANUAL or diagnostic.rule_id in NEVER_COUNTED_CODES:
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
        if diagnostic.rule_id in CRASH_CODES:
            return ExitCode.INTERNAL
        if counts_toward_failure(diagnostic, fail_on, strict_heuristics):
            failing += 1
    return ExitCode.FINDINGS if failing > max_errors else ExitCode.OK


@dataclass(frozen=True, slots=True)
class LimitsVerdict:
    """
        How a run compares with the `[limits]` of the project (plan 05, section 4.6).
        (dataclass)

        Attributes
        ----------
        name : str
            Name of the grader (`[limits] name`, or DEFAULT_LIMITS_NAME).
        counts : Mapping[SeverityLevel, int]
            Findings of each severity that count (every severity, whatever `fail_on`).
        maxima : Mapping[SeverityLevel, int]
            Tolerated findings of each limited severity.
    """

    name: str
    counts: Mapping[SeverityLevel, int] = field(default_factory=lambda: MappingProxyType({}))
    maxima: Mapping[SeverityLevel, int] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def exceeded(self) -> tuple[SeverityLevel, ...]:
        """
            Severities over their limit, most severe first.

            Returns
            ----------
            tuple[SeverityLevel, ...]
                The severities.
        """
        return tuple(level for level in sorted(self.maxima, key=lambda item: -SEVERITY_RANK[item]) if self.counts.get(level, 0) > self.maxima[level])

    @property
    def passed(self) -> bool:
        """
            Whether every severity is within its limit.

            Returns
            ----------
            bool
                True when the grader would accept the project.
        """
        return not self.exceeded

    def ratios(self) -> list[tuple[SeverityLevel, int, int]]:
        """
            Count and limit of each limited severity, most severe first.

            Returns
            ----------
            list[tuple[SeverityLevel, int, int]]
                (severity, findings, tolerated) triples.
        """
        return [(level, self.counts.get(level, 0), self.maxima[level]) for level in sorted(self.maxima, key=lambda item: -SEVERITY_RANK[item])]

    def summary(self) -> str:
        """
            One-line summary: `fatal 0/0, major 6/4, minor 3/9` (findings / tolerated).

            Returns
            ----------
            str
                The text.
        """
        return ", ".join(f"{level.value} {count}/{maximum}" for level, count, maximum in self.ratios())


def judge_limits(diagnostics: Iterable[Diagnostic], limits: SeverityLimits, strict_heuristics: bool) -> LimitsVerdict | None:
    """
        Compare the findings of a run with the `[limits]` of the project. Every severity is counted (the limits do
        not depend on `fail_on`), with the same rules as `counts_toward_failure`.

        Parameters
        ----------
        diagnostics : Iterable[Diagnostic]
            Every diagnostic of the run.
        limits : SeverityLimits
            The limits.
        strict_heuristics : bool
            Whether heuristic findings count.

        Returns
        ----------
        LimitsVerdict | None
            The verdict, or None when no severity has a limit.
    """
    if not limits.active:
        return None
    counts: dict[SeverityLevel, int] = {level: 0 for level in SeverityLevel}
    for diagnostic in diagnostics:
        if counts_toward_failure(diagnostic, SeverityLevel.INFO, strict_heuristics):
            counts[diagnostic.severity] += 1
    return LimitsVerdict(limits.name or DEFAULT_LIMITS_NAME, MappingProxyType(counts), limits.maxima)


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
        limits : LimitsVerdict | None
            Comparison with the `[limits]` of the project, or None without limits.
    """

    exit_code: ExitCode
    counted: int
    reason: str
    limits: LimitsVerdict | None = None


def describe_outcome(
        diagnostics: Iterable[Diagnostic],
        *,
        fail_on: SeverityLevel,
        max_errors: int,
        strict_heuristics: bool,
        limits: SeverityLimits | None = None,
        timeout: str | None = None,
) -> Outcome:
    """
        Exit code of a run with its explanation (same logic as evaluate_outcome), plus the `[limits]` verdict: a
        severity over its limit makes the run fail (FINDINGS) whatever `fail_on` and `max_errors`. A run that its
        `--timeout` budget cut exits TIMEOUT whatever its findings; a crash still wins (INTERNAL).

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
        limits : SeverityLimits | None
            `[limits]` of the project, or None.
        timeout : str | None
            Why the time budget cut the run (`RunBudget.reason`), or None when it did not.

        Returns
        ----------
        Outcome
            The outcome.
    """
    items: list[Diagnostic] = list(diagnostics)
    crashes: int = sum(1 for diagnostic in items if diagnostic.rule_id == INTERNAL_ERROR_CODE)
    failures: int = sum(1 for diagnostic in items if diagnostic.rule_id == ANALYSIS_ERROR_CODE)
    counted: int = sum(1 for diagnostic in items if counts_toward_failure(diagnostic, fail_on, strict_heuristics))
    verdict: LimitsVerdict | None = judge_limits(items, limits, strict_heuristics) if limits is not None else None
    if crashes or failures:
        reasons: list[str] = ([f"{crashes} check(s) crashed"] if crashes else []) + ([f"{failures} file(s) could not be analysed"] if failures else [])
        return Outcome(ExitCode.INTERNAL, counted, "; ".join(reasons + ([timeout] if timeout else [])), verdict)
    if timeout is not None:
        return Outcome(ExitCode.TIMEOUT, counted, f"{timeout}; {counted} finding(s) >= {fail_on.value} in the files analysed", verdict)
    comparison: str = "exceeded" if counted > max_errors else "within"
    reviewed: int = sum(1 for diagnostic in items if diagnostic.review and counts_toward_failure(diagnostic, fail_on, strict_heuristics))
    included: str = f" (including {reviewed} heuristic review item(s))" if reviewed else ""
    reason: str = f"{counted} finding(s) >= {fail_on.value}{included} {comparison} max_errors {max_errors}"
    if verdict is not None:
        label: str = "limits" if verdict.name == DEFAULT_LIMITS_NAME else f"{verdict.name} limits"
        reason += f"; {label} {'exceeded' if not verdict.passed else 'respected'} ({verdict.summary()})"
    failed: bool = counted > max_errors or (verdict is not None and not verdict.passed)
    return Outcome(ExitCode.FINDINGS if failed else ExitCode.OK, counted, reason, verdict)


# Status of a run against its `[limits]`, as written in the reports and the `--ci` line.
LIMITS_ACCEPTED: str = "accepted"
LIMITS_REJECTED: str = "rejected"


def limits_status(verdict: LimitsVerdict) -> str:
    """
        Status word of a limits verdict.

        Parameters
        ----------
        verdict : LimitsVerdict
            The verdict.

        Returns
        ----------
        str
            LIMITS_ACCEPTED or LIMITS_REJECTED.
    """
    return LIMITS_ACCEPTED if verdict.passed else LIMITS_REJECTED


def limits_payload(verdict: LimitsVerdict | None) -> dict[str, object] | None:
    """
        `limits` object of the JSON and SARIF reports.

        Parameters
        ----------
        verdict : LimitsVerdict | None
            The verdict, or None without limits.

        Returns
        ----------
        dict[str, object] | None
            name, status, exceeded severities and, per limited severity, its findings and tolerated count; None
            without limits.
    """
    if verdict is None:
        return None
    return {
        "name": verdict.name,
        "status": limits_status(verdict),
        "exceeded": [level.value for level in verdict.exceeded],
        "severities": {level.value: {"findings": count, "tolerated": maximum} for level, count, maximum in verdict.ratios()},
    }


def limits_record(verdict: LimitsVerdict) -> str:
    """
        Machine-readable line of a limits verdict, printed on stderr under `--ci`:
        `jccs: limits: status=rejected name="Epitech TA" fatal=0/0 major=6/4 minor=3/9`.

        Parameters
        ----------
        verdict : LimitsVerdict
            The verdict.

        Returns
        ----------
        str
            The line, without a newline.
    """
    name: str = verdict.name.replace("\\", "\\\\").replace('"', '\\"')
    ratios: str = " ".join(f"{level.value}={count}/{maximum}" for level, count, maximum in verdict.ratios())
    return f'jccs: limits: status={limits_status(verdict)} name="{name}" {ratios}'


def limits_sentence(verdict: LimitsVerdict) -> str:
    """
        Human sentence of a limits verdict: `Epitech TA would reject this project: major 6/4.` or
        `Epitech TA would accept this project.`

        Parameters
        ----------
        verdict : LimitsVerdict
            The verdict.

        Returns
        ----------
        str
            The sentence.
    """
    name: str = verdict.name[:1].upper() + verdict.name[1:]
    if verdict.passed:
        return f"{name} would accept this project."
    over: str = ", ".join(f"{level.value} {verdict.counts.get(level, 0)}/{verdict.maxima[level]}" for level in verdict.exceeded)
    return f"{name} would reject this project: {over}."
