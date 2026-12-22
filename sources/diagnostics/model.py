from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import Any

from sources.constants import ESCAPED_BYTE_PATTERN
from sources.enums import Detection, FixApplicability, SeverityLevel


def printable_text(text: str) -> str:
    """
        A text where every byte that was not UTF-8 in its file (a lone surrogate of `surrogateescape`) is written
        `\\xNN`, so that it can be printed, written as JSON and stored.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The text, unchanged when it holds no such byte.
    """
    if text.isascii() or ESCAPED_BYTE_PATTERN.search(text) is None:
        return text
    return ESCAPED_BYTE_PATTERN.sub(lambda found: f"\\x{ord(found.group()) - 0xDC00:02x}", text)


def _escaped(value: Any) -> bool:
    """
        Whether a diagnostic data value holds a string with a byte `printable_text` escapes; the cheap test, done for
        every diagnostic, before any copy.

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        bool
            True when a string of the value holds such a byte.
    """
    kind: type = type(value)
    if kind is str:
        return not value.isascii() and ESCAPED_BYTE_PATTERN.search(value) is not None
    if kind is int or kind is float or kind is bool or value is None:
        return False
    if isinstance(value, (list, tuple)):
        return any(_escaped(item) for item in value)
    if isinstance(value, Mapping):
        return any(_escaped(item) for item in value.values())
    return False


def _printable(value: Any) -> Any:
    """
        A diagnostic data value with `printable_text` applied to every string it holds (lists, tuples and mappings
        included).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        Any
            The same object when nothing changed, a copy otherwise.
    """
    if isinstance(value, str):
        return printable_text(value)
    if isinstance(value, (list, tuple)):
        items: list[Any] = [_printable(item) for item in value]
        return value if all(new is old for new, old in zip(items, value)) else type(value)(items)
    if isinstance(value, Mapping):
        entries: dict[Any, Any] = {key: _printable(item) for key, item in value.items()}
        return value if all(entries[key] is item for key, item in value.items()) else MappingProxyType(entries)
    return value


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
class Suppression:
    """
        Why a diagnostic is suppressed (plan 25, section 7.2): it stays in the results, is never counted and never
        fixed.
        (dataclass)

        Attributes
        ----------
        kind : str
            `inline` (a directive in the file) or `baseline` (plan 06).
        form : str
            `jccs`, or the tool name of a native form (`noqa`, `clang-tidy`).
        scope : str
            `line`, `next_line`, `block` or `file`.
        line : int
            1-based line of the directive.
        column : int
            1-based column of the directive.
        reason : str
            The reason written after `--` ("" when none).
    """

    kind: str
    form: str
    scope: str
    line: int
    column: int
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """
            JSON form, as in the JSON report (plan 25, section 8).

            Returns
            ----------
            dict[str, Any]
                The fields.
        """
        return {"kind": self.kind, "form": self.form, "scope": self.scope, "line": self.line, "column": self.column, "reason": self.reason}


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
        suppressed : Suppression | None
            Why the diagnostic is suppressed (plan 25), or None.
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
    suppressed: Suppression | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        """
            Write the bytes of a non-UTF-8 file that the message or the data quote as `\\xNN` (`printable_text`):
            a diagnostic always prints, serialises and caches.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.message.isascii():
            object.__setattr__(self, "message", printable_text(self.message))
        if self.data and _escaped(self.data):
            object.__setattr__(self, "data", _printable(self.data))

    def with_fingerprint(self, fingerprint: str) -> "Diagnostic":
        """
            The same diagnostic with a fingerprint, built without `__post_init__`: its message and data are already
            printable (plan 36, POLISH-02: the escaping walk of the data cost 4 s on 134 000 findings).

            Parameters
            ----------
            fingerprint : str
                The fingerprint.

            Returns
            ----------
            Diagnostic
                A new diagnostic.
        """
        copy: Diagnostic = object.__new__(Diagnostic)
        for name in DIAGNOSTIC_SLOTS:
            object.__setattr__(copy, name, getattr(self, name))
        object.__setattr__(copy, "fingerprint", fingerprint)
        return copy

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


# Fields of a diagnostic, copied by `Diagnostic.with_fingerprint`.
DIAGNOSTIC_SLOTS: tuple[str, ...] = tuple(item.name for item in fields(Diagnostic))
