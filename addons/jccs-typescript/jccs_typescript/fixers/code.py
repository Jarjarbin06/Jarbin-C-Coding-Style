"""
    Function, expression and control-flow fixers (plan 27, section 8). Each fixer analyses the text it receives again
    (a `FixContext` carries no unit for an addon language), finds the construct at the position of the diagnostic, and
    proposes no edit when it finds nothing it can change. Safe fixers declare the proof the verifier needs
    (`whitespace` or `tree`, plan 27 section 5.9); unsafe ones change tokens and are only listed by `jccs check --fix`.
"""
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES, PROOF_TREE, PROOF_WHITESPACE, TERMINATOR_ASI_BRACE
from jccs_typescript.fixers.proofs import removal_proven, span_proven
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.control import (
    CONDITION_HOLDERS, CONTROL_BLOCK_PARENTS, _clause_statements, _terminates, control_bodies, first_statement, redundant_parentheses,
)
from jccs_typescript.primitives.expressions import NO_OPTIONS, OPTIONS_INDEX, error_class_call
from jccs_typescript.primitives.functions import global_root, unwrap
from jccs_typescript.primitives.layout import in_error
from jccs_typescript.scopes import scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier, same_type_equality


__all__ = [
    "AddBraces",
    "AddSwitchDefault",
    "AssertionToAnnotation",
    "ConcatToTemplate",
    "ConstructorToLiteral",
    "DropNew",
    "ErrorCause",
    "ErrorNew",
    "ExplicitCoercion",
    "FIXERS",
    "ForInToKeys",
    "MoveDefaultLast",
    "NumberParse",
    "OmitDestructured",
    "Parens",
    "PlainEnum",
    "RemoveDoubleNegation",
    "RemoveStatement",
    "SplitBlockLine",
    "SpreadCall",
    "StrictEquality",
    "WrapError",
]


# Indentation added for a statement moved inside a block (the Google guide's examples use two spaces).
BLOCK_INDENT: str = "  "

# Characters that glue to a neighbouring identifier or keyword when the parentheses between them are removed.
WORD_CHARACTERS: frozenset[str] = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$\\")

# Strict forms of the loose equality operators.
STRICT_OPERATORS: dict[str, str] = {"==": "===", "!=": "!=="}

# Values `wrap_error` wraps in `new Error(...)`: a string literal and an untagged template (plan 28, T-24).
MESSAGE_KINDS: tuple[str, ...] = ("string", "template_literal")

# Parents whose children form a statement list: a statement there is removed with its line (plan 28, T-28).
STATEMENT_LIST_KINDS: frozenset[str] = frozenset({"file", "block", "case", "default", "static_block"})

# Statements `remove_statement` removes (`TSGOOGLE-X10`).
REMOVABLE_STATEMENTS: tuple[str, ...] = ("debugger_statement",)

# Token kinds of comments: a comment inside a rewritten expression refuses the fix.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Operand kinds that make a `+` chain a string concatenation and become text of a template literal (plan 28, T-22).
TEMPLATE_PART_KINDS: frozenset[str] = frozenset({"string", "template_literal"})

# Primitive wrapper constructors `drop_new` calls without `new` (`TSGOOGLE-X7`; plan 28, T-30).
WRAPPER_NAMES: frozenset[str] = frozenset({"String", "Number", "Boolean"})

# Type kinds written without parentheses as the element of an array type (`T[]`, `Foo<T>[]`, `[a, b][]`).
ELEMENT_TYPE_KINDS: frozenset[str] = frozenset({"type_reference", "keyword_type", "array_type", "tuple_type", "type_literal", "literal_type",
                                                "this_type", "parenthesized_type", "type_query", "indexed_access_type"})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _unit(context: FixContext) -> TypeScriptUnit:
    """
        Unit of the file of a fix context, analysed again from its text (never cached: plan 27, section 5.10).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    return analyse_source(context.source)


def _position(context: FixContext) -> tuple[int, int]:
    """
        Line and column of the diagnostic of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        tuple[int, int]
            (line, column), 1-based.
    """
    location: Any = context.diagnostic.location
    return int(location.line), int(location.column)


def _at(unit: TypeScriptUnit, kinds: tuple[str, ...], line: int, column: int) -> list[TsNode]:
    """
        Nodes of some kinds that start at a position, outermost first.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        kinds : tuple[str, ...]
            Node kinds.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        list[TsNode]
            The nodes.
    """
    return [node for node in unit.nodes(*kinds) if node.first is not None and node.line == line and node.column == column]


def _line_indent(text: str, offset: int) -> str:
    """
        Leading whitespace of the line that holds an offset.

        Parameters
        ----------
        text : str
            Text of the file.
        offset : int
            0-based offset.

        Returns
        ----------
        str
            The indentation.
    """
    start: int = max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1
    end: int = start
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[start:end]


def _starts_line(text: str, offset: int) -> bool:
    """
        Whether only spaces and tabs come before an offset on its line.

        Parameters
        ----------
        text : str
            Text of the file.
        offset : int
            0-based offset.

        Returns
        ----------
        bool
            True when the character at the offset is the first one of its line besides the indentation.
    """
    start: int = max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1
    return not text[start:offset].strip(" \t")


def _previous_significant(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The last significant token before another one.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token.
    """
    index: int = token.index - 1
    while index >= 0:
        if unit.tokens[index].is_significant:
            return unit.tokens[index]
        index -= 1
    return None


def _whitespace_before(unit: TypeScriptUnit, token: TsToken) -> tuple[int, int]:
    """
        Span of the whitespace and line breaks just before a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        tuple[int, int]
            (start, end) offsets; empty when the token follows another one directly.
    """
    start: int = token.offset
    index: int = token.index - 1
    while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
        start = unit.tokens[index].offset
        index -= 1
    return start, token.offset


def _glue(left: str, right: str) -> str:
    """
        Separator needed between two characters once the parentheses between them are removed.

        Parameters
        ----------
        left : str
            Character before (may be empty).
        right : str
            Character after (may be empty).

        Returns
        ----------
        str
            " " when the two would form one token, else "".
    """
    if not left or not right:
        return ""
    joined: bool = (left in WORD_CHARACTERS or not left.isascii()) and (right in WORD_CHARACTERS or not right.isascii())
    return " " if joined else ""


# ---------------------------------------------------------------------------
# Safe fixers
# ---------------------------------------------------------------------------

