from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.analysis.source import Line, SourceFile
from sources.analysis.unit import CUnit
from sources.constants import INDENT_WIDTH
from sources.diagnostics.model import Diagnostic
from sources.enums import FixApplicability
from sources.fixers.project import FixProject


# End of line used when a file has none yet.
DEFAULT_EOL: str = "\n"


@dataclass(frozen=True, slots=True, order=True)
class Edit:
    """
        One text replacement (plan 07, section 2). A fixer edits the file of its diagnostic; an edit whose `path` names
        another file of the project makes the fix a multi-file fix (plan 28, C6), applied, verified, journalled and
        shown as one unit.
        (dataclass)

        Attributes
        ----------
        start : int
            Character offset of the first replaced character in the decoded text.
        end : int
            Character offset just after the last replaced character (start == end for an insertion).
        replacement : str
            New text.
        path : str
            File the edit applies to, relative POSIX path as in the project ("" or the path of the diagnostic: the
            file of the diagnostic).
    """

    start: int
    end: int
    replacement: str
    path: str = ""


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
            safe or unsafe: the applicability of the check, or unsafe for the fallback of a safe check (plan 28, C4:
            `Fixer.fallback`).
        diagnostic : Diagnostic
            The diagnostic it resolves.
        proofs : tuple[str, ...]
            Named proofs its edits pass (plan 28, C2: `Fixer.proofs`); the verifier of the language accepts the batch
            under them besides `whitespace_only`, and a language without a verifier accepts a fix only with one.
        extra_edits : tuple[tuple[str, tuple[Edit, ...]], ...]
            Edits of the other files of a multi-file fix (plan 28, C6), by path in path order, each group sorted, their
            `path` reset to "" (empty for a fix of one file). The fix is resolved, verified, applied, journalled and
            rolled back with every file, and a file that fails rejects it whole.
    """

    path: str
    rule_id: str
    check_id: str | None
    kind: str
    description: str
    edits: tuple[Edit, ...]
    applicability: FixApplicability
    diagnostic: Diagnostic = field(compare=False, repr=False)
    proofs: tuple[str, ...] = ()
    extra_edits: tuple[tuple[str, tuple[Edit, ...]], ...] = ()

    @property
    def multi_file(self) -> bool:
        """
            Whether the fix edits other files than the file of its diagnostic (plan 28, C6).

            Returns
            ----------
            bool
                True for a multi-file fix.
        """
        return bool(self.extra_edits)

    @property
    def paths(self) -> tuple[str, ...]:
        """
            Files the fix edits: the file of its diagnostic first, then the others in path order.

            Returns
            ----------
            tuple[str, ...]
                The paths.
        """
        return (self.path, *(path for path, _ in self.extra_edits))

    @property
    def files(self) -> dict[str, tuple[Edit, ...]]:
        """
            Edits of every file of the fix, by path (the file of the diagnostic first).

            Returns
            ----------
            dict[str, tuple[Edit, ...]]
                The edits.
        """
        return {self.path: self.edits, **dict(self.extra_edits)}

    def edits_for(self, path: str) -> tuple[Edit, ...]:
        """
            Edits of one file of the fix.

            Parameters
            ----------
            path : str
                The file.

            Returns
            ----------
            tuple[Edit, ...]
                Its edits (empty when the fix does not edit it).
        """
        return self.files.get(path, ())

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


def split_edits(path: str, edits: Iterable[Edit]) -> tuple[tuple[Edit, ...], tuple[tuple[str, tuple[Edit, ...]], ...]]:
    """
        Split the edits of a fixer by file (plan 28, C6): the edits of the file of the diagnostic (`path` "" or equal
        to it) keep their order; the edits of each other file are sorted by offset (insertions at one offset keep their
        order) and get their `path` reset to "", grouped by path in path order.

        Parameters
        ----------
        path : str
            File of the diagnostic.
        edits : Iterable[Edit]
            Edits returned by the fixer.

        Returns
        ----------
        tuple[tuple[Edit, ...], tuple[tuple[str, tuple[Edit, ...]], ...]]
            Edits of the file, and edits of the other files by path (`Fix.extra_edits`).
    """
    own: list[Edit] = []
    others: dict[str, list[Edit]] = {}
    for edit in edits:
        if edit.path in ("", path):
            own.append(edit if not edit.path else Edit(edit.start, edit.end, edit.replacement))
        else:
            others.setdefault(edit.path, []).append(Edit(edit.start, edit.end, edit.replacement))
    extra: tuple[tuple[str, tuple[Edit, ...]], ...] = tuple(
        (other, tuple(sorted(group, key=lambda edit: (edit.start, edit.end)))) for other, group in sorted(others.items())
    )
    return tuple(own), extra


@dataclass(frozen=True, slots=True)
class IndentStyle:
    """
        Indentation of the ruleset of a file (plan 28, C8), read from the bound parameters of its indentation rule:
        C-L2 `unit` (Epitech, spaces), CLINUX-L1 `tab_width` (Linux, tabs), CGNU-L2 `unit` and `brace_levels` (GNU).
        Fixers that insert or re-indent a line build its whitespace here instead of using a fixed width.
        (dataclass)

        Attributes
        ----------
        unit : int
            Columns per indentation level.
        tabs : bool
            Whether a level is one tab (otherwise `unit` spaces).
        tab_width : int
            Columns between two tab stops, to measure and expand existing tabs.
        brace_levels : int
            Extra levels of the brackets of a control statement body, whose content is one level deeper (GNU: 1).
    """

    unit: int = INDENT_WIDTH
    tabs: bool = False
    tab_width: int = INDENT_WIDTH
    brace_levels: int = 0

    @property
    def step(self) -> str:
        """
            Whitespace of one level.

            Returns
            ----------
            str
                A tab, or `unit` spaces.
        """
        return "\t" if self.tabs else " " * self.unit

    def width(self, whitespace: str) -> int:
        """
            Visual width of leading whitespace, tabs up to the next tab stop.

            Parameters
            ----------
            whitespace : str
                Spaces and tabs.

            Returns
            ----------
            int
                The width in columns.
        """
        column: int = 0
        for character in whitespace:
            column = (column // self.tab_width + 1) * self.tab_width if character == "\t" else column + 1
        return column

    def indentation(self, level: int, base: str = "") -> str:
        """
            Whitespace of a line `level` levels deeper than `base`.

            Parameters
            ----------
            level : int
                Levels to add (0 or more).
            base : str
                Indentation of the reference line (the owner of the block).

            Returns
            ----------
            str
                The whitespace.
        """
        return base + self.step * max(level, 0)

    def brace(self, base: str = "") -> str:
        """
            Whitespace of a bracket of a control statement body on its own line (`brace_levels` deeper than `base`).

            Parameters
            ----------
            base : str
                Indentation of the statement that owns the body.

            Returns
            ----------
            str
                The whitespace.
        """
        return self.indentation(self.brace_levels, base)

    def body(self, base: str = "") -> str:
        """
            Whitespace of a statement of a body whose owner is indented by `base` (one level deeper than its brackets).

            Parameters
            ----------
            base : str
                Indentation of the statement that owns the body.

            Returns
            ----------
            str
                The whitespace.
        """
        return self.indentation(self.brace_levels + 1, base)


@dataclass(frozen=True, slots=True)
class FixContext:
    """
        What a fixer receives: the file (text and, for C/H files, tokens and syntax tree), the diagnostic, the
        parameters of the check that produced it, the indentation of the ruleset and a read-only view of the project.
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
        root : str
            Project root (`ProjectContext.root`: absolute path of the directory holding `.JCCS/`, or "." for an
            in-memory project).
        indent : IndentStyle
            Indentation of the ruleset of the file (plan 28, C8; 4 spaces when the ruleset has no indentation rule).
        project : FixProject
            Read-only view of the project bound to the file (plan 28, C5): units, indexes, settings and hints of the
            run, C uses, calls, definitions, includes and macros. Empty when the context is built without a project.
    """

    source: SourceFile
    unit: CUnit | None
    diagnostic: Diagnostic
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    root: str = "."
    indent: IndentStyle = IndentStyle()
    project: FixProject = FixProject()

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

    def insert_line(self, number: int, text: str, level: int, *, base: str = "", after: bool = False) -> Edit | None:
        """
            Edit inserting a statement line `level` levels deeper than `base`, in the indentation of the ruleset
            (`indent`), with the end of line of the file (plan 28, C8).

            Parameters
            ----------
            number : int
                1-based line the new line goes before (or after, with `after`).
            text : str
                Content of the new line, without indentation nor end of line.
            level : int
                Levels deeper than `base`.
            base : str
                Indentation the level counts from ("" for column 1).
            after : bool
                Insert after the line instead of before.

            Returns
            ----------
            Edit | None
                The insertion, or None when the line does not exist.
        """
        line: Line | None = self.line(number)
        if line is None:
            return None
        content: str = self.indent.indentation(level, base) + text
        if not after:
            return Edit(line.start, line.start, content + self.eol)
        if line.eol:
            return Edit(line.end + len(line.eol), line.end + len(line.eol), content + self.eol)
        return Edit(line.end, line.end, self.eol + content)
