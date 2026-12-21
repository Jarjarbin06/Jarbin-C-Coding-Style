from sources.analysis.source import Line
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import BLOCK_OWNERS, BREAK_KINDS, CONTROL_KINDS, DECLARATION_KINDS, RECORD_KINDS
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
from sources.fixers.model import Edit, FixContext, IndentStyle
from sources.fixers.verify import comments_only, token_permutation
from sources.rules.primitives.braces import _required_follower
from sources.rules.primitives.indentation import _Layout
from sources.rules.primitives.layout import ends_line, next_code, previous_code, starts_line
from sources.rules.primitives.tabs import _TabLayout


# Spacing classes fixed on a whitespace token (C-L3: one space as separator, never a tab).
SEPARATOR_CLASSES: frozenset[str] = frozenset({"separator", "tab_separator"})

# Statements after which a second statement on the same line is not split (`case 1: a; break;`, `out: a; b;`).
LABEL_KINDS: frozenset[NodeKind] = frozenset({NodeKind.CASE_STATEMENT, NodeKind.LABELED_STATEMENT})

# Node field of the checks whose statement is on the line of a control header (`pattern.fields`), and the check ID
# used when the parameters do not tell (C-L1, CLINUX-L2).
HEADER_FIELD: str = "body_on_header_line"
HEADER_CHECK: str = "condition_and_statement"

# Labels of a `switch` body, aligned with the `switch` in a tab-indented ruleset (CLINUX-L1).
SWITCH_LABELS: frozenset[str] = frozenset({"case", "default"})

# Token kinds that `break_before_operator` refuses next to the operator (pieces of a string concatenation).
LITERAL_KINDS: frozenset[TokenKind] = frozenset({TokenKind.STRING, TokenKind.CHAR})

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


def _gap(unit: CUnit, token: Token, whitespace: str, *, before: bool) -> tuple[bool, Edit | None]:
    """
        Line break needed before or after a token so that it starts or ends its line, and the edit that puts it there.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        whitespace : str
            End of line then indentation of the new line.
        before : bool
            Break before (True) or after (False) the token.

        Returns
        ----------
        tuple[bool, Edit | None]
            (whether a break is needed, the edit or None when it cannot be made).
    """
    if before:
        return (False, None) if starts_line(unit, token) else (True, _break_edit(unit, token, whitespace, before=True))
    return (False, None) if ends_line(unit, token) else (True, _break_edit(unit, token, whitespace, before=False))


