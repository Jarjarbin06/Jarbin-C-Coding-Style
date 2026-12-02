from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.analysis.source import Line, SourceFile
from sources.analysis.unit import CUnit
from sources.diagnostics.model import Diagnostic
from sources.enums import FixApplicability


# End of line used when a file has none yet.
DEFAULT_EOL: str = "\n"


@dataclass(frozen=True, slots=True, order=True)
class Edit:
    """
        One text replacement (plan 07, section 2).
        (dataclass)

        Attributes
        ----------
        start : int
            Character offset of the first replaced character in the decoded text.
        end : int
            Character offset just after the last replaced character (start == end for an insertion).
        replacement : str
            New text.
    """

    start: int
    end: int
    replacement: str


@dataclass(frozen=True, slots=True)
class Fix:
    """
        Edits that resolve one diagnostic, applied together or not at all (plan 07, section 2).
        (dataclass)

        Attributes
        ----------
        path : str
            File the edits apply to.
        rule_id : str
            Rule of the diagnostic.
        check_id : str | None
            Check of the diagnostic.
        kind : str
            Fix primitive that produced the fix.
        description : str
            What the fix does.
        edits : tuple[Edit, ...]
            The edits, sorted and non-overlapping.
        applicability : FixApplicability
            safe or unsafe.
        diagnostic : Diagnostic
            The diagnostic it resolves.
    """

    path: str
    rule_id: str
    check_id: str | None
    kind: str
    description: str
    edits: tuple[Edit, ...]
    applicability: FixApplicability
    diagnostic: Diagnostic = field(compare=False, repr=False)

    @property
    def start(self) -> int:
        """
            Smallest offset touched by the fix.

            Returns
            ----------
            int
                The offset.
        """
        return self.edits[0].start

    @property
    def end(self) -> int:
        """
            Largest offset touched by the fix.

            Returns
            ----------
            int
                The offset.
        """
        return max(edit.end for edit in self.edits)


@dataclass(frozen=True, slots=True)
class FixContext:
    """
        What a fixer receives: the file (text and, for C/H files, tokens and syntax tree), the diagnostic and
        the parameters of the check that produced it.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        unit : CUnit | None
            Its parsed form (C/H files only).
        diagnostic : Diagnostic
            The diagnostic to resolve.
        parameters : Mapping[str, Any]
            Effective parameters of the check.
    """

    source: SourceFile
    unit: CUnit | None
    diagnostic: Diagnostic
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def eol(self) -> str:
        """
            Dominant end of line of the file, used for inserted line breaks (plan 07, section 7).

            Returns
            ----------
            str
                "\\n", "\\r\\n" or "\\r".
        """
        counts: Counter[str] = Counter(line.eol for line in self.source.lines if line.eol)
        return counts.most_common(1)[0][0] if counts else DEFAULT_EOL

    def line(self, number: int) -> Line | None:
        """
            A line of the file.

            Parameters
            ----------
            number : int
                1-based line number.

            Returns
            ----------
            Line | None
                The line, or None when it does not exist.
        """
        if 1 <= number <= len(self.source.lines):
            return self.source.line(number)
        return None
