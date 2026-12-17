"""
    Safe fixers of the C++ addon (plan 24, section 8): they change spaces, tabs and line breaks only, and the verifier
    of the frontend proves it on every fix. Each one runs the issue function of the primitive whose diagnostic it fixes
    (`jccs_cpp.primitives.layout`) on the current text, with the parameters of the check, and returns the edits of the
    issue at the position of the diagnostic. Two give an unsafe fallback (plan 28, C4) when no whitespace edit exists,
    proven on its own: `cpp:reindent` turns a tab inside a comment into a space (`same_code`) or inside a string into
    `\\t` (`same_literal_values`, C-44), and `cpp:place_braces` moves a `//` comment that stands between a header
    and its brace after the brace (`same_code`, C-50).
"""
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.primitives import ArgumentSpec
from jccs_cpp.constants import LANGUAGES, SAME_LITERAL_VALUES_PROOF
from jccs_cpp.fixers.common import analysed, diagnostic_position, reanalysed, whitespace_edits
from jccs_cpp.primitives.layout import (
    BlankLines, BracePlacement, DeclaratorLayout, DirectiveLayout, Indentation, Issue, Spacing, blank_line_issues,
    brace_placement_issues, declarator_issues, directive_issues, indentation_issues, issues_at, merged, spacing_issues,
    statements_by_line, walk_valid,
)
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import CppVerifier, same_code


__all__ = ["BlankLinesFixer", "FixSpacing", "PlaceBraces", "Reindent", "SplitStatements"]


# Spaces that replace one tab of the leading whitespace when no indentation parameter is known (`CPPGOOGLE-L3`: the
# Google guide indents by 2 spaces); a tab after the first token becomes one space.
TAB_SPACES: str = "  "

# Encoding prefix and `R"` of a raw string literal (its tabs are its value: never rewritten).
RAW_PREFIX: re.Pattern[str] = re.compile(r'(?:u8|u|U|L)?R"')

# Token kinds whose tabs the fallback of `cpp:reindent` rewrites, with the text that replaces one tab.
TAB_REPLACEMENTS: dict[str, str] = {"comment": " ", "string": "\\t", "char": "\\t"}

# Construct names of `cpp:brace_placement` whose brace the fallback of `cpp:place_braces` joins to its header.
JOINED_BRACE_VALUES: frozenset[str] = frozenset({"same_line", "attach"})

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
        (`TAB_SPACES` per leading tab, one space for a tab after the first token). A tab inside a comment or a string
        literal is not whitespace: the unsafe fallback (plan 28, C-44) writes it as a space in a comment, proven by
        `same_code`, and as `\\t` in a string or character literal that is not raw, proven by `same_literal_values`.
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

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback of a tab check: the tabs of the line of the diagnostic inside the comment or the string
            literal that holds it, written as a space (comment) or as `\\t` (string or character literal). A raw string, a
            literal in a directive or a macro body, and a token next to `#` or `##` are left alone.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit per tab, or none.
        """
        if "width" in context.parameters or "hash_column" in context.parameters:
            return ()
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        if not 1 <= line <= len(context.source.lines):
            return ()
        offset: int = context.source.lines[line - 1].start + column - 1
        token: CppToken | None = next((item for item in unit.tokens if item.offset <= offset < item.end_offset), None)
        if token is None or token.kind not in TAB_REPLACEMENTS or context.source.text[offset:offset + 1] != "\t":
            return ()
        if token.kind != "comment" and (token.in_directive or token.in_macro_body or RAW_PREFIX.match(token.text)):
            return ()
        start: int = context.source.lines[line - 1].start
        end: int = start + len(context.source.lines[line - 1].text)
        return tuple(Edit(index, index + 1, TAB_REPLACEMENTS[token.kind]) for index in range(max(start, token.offset), min(end, token.end_offset))
                     if context.source.text[index] == "\t")

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            The fallback changed comments only (`same_code`), or string literals into the same decoded values
            (`same_literal_values`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the fallback edits applied.

            Returns
            ----------
            bool
                True when one of the proofs holds.
        """
        if after == context.source.text:
            return False
        before: CppUnit = analysed(context)
        fixed: CppUnit = reanalysed(context, after)
        return same_code(before, fixed) is None or CppVerifier().same_program(before, fixed, (SAME_LITERAL_VALUES_PROOF,)) is None