def _break_edit(unit: CUnit, token: Token, whitespace: str, *, before: bool) -> Edit | None:
    """
        Edit replacing the whitespace of the gap before or after a token by a line break and an indentation.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        whitespace : str
            End of line then indentation of the new line.
        before : bool
            Break before (True) or after (False) the token.

        Returns
        ----------
        Edit | None
            The edit, or None when a comment, a splice or a directive is in the way.
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index - 1 if before else token.index + 1
    if token.in_directive or index < 0 or index >= len(tokens) or tokens[index].kind in BREAK_KINDS:
        return None
    neighbour: Token = tokens[index]
    if neighbour.kind is TokenKind.WHITESPACE:
        beyond: int = index - 1 if before else index + 1
        if beyond < 0 or beyond >= len(tokens) or tokens[beyond].kind in BREAK_KINDS or tokens[beyond].kind is TokenKind.COMMENT:
            return None
        return Edit(neighbour.offset, token_end(neighbour), whitespace)
    if neighbour.kind is TokenKind.COMMENT:
        return None
    offset: int = token.offset if before else token_end(token)
    return Edit(offset, offset, whitespace)


def _alone(unit: CUnit, context: FixContext, token: Token, indent: str, inner: str) -> tuple[Edit, ...] | None:
    """
        Edits putting a token alone on its line at `indent` (the code after it goes to a new line at `inner`). Shared by
        `place_braces` and `column_one`, so that their identical edits merge (plan 28, V-06). A token that starts its
        line keeps its indentation (`reindent_line` and `column_one` fix it).

        Parameters
        ----------
        unit : CUnit
            The file.
        context : FixContext
            The fix context (end of line).
        token : Token
            The token.
        indent : str
            Indentation of the token on its new line.
        inner : str
            Indentation of the code that followed the token on its line.

        Returns
        ----------
        tuple[Edit, ...] | None
            The edits, or None when a needed break cannot be made.
    """
    return _all_needed(_gap(unit, token, context.eol + indent, before=True), _gap(unit, token, context.eol + inner, before=False))


def _all_needed(*gaps: tuple[bool, Edit | None]) -> tuple[Edit, ...] | None:
    """
        Edits of needed line breaks, or None when one of them cannot be made (a fix is never partial).

        Parameters
        ----------
        *gaps : tuple[bool, Edit | None]
            (needed, edit) pairs of `_gap` and `_join_gap`.

        Returns
        ----------
        tuple[Edit, ...] | None
            The edits, or None.
    """
    edits: list[Edit] = []
    for needed, edit in gaps:
        if needed and edit is None:
            return None
        if needed and edit is not None:
            edits.append(edit)
    return tuple(sorted(edits))


def _join_gap(unit: CUnit, first: Token | None, last: Token) -> tuple[bool, Edit | None]:
    """
        Join needed between two tokens on different lines, and its edit.

        Parameters
        ----------
        unit : CUnit
            The file.
        first : Token | None
            Earlier token (None: nothing to join).
        last : Token
            Later token.

        Returns
        ----------
        tuple[bool, Edit | None]
            (whether a join is needed, the edit or None when it cannot be made).
    """
    if first is None or first.line == last.line:
        return False, None
    return True, _join(unit, first, last)


class PlaceBraces(Fixer):
    """
        C-L4, CLINUX-L3 and CGNU-L3: move a curly bracket where the check wants it. A function body bracket is alone on
        its line. With `open_line = end` (Epitech, Linux) the opening bracket of a block or a record goes to the end of
        the line of its statement; with `open_line = own` (GNU) it is alone on its line, the bracket of a block body
        `brace_levels` deeper than its statement and the body one level more (plan 28 V-05, CGNU-L2 `level`). A closing
        bracket is alone on its line, or followed by `else` / `while` on the same line when `cuddle` is true; with
        `cuddle = false` the keyword goes to the next line at the level of the statement. Only whitespace and line
        breaks change; a comment, a splice or a directive in the way refuses the whole fix (never a partial one). The
        indentation is the ruleset's (`FixContext.indent`: spaces or tabs, plan 28 C8 and V-56); an owner indented with
        a tab when the ruleset indents with spaces is refused, since the new lines would copy that indentation and get
        indentation findings no fix clears (fuzz case of plan 31, FIXQ-02). A body written on one line is left alone
        where the check accepts it.
        (Fixer)
    """

    kind = "place_braces"
    languages = ("c",)
    description = "move the curly bracket"

    def _opening(self, unit: CUnit, context: FixContext, brace: Token, compound: Node | None, function: bool, base: str) -> tuple[Edit, ...] | None:
        """
            Edits of an opening bracket.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                File, diagnostic and check parameters.
            brace : Token
                The bracket.
            compound : Node | None
                Its block (None for a record).
            function : bool
                Whether it opens a function body.
            base : str
                Indentation of the owner of the bracket.

            Returns
            ----------
            tuple[Edit, ...] | None
                The edits, or None when the fix is refused.
        """
        style: IndentStyle = context.indent
        own: bool = context.parameters.get("open_line") == "own"
        if function or (own and compound is None):
            return _alone(unit, context, brace, base, style.indentation(1, base))
        if own:
            return _alone(unit, context, brace, style.brace(base), style.body(base))
        inner: str = style.body(base) if compound is not None else style.indentation(1, base)
        following: Token | None = next_code(unit, brace)
        parent: Node | None = compound.parent if compound is not None else None
        if style.tabs and parent is not None and parent.kind is NodeKind.SWITCH_STATEMENT and following is not None and following.text in SWITCH_LABELS:
            inner = style.brace(base)
        previous: Token | None = previous_code(unit, brace)
        return _all_needed(_join_gap(unit, previous, brace), _gap(unit, brace, context.eol + inner, before=False))

    def _closing(self, unit: CUnit, context: FixContext, brace: Token, compound: Node | None, function: bool, base: str) -> tuple[Edit, ...] | None:
        """
            Edits of a closing bracket.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                File, diagnostic and check parameters.
            brace : Token
                The bracket.
            compound : Node | None
                Its block (None for a record).
            function : bool
                Whether it closes a function body.
            base : str
                Indentation of the owner of the bracket.

            Returns
            ----------
            tuple[Edit, ...] | None
                The edits, or None when the fix is refused.
        """
        cuddle: bool = context.parameters.get("cuddle", True) is not False
        indent: str = base if function or compound is None else context.indent.brace(base)
        before: tuple[bool, Edit | None] = _gap(unit, brace, context.eol + indent, before=True)
        if compound is None:
            return _all_needed(before)
        follower: str | None = _required_follower(compound) if cuddle else None
        following: Token | None = next_code(unit, brace)
        if follower is not None:
            if following is None or following.text != follower:
                return None
            return _all_needed(before, _join_gap(unit, brace, following))
        return _all_needed(before, _gap(unit, brace, context.eol + base, before=False))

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
        if brace is None or found is None or brace.in_directive:
            return ()
        owner, compound, function = found
        base: str = leading_whitespace(context.source.line(owner.line))
        if "\t" in base and not context.indent.tabs:
            return ()
        edits: tuple[Edit, ...] | None
        if brace.text == "{":
            edits = self._opening(unit, context, brace, compound, function, base)
        else:
            edits = self._closing(unit, context, brace, compound, function, base)
        return edits or ()

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback (plan 28, V-57 and C4): a closing bracket followed by a `//` comment, with the `else` or
            `while` that must follow it on the next line, is joined to the keyword and the comment goes to the end of
            the line of the keyword (`} else { // c`). Refused: anything else than one line comment between the bracket
            and the keyword, a comment, a splice or a directive on the line of the keyword.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty: no fallback).
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None or context.parameters.get("cuddle", True) is False:
            return ()
        brace: Token | None = token_at(unit, location.line, location.column)
        found: tuple[Node, Node | None, bool] | None = _brace_owner(unit, brace) if brace is not None and brace.text == "}" else None
        if brace is None or found is None or found[1] is None or found[2] or brace.in_directive:
            return ()
        owner, compound, _ = found
        following: Token | None = next((token for token in unit.tokens[brace.index + 1:] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.COMMENT)), None)
        follower: str | None = _required_follower(compound) if compound is not None else None
        if follower is None or following is None or following.text != follower or following.line == brace.line or following.in_directive:
            return ()
        between: list[Token] = [token for token in unit.tokens[brace.index + 1:following.index] if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE)]
        comment: Token | None = between[0] if len(between) == 1 else None
        if comment is None or comment.kind is not TokenKind.COMMENT or not comment.text.startswith("//") or comment.line != brace.line:
            return ()
        line: Line | None = context.line(following.line)
        if line is None or any(token.kind in (TokenKind.COMMENT, TokenKind.LINE_SPLICE) or token.in_directive for token in unit.tokens_on_line(following.line)):
            return ()
        end: int = line.start + len(line.text.rstrip(" \t"))
        base: str = leading_whitespace(context.source.line(owner.line))
        before: tuple[bool, Edit | None] = _gap(unit, brace, context.eol + context.indent.brace(base), before=True)
        edits: tuple[Edit, ...] | None = _all_needed(before, (True, Edit(token_end(brace), following.offset, " ")))
        if edits is None:
            return ()
        return tuple(sorted(edits + (Edit(end, end, " " + comment.text),)))

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the fallback (plan 28, V-57): only comments and layout changed (`comments_only`), and the comment
            moved as a whole after the keyword (`token_permutation`).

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
        return comments_only(context.source.text, after) and token_permutation(context.source.text, after)


class SplitStatements(Fixer):
    """
        C-L1 and CLINUX-L2 `several_statements`, `condition_and_statement` (plan 28, V-01): put a line break before the
        second statement on a line, at the indentation of the first statement of the line, or before the statement of
        an `if`, `while`, `for` or `switch` header (and after `else`, which goes to its own line when it follows a
        statement), one level of the ruleset deeper than the header (`FixContext.indent`). Left alone: a comment or a splice between the two, directives and unparsed regions, a
        statement after a `case` or goto label, a block body (`{ a; }`, which `place_braces` splits), and a statement
        on the line of the `{` of its block. A split that makes a function too long (C-F4, CLINUX-F3) is rejected by
        the regression check of the engine (plan 28, C3).
        (Fixer)
    """

    kind = "split_statements"
    languages = ("c",)
    description = "put the statement on its own line"

    def _break_before(self, unit: CUnit, context: FixContext, statement: Node, indent: str) -> Edit | None:
        """
            Edit putting a statement on a new line, when only whitespace separates it from the code before it.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context (end of line).
            statement : Node
                The statement.
            indent : str
                Indentation of the new line.

            Returns
            ----------
            Edit | None
                The edit, or None when the split is refused.
        """
        first: Token | None = statement.first
        if first is None or first.in_directive or unit.in_error(first.offset) or starts_line(unit, first):
            return None
        previous: Token | None = previous_code(unit, first)
        if previous is None or previous.in_directive or not only_layout_between(unit, previous, first):
            return None
        return _break_edit(unit, first, context.eol + indent, before=True)

    def _several(self, unit: CUnit, context: FixContext, statement: Node) -> tuple[Edit, ...]:
        """
            Edits of a second statement on a line.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                File, diagnostic and check parameters.
            statement : Node
                The statement that shares the line of the previous one.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        block: Node | None = statement.parent
        if block is None or block.kind is not NodeKind.COMPOUND_STATEMENT or block.first is None or block.first.line == statement.line:
            return ()
        siblings: list[Node] = block.children
        index: int = next((position for position, child in enumerate(siblings) if child is statement), 0)
        if index == 0 or siblings[index - 1].kind in LABEL_KINDS:
            return ()
        position: int = index - 1
        while position > 0 and (siblings[position].first is None or not starts_line(unit, siblings[position].first)):
            position -= 1
        anchor: Token | None = siblings[position].first
        if anchor is None or not starts_line(unit, anchor):
            return ()
        edit: Edit | None = self._break_before(unit, context, statement, leading_whitespace(context.source.line(anchor.line)))
        return (edit,) if edit is not None else ()

    def _header(self, unit: CUnit, context: FixContext, statement: Node) -> tuple[Edit, ...]:
        """
            Edits of a control statement whose body (or `else` statement) is on the line of its header.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                File, diagnostic and check parameters.
            statement : Node
                The control statement.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (none when one part is refused).
        """
        parts: list[tuple[Node, Token]] = []
        body: Node | None = statement.fields.get("consequence") if statement.kind is NodeKind.IF_STATEMENT else statement.fields.get("body")
        if statement.first is not None and body is not None:
            parts.append((body, statement.first))
        alternative: Node | None = statement.fields.get("alternative") if statement.kind is NodeKind.IF_STATEMENT else None
        else_token: Token | None = statement.fields.get("else_token")
        if alternative is not None and else_token is not None and alternative.kind is not NodeKind.IF_STATEMENT:
            parts.append((alternative, else_token))
        edits: list[Edit] = []
        for part, header in parts:
            if part.first is None or part.first.line != (previous_code(unit, part.first) or part.first).line:
                continue
            if part.kind is NodeKind.COMPOUND_STATEMENT:
                if part.children and part.children[0].line == part.first.line:
                    return ()
                continue
            if part.kind in LABEL_KINDS:
                return ()
            base: str = leading_whitespace(context.source.line(statement.line))
            edit: Edit | None = self._break_before(unit, context, part, context.indent.indentation(1, base))
            if edit is None:
                return ()
            edits.append(edit)
            if header is else_token and not starts_line(unit, else_token):
                before: Token | None = previous_code(unit, else_token)
                if before is None or before.text != ";" or not only_layout_between(unit, before, else_token):
                    return ()
                edit = _break_edit(unit, else_token, context.eol + base, before=True)
                if edit is None:
                    return ()
                edits.append(edit)
        return tuple(sorted(edits))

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
        fields: object = context.parameters.get("pattern.fields") or ()
        header: bool = any(str(field).startswith(HEADER_FIELD) for field in fields) if fields else context.diagnostic.check_id == HEADER_CHECK  # type: ignore[union-attr]
        for node in unit.tree.walk():
            if node.line != location.line or node.column != location.column or node.first is None:
                continue
            if header and node.kind in CONTROL_KINDS:
                return self._header(unit, context, node)
            if not header and node.parent is not None and node.parent.kind is NodeKind.COMPOUND_STATEMENT:
                return self._several(unit, context, node)
        return ()