class SplitBlockLine(Fixer):
    """
        Put the first statement of a control-statement block on its own line, after a line break following the `{`
        (and the `}` on its own line when it shares the line of the last statement), indented two spaces more than the
        line of the `{` (`TSGOOGLE-K2`). Whitespace only.
        (Fixer)

        Attributes
        ----------
        kind : str
            `split_block_line`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
        proof : str
            `whitespace`.
    """

    kind = "split_block_line"
    description = "Start the first statement of a control-statement block on its own line."
    languages = LANGUAGES
    proof = PROOF_WHITESPACE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Break the line after the `{` of the block whose first statement is at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (whitespace only), or none.
        """
        unit: TypeScriptUnit = _unit(context)
        text: str = context.source.text
        line, column = _position(context)
        eol: str = context.eol
        for block in unit.nodes("block"):
            parent: TsNode | None = block.parent
            if parent is None or parent.kind not in CONTROL_BLOCK_PARENTS or block.first is None or block.last is None:
                continue
            statement: TsNode | None = first_statement(block)
            if statement is None or statement.first is None or (statement.line, statement.column) != (line, column) or statement.line != block.first.line:
                continue
            indent: str = _line_indent(text, block.first.offset)
            edits: list[Edit] = []
            start, end = _whitespace_before(unit, statement.first)
            edits.append(Edit(start, end, eol + indent + BLOCK_INDENT))
            statements: list[TsNode] = [child for child in block.children if child.kind not in ("comment", "jsdoc", "directive")]
            last: TsNode = statements[-1]
            closing: TsToken = block.last
            previous: TsToken | None = _previous_significant(unit, closing)
            between: bool = previous is not None and all(unit.tokens[index].kind == "whitespace" for index in range(previous.index + 1, closing.index))
            if previous is not None and between and previous.end_line == closing.line and last.fields.get("terminator") != TERMINATOR_ASI_BRACE:
                close_start, close_end = _whitespace_before(unit, closing)
                edits.append(Edit(close_start, close_end, eol + indent))
            return tuple(sorted(edits))
        return ()


class Parens(Fixer):
    """
        Remove the parentheses around the whole operand of `delete`, `typeof`, `void`, `return`, `throw`, `case`, `in`,
        `of` and `yield` (`TSGOOGLE-K8`, check parameter `unnecessary_parens`), or add a second pair around an
        assignment used as a condition (`TSGOOGLE-K3`, check parameter `assignment_in_condition`). The normalised tree
        is unchanged.
        (Fixer)

        Attributes
        ----------
        kind : str
            `parens`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
        proof : str
            `tree`.
    """

    kind = "parens"
    description = "Remove unnecessary grouping parentheses, or add a second pair around an assignment used as a condition."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove or add the parentheses at the diagnostic, as the check that reported it asks.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        if context.parameters.get("assignment_in_condition") == "double_parens":
            for node in _at(unit, ("assignment",), line, column):
                parent: TsNode | None = node.parent
                if parent is not None and parent.kind in CONDITION_HOLDERS and parent.fields.get("condition") is node:
                    return (Edit(node.start_offset, node.start_offset, "("), Edit(node.end_offset, node.end_offset, ")"))
            return ()
        text: str = context.source.text
        for node in _at(unit, ("parenthesized",), line, column):
            inner: Any = node.fields.get("expression")
            if not redundant_parentheses(node) or not isinstance(inner, TsNode) or node.first is None or node.last is None:
                continue
            opening: TsToken = node.first
            closing: TsToken = node.last
            before: str = text[opening.offset - 1] if opening.offset > 0 else ""
            after: str = text[closing.end_offset] if closing.end_offset < len(text) else ""
            first_char: str = text[opening.end_offset] if opening.end_offset < len(text) else ""
            last_char: str = text[closing.offset - 1] if closing.offset > 0 else ""
            return (Edit(opening.offset, opening.end_offset, _glue(before, first_char)), Edit(closing.offset, closing.end_offset, _glue(last_char, after)))
        return ()


def _after_trailing_comments(unit: TypeScriptUnit, node: TsNode) -> int:
    """
        Offset after the comments that follow a node on its last line: a `//` comment, or block comments that end on
        that line (a block comment that runs over a line break stays after the insertion point).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        int
            The end offset of the last such comment, or the end of the node.
    """
    end: int = node.end_offset
    last: TsToken | None = node.last
    if last is None:
        return end
    for token in unit.tokens[last.index + 1:]:
        if token.kind == "whitespace":
            continue
        if token.kind not in ("comment", "jsdoc") or "\n" in token.text or "\r" in token.text:
            break
        end = token.end_offset
        if not token.text.startswith("/*"):
            break
    return end


# ---------------------------------------------------------------------------
# Unsafe fixers
# ---------------------------------------------------------------------------

class AddBraces(Fixer):
    """
        Put a one-statement body of `if`, `else`, a loop or `do` in braces (`TSGOOGLE-K1`, `TSCORE-S3`). Unsafe: it
        changes the tokens.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_braces`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "add_braces"
    description = "Put the body of a control statement in braces."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Wrap the body statement at the diagnostic in braces. On a body of its own line, the closing brace goes on
            the next line, after the comments that end the body's last line (`b();  // why` keeps its comment).

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        text: str = context.source.text
        line, column = _position(context)
        for node in unit.nodes("if", "else", "for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement"):
            for body in control_bodies(node):
                if body.kind == "block" or body.first is None or (body.line, body.column) != (line, column):
                    continue
                header: TsToken | None = _previous_significant(unit, body.first)
                if header is None:
                    return ()
                if body.line == header.end_line:
                    return (Edit(header.end_offset, header.end_offset, " {"), Edit(body.end_offset, body.end_offset, " }"))
                indent: str = _line_indent(text, node.start_offset)
                end: int = _after_trailing_comments(unit, body)
                return (Edit(header.end_offset, header.end_offset, " {"), Edit(end, end, context.eol + indent + "}"))
        return ()


