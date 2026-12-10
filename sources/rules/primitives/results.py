import re
from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding


# Operators whose operands are tested (comparisons and logical negation).
TEST_OPERATORS: frozenset[str] = frozenset({"==", "!=", "<", ">", "<=", ">=", "!"})

# Nodes through which a value reaches its parent unchanged.
TRANSPARENT_KINDS: frozenset[NodeKind] = frozenset({NodeKind.PARENTHESIZED_EXPRESSION, NodeKind.CAST_EXPRESSION})

# Nodes that read the memory a pointer designates (`p->x`, `p[i]`, `*p`).
ACCESS_KINDS: frozenset[NodeKind] = frozenset({NodeKind.MEMBER_EXPRESSION, NodeKind.SUBSCRIPT_EXPRESSION, NodeKind.UNARY_EXPRESSION})


def _text(unit: CUnit, node: Node) -> str:
    """
        Source text of an expression, spaces removed (used to recognise the same variable or lvalue again).

        Parameters
        ----------
        unit : CUnit
            The file.
        node : Node
            The expression.

        Returns
        ----------
        str
            The text.
    """
    if node.first is None or node.last is None:
        return ""
    return "".join(token.text for token in unit.tokens[node.first.index:node.last.index + 1] if not token.is_trivia)


def _outer(node: Node) -> Node:
    """
        Outermost node that carries the value of an expression unchanged (through parentheses and casts).

        Parameters
        ----------
        node : Node
            The expression.

        Returns
        ----------
        Node
            The node whose parent uses the value.
    """
    while node.parent is not None and node.parent.kind in TRANSPARENT_KINDS:
        node = node.parent
    return node


def _tested(node: Node) -> bool:
    """
        Whether the value of an expression is tested: it is a condition, an operand of a comparison, of `!`, of
        `&&` / `||`, or the condition of `?:`.

        Parameters
        ----------
        node : Node
            The expression.

        Returns
        ----------
        bool
            True when the value is tested.
    """
    node = _outer(node)
    parent: Node | None = node.parent
    if parent is None:
        return False
    if parent.kind in (NodeKind.CONDITION, NodeKind.LOGICAL_EXPRESSION):
        return True
    if parent.kind in (NodeKind.BINARY_EXPRESSION, NodeKind.UNARY_EXPRESSION):
        return parent.fields.get("operator") in TEST_OPERATORS
    if parent.kind is NodeKind.CONDITIONAL_EXPRESSION:
        return bool(parent.children) and parent.children[0] is node
    return False


