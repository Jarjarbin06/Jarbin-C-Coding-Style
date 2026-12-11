"""
    Safe fixers of the C++ addon (plan 24, section 8): they change spaces, tabs and line breaks only, and the verifier
    of the frontend proves it on every fix. Each one runs the issue function of the primitive whose diagnostic it fixes
    (`jccs_cpp.primitives.layout`) on the current text, with the parameters of the check, and returns the edits of the
    issue at the position of the diagnostic.
"""
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.primitives import ArgumentSpec
from jccs_cpp.constants import LANGUAGES
from jccs_cpp.fixers.common import analysed, diagnostic_position, whitespace_edits
from jccs_cpp.primitives.layout import (
    BlankLines, BracePlacement, DeclaratorLayout, DirectiveLayout, Indentation, Issue, Spacing, blank_line_issues,
    brace_placement_issues, declarator_issues, directive_issues, indentation_issues, issues_at, merged, spacing_issues,
)
from jccs_cpp.unit import CppUnit


__all__ = ["BlankLinesFixer", "FixSpacing", "PlaceBraces", "Reindent"]


# Spaces that replace one tab of the leading whitespace when no indentation parameter is known (`CPPGOOGLE-L3`: the
# Google guide indents by 2 spaces); a tab after the first token becomes one space.
TAB_SPACES: str = "  "

# One source of issues for a fixer: the issue function, the parameters of its primitive, and a parameter key that
# tells that the diagnostic comes from that primitive (None: any check).
IssueSource = tuple[Callable[[CppUnit, Mapping[str, Any]], list[Issue]], Sequence[ArgumentSpec], str | None]


def _issue_edits(context: FixContext, sources: Sequence[IssueSource]) -> tuple[Edit, ...]:
    """
        Edits of the issue at the position of the diagnostic, from the first source whose marker key the check has.

        Parameters
        ----------
        context : FixContext
            The context.
        sources : Sequence[IssueSource]
            Issue sources, tried in order.

        Returns
        ----------
        tuple[Edit, ...]
            Whitespace-only edits, or none.
    """
    unit: CppUnit = analysed(context)
    line, column = diagnostic_position(context)
    value: Any = context.diagnostic.data.get("value")
    for function, specs, marker in sources:
        if marker is not None and marker not in context.parameters:
            continue
        issue: Issue | None = issues_at(function(unit, merged(specs, context.parameters)), line, column, value)
        if issue is not None:
            return whitespace_edits(context.source.text, issue.edits)
    return ()


class Reindent(Fixer):
    """
        Set the leading whitespace of a line: the indentation `cpp:indentation` expects, the column of a directive
        `cpp:directive_layout` expects, or, for a tab found by a text check, the tabs of the line turned into spaces
        (`TAB_SPACES` per leading tab, one space for a tab after the first token).
        (Fixer)

        Attributes
        ----------
        kind : str
            `reindent`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "reindent"
    description = "Reindent the line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the leading whitespace of the line of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if "width" in context.parameters or "hash_column" in context.parameters:
            return _issue_edits(context, ((indentation_issues, Indentation.parameters, "width"), (directive_issues, DirectiveLayout.parameters, "hash_column")))
        unit: CppUnit = analysed(context)
        line, _ = diagnostic_position(context)
        edits: list[tuple[int, int, str]] = []
        first: bool = True
        for token in unit.tokens:
            if token.line < line:
                continue
            if token.line > line or token.kind == "newline":
                break
            if token.kind == "whitespace" and "\t" in token.text:
                edits.append((token.offset, token.end_offset, token.text.replace("\t", TAB_SPACES if first else " ")))
            if token.kind != "whitespace":
                first = False
        return whitespace_edits(context.source.text, edits)


class PlaceBraces(Fixer):
    """
        Move a brace: join an opening brace to its header, put it on its own line, end its line after it, or start a
        line with a closing brace (`cpp:brace_placement`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `place_braces`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "place_braces"
    description = "Move the brace to its expected line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits around the brace of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        return _issue_edits(context, ((brace_placement_issues, BracePlacement.parameters, None),))


class FixSpacing(Fixer):
    """
        Set the spaces between two tokens: keyword and call parentheses, inside parentheses, around operators, inside
        template brackets, after commas and `for` semicolons, lambda captures (`cpp:spacing`), and around pointer and
        reference operators of declarators (`cpp:declarator_layout`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_spacing`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "fix_spacing"
    description = "Fix the spaces between the tokens."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the spacing problem of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        return _issue_edits(context, ((declarator_issues, DeclaratorLayout.parameters, "pointer_attach"), (spacing_issues, Spacing.parameters, None)))


class BlankLinesFixer(Fixer):
    """
        Remove the blank lines at the edges of a block or after an access specifier, or add one before an access
        specifier (`cpp:blank_lines`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `blank_lines`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "blank_lines"
    description = "Remove or add the blank line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the blank-line problem of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        return _issue_edits(context, ((blank_line_issues, BlankLines.parameters, None),))
