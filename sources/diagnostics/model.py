from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.enums import Detection, FixApplicability, SeverityLevel


# Order of severities, from least to most severe.
SEVERITY_RANK: Mapping[SeverityLevel, int] = MappingProxyType({
    SeverityLevel.INFO: 0,
    SeverityLevel.MINOR: 1,
    SeverityLevel.MAJOR: 2,
    SeverityLevel.FATAL: 3,
})

# Code of the diagnostic emitted when a check or an analysis step crashes.
INTERNAL_ERROR_CODE: str = "jccs/internal-error"

# Code of the diagnostic emitted once per file that could only be partially parsed.
SYNTAX_ERROR_CODE: str = "jccs/syntax-error"

# Code of the diagnostic emitted for files that are not valid UTF-8.
ENCODING_CODE: str = "jccs/encoding"

# Code of the diagnostic emitted for files whose content was not loaded.
FILE_SKIPPED_CODE: str = "jccs/file-skipped"

# Code of the diagnostic emitted for a fix the verification rejected (plan 07, section 4).
FIX_REJECTED_CODE: str = "jccs/fix-rejected"

# Internal codes that never count toward failure, whatever the threshold (plan 06, section 4).
NEVER_COUNTED_CODES: frozenset[str] = frozenset({FILE_SKIPPED_CODE, FIX_REJECTED_CODE})


@dataclass(frozen=True, slots=True)
class Location:
    """
        Where a diagnostic is (plan 06, section 2).
        (dataclass)

        Attributes
        ----------
        path : str
            File, relative to the project root, POSIX separators.
        line : int
            1-based line.
        column : int
            1-based column, in code points.
        end_line : int | None
            1-based line of the end of the span.
        end_column : int | None
            1-based column just after the span.
    """

    path: str
    line: int
    column: int
    end_line: int | None = None
    end_column: int | None = None


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """
        One finding reported to the user (plan 06, section 2).
        (dataclass)

        Attributes
        ----------
        rule_id : str
            `<category>/<name>`, or an internal `jccs/*` code.
        check_id : str | None
            Check that produced the finding.
        code : str
            Display code (e.g. "C-F4").
        severity : SeverityLevel
            Effective severity.
        message : str
            Rendered message.
        location : Location
            Primary location.
        detection : Detection
            Detection level of the check.
        review : bool
            Whether the item needs a human review (heuristic or manual checks, uncertain findings).
        data : Mapping[str, Any]
            Structured payload (value, limit...).
        fix : FixApplicability
            Fix applicability of the check.
        fix_kind : str | None
            Fix primitive of the check (plan 07).
        tags : tuple[str, ...]
            Tags of the rule.
        fingerprint : str
            Stable identity across unrelated edits (plan 06, DIAG-03); "" until assigned by the runner.
    """

    rule_id: str
    check_id: str | None
    code: str
    severity: SeverityLevel
    message: str
    location: Location
    detection: Detection = Detection.AUTOMATIC
    review: bool = False
    data: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fix: FixApplicability = FixApplicability.NONE
    fix_kind: str | None = None
    tags: tuple[str, ...] = ()
    fingerprint: str = field(default="", compare=False)

    @property
    def is_manual(self) -> bool:
        """
            Whether the item comes from a manual check (never counts toward failure).

            Returns
            ----------
            bool
                True for a manual review item.
        """
        return self.detection is Detection.MANUAL

    @property
    def display_code(self) -> str:
        """
            Code shown in reports: the rule code, followed by the check ID when there is one.

            Returns
            ----------
            str
                e.g. "C-L1:assignment_in_condition".
        """
        return f"{self.code}:{self.check_id}" if self.check_id else self.code

    def sort_key(self) -> tuple[str, int, int, str, str, str]:
        """
            Deterministic ordering key (plan 06, DIAG-06).

            Returns
            ----------
            tuple[str, int, int, str, str, str]
                (path, line, column, rule, check, message).
        """
        return (self.location.path, self.location.line, self.location.column, self.rule_id, self.check_id or "", self.message)