class StrictEquality(Fixer):
    """
        Write `===` for `==` and `!==` for `!=` (`TSGOOGLE-K20`). Safe when both operands are of one primitive type
        the syntax proves (`typeof x == 'string'`, two literals of one type, plan 28 T-80): the tree proof equals them
        (TS3). Any other comparison may convert its operands: its edit is the unsafe fallback (plan 28, C4), applied
        only with `--unsafe-fixes`, after its own proof (only that operator changed, no new error node).
        (Fixer)

        Attributes
        ----------
        kind : str
            `strict_equality`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
        proof : str
            `tree` for the safe edit.
    """

    kind = "strict_equality"
    description = "Replace == by === and != by !==."
    languages = LANGUAGES
    proof = PROOF_TREE

    @staticmethod
    def _comparison(context: FixContext) -> tuple[TsToken, bool] | None:
        """
            The loose operator at the diagnostic and whether its operands are of one provable primitive type.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[TsToken, bool] | None
                (operator token, same type), or None when no loose operator of a comparison is there.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in unit.nodes("binary"):
            left: Any = node.fields.get("left")
            if node.fields.get("operator") not in STRICT_OPERATORS or not isinstance(left, TsNode) or left.last is None:
                continue
            index: int = left.last.index + 1
            while index < len(unit.tokens) and not unit.tokens[index].is_significant:
                index += 1
            operator: TsToken | None = unit.tokens[index] if index < len(unit.tokens) else None
            if operator is not None and operator.line == line and operator.column == column and operator.text in STRICT_OPERATORS:
                return operator, same_type_equality(node)
        return None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the loose operator at the diagnostic when its operands are of one provable type.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        found: tuple[TsToken, bool] | None = self._comparison(context)
        if found is None or not found[1]:
            return ()
        return (Edit(found[0].offset, found[0].end_offset, STRICT_OPERATORS[found[0].text]),)

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the loose operator of any other comparison (unsafe: the comparison no longer converts types).

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        found: tuple[TsToken, bool] | None = self._comparison(context)
        if found is None or found[1]:
            return ()
        return (Edit(found[0].offset, found[0].end_offset, STRICT_OPERATORS[found[0].text]),)

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the unsafe edit: no new error node, and the significant tokens are the same but for one loose
            operator made strict.

            Parameters
            ----------
            context : FixContext
                File (text before the fix) and diagnostic.
            after : str
                Text with the fallback edit applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        before_unit: TypeScriptUnit = _unit(context)
        original: Any = context.source
        raw: bytes = (("\ufeff" if original.has_bom else "") + after).encode("utf-8", "surrogateescape")
        after_unit: TypeScriptUnit = analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))
        verifier: TypeScriptVerifier = TypeScriptVerifier()
        if verifier.health(after_unit).errors > verifier.health(before_unit).errors:
            return False
        old: list[str] = [token.text for token in before_unit.tokens if token.is_significant]
        new: list[str] = [token.text for token in after_unit.tokens if token.is_significant]
        changed: list[tuple[str, str]] = [(first, second) for first, second in zip(old, new) if first != second]
        return len(old) == len(new) and len(changed) == 1 and STRICT_OPERATORS.get(changed[0][0]) == changed[0][1]


class ErrorNew(Fixer):
    """
        Call an error class with `new` (`TSGOOGLE-K10`): `Error('x')` becomes `new Error('x')`, and a class reached
        through a namespace import, `errors.MyError('x')`, becomes `new errors.MyError('x')` (plan 28, T-81; an
        optional call is refused). Unsafe: it changes the tokens; the member form is proven by
        `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `error_new`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "error_new"
    description = "Instantiate the error class with new."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `new ` before the call at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, ("call",), line, column):
            callee: Any = unwrap(node.fields.get("callee"))
            if isinstance(callee, TsNode) and callee.kind == "identifier":
                return (Edit(node.start_offset, node.start_offset, "new "),)
            owner: Any = callee.fields.get("object") if isinstance(callee, TsNode) and callee.kind == "member_access" else None
            if isinstance(owner, TsNode) and owner.kind == "identifier" and not callee.fields.get("optional") and not node.fields.get("optional"):
                return span_proven(context, unit, (Edit(node.start_offset, node.start_offset, "new "),), node)
        return ()


class RemoveDoubleNegation(Fixer):
    """
        Remove the `!!` of a condition that already coerces to a boolean (`TSGOOGLE-P12`): `if (!!x)` becomes `if (x)`.
        Unsafe: it changes the tokens.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_double_negation`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_double_negation"
    description = "Remove a double negation from a condition."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the two `!` of the double negation at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, ("unary",), line, column):
            inner: Any = node.fields.get("argument")
            if node.fields.get("operator") != "!" or not isinstance(inner, TsNode) or inner.kind != "unary" or inner.fields.get("operator") != "!":
                continue
            operand: Any = inner.fields.get("argument")
            if isinstance(operand, TsNode) and operand.first is not None:
                return (Edit(node.start_offset, operand.start_offset, ""),)
        return ()


class AddSwitchDefault(Fixer):
    """
        Append an empty `default:` clause to a `switch` that has none (`TSGOOGLE-K17`), on its own line before the
        closing `}`, indented like the first `case`. Safe: the tree proof drops an empty trailing `default:` (plan 28,
        TS3). Refused when the switch has no clause, when its first `case` or its `}` does not start a line, when
        the last clause has statements and can complete normally (it would fall through into the new clause,
        `TSGOOGLE-K19`), and in an error region.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_switch_default`.
        proof : str
            `tree`.
    """

    kind = "add_switch_default"
    description = "Add an empty default clause at the end of the switch."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `default:` before the closing brace of the switch at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        text: str = context.source.text
        for node in _at(unit, ("switch",), line, column):
            clauses: list[TsNode] = [child for child in node.children if child.kind in ("case", "default")]
            closing: Any = node.fields.get("close")
            if not clauses or any(clause.kind == "default" for clause in clauses) or not isinstance(closing, TsToken) or closing.text != "}":
                return ()
            if in_error(unit, node.start_offset) or in_error(unit, closing.offset):
                return ()
            statements: list[TsNode] = _clause_statements(clauses[-1])
            if statements and not _terminates(statements[-1]):
                return ()
            if not _starts_line(text, clauses[0].start_offset) or not _starts_line(text, closing.offset):
                return ()
            indent: str = _line_indent(text, clauses[0].start_offset)
            start: int = closing.offset - len(_line_indent(text, closing.offset))
            return (Edit(start, start, f"{indent}default:{context.eol}"),)
        return ()


