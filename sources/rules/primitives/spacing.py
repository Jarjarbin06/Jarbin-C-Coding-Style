from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import BEFORE_COMMENT, LINE_BREAK_KINDS, LINE_END, LINE_START
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.rules.primitives.layout import gap_after, gap_before, next_code


# Token classes checked by `spacing` (plan 03, section 6.4).
SPACING_CLASSES: tuple[str, ...] = (
    "comma", "semicolon", "for_semicolon", "keyword", "else", "call_paren", "unary_operator",
    "binary_operator", "ternary_operator", "separator", "tab_separator", "pointer_star",
    "space_before_paren", "operator_break",
)

# Keywords that take an argument and must be followed by a space when they have one.
ARGUMENT_KEYWORDS: frozenset[str] = frozenset({"if", "while", "for", "switch", "case", "return", "goto"})

# Unary operators whose operand must be attached (the pointer `*` belongs to the pointer_star class).
ATTACHED_UNARY_OPERATORS: frozenset[str] = frozenset({"!", "~", "-", "+", "&"})

# Accepted whitespace on each side of a binary or ternary operator.
OPERATOR_BEFORE: frozenset[str] = frozenset({" ", LINE_START})

# Accepted whitespace after a binary or ternary operator, or a comma.
OPERATOR_AFTER: frozenset[str] = frozenset({" ", LINE_END, BEFORE_COMMENT})


