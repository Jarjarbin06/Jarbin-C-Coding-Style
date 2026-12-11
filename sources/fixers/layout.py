from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import BLOCK_OWNERS, BREAK_KINDS, DECLARATION_KINDS, INDENT_WIDTH, RECORD_KINDS
from sources.enums import NodeKind, TokenKind
from sources.fixers.base import (
    Fixer,
    delete_line,
    leading_whitespace,
    only_layout_between,
    set_gap_after,
    set_gap_before,
    token_at,
    token_end,
)
from sources.fixers.model import Edit, FixContext
from sources.rules.primitives.braces import _required_follower
from sources.rules.primitives.layout import next_code, previous_code


# Spacing classes fixed on a whitespace token (C-L3: one space as separator, never a tab).
SEPARATOR_CLASSES: frozenset[str] = frozenset({"separator", "tab_separator"})

# Whitespace wanted (before, after) the token of each spacing class; None leaves a side alone.
SPACING_RULES: dict[str, tuple[str | None, str | None]] = {
    "comma": ("", " "),
    "semicolon": ("", None),
    "for_semicolon": (None, " "),
    "keyword": (None, " "),
    "else": (" ", " "),
    "call_paren": ("", None),
    "space_before_paren": (" ", None),
    "binary_operator": (" ", " "),
    "ternary_operator": (" ", " "),
}


def _edits(*edits: Edit | None) -> tuple[Edit, ...]:
    """
        Keep the edits that exist, sorted.

        Parameters
        ----------
        *edits : Edit | None
            Candidate edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    return tuple(sorted(edit for edit in edits if edit is not None))


class FixSpacing(Fixer):
    """
        C-L3 / C-V3: set the whitespace around the token of the diagnostic as its spacing class requires.
        Line breaks are never added or removed: a gap that spans lines is left alone.
        (Fixer)
    """

    kind = "fix_spacing"
    languages = ("c",)
    description = "fix the spacing"

    def _unary(self, unit: CUnit, token: Token) -> tuple[Edit, ...]:
        """
            Unary operators: attached to their operand (postfix `++`/`--` attached to the left).

            Parameters
            ----------
            unit : CUnit
                The file.
            token : Token
                The operator.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        if token.text in ("++", "--"):
            for node in unit.nodes(NodeKind.UPDATE_EXPRESSION):
                if node.fields.get("operator_token") is token and not node.fields["prefix"]:
                    return _edits(set_gap_before(unit, token, ""))
        return _edits(set_gap_after(unit, token, ""))

    def _pointer(self, unit: CUnit, token: Token) -> tuple[Edit, ...]:
        """
            Pointer asterisks: attached to the right, preceded by a space unless after `(` or `*`.

            Parameters
            ----------
            unit : CUnit
                The file.
            token : Token
                The asterisk.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        previous: Token | None = unit.tokens[token.index - 1] if token.index > 0 else None
        before: Edit | None = None
        if previous is not None and previous.text not in ("(", "*"):
            before = set_gap_before(unit, token, " ")
        return _edits(before, set_gap_after(unit, token, ""))

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        spacing_class: object = context.diagnostic.data.get("value")
        if unit is None or not isinstance(spacing_class, str):
            return ()
        if spacing_class in SEPARATOR_CLASSES:
            gap: Token | None = token_at(unit, location.line, location.column, whitespace=True)
            return (Edit(gap.offset, token_end(gap), " "),) if gap is not None and gap.text != " " else ()
        token: Token | None = token_at(unit, location.line, location.column)
        if token is None:
            return ()
        if spacing_class == "unary_operator":
            if token.text == "sizeof":
                return _edits(set_gap_after(unit, token, ""))
            return self._unary(unit, token)
        if spacing_class == "pointer_star":
            return self._pointer(unit, token)
        before, after = SPACING_RULES.get(spacing_class, (None, None))
        return _edits(
            set_gap_before(unit, token, before) if before is not None else None,
            set_gap_after(unit, token, after) if after is not None else None,
        )


def _brace_owner(unit: CUnit, brace: Token) -> tuple[Node, Node | None, bool] | None:
    """
        Construct a curly bracket belongs to.

        Parameters
        ----------
        unit : CUnit
            The file.
        brace : Token
            An opening or closing bracket.

        Returns
        ----------
        tuple[Node, Node | None, bool] | None
            (owner node whose first line sets the indentation, compound statement or None for a record,
            whether it is a function body), or None when the bracket is not found.
    """
    for definition in unit.nodes(NodeKind.FUNCTION_DEFINITION):
        body: Node = definition.fields["body"]
        if brace is body.first or brace is body.last:
            return definition, body, True
    for compound in unit.nodes(NodeKind.COMPOUND_STATEMENT):
        if brace is compound.first or brace is compound.last:
            owner: Node = compound.parent if compound.parent is not None and compound.parent.kind in BLOCK_OWNERS else compound
            return owner, compound, False
    for record in unit.nodes(*RECORD_KINDS):
        if brace is record.fields.get("body_open") or brace is record.fields.get("body_close"):
            return record, None, False
    return None


def _break(unit: CUnit, context: FixContext, token: Token, indent: str, *, before: bool) -> Edit | None:
    """
        Edit putting a line break (then an indentation) before or after a token, replacing the whitespace of
        the gap. Nothing is done when the token already starts/ends its line.

        Parameters
        ----------
        unit : CUnit
            The file.
        context : FixContext
            The fix context (end of line).
        token : Token
            The token.
        indent : str
            Indentation of the new line.
        before : bool
            Break before (True) or after (False) the token.

        Returns
        ----------
        Edit | None
            The edit.
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index - 1 if before else token.index + 1
    if index < 0 or index >= len(tokens) or tokens[index].kind in BREAK_KINDS:
        return None
    neighbour: Token = tokens[index]
    if neighbour.kind is TokenKind.WHITESPACE:
        beyond: int = index - 1 if before else index + 1
        if beyond < 0 or beyond >= len(tokens) or tokens[beyond].kind in BREAK_KINDS:
            return None
        if not before and tokens[beyond].kind is TokenKind.COMMENT:
            return None
        return Edit(neighbour.offset, token_end(neighbour), context.eol + indent)
    if not before and neighbour.kind is TokenKind.COMMENT:
        return None
    offset: int = token.offset if before else token_end(token)
    return Edit(offset, offset, context.eol + indent)