class WrapError(Fixer):
    """
        Wrap a thrown or rejected message in an Error (`TSGOOGLE-K11`, `TSGOOGLE-K12`; plan 28, T-24): `throw 'msg'`,
        `Promise.reject('msg')` and `reject('msg')` get `new Error('msg')`. Only a string literal or an untagged
        template is wrapped; refused when `Error` is shadowed by a declaration of the file. Unsafe: a `catch` that
        compares the caught value with a string no longer matches; proven by `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `wrap_error`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "wrap_error"
    description = "Wrap the thrown or rejected message in new Error(...)."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Wrap the string or template at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, MESSAGE_KINDS, line, column):
            parent: TsNode | None = node.parent
            if parent is not None and parent.kind == "tagged_template":
                continue
            if scopes(unit).is_shadowed("Error", node):
                return ()
            return span_proven(context, unit, (Edit(node.start_offset, node.start_offset, "new Error("), Edit(node.end_offset, node.end_offset, ")")))
        return ()


def _line_end(text: str, offset: int) -> int:
    """
        Offset of the line break that ends the line holding an offset (the end of the text on the last line).

        Parameters
        ----------
        text : str
            Text of the file.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset.
    """
    position: int = offset
    while position < len(text) and text[position] not in "\r\n":
        position += 1
    return position


def _statement_removal(unit: TypeScriptUnit, text: str, node: TsNode) -> Edit | None:
    """
        Edit that removes a statement of a statement list: its whole line when it stands alone on it, else the
        statement and the spaces after it (before it at the end of a line). None when a comment sits inside it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        text : str
            Text of the file.
        node : TsNode
            The statement.

        Returns
        ----------
        Edit | None
            The edit, or None.
    """
    if node.first is None or node.last is None:
        return None
    if any(token.kind in ("comment", "jsdoc") for token in unit.tokens[node.first.index:node.last.index + 1]):
        return None
    start: int = node.start_offset
    end: int = node.end_offset
    line_end: int = _line_end(text, end)
    if _starts_line(text, start) and not text[end:line_end].strip(" \t"):
        line_start: int = start - len(_line_indent(text, start))
        following: int = line_end + (2 if text.startswith("\r\n", line_end) else 1 if line_end < len(text) else 0)
        return Edit(line_start, following, "")
    after: int = end
    while after < len(text) and text[after] in " \t":
        after += 1
    if after == line_end:
        before: int = start
        while before > 0 and text[before - 1] in " \t":
            before -= 1
        return Edit(before, end, "")
    return Edit(start, after, "")


class RemoveStatement(Fixer):
    """
        Remove a `debugger` statement (`TSGOOGLE-X10`; plan 28, T-28): with its line when it stands alone on it; as the
        whole body of an `if`, an `else`, a loop or a label it becomes `{}`. Refused when a comment sits inside the
        statement. Unsafe: it changes the tokens; proven by `TypeScriptVerifier.span_proof` (the statements around it
        parse as before, semicolon insertion included).
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_statement`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_statement"
    description = "Remove the statement."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the statement at the diagnostic, or replace it by `{}` where a statement is required.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        text: str = context.source.text
        for node in _at(unit, REMOVABLE_STATEMENTS, line, column):
            parent: TsNode | None = node.parent
            if parent is None or (node.first is not None and node.last is not None
                                  and any(token.kind in ("comment", "jsdoc") for token in unit.tokens[node.first.index:node.last.index + 1])):
                return ()
            if parent.kind in STATEMENT_LIST_KINDS:
                edit: Edit | None = _statement_removal(unit, text, node)
                return span_proven(context, unit, (edit,)) if edit is not None else ()
            return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, "{}"),))
        return ()


# ---------------------------------------------------------------------------
# Expressions and declarations (plan 28, M4)
# ---------------------------------------------------------------------------

def _comments_in(unit: TypeScriptUnit, node: TsNode) -> bool:
    """
        Whether a comment sits inside a node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True when one does.
    """
    if node.first is None or node.last is None:
        return False
    return any(token.kind in COMMENT_KINDS for token in unit.tokens[node.first.index:node.last.index + 1])


def _text(unit: TypeScriptUnit, node: TsNode) -> str:
    """
        Source text of a node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        str
            The text.
    """
    return unit.source.text[node.start_offset:node.end_offset]


def _shadowed(unit: TypeScriptUnit, name: str, node: TsNode) -> bool:
    """
        Whether a global name is declared by the file where a node stands.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        name : str
            The global name (`Array`, `String`...).
        node : TsNode
            Where the name is used.

        Returns
        ----------
        bool
            True when a declaration of the file hides the global.
    """
    return scopes(unit).is_shadowed(name, node)


def _arguments(node: TsNode) -> list[Any]:
    """
        Arguments of a call or `new` expression.

        Parameters
        ----------
        node : TsNode
            The call.

        Returns
        ----------
        list[Any]
            The argument nodes.
    """
    return list(node.fields.get("arguments", ()) or ())


def _statement_start(node: TsNode) -> bool:
    """
        Whether an expression starts an expression statement or is the concise body of an arrow function, where a
        `{` would open a block.

        Parameters
        ----------
        node : TsNode
            The expression.

        Returns
        ----------
        bool
            True when it does.
    """
    current: TsNode = node
    while current.parent is not None and current.parent.start_offset == current.start_offset and current.parent.kind not in ("expression_statement", "arrow_function"):
        current = current.parent
    parent: TsNode | None = current.parent
    if parent is None:
        return False
    if parent.kind == "expression_statement":
        return parent.start_offset == current.start_offset
    return parent.kind == "arrow_function" and parent.fields.get("body") is current


class SpreadCall(Fixer):
    """
        Pass an array of arguments with the spread syntax (`TSGOOGLE-F15`; plan 28, T-18): `f.apply(null, args)` and
        `f.apply(undefined, args)` become `f(...args)`, and `obj.m.apply(obj, args)` becomes `obj.m(...args)` when
        `obj` is the same plain identifier or `this`. Only for an `args` that is an array literal or `arguments`.
        Refused for another `thisArg`, an optional call, a callee that may have its own `apply` (anything but a plain
        name or member path), and a comment in the call. Unsafe: `f.apply` may be shadowed by an own `apply` of `f`;
        proven by `TypeScriptVerifier.span_proof`. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `spread_call`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "spread_call"
    description = "Call the function with the spread syntax instead of apply()."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the `apply` call at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in reversed(_at(unit, ("call",), line, column)):
            callee: Any = node.fields.get("callee")
            arguments: list[Any] = _arguments(node)
            if not isinstance(callee, TsNode) or callee.kind != "member_access" or callee.fields.get("member") != "apply" or len(arguments) != 2:
                continue
            if node.fields.get("optional") or callee.fields.get("optional") or node.fields.get("type_arguments") or _comments_in(unit, node):
                return ()
            function: Any = callee.fields.get("object")
            receiver: Any = unwrap(arguments[0])
            values: Any = unwrap(arguments[1])
            if not isinstance(function, TsNode) or not isinstance(receiver, TsNode) or not isinstance(values, TsNode) or not _plain_path(function):
                return ()
            if not (values.kind == "array_literal" or (values.kind == "identifier" and values.name == "arguments")):
                return ()
            if receiver.kind in ("null", "identifier") and (receiver.kind == "null" or receiver.name == "undefined"):
                if receiver.kind == "identifier" and _shadowed(unit, "undefined", receiver):
                    return ()
            else:
                owner: Any = function.fields.get("object") if function.kind == "member_access" else None
                if not isinstance(owner, TsNode) or owner.kind not in ("identifier", "this") or _text(unit, owner) != _text(unit, receiver):
                    return ()
            replacement: str = _text(unit, function) + "(..." + _text(unit, values) + ")"
            return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, replacement),), node)
        return ()


def _plain_path(node: TsNode) -> bool:
    """
        Whether an expression is a plain name or a member path of names (`f`, `obj.m`, `this.a.b`).

        Parameters
        ----------
        node : TsNode
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    current: Any = node
    while isinstance(current, TsNode) and current.kind == "member_access" and not current.fields.get("optional"):
        current = current.fields.get("object")
    return isinstance(current, TsNode) and current.kind in ("identifier", "this")


class ExplicitCoercion(Fixer):
    """
        Write a coercion explicitly (`TSGOOGLE-P7`, `TSGOOGLE-P9`; plan 28, T-21): `'' + x` and `x + ''` become
        `String(x)`, `x += ''` becomes `x = String(x)` for a plain name `x`, and `+x` becomes `Number(x)`. Refused when
        `String` or `Number` is declared by the file, and for a comment in the expression. Unsafe: `'' + x` converts
        an object with the `default` hint (`valueOf` first, a `Date` as a string), `'' + symbol` throws where
        `String(symbol)` does not, and `+1n` throws where `Number(1n)` does not; proven by
        `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explicit_coercion`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "explicit_coercion"
    description = "Write the coercion with String() or Number()."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the coercion at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in reversed(_at(unit, ("binary", "assignment", "unary"), line, column)):
            if _comments_in(unit, node):
                return ()
            replacement: str | None = self._replacement(unit, node)
            if replacement is not None:
                name: str = "Number" if node.kind == "unary" else "String"
                if _shadowed(unit, name, node):
                    return ()
                return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, replacement),), node)
        return ()

    @staticmethod
    def _replacement(unit: TypeScriptUnit, node: TsNode) -> str | None:
        """
            Explicit form of a coercion node.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            node : TsNode
                A `binary`, `assignment` or `unary` node.

            Returns
            ----------
            str | None
                The replacement, or None when the node is not a coercion the fixer rewrites.
        """
        if node.kind == "unary":
            argument: Any = node.fields.get("argument")
            if node.fields.get("operator") != "+" or not isinstance(argument, TsNode):
                return None
            return f"Number({_text(unit, argument)})"
        left: Any = node.fields.get("left")
        right: Any = node.fields.get("right")
        if not isinstance(left, TsNode) or not isinstance(right, TsNode):
            return None
        if node.kind == "assignment":
            if node.fields.get("operator") != "+=" or not _empty_string(right) or left.kind != "identifier":
                return None
            return f"{_text(unit, left)} = String({_text(unit, left)})"
        if node.fields.get("operator") != "+":
            return None
        if _empty_string(right):
            return f"String({_text(unit, left)})"
        if _empty_string(left):
            return f"String({_text(unit, right)})"
        return None


def _empty_string(node: Any) -> bool:
    """
        Whether an expression is the empty string literal (`''` or `""`).

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    return isinstance(node, TsNode) and node.kind == "string" and node.first is not None and node.first.text in ("''", '""')


def _chain(node: TsNode) -> list[TsNode]:
    """
        Operands of a left-nested `+` chain, in order (`a + b + c` gives a, b, c; operands in parentheses stay whole).

        Parameters
        ----------
        node : TsNode
            The outermost `+` binary.

        Returns
        ----------
        list[TsNode]
            The operands.
    """
    operands: list[TsNode] = []
    current: Any = node
    while isinstance(current, TsNode) and current.kind == "binary" and current.fields.get("operator") == "+":
        operands.append(current.fields.get("right"))
        current = current.fields.get("left")
    operands.append(current)
    return list(reversed(operands))


def _template_text(unit: TypeScriptUnit, operand: TsNode) -> str | None:
    """
        Text an operand of a `+` chain takes in a template literal: the raw content of a string literal (its quote
        escapes kept, backticks and `${` escaped), the content of an untagged template, else `${operand}`.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        operand : TsNode
            The operand.

        Returns
        ----------
        str | None
            The text, or None for a string the fixer cannot move (a line continuation).
    """
    written: str = _text(unit, operand)
    if operand.kind == "string":
        content: str = written[1:-1]
        if "\\\n" in content or "\\\r" in content:
            return None
        result: list[str] = []
        index: int = 0
        while index < len(content):
            char: str = content[index]
            if char == "\\" and index + 1 < len(content):
                result.append(content[index:index + 2])
                index += 2
                continue
            if char == "`":
                result.append("\\`")
            elif char == "$" and content[index + 1:index + 2] == "{":
                result.append("\\$")
            else:
                result.append(char)
            index += 1
        return "".join(result)
    if operand.kind == "template_literal":
        return written[1:-1]
    inner: Any = operand
    while isinstance(inner, TsNode) and inner.kind == "parenthesized" and isinstance(inner.fields.get("expression"), TsNode):
        inner = inner.fields.get("expression")
    return "${" + _text(unit, inner) + "}"


class ConcatToTemplate(Fixer):
    """
        Write a `+` chain of string literals and values as a template literal (`TSGOOGLE-P3`; plan 28, T-22):
        `'Hello ' + name + '!'` becomes `` `Hello ${name}!` ``; string literals keep their escapes, backticks and `${`
        are escaped, untagged templates are merged, other operands become substitutions. Refused when neither of the
        first two operands is a string (`1 + 2 + 'a'` adds first), for a chain over several lines, a comment in the
        chain, and a string with a line continuation. Unsafe: an object operand is converted with the `string` hint
        instead of `default`; proven by `TypeScriptVerifier.span_proof`. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `concat_to_template`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "concat_to_template"
    description = "Write the concatenation as a template literal."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the chain at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, ("binary",), line, column):
            parent: TsNode | None = node.parent
            if node.fields.get("operator") != "+" or (parent is not None and parent.kind == "binary" and parent.fields.get("operator") == "+"):
                continue
            written: str = _text(unit, node)
            if "\n" in written or "\r" in written or _comments_in(unit, node):
                return ()
            operands: list[TsNode] = _chain(node)
            if not any(isinstance(item, TsNode) and item.kind in TEMPLATE_PART_KINDS for item in operands[:2]):
                return ()
            parts: list[str] = []
            for operand in operands:
                part: str | None = _template_text(unit, operand) if isinstance(operand, TsNode) else None
                if part is None:
                    return ()
                parts.append(part)
            return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, "`" + "".join(parts) + "`"),), node)
        return ()


class PlainEnum(Fixer):
    """
        Make a `const enum` a plain enum (`TSGOOGLE-X9`; plan 28, T-27): `const enum E {...}` becomes `enum E {...}`
        (also under `export`). Refused for `declare const enum` (ambient) and a comment after `const`. Unsafe:
        without `preserveConstEnums` an object is now emitted and the members are no longer inlined; proven by
        `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `plain_enum`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "plain_enum"
    description = "Remove const from the enum declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the `const` of the enum at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in unit.nodes("enum_declaration"):
            if not node.fields.get("const") or node.first is None or node.last is None:
                continue
            keyword: TsToken | None = next((token for token in unit.tokens[node.first.index:node.last.index + 1] if token.text == "const" and token.is_significant), None)
            if keyword is None or ((node.line, node.column) != (line, column) and (keyword.line, keyword.column) != (line, column)):
                continue
            if node.fields.get("ambient"):
                return ()
            following: TsToken | None = unit.tokens[keyword.index + 1] if keyword.index + 1 < len(unit.tokens) else None
            if following is None or following.kind != "whitespace":
                return ()
            after: TsToken | None = unit.tokens[following.index + 1] if following.index + 1 < len(unit.tokens) else None
            if after is None or after.text != "enum":
                return ()
            return span_proven(context, unit, (Edit(keyword.offset, after.offset, ""),), node)
        return ()


class AssertionToAnnotation(Fixer):
    """
        Give an object literal its type with an annotation, not an assertion (`TSGOOGLE-X4`; plan 28, T-29):
        `const x = {...} as Foo;` and `const x = <Foo>{...};` become `const x: Foo = {...};`. Only for the initializer
        of a declarator with a plain name and no annotation; refused for a return value, an argument and any other
        place, `as const` (allowed by the guide), and a comment in the declarator. Unsafe: the excess-property check
        now applies and may report errors the assertion hid (a compile error only); proven by
        `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `assertion_to_annotation`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "assertion_to_annotation"
    description = "Annotate the variable instead of asserting the object literal."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the asserted type of the literal at the diagnostic to the variable.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for literal in _at(unit, ("object_literal",), line, column):
            assertion: TsNode | None = literal.parent
            declarator: TsNode | None = assertion.parent if assertion is not None else None
            if assertion is None or declarator is None or assertion.kind not in ("as_expression", "type_assertion") or assertion.fields.get("const"):
                return ()
            kind: Any = assertion.fields.get("type")
            name: Any = declarator.fields.get("binding")
            if declarator.kind != "variable_declarator" or declarator.fields.get("initializer") is not assertion or declarator.fields.get("type") is not None:
                return ()
            if not isinstance(name, TsNode) or name.kind != "identifier" or not isinstance(kind, TsNode) or _comments_in(unit, declarator):
                return ()
            annotation: Edit = Edit(name.end_offset, name.end_offset, ": " + _text(unit, kind))
            if assertion.kind == "as_expression":
                removal: Edit = Edit(literal.end_offset, assertion.end_offset, "")
            else:
                removal = Edit(assertion.start_offset, literal.start_offset, "")
            return span_proven(context, unit, (annotation, removal), declarator)
        return ()


class DropNew(Fixer):
    """
        Call a primitive wrapper without `new` (`TSGOOGLE-X7`; plan 28, T-30): `new String(x)`, `new Number(x)` and
        `new Boolean(x)` become `String(x)`, `Number(x)` and `Boolean(x)`. Refused without parentheses (`new String`),
        with type arguments, for a name declared by the file, and for a comment after `new`. Unsafe: `typeof` gives the
        primitive type instead of `object`, identity comparisons and properties set on the value change; proven by
        `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `drop_new`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "drop_new"
    description = "Call the wrapper function without new to get a primitive value."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the `new` at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, ("new_expression",), line, column):
            callee: Any = node.fields.get("callee")
            if not isinstance(callee, TsNode) or callee.kind != "identifier" or callee.name not in WRAPPER_NAMES or callee.first is None or node.first is None:
                return ()
            if not node.fields.get("has_arguments") or node.fields.get("type_arguments") or _shadowed(unit, str(callee.name), callee):
                return ()
            if any(token.kind in COMMENT_KINDS for token in unit.tokens[node.first.index:callee.first.index]):
                return ()
            return span_proven(context, unit, (Edit(node.start_offset, callee.start_offset, ""),), node)
        return ()


def _element_type(unit: TypeScriptUnit, node: TsNode) -> str:
    """
        Text of a type as the element type of an array type (`T[]`), in parentheses when its operators bind looser.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The type.

        Returns
        ----------
        str
            The text.
    """
    written: str = _text(unit, node)
    return written if node.kind in ELEMENT_TYPE_KINDS else f"({written})"


class ConstructorToLiteral(Fixer):
    """
        Write an array or object literal instead of the `Array` or `Object` constructor (`TSGOOGLE-V5`,
        `TSGOOGLE-V10`; plan 28, T-31): `new Array()` and `Array()` become `[]`, `Array(a, b)` becomes `[a, b]`,
        `const x = new Array<T>()` becomes `const x: T[] = []`, `new Object()` and `Object()` become `{}` (`({})` as a
        statement or a concise arrow body). Refused for `Array(n)` with one argument (a sized array), a spread argument,
        `Object(x)` with an argument, type arguments anywhere but the initializer of a declarator with a plain name and
        no annotation, a name declared by the file, and a comment in the expression. Unsafe: the type of an empty
        literal is inferred differently; proven by `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `constructor_to_literal`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "constructor_to_literal"
    description = "Write an array or object literal instead of the constructor."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the constructor call at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in _at(unit, ("new_expression", "call"), line, column):
            callee: Any = node.fields.get("callee")
            if not isinstance(callee, TsNode) or callee.kind != "identifier" or callee.name not in ("Array", "Object"):
                continue
            if _shadowed(unit, str(callee.name), callee) or _comments_in(unit, node) or node.fields.get("optional"):
                return ()
            arguments: list[Any] = _arguments(node)
            if any(not isinstance(argument, TsNode) or argument.kind == "spread" for argument in arguments):
                return ()
            if callee.name == "Object":
                if arguments or node.fields.get("type_arguments"):
                    return ()
                literal: str = "({})" if _statement_start(node) else "{}"
                return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, literal),), node)
            if len(arguments) == 1:
                return ()
            edits: list[Edit] = [Edit(node.start_offset, node.end_offset, "[" + ", ".join(_text(unit, argument) for argument in arguments) + "]")]
            types: tuple[Any, ...] = tuple(node.fields.get("type_arguments", ()) or ())
            if types:
                declarator: TsNode | None = node.parent
                name: Any = declarator.fields.get("binding") if declarator is not None else None
                if len(types) != 1 or not isinstance(types[0], TsNode) or declarator is None or declarator.kind != "variable_declarator" \
                        or declarator.fields.get("initializer") is not node or declarator.fields.get("type") is not None \
                        or not isinstance(name, TsNode) or name.kind != "identifier":
                    return ()
                edits.insert(0, Edit(name.end_offset, name.end_offset, ": " + _element_type(unit, types[0]) + "[]"))
                return span_proven(context, unit, tuple(edits), declarator)
            return span_proven(context, unit, tuple(edits), node)
        return ()


class OmitDestructured(Fixer):
    """
        Leave out an unused element of an array destructuring (`TSGOOGLE-V6`; plan 28, T-32): `const [a, b] = x` with
        `a` never used becomes `const [, b] = x`, and an unused last element is dropped with its comma
        (`const [a, b] = x` with `b` unused becomes `const [a] = x`). Refused for a binding that is written or read,
        an element with a default (its side effects), a rest element, a nested pattern, and a comment in the edited
        text. Unsafe: the iterator is no longer read up to a dropped last element; proven by
        `TypeScriptVerifier.bindings_proof` (every reference keeps its binding, only the element tokens are gone).
        (Fixer)

        Attributes
        ----------
        kind : str
            `omit_destructured`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "omit_destructured"
    description = "Omit the unused element of the destructuring."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the element at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for element in _at(unit, ("binding_element",), line, column):
            pattern: TsNode | None = element.parent
            target: Any = element.fields.get("target")
            if pattern is None or pattern.kind != "binding_pattern" or pattern.fields.get("shape") != "array" or not isinstance(target, TsNode) \
                    or target.kind != "identifier" or element.fields.get("initializer") is not None or element.fields.get("rest") or element.last is None:
                return ()
            binding: Any = scopes(unit).binding_of(target)
            if binding is None or binding.references or binding.exported or _comments_in(unit, pattern):
                return ()
            following: TsToken | None = _next_significant_token(unit, element.last.index + 1)
            if following is None:
                return ()
            if following.text == ",":
                closing: TsToken | None = _next_significant_token(unit, following.index + 1)
                if closing is not None and closing.text == "]":
                    edit: Edit | None = self._last(unit, element, following.end_offset)
                else:
                    edit = Edit(element.start_offset, element.end_offset, "")
            elif following.text == "]":
                edit = self._last(unit, element, element.end_offset)
            else:
                return ()
            if edit is None:
                return ()
            return removal_proven(context, unit, (edit,), frozenset({str(target.name), ","}))
        return ()

    @staticmethod
    def _last(unit: TypeScriptUnit, element: TsNode, end: int) -> Edit | None:
        """
            Edit that drops the last element of a pattern with the comma before it, and the holes before it (an array
            pattern does not end with a hole); None when no element would be left.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            element : TsNode
                The element.
            end : int
                End of the removed text (after a trailing comma, if any).

            Returns
            ----------
            Edit | None
                The edit, or None.
        """
        if element.first is None:
            return None
        previous: TsToken | None = _previous_significant(unit, element.first)
        while previous is not None and previous.text == ",":
            previous = _previous_significant(unit, previous)
        if previous is None or previous.text == "[":
            return None
        return Edit(previous.end_offset, end, "")


def _next_significant_token(unit: TypeScriptUnit, index: int) -> TsToken | None:
    """
        The first significant token at or after a token index.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        index : int
            Token index.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    while index < len(unit.tokens):
        if unit.tokens[index].is_significant:
            return unit.tokens[index]
        index += 1
    return None


# ---------------------------------------------------------------------------
# Number parsing, error options, switch order and for...in (plan 28, M6)
# ---------------------------------------------------------------------------

# Callees `number_parse` replaces by `Number(s)` with one argument (plan 28, T-23).
FLOAT_PARSERS: frozenset[str] = frozenset({"parseFloat", "Number.parseFloat"})

# Callees `number_parse` replaces by `Number(s)` when the radix is the literal 10.
INT_PARSERS: frozenset[str] = frozenset({"parseInt", "Number.parseInt"})

# Text of the decimal radix argument of `parseInt`.
DECIMAL_RADIX: str = "10"

# Binding kinds of a value `error_cause` accepts as an error by itself: the parameter of a `catch` clause.
CAUGHT_KINDS: frozenset[str] = frozenset({"catch"})

# Suffix of the type names `error_cause` accepts as an error (`Error`, `TypeError`, `HttpError`).
ERROR_TYPE_SUFFIX: str = "Error"

# Type names of an array `for_in_to_keys` refuses to iterate by keys (`TSGOOGLE-K6` reports them).
ARRAY_TYPE_NAMES: frozenset[str] = frozenset({"Array", "ReadonlyArray"})


def _arguments_comment_free(unit: TypeScriptUnit, node: TsNode) -> bool:
    """
        Whether a call has neither a comment nor a spread argument.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The call.

        Returns
        ----------
        bool
            True when it has none.
    """
    return not _comments_in(unit, node) and not any(isinstance(item, TsNode) and item.kind == "spread" for item in _arguments(node))


class NumberParse(Fixer):
    """
        Parse a decimal number with `Number` (`TSGOOGLE-P10`, `TSGOOGLE-P11`; plan 28, T-23): `parseFloat(s)`,
        `Number.parseFloat(s)`, `parseInt(s, 10)` and `Number.parseInt(s, 10)` become `Number(s)`. Refused for
        `parseInt` with another radix or without one (the argument may be hexadecimal), an argument count other than
        one (two for `parseInt`), a spread argument, an optional call, type arguments, a comment in the call and a
        shadowed `parseFloat`, `parseInt` or `Number`. Unsafe: the result changes by design for a trailing text
        (`'12px'` gives `NaN`) and the empty string (`0`); proven by `TypeScriptVerifier.span_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `number_parse`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "number_parse"
    description = "Parse the number with Number()."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the parsing call at the diagnostic by `Number(...)`.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        model: Any = scopes(unit)
        for node in reversed(_at(unit, ("call",), line, column)):
            name: str = global_root(model, node.fields.get("callee"))
            if name not in FLOAT_PARSERS and name not in INT_PARSERS:
                continue
            arguments: list[Any] = _arguments(node)
            if node.fields.get("optional") or node.fields.get("type_arguments") or not _arguments_comment_free(unit, node) or _shadowed(unit, "Number", node):
                return ()
            if len(arguments) != (1 if name in FLOAT_PARSERS else 2):
                return ()
            if name in INT_PARSERS:
                radix: Any = unwrap(arguments[1])
                if not isinstance(radix, TsNode) or radix.kind != "number" or _text(unit, radix) != DECIMAL_RADIX:
                    return ()
            replacement: str = "Number(" + _text(unit, arguments[0]) + ")"
            return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, replacement),), node)
        return ()


