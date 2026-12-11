from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding


# Type words that make an integer type in a cast.
INTEGER_TYPE_WORDS: frozenset[str] = frozenset({
    "char", "short", "int", "long", "signed", "unsigned", "size_t", "ssize_t", "ptrdiff_t", "off_t",
    "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
})


def _is_pointer(declarator: Node | None) -> bool:
    """
        Whether a declarator declares a pointer or an array.

        Parameters
        ----------
        declarator : Node | None
            A DECLARATOR (or INIT_DECLARATOR) node.

        Returns
        ----------
        bool
            True for a pointer or an array.
    """
    if declarator is None:
        return False
    if declarator.kind is NodeKind.INIT_DECLARATOR:
        declarator = declarator.fields["declarator"]
    return bool(declarator.fields.get("pointer_depth")) or "array" in declarator.fields.get("suffixes", ())


def _pointer_names(unit: CUnit, function: Node | None) -> frozenset[str]:
    """
        Names declared as pointers or arrays at file scope and, inside a function, as its parameters and locals.

        Parameters
        ----------
        unit : CUnit
            The file.
        function : Node | None
            The FUNCTION_DEFINITION around the cast, if any.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    names: set[str] = {variable.name for variable in unit.variables if not variable.local and _is_pointer(variable.node)}
    if function is None:
        return frozenset(names)
    local: set[str] = set()
    for node in function.walk():
        if node.kind is NodeKind.PARAMETER and node.name:
            (names if node.fields.get("pointer_depth") or _is_pointer(node.fields.get("declarator")) else local).add(node.name)
        elif node.kind is NodeKind.DECLARATION:
            for item in node.fields.get("declarators", ()):
                if item.name:
                    (names if _is_pointer(item) else local).add(item.name)
    return frozenset(names - local)


class PointerIntegerCast(Primitive):
    """
        Casts of a pointer to an integer type: the cast type is made of integer type words only (no pointer), and the
        operand is the address of an object (`&x`) or a name declared as a pointer or an array in the function or at
        file scope. Integer types listed in `allowed` (for example `uintptr_t`) are accepted.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "pointer_integer_cast".
    """

    kind = "pointer_integer_cast"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("allowed", ArgumentType.LIST, default=("intptr_t", "uintptr_t"), description="Integer types a pointer may be cast to."),
    )
    default_message = "{code}: pointer '{name}' is cast to an integer"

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
        allowed: frozenset[str] = frozenset(run.parameters["allowed"])
        for unit in run.units():
            for cast in unit.nodes(NodeKind.CAST_EXPRESSION):
                type_name: Node = cast.fields["type"]
                words: list[str] = list(type_name.fields["specifiers"].type_words)
                if not words or type_name.fields.get("pointer_depth") or not set(words) <= INTEGER_TYPE_WORDS or set(words) & allowed:
                    continue
                operand: Node = cast.fields["value"]
                while operand.kind is NodeKind.PARENTHESIZED_EXPRESSION and operand.children:
                    operand = operand.children[0]
                if operand.kind is NodeKind.UNARY_EXPRESSION and operand.fields.get("operator") == "&":
                    yield node_finding(unit.path, cast, name=operand.fields["operand"].name or "&", value=" ".join(words))
                elif operand.kind is NodeKind.IDENTIFIER and operand.name in _pointer_names(unit, cast.nearest(NodeKind.FUNCTION_DEFINITION)):
                    yield node_finding(unit.path, cast, name=operand.name, value=" ".join(words))