class CloseTokenGap(Fixer):
    """
        CLINUX-L4 `inside_open_parenthesis`, `inside_close_parenthesis`, `member_operator` (`token_gap` checks; plan 28,
        V-04): remove the whitespace on each side of the token whose check parameter (`before`, `after`) is `none`. A
        gap that holds a line break or that is followed by a comment is accepted by the check and left alone;
        directives are not reported.
        (Fixer)
    """

    kind = "close_token_gap"
    languages = ("c",)
    description = "remove the space"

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
        token: Token | None = token_at(unit, location.line, location.column)
        if token is None or token.in_directive:
            return ()
        before: Edit | None = set_gap_before(unit, token, "") if context.parameters.get("before") == "none" else None
        after: Edit | None = set_gap_after(unit, token, "") if context.parameters.get("after") == "none" else None
        return _edits(before, after)


class ColumnOne(Fixer):
    """
        CGNU-F2 `name_column`, `brace_column`, CGNU-V2 `braces` and CGNU-L1 `opener` (`column_one` checks; plan 28,
        V-06). The name of a defined function goes to column one on a new line (after its type); the opening bracket
        of a function body and the brackets of a file-scope record go alone in column one (the edits of
        `place_braces`, which merge with them); a `{`, `(` or `[` in column one inside a function body is indented to
        the level the syntax tree expects (the ruleset indentation, `FixContext.indent`). Left alone: a K&R
        definition, a function with something else than its type and pointer stars before the name (an attribute or a
        storage macro), a name produced by a macro, and a comment in the way.
        (Fixer)
    """

    kind = "column_one"
    languages = ("c",)
    description = "move the token to column one"

    def _plain_function(self, unit: CUnit, function: Node) -> bool:
        """
            Whether a function definition is written plainly: specifiers, pointer stars, name, its parameter list,
            then the body (no K&R declarations, no macro between the type and the name, no nested declarator).

            Parameters
            ----------
            unit : CUnit
                The file.
            function : Node
                The FUNCTION_DEFINITION.

            Returns
            ----------
            bool
                True when the layout can be changed safely.
        """
        declarator: Node | None = function.fields.get("declarator")
        body: Node | None = function.fields.get("body")
        if declarator is None or body is None or body.first is None or declarator.fields.get("nested") is not None:
            return False
        name: Token | None = declarator.fields.get("name_token")
        parameters: Node | None = declarator.fields.get("own_parameters")
        if name is None or parameters is None or parameters.first is None or parameters.last is None or name.in_directive:
            return False
        if next_code(unit, name) is not parameters.first or previous_code(unit, body.first) is not parameters.last:
            return False
        before: Token | None = previous_code(unit, name)
        allowed: set[int] = {token.index for token in function.fields["specifiers"].tokens} | {token.index for token in declarator.fields.get("star_tokens") or ()}
        return before is not None and before.index in allowed

    def _to_column_one(self, unit: CUnit, context: FixContext, token: Token, inner: str | None) -> tuple[Edit, ...]:
        """
            Edits putting a token in column one: its indentation removed when it starts its line, a line break before
            it otherwise; with `inner`, the code after it goes to a new line at that indentation.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            token : Token
                The token.
            inner : str | None
                Indentation of the code after it, or None to leave the rest of the line.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        if starts_line(unit, token):
            line: Line = context.source.line(token.line)
            leading: str = leading_whitespace(line)
            after: tuple[Edit, ...] | None = _all_needed(_gap(unit, token, context.eol + inner, before=False)) if inner is not None else ()
            if after is None:
                return ()
            return tuple(sorted((Edit(line.start, line.start + len(leading), ""),) + after)) if leading else after
        if inner is None:
            return _all_needed(_gap(unit, token, context.eol, before=True)) or ()
        return _alone(unit, context, token, "", inner) or ()

    def _opener(self, unit: CUnit, context: FixContext, token: Token) -> tuple[Edit, ...]:
        """
            Edits indenting an opener in column one inside a function body to its expected level.

            Parameters
            ----------
            unit : CUnit
                The file.
            context : FixContext
                The fix context.
            token : Token
                The opener.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        if token.column != 1 or unit.in_error(token.offset):
            return ()
        style: IndentStyle = context.indent
        layout: _Layout = _TabLayout(unit) if style.tabs else _Layout(unit, style.unit, style.brace_levels)
        low, _, _ = layout.expected(token)
        indent: str = style.indentation(low)
        line: Line = context.source.line(token.line)
        return (Edit(line.start, line.start, indent),) if indent else ()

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
        item: object = context.diagnostic.data.get("value")
        token: Token | None = token_at(unit, location.line, location.column) if unit is not None else None
        if unit is None or token is None or token.in_directive:
            return ()
        if item == "function_body_openers":
            return self._opener(unit, context, token)
        inner: str = context.indent.indentation(1)
        if item == "record_braces":
            return self._to_column_one(unit, context, token, inner if token.text == "{" else None)
        for function in unit.nodes(NodeKind.FUNCTION_DEFINITION):
            declarator: Node | None = function.fields.get("declarator")
            body: Node | None = function.fields.get("body")
            name: Token | None = declarator.fields.get("name_token") if declarator is not None else None
            if item == "function_name" and token is name and self._plain_function(unit, function):
                return self._to_column_one(unit, context, token, None)
            if item == "function_brace" and body is not None and token is body.first and self._plain_function(unit, function):
                return self._to_column_one(unit, context, token, inner)
        return ()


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