class ResultChecked(Primitive):
    """
        Calls to the named functions whose result is not checked. A result is checked when it is tested where it is
        produced (`if (close (fd) != 0)`, `if (!(p = malloc (n)))`), returned to the caller, or stored in a variable
        or lvalue that is tested later in the same function (`p = malloc (n); if (p == NULL)`). A discarded result,
        or one passed straight to another call, is reported.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "result_checked".
    """

    kind = "result_checked"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("functions", ArgumentType.REGEX, required=True, description="Full-match pattern of the names of the functions whose result must be checked."),
    )
    default_message = "{code}: the result of '{name}' is not checked"

    def _stored(self, unit: CUnit, call: Node) -> tuple[str, int] | None:
        """
            Variable or lvalue the result of a call is stored in, and where the store ends.

            Parameters
            ----------
            unit : CUnit
                The file.
            call : Node
                The call.

            Returns
            ----------
            tuple[str, int] | None
                (text of the variable, end offset of the store), or None when the result is not stored.
        """
        node: Node = _outer(call)
        parent: Node | None = node.parent
        if parent is None:
            return None
        if parent.kind is NodeKind.ASSIGNMENT_EXPRESSION and parent.fields.get("operator") == "=" and parent.fields.get("right") is node:
            return _text(unit, parent.fields["left"]), parent.end_offset
        if parent.kind is NodeKind.INIT_DECLARATOR and parent.fields.get("value") is node:
            return parent.fields["declarator"].name or "", parent.end_offset
        return None

    def _checked(self, unit: CUnit, call: Node) -> bool:
        """
            Whether the result of a call is checked (see class description).

            Parameters
            ----------
            unit : CUnit
                The file.
            call : Node
                The call.

            Returns
            ----------
            bool
                True when it is checked.
        """
        outer: Node = _outer(call)
        if _tested(call) or (outer.parent is not None and outer.parent.kind is NodeKind.RETURN_STATEMENT):
            return True
        stored: tuple[str, int] | None = self._stored(unit, call)
        if stored is None or not stored[0]:
            return False
        if _tested(_outer(call).parent):  # type: ignore[arg-type]
            return True
        name, end = stored
        function: Node | None = call.nearest(NodeKind.FUNCTION_DEFINITION)
        if function is None:
            return False
        for candidate in function.walk():
            if candidate.start_offset < end or candidate.kind not in (NodeKind.IDENTIFIER, NodeKind.MEMBER_EXPRESSION, NodeKind.SUBSCRIPT_EXPRESSION):
                continue
            if _text(unit, candidate) == name and (_tested(candidate) or (_outer(candidate).parent is not None and _outer(candidate).parent.kind is NodeKind.RETURN_STATEMENT)):  # type: ignore[union-attr]
                return True
        return False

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
        functions: re.Pattern[str] = run.parameters["functions"]
        for unit in run.units():
            for call in unit.nodes(NodeKind.CALL_EXPRESSION):
                if call.name is None or call.fields.get("opaque") or functions.fullmatch(call.name) is None:
                    continue
                if not self._checked(unit, call):
                    yield node_finding(unit.path, call, value=call.name)


class FreedBlockUse(Primitive):
    """
        Reads of a freed block: after a call to a releasing function (`free (p)`), a later `p->x`, `p[i]` or `*p` in
        the same function, before `p` is assigned again, is reported (in source order, whatever the branches).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "freed_block_use".
    """

    kind = "freed_block_use"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("functions", ArgumentType.REGEX, default="free", description="Full-match pattern of the names of the releasing functions."),
    )
    default_message = "{code}: '{name}' is read after it was freed"

    def _uses(self, unit: CUnit, call: Node, name: str) -> Iterator[Node]:
        """
            Reads of the memory of a freed pointer after the call that freed it.

            Parameters
            ----------
            unit : CUnit
                The file.
            call : Node
                The releasing call.
            name : str
                Text of the freed pointer.

            Returns
            ----------
            Iterator[Node]
                The reads, until the pointer is assigned again.
        """
        function: Node | None = call.nearest(NodeKind.FUNCTION_DEFINITION)
        if function is None:
            return
        for candidate in sorted(function.walk(), key=lambda node: node.start_offset):
            if candidate.start_offset < call.end_offset:
                continue
            if candidate.kind is NodeKind.ASSIGNMENT_EXPRESSION and _text(unit, candidate.fields["left"]) == name:
                return
            if candidate.kind not in ACCESS_KINDS:
                continue
            if candidate.kind is NodeKind.UNARY_EXPRESSION and candidate.fields.get("operator") != "*":
                continue
            base: Node | None = candidate.fields.get("operand") if candidate.kind is NodeKind.UNARY_EXPRESSION else candidate.fields.get("value")
            if base is not None and _text(unit, base) == name:
                yield candidate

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
        functions: re.Pattern[str] = re.compile(run.parameters["functions"]) if isinstance(run.parameters["functions"], str) else run.parameters["functions"]
        for unit in run.units():
            found: dict[int, Finding] = {}
            for call in unit.nodes(NodeKind.CALL_EXPRESSION):
                arguments: tuple[Node, ...] = call.fields.get("arguments", ())
                if call.name is None or len(arguments) != 1 or functions.fullmatch(call.name) is None:
                    continue
                name: str = _text(unit, arguments[0])
                for use in self._uses(unit, call, name):
                    found.setdefault(id(use), node_finding(unit.path, use, name=name, value=call.name))
            yield from sorted(found.values(), key=lambda finding: (finding.line, finding.column))