def _known_error(unit: TypeScriptUnit, model: Any, node: TsNode) -> bool:
    """
        Whether an identifier is known to hold an error: the parameter of a `catch` clause, or a parameter or `const`
        whose type annotation names an `...Error` type, or a `const` initialised with `new` of a built-in error class.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : Any
            Scopes of the file.
        node : TsNode
            The identifier.

        Returns
        ----------
        bool
            True when it is.
    """
    reference: Any = model.reference_of(node)
    binding: Any = reference.binding if reference is not None else None
    if binding is None:
        return False
    if binding.kind in CAUGHT_KINDS:
        return True
    if binding.kind not in ("parameter", "const") or model.is_reassigned(binding):
        return False
    declaration: Any = binding.declaration
    annotation: Any = declaration.fields.get("type") if isinstance(declaration, TsNode) else None
    if isinstance(annotation, TsNode) and annotation.kind == "type_reference" and str(annotation.name or "").endswith(ERROR_TYPE_SUFFIX) \
            and not annotation.fields.get("type_arguments"):
        return True
    value: Any = unwrap(declaration.fields.get("initializer")) if isinstance(declaration, TsNode) and declaration.kind == "variable_declarator" else None
    return isinstance(value, TsNode) and value.kind == "new_expression" and bool(error_class_call(model, value, unit, None, False))