class BreakBeforeOperator(Fixer):
    """
        CGNU-L5 `break_before_operator` (plan 28, V-07): an expression broken after a binary, logical, assignment or
        conditional operator is broken before it instead: `a &&` then `b` becomes `a` then `&& b`. The operator moves to
        the start of the next line, followed by one space, and the indentation of that line is kept; the order of the
        tokens does not change (`whitespace_only`). Refused: a comment or a splice around the break, an operator inside
        a directive, an operator that does not follow code on its line, and a string or character constant on either
        side (string concatenation).
        (Fixer)
    """

    kind = "break_before_operator"
    languages = ("c",)
    description = "break the line before the operator"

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
        operator: Token | None = token_at(unit, location.line, location.column)
        if operator is None or operator.in_directive or operator.kind is not TokenKind.PUNCTUATOR:
            return ()
        previous: Token | None = previous_code(unit, operator)
        following: Token | None = next_code(unit, operator)
        if previous is None or following is None or previous.line != operator.line or following.line == operator.line or following.in_directive:
            return ()
        if previous.kind in LITERAL_KINDS or following.kind in LITERAL_KINDS:
            return ()
        if not only_layout_between(unit, previous, operator) or not only_layout_between(unit, operator, following):
            return ()
        newline: Token = next(token for token in unit.tokens[operator.index + 1:following.index] if token.kind is TokenKind.NEWLINE)
        return (Edit(token_end(previous), newline.offset, ""), Edit(following.offset, following.offset, operator.text + " "))