def _finding(unit: CUnit, token: Token, kind: str) -> Finding:
    """
        Finding located on a token, for one spacing class.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.
        kind : str
            Spacing class that is broken.

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=token.text, value=kind, node_key=(token.index, kind))


class Spacing(Primitive):
    """
        Whitespace around tokens, by token class: commas, semicolons (and the `for` header rule), keywords with
        arguments, `else`, function call/declaration parentheses, unary, binary and ternary operators,
        separators (one space, never a tab), and pointer asterisks (attached to their right, preceded by a space
        unless after `(` or `*`). `space_before_paren` requires one space between a function name and its bracket
        (the opposite of `call_paren`); `operator_break` reports an operator that ends a line (break before it).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "spacing".
    """

    kind = "spacing"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("classes", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=SPACING_CLASSES, description="Token classes checked."),
    )
    default_message = "{code}: bad spacing around '{name}' ({value})"

    def _token_classes(self, unit: CUnit, classes: frozenset[str]) -> Iterator[Finding]:
        """
            Checks that only need tokens: commas, semicolons, keywords, `else` and separators.

            Parameters
            ----------
            unit : CUnit
                The file.
            classes : frozenset[str]
                Enabled classes.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        tokens: tuple[Token, ...] = unit.tokens
        for token in tokens:
            if token.kind is TokenKind.WHITESPACE:
                index: int = token.index
                leading: bool = index == 0 or tokens[index - 1].kind in LINE_BREAK_KINDS
                trailing: bool = index + 1 >= len(tokens) or tokens[index + 1].kind in LINE_BREAK_KINDS
                if leading or trailing:
                    continue
                if "\t" in token.text:
                    if "tab_separator" in classes:
                        yield _finding(unit, token, "tab_separator")
                elif len(token.text) > 1 and "separator" in classes and not token.in_directive and tokens[index + 1].kind is not TokenKind.COMMENT:
                    yield _finding(unit, token, "separator")
                continue
            if token.in_directive or token.is_trivia:
                continue
            if token.kind is TokenKind.PUNCTUATOR and token.text == "," and "comma" in classes:
                if gap_before(unit, token) not in ("", LINE_START) or gap_after(unit, token) not in OPERATOR_AFTER:
                    yield _finding(unit, token, "comma")
            elif token.kind is TokenKind.PUNCTUATOR and token.text == ";" and "semicolon" in classes:
                if gap_before(unit, token) not in ("", LINE_START):
                    yield _finding(unit, token, "semicolon")
            elif token.kind is TokenKind.KEYWORD and token.text in ARGUMENT_KEYWORDS and "keyword" in classes:
                following: Token | None = next_code(unit, token)
                if gap_after(unit, token) == "" and following is not None and following.text not in (";", ":"):
                    yield _finding(unit, token, "keyword")
            elif token.kind is TokenKind.KEYWORD and token.text == "else" and "else" in classes:
                if gap_before(unit, token) not in OPERATOR_BEFORE or gap_after(unit, token) not in OPERATOR_AFTER:
                    yield _finding(unit, token, "else")

    def _syntax_classes(self, unit: CUnit, classes: frozenset[str]) -> Iterator[Finding]:
        """
            Checks that need the syntax tree: `for` semicolons, call/declaration parentheses, operators and
            pointer asterisks.

            Parameters
            ----------
            unit : CUnit
                The file.
            classes : frozenset[str]
                Enabled classes.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        if "for_semicolon" in classes:
            for loop in unit.nodes(NodeKind.FOR_STATEMENT):
                opening: Token = loop.fields["open_paren"]
                closing: Token = loop.fields["close_paren"]
                for token in unit.tokens[opening.index + 1:closing.index]:
                    if token.text == ";" and token.kind is TokenKind.PUNCTUATOR:
                        following: Token = unit.tokens[token.index + 1]
                        if following.text != ";" and gap_after(unit, token) != " ":
                            yield _finding(unit, token, "for_semicolon")
        if "call_paren" in classes:
            for call in unit.nodes(NodeKind.CALL_EXPRESSION):
                opening = call.fields.get("open_paren")
                if opening is not None and not call.fields.get("opaque") and gap_before(unit, opening) != "":
                    yield _finding(unit, opening, "call_paren")
            for declarator in unit.nodes(NodeKind.FUNCTION_DECLARATOR):
                parameters: Node | None = declarator.fields.get("own_parameters")
                name: Token | None = declarator.fields.get("name_token")
                if parameters is None or name is None or declarator.fields.get("nested") is not None:
                    continue
                if gap_before(unit, parameters.first) != "":  # type: ignore[arg-type]
                    yield _finding(unit, parameters.first, "call_paren")  # type: ignore[arg-type]
        if "unary_operator" in classes:
            for node in unit.nodes(NodeKind.UNARY_EXPRESSION, NodeKind.UPDATE_EXPRESSION, NodeKind.SIZEOF_EXPRESSION):
                token = node.fields.get("operator_token") or node.first
                if node.kind is NodeKind.UNARY_EXPRESSION and token.text not in ATTACHED_UNARY_OPERATORS:
                    continue
                if node.kind is NodeKind.UPDATE_EXPRESSION and not node.fields["prefix"]:
                    if gap_before(unit, token) != "":
                        yield _finding(unit, token, "unary_operator")
                    continue
                if node.kind is NodeKind.SIZEOF_EXPRESSION:
                    following = next_code(unit, token)
                    if following is not None and following.text == "(" and gap_after(unit, token) != "":
                        yield _finding(unit, token, "unary_operator")
                    continue
                if gap_after(unit, token) != "":
                    yield _finding(unit, token, "unary_operator")
        if "binary_operator" in classes:
            for node in unit.nodes(NodeKind.BINARY_EXPRESSION, NodeKind.LOGICAL_EXPRESSION, NodeKind.ASSIGNMENT_EXPRESSION, NodeKind.INIT_DECLARATOR):
                token = node.fields["operator_token"]
                if gap_before(unit, token) not in OPERATOR_BEFORE or gap_after(unit, token) not in OPERATOR_AFTER:
                    yield _finding(unit, token, "binary_operator")
        if "ternary_operator" in classes:
            for node in unit.nodes(NodeKind.CONDITIONAL_EXPRESSION):
                for token in (node.fields["question_token"], node.fields["colon_token"]):
                    if gap_before(unit, token) not in OPERATOR_BEFORE or gap_after(unit, token) not in OPERATOR_AFTER:
                        yield _finding(unit, token, "ternary_operator")
        if "pointer_star" in classes:
            stars: list[Token] = [star for node in unit.nodes(NodeKind.DECLARATOR, NodeKind.FUNCTION_DECLARATOR) for star in node.fields.get("star_tokens", ())]
            stars.extend(node.fields["operator_token"] for node in unit.nodes(NodeKind.UNARY_EXPRESSION) if node.fields["operator"] == "*")
            for star in sorted(stars, key=lambda item: item.index):
                previous: Token | None = unit.tokens[star.index - 1] if star.index > 0 else None
                before_ok: bool = (previous is not None and previous.text in ("(", "*")) or gap_before(unit, star) in OPERATOR_BEFORE
                if gap_after(unit, star) != "" or not before_ok:
                    yield _finding(unit, star, "pointer_star")
        if "space_before_paren" in classes:
            for call in unit.nodes(NodeKind.CALL_EXPRESSION):
                opening = call.fields.get("open_paren")
                if opening is not None and not call.fields.get("opaque") and gap_before(unit, opening) != " ":
                    yield _finding(unit, opening, "space_before_paren")
            for declarator in unit.nodes(NodeKind.FUNCTION_DECLARATOR):
                parameters = declarator.fields.get("own_parameters")
                name = declarator.fields.get("name_token")
                if parameters is None or name is None or declarator.fields.get("nested") is not None:
                    continue
                if gap_before(unit, parameters.first) != " ":  # type: ignore[arg-type]
                    yield _finding(unit, parameters.first, "space_before_paren")  # type: ignore[arg-type]
        if "operator_break" in classes:
            operators: list[Token] = [node.fields["operator_token"] for node in unit.nodes(NodeKind.BINARY_EXPRESSION, NodeKind.LOGICAL_EXPRESSION, NodeKind.ASSIGNMENT_EXPRESSION)]
            operators.extend(token for node in unit.nodes(NodeKind.CONDITIONAL_EXPRESSION) for token in (node.fields["question_token"], node.fields["colon_token"]))
            for token in sorted(operators, key=lambda item: item.index):
                if gap_after(unit, token) == LINE_END:
                    yield _finding(unit, token, "operator_break")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the check (see class description).

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        classes: frozenset[str] = frozenset(run.parameters["classes"])
        for unit in run.units():
            found: list[Finding] = list(self._token_classes(unit, classes))
            found.extend(self._syntax_classes(unit, classes))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))
