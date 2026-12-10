from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive


# Items checked by `column_one`.
COLUMN_ONE_ITEMS: tuple[str, ...] = ("function_name", "function_brace", "record_braces", "function_body_openers")

# Record kinds whose braces go in column one (`record_braces`): structures and enumerations.
COLUMN_ONE_RECORDS: tuple[NodeKind, ...] = (NodeKind.STRUCT_SPECIFIER, NodeKind.ENUM_SPECIFIER)

# Kinds whose body hides a record from file scope (a record inside them is not at file scope).
ENCLOSING_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.FUNCTION_DEFINITION, NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER,
    NodeKind.PARAMETER_LIST,
})

# Opening tokens that must not be in column one inside a function body (`function_body_openers`).
BODY_OPENERS: frozenset[str] = frozenset({"{", "(", "["})


def _finding(unit: CUnit, token: Token, item: str, name: str | None = None) -> Finding:
    """
        Finding located on a token, for one item of `column_one`.

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            The token.
        item : str
            The item that is broken.
        name : str | None
            Name of the item (default: the token text).

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=name or token.text, value=item, node_key=(token.index, item))


class ColumnOne(Primitive):
    """
        Tokens that must start in column one, or must not: the name of a defined function (`function_name`), the
        opening bracket of a function body (`function_brace`), the brackets of a file-scope structure or enumeration
        body written on several lines (`record_braces`), and no `{`, `(` or `[` in column one inside a function body
        (`function_body_openers`). Tools that look for a definition start in column one rely on this layout.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "column_one".
    """

    kind = "column_one"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("items", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=COLUMN_ONE_ITEMS, description="What is checked."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' is misplaced ({value})"

    def _functions(self, unit: CUnit, items: frozenset[str]) -> Iterator[Finding]:
        """
            Function names, body brackets and openers inside bodies.

            Parameters
            ----------
            unit : CUnit
                The file.
            items : frozenset[str]
                Enabled items.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for function in unit.functions:
            name_token: Token | None = function.declarator.fields.get("name_token")
            body: Node | None = function.body
            if "function_name" in items and name_token is not None and name_token.column != 1:
                yield _finding(unit, name_token, "function_name")
            if body is None or body.first is None or body.last is None:
                continue
            if "function_brace" in items and body.first.column != 1:
                yield _finding(unit, body.first, "function_brace", function.name)
            if "function_body_openers" in items:
                for token in unit.tokens[body.first.index + 1:body.last.index]:
                    if token.column == 1 and token.kind is TokenKind.PUNCTUATOR and token.text in BODY_OPENERS and not token.in_directive:
                        yield _finding(unit, token, "function_body_openers")

    def _records(self, unit: CUnit) -> Iterator[Finding]:
        """
            Brackets of file-scope structure and enumeration bodies written on several lines.

            Parameters
            ----------
            unit : CUnit
                The file.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for record in unit.nodes(*COLUMN_ONE_RECORDS):
            opening: Token | None = record.fields.get("body_open")
            closing: Token | None = record.fields.get("body_close")
            if opening is None or closing is None or opening.line == closing.line:
                continue
            if any(ancestor.kind in ENCLOSING_KINDS for ancestor in record.ancestors()):
                continue
            for brace in (opening, closing):
                if brace.column != 1:
                    yield _finding(unit, brace, "record_braces", record.name)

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
        items: frozenset[str] = frozenset(run.parameters["items"])
        for unit in run.units():
            found: list[Finding] = list(self._functions(unit, items))
            if "record_braces" in items:
                found.extend(self._records(unit))
            yield from sorted((item for item in found if run.selection.name_matches(item.name)), key=lambda item: (item.line, item.column))