class JoinElseIf(Fixer):
    """
        CGNU-C1 `else_if` (plan 28, V-08): an `if` written on the line after its `else` is joined to it (`else if`),
        and the lines of the nested `if` statement after its first one are shifted left by the columns the `if` moves
        (one level of CGNU-L2 when the nested `if` was indented one level deeper than the `else`), so that its body
        keeps its level relative to the `if`. Only whitespace changes (`whitespace_only`). Refused: a comment between
        `else` and `if`, a nested `if` indented left of the `else`, a tab in the indentation of the lines it moves,
        and a nested statement holding a directive, a line splice or a line that starts inside a comment or a string.
        (Fixer)
    """

    kind = "join_else_if"
    languages = ("c",)
    description = "join else and if on one line"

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
        nested: Node | None = next((node for node in unit.nodes(NodeKind.IF_STATEMENT) if node.line == location.line and node.column == location.column), None)
        parent: Node | None = nested.parent if nested is not None else None
        if nested is None or parent is None or parent.kind is not NodeKind.IF_STATEMENT or parent.fields.get("alternative") is not nested:
            return ()
        else_token: Token | None = parent.fields.get("else_token")
        first: Token | None = nested.first
        last: Token | None = nested.last
        if else_token is None or first is None or last is None or else_token.line == first.line or not only_layout_between(unit, else_token, first):
            return ()
        if any(token.in_directive or token.kind is TokenKind.LINE_SPLICE for token in unit.tokens[first.index:last.index + 1]):
            return ()
        outer: str = leading_whitespace(context.source.line(else_token.line))
        inner: str = leading_whitespace(context.source.line(first.line))
        if "\t" in outer or "\t" in inner or len(inner) < len(outer):
            return ()
        shift: int = len(inner) - len(outer)
        edits: list[Edit] = [Edit(token_end(else_token), first.offset, " ")]
        for number in range(first.line + 1, last.line + 1):
            line: Line = context.source.line(number)
            if line.is_blank:
                continue
            tokens: list[Token] = list(unit.tokens_on_line(number))
            leading: str = leading_whitespace(line)
            if not tokens or tokens[0].column != 1 or "\t" in leading or len(leading) < shift:
                return ()
            if shift:
                edits.append(Edit(line.start, line.start + shift, ""))
        return tuple(sorted(edits))