class ErrorCause(Fixer):
    """
        Give the cause of an error in its options (`TSGOOGLE-K16`; plan 28, T-25): `new Error('m', e)` becomes
        `new Error('m', {cause: e})`. Only for a built-in error class (`AggregateError` takes its options third) and
        an identifier known to hold an error (`_known_error`: a `catch` parameter, an `...Error` annotation, a `new`
        error). Refused for a member expression or any other value, a project error class, a spread or a comment in
        the call. Unsafe: the value is no longer passed where the class took it; proven by
        `TypeScriptVerifier.span_proof`. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `error_cause`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "error_cause"
    description = "Pass the cause of the error in its options object."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Wrap the options argument at the diagnostic in `{cause: ...}`.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        model: Any = scopes(unit)
        for node in _at(unit, ("identifier",), line, column):
            argument: TsNode = node
            while argument.parent is not None and argument.parent.kind in ("parenthesized", "non_null", "as_expression", "type_assertion", "satisfies_expression"):
                argument = argument.parent
            call: TsNode | None = argument.parent
            if call is None or call.kind not in ("new_expression", "call"):
                continue
            name: str = error_class_call(model, call, unit, None, False)
            arguments: list[Any] = _arguments(call)
            if not name or name in NO_OPTIONS or argument not in arguments or arguments.index(argument) != OPTIONS_INDEX.get(name, 1):
                return ()
            if not _arguments_comment_free(unit, call) or argument is not node or not _known_error(unit, model, node):
                return ()
            edit: Edit = Edit(node.start_offset, node.end_offset, "{cause: " + _text(unit, node) + "}")
            return span_proven(context, unit, (edit,), call)
        return ()


def _line_start(text: str, offset: int) -> int:
    """
        Offset of the start of the line holding an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset of the first character of the line.
    """
    return max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1


def _attached_start(unit: TypeScriptUnit, node: TsNode) -> int:
    """
        Start of the line of a clause, or of the comment lines right above it that have its indentation (they belong
        to it).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The clause.

        Returns
        ----------
        int
            The offset.
    """
    text: str = unit.source.text
    indent: str = _line_indent(text, node.start_offset)
    start: int = _line_start(text, node.start_offset)
    index: int = node.first.index - 1 if node.first is not None else -1
    while index >= 0:
        token: TsToken = unit.tokens[index]
        if token.kind in ("whitespace", "newline"):
            index -= 1
            continue
        if token.kind not in COMMENT_KINDS or not _starts_line(text, token.offset) or _line_indent(text, token.offset) != indent:
            break
        start = _line_start(text, token.offset)
        index -= 1
    return start


class MoveDefaultLast(Fixer):
    """
        Move the `default` clause to the end of its switch (`TSGOOGLE-K18`; plan 28, T-26), with the comment lines
        above it that have its indentation, before the closing `}`. Refused when the default clause has no statement
        (it shares a group with the next clause) or can complete normally (it falls through into the next group), when
        the clause before it can complete normally or is empty (it falls into the default), when the last clause is
        empty or can complete normally (it would fall into the moved default), and when a clause or the `}` does not
        start its line. Unsafe: the order of the case tests changes (a `case` expression with side effects now runs
        before the default is chosen); proven by `TypeScriptVerifier.span_proof` on the switch.
        (Fixer)

        Attributes
        ----------
        kind : str
            `move_default_last`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "move_default_last"
    description = "Move the default clause to the end of the switch."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the default clause at the diagnostic last.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        text: str = unit.source.text
        for clause in _at(unit, ("default",), line, column):
            switch: TsNode | None = clause.parent
            closing: Any = switch.fields.get("close") if switch is not None else None
            if switch is None or switch.kind != "switch" or not isinstance(closing, TsToken) or closing.text != "}":
                return ()
            clauses: list[TsNode] = [child for child in switch.children if child.kind in ("case", "default")]
            index: int = clauses.index(clause)
            own: list[TsNode] = _clause_statements(clause)
            last: list[TsNode] = _clause_statements(clauses[-1])
            if index == len(clauses) - 1 or not own or not _terminates(own[-1]) or not last or not _terminates(last[-1]):
                return ()
            if index > 0:
                previous: list[TsNode] = _clause_statements(clauses[index - 1])
                if not previous or not _terminates(previous[-1]):
                    return ()
            following: TsNode = clauses[index + 1]
            if not all(_starts_line(text, offset) for offset in (clause.start_offset, following.start_offset, closing.offset)):
                return ()
            start: int = _attached_start(unit, clause)
            end: int = _attached_start(unit, following)
            target: int = _line_start(text, closing.offset)
            moved: str = text[start:end]
            if not moved.endswith(("\n", "\r")) or target < end:
                return ()
            return span_proven(context, unit, (Edit(start, end, ""), Edit(target, target, moved)), switch)
        return ()