def _join(unit: CUnit, first: Token, last: Token) -> Edit | None:
    """
        Edit putting two tokens on one line separated by one space, when only whitespace and line breaks lie
        between them.

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token
            Earlier token.
        last : Token
            Later token.

        Returns
        ----------
        Edit | None
            The edit, or None when something else (a comment, a directive) is in between.
    """
    line_comment: bool = first.kind is TokenKind.COMMENT and first.text.startswith("//")
    if first.in_directive or line_comment or not only_layout_between(unit, first, last):
        return None
    return Edit(token_end(first), last.offset, " ")


class PlaceBraces(Fixer):
    """
        C-L4: move a curly bracket where the rule wants it: alone on its line for a function body, at the end
        of the line of its statement otherwise; a closing bracket alone on its line, or followed by `else` /
        `while` on the same line. Only whitespace and line breaks change; a comment in the way stops the fix.
        (Fixer)
    """

    kind = "place_braces"
    languages = ("c",)
    description = "move the curly bracket"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        brace: Token | None = token_at(unit, location.line, location.column)
        found: tuple[Node, Node | None, bool] | None = _brace_owner(unit, brace) if brace is not None and brace.text in "{}" else None
        if brace is None or found is None:
            return ()
        owner, compound, function = found
        base: str = leading_whitespace(context.source.line(owner.line))
        inner: str = base + " " * INDENT_WIDTH
        if brace.text == "{":
            if function:
                return _edits(_break(unit, context, brace, base, before=True), _break(unit, context, brace, inner, before=False))
            previous: Token | None = previous_code(unit, brace)
            joined: Edit | None = _join(unit, previous, brace) if previous is not None and previous.line != brace.line else None
            return _edits(joined, _break(unit, context, brace, inner, before=False))
        follower: str | None = _required_follower(compound) if compound is not None else None
        edits: list[Edit | None] = [_break(unit, context, brace, base, before=True)]
        following: Token | None = next_code(unit, brace)
        if follower is not None:
            if following is not None and following.text == follower and following.line != brace.line:
                edits.append(_join(unit, brace, following))
        elif compound is not None:
            edits.append(_break(unit, context, brace, base, before=False))
        return _edits(*edits)


class SeparateFunctions(Fixer):
    """
        C-G2: leave exactly one empty line between two function implementations, right after the first one
        (comments before the second function stay attached to it).
        (Fixer)
    """

    kind = "separate_functions"
    languages = ("c",)
    description = "separate functions by one empty line"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        items: list[Node] = unit.tree.children
        for previous, current in zip(items, items[1:]):
            if current.kind is NodeKind.FUNCTION_DEFINITION and previous.kind is NodeKind.FUNCTION_DEFINITION and current.line == location.line:
                wanted: int = int(context.diagnostic.data.get("limit", context.parameters.get("exact") or 1))
                return blank_gap(context, previous.end_line, current.line, wanted=wanted)
        return ()


class BlankAfterDeclarations(Fixer):
    """
        C-L6: leave exactly one blank line between the variable declarations and the rest of the function,
        right after the last declaration.
        (Fixer)
    """

    kind = "blank_after_declarations"
    languages = ("c",)
    description = "separate the declarations by one blank line"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        wanted: int = int(context.diagnostic.data.get("limit", context.parameters.get("exact") or 1))
        for function in unit.functions:
            items: list[Node] = function.node.fields["body"].children
            count: int = 0
            while count < len(items) and items[count].kind in DECLARATION_KINDS:
                count += 1
            if 0 < count < len(items) and items[count].line == location.line and items[count].column == location.column:
                return blank_gap(context, items[count - 1].end_line, items[count].line, wanted=wanted)
        return ()


def blank_gap(context: FixContext, last: int, first: int, *, wanted: int) -> tuple[Edit, ...]:
    """
        Edits leaving exactly `wanted` blank lines right after line `last` and no other blank line before line
        `first` (lines with comments are kept as they are).

        Parameters
        ----------
        context : FixContext
            The fix context.
        last : int
            Line after which the blank lines go.
        first : int
            Line that ends the gap (not touched).
        wanted : int
            Number of blank lines wanted.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    if last >= first or context.line(last) is None or not context.line(last).eol:  # type: ignore[union-attr]
        return ()
    gap: list[int] = list(range(last + 1, first))
    leading: list[int] = []
    for number in gap:
        if not context.source.line(number).is_blank:
            break
        leading.append(number)
    later: list[int] = [number for number in gap[len(leading):] if context.source.line(number).is_blank]
    edits: list[Edit] = []
    kept: list[int] = leading[:wanted]
    edits.extend(delete_line(context.source.line(number)) for number in leading[wanted:])
    edits.extend(delete_line(context.source.line(number)) for number in later)
    missing: int = wanted - len(kept)
    if missing > 0:
        offset: int = context.source.line(last).end + len(context.source.line(last).eol)
        edits.append(Edit(offset, offset, context.eol * missing))
    return tuple(sorted(edits))