class PlaceBraces(Fixer):
    """
        Move a brace: join an opening brace to its header, put it on its own line, end its line after it, or start a
        line with a closing brace (`cpp:brace_placement`). When a `//` comment ends the header line, no whitespace edit
        can join the brace: the unsafe fallback (plan 28, C-50) moves the brace before the comment (`void f() {  //
        note`), proven by `same_code`.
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

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback of an opening brace that belongs on the line of its header when a `//` comment ends that
            line: the brace goes between the header and the comment, and its own line goes when nothing else is on it.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if str(context.diagnostic.data.get("value") or "") not in JOINED_BRACE_VALUES:
            return ()
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        brace: CppToken | None = next((token for token in unit.tokens if token.line == line and token.column == column and token.value == "{"), None)
        if brace is None or brace.in_directive or brace.in_macro_body:
            return ()
        index: int = brace.index - 1
        while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
            index -= 1
        comment: CppToken | None = unit.tokens[index] if index >= 0 else None
        if comment is None or comment.kind != "comment" or not comment.text.startswith("//"):
            return ()
        header: int = comment.index - 1
        while header >= 0 and unit.tokens[header].kind == "whitespace":
            header -= 1
        if header < 0 or unit.tokens[header].kind in ("newline", "comment", "line_splice") or unit.tokens[header].in_directive:
            return ()
        after: int = brace.index + 1
        while after < len(unit.tokens) and unit.tokens[after].kind == "whitespace":
            after += 1
        alone: bool = after >= len(unit.tokens) or unit.tokens[after].kind == "newline"
        line_start: int = context.source.lines[brace.line - 1].start
        removal: Edit = Edit(line_start, unit.tokens[after].end_offset if alone and after < len(unit.tokens) else brace.end_offset, "")
        if not alone or context.source.text[line_start:brace.offset].strip():
            return ()
        return (Edit(unit.tokens[header].end_offset, unit.tokens[header].end_offset, " {"), removal)

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            The fallback moved the brace across the comment only: the code tokens are the same (`same_code`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the fallback edits applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        return after != context.source.text and same_code(analysed(context), reanalysed(context, after)) is None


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


def _line_indentation(unit: CppUnit, first: CppToken) -> str | None:
    """
        Leading whitespace of the line of a token, when only whitespace and `/* */` comments come before it on its
        line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        first : CppToken
            First token of a statement.

        Returns
        ----------
        str | None
            The leading whitespace ("" for none), or None when code (a label) comes before the token on its line.
    """
    index: int = first.index
    while index > 0 and unit.tokens[index - 1].kind != "newline":
        index -= 1
        token: CppToken = unit.tokens[index]
        if token.kind == "comment" and token.text.startswith("/*") and token.line == first.line:
            continue
        if token.kind != "whitespace":
            return None
    leading: CppToken = unit.tokens[index]
    return leading.text if leading.kind == "whitespace" and leading is not first else ""


def _line_break(unit: CppUnit, token: CppToken) -> str:
    """
        Line ending of the line of a token (`\\n` when the line is the last one).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            A token.

        Returns
        ----------
        str
            The line ending.
    """
    for following in unit.tokens[token.index:]:
        if following.kind == "newline":
            return following.text
    return "\n"


class SplitStatements(Fixer):
    """
        Move a statement that shares its line with another one to a line of its own, at the indentation of the first
        statement of the line (`cpp:statements_per_line`). It refuses a statement of a one-line block (`{ a; b; }`: the
        braces would then need their own fixes), a line whose first statement follows a label or other code, and a
        statement in a directive or a macro body.
        (Fixer)

        Attributes
        ----------
        kind : str
            `split_statements`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "split_statements"
    description = "Move the statement to a line of its own."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the whitespace before the statement of the diagnostic: a line break and the indentation of the
            first statement of the line.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        for block in walk_valid(unit.tree):
            if block.kind != "block" or block.first is None or block.last is None:
                continue
            items: list[CppNode] = statements_by_line(block).get(line, [])
            item: CppNode | None = next((node for node in items if node.column == column), None)
            if item is None:
                continue
            if item is items[0] or item.first is None or item.last is None or line in (block.first.line, block.last.line):
                return ()
            tokens: list[CppToken] = list(unit.tokens[items[0].first.index:item.last.index + 1])
            if any(token.in_directive or token.in_macro_body for token in tokens):
                return ()
            indentation: str | None = _line_indentation(unit, items[0].first)
            if indentation is None:
                return ()
            start: CppToken = item.first
            before: CppToken | None = unit.tokens[start.index - 1] if start.index > 0 else None
            replacement: str = _line_break(unit, start) + indentation
            if before is not None and before.kind == "whitespace":
                return whitespace_edits(context.source.text, ((before.offset, before.end_offset, replacement),))
            return whitespace_edits(context.source.text, ((start.offset, start.offset, replacement),))
        return ()