def _array_value(model: Any, node: Any) -> bool:
    """
        Whether an expression is known to be an array: an array literal, or a name declared with an array type
        (`T[]`, `Array<T>`, `ReadonlyArray<T>`, a tuple) or initialised with an array literal.

        Parameters
        ----------
        model : Any
            Scopes of the file.
        node : Any
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    value: Any = unwrap(node)
    if not isinstance(value, TsNode):
        return False
    if value.kind == "array_literal":
        return True
    if value.kind != "identifier":
        return False
    reference: Any = model.reference_of(value)
    declaration: Any = reference.binding.declaration if reference is not None and reference.binding is not None else None
    if not isinstance(declaration, TsNode):
        return False
    annotation: Any = declaration.fields.get("type")
    if isinstance(annotation, TsNode):
        if annotation.kind == "type_operator":
            annotation = next((child for child in annotation.children if isinstance(child, TsNode)), annotation)
        if annotation.kind in ("array_type", "tuple_type") or (annotation.kind == "type_reference" and annotation.name in ARRAY_TYPE_NAMES):
            return True
    initializer: Any = unwrap(declaration.fields.get("initializer"))
    return isinstance(initializer, TsNode) and initializer.kind == "array_literal"


class ForInToKeys(Fixer):
    """
        Iterate the own keys of an object (`TSGOOGLE-V11`, `TSCORE-G1`; plan 28, T-36): `for (const k in obj)`
        becomes `for (const k of Object.keys(obj))`; a `hasOwnProperty` guard in the body is kept. Refused for a
        `let`, `var` or bare loop head, a pattern, a comma expression, a value known to be an array (`TSGOOGLE-K6`),
        a shadowed `Object` and a comment in the loop head. Unsafe: inherited enumerable properties are no longer
        visited (intended) and `Object.keys(null)` throws where the loop did nothing; proven by
        `TypeScriptVerifier.span_proof` on the loop.
        (Fixer)

        Attributes
        ----------
        kind : str
            `for_in_to_keys`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "for_in_to_keys"
    description = "Iterate Object.keys() with for...of."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the `for...in` loop at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        model: Any = scopes(unit)
        for node in _at(unit, ("for_in_statement",), line, column):
            left: Any = node.fields.get("left")
            right: Any = node.fields.get("right")
            if not isinstance(left, TsNode) or left.kind != "variable_statement" or left.fields.get("keyword") != "const" or not isinstance(right, TsNode):
                return ()
            declarators: list[TsNode] = [child for child in left.children if child.kind == "variable_declarator"]
            binding: Any = declarators[0].fields.get("binding") if len(declarators) == 1 else None
            if not isinstance(binding, TsNode) or binding.kind != "identifier" or unwrap(right).kind == "comma" or _array_value(model, right):
                return ()
            if _shadowed(unit, "Object", node) or left.last is None or right.last is None:
                return ()
            keyword: TsToken | None = _next_significant_token(unit, left.last.index + 1)
            if keyword is None or keyword.text != "in" or any(token.kind in COMMENT_KINDS for token in unit.tokens[left.first.index:right.last.index + 1]):
                return ()
            edits: tuple[Edit, ...] = (Edit(keyword.offset, keyword.offset + len(keyword.text), "of"), Edit(right.start_offset, right.start_offset, "Object.keys("),
                                       Edit(right.end_offset, right.end_offset, ")"))
            return span_proven(context, unit, edits, node)
        return ()


# Fixer instances of this family: safe ones first.
FIXERS: tuple[Fixer, ...] = (SplitBlockLine(), Parens(), AddBraces(), AddSwitchDefault(), StrictEquality(), ErrorNew(), RemoveDoubleNegation(), WrapError(),
                             RemoveStatement(), SpreadCall(), ExplicitCoercion(), ConcatToTemplate(), PlainEnum(), AssertionToAnnotation(), DropNew(),
                             ConstructorToLiteral(), OmitDestructured(), NumberParse(), ErrorCause(), MoveDefaultLast(), ForInToKeys())
