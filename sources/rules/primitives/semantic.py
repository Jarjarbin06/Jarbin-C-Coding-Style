import re
from collections.abc import Iterator

from sources.analysis.facts import FunctionFact, ParameterFact
from sources.analysis.project import Located, ProjectContext
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding


# Assignment-like parents: the node is written when it is their left operand.
WRITE_PARENTS: frozenset[NodeKind] = frozenset({NodeKind.ASSIGNMENT_EXPRESSION})

# Nodes that keep designating the same object as their first child (`p->f`, `p[i]`, `(p)`).
ACCESS_KINDS: frozenset[NodeKind] = frozenset({NodeKind.MEMBER_EXPRESSION, NodeKind.SUBSCRIPT_EXPRESSION, NodeKind.PARENTHESIZED_EXPRESSION})

# Comparison operators: reading a pointer to compare it never modifies the data.
COMPARISONS: frozenset[str] = frozenset({"==", "!=", "<", ">", "<=", ">=", "&&", "||"})

# Basic integer types that a more accurate type usually replaces (C-A2 hints).
PLAIN_INTEGER_TYPES: frozenset[str] = frozenset({"int", "unsigned int", "unsigned", "long", "unsigned long", "short"})

# Names that hold a size or a length (C-A2 hint: size_t).
SIZE_NAME_PATTERN: re.Pattern[str] = re.compile(r"(?:^|_)(?:size|len|length)(?:$|_)")

# Calls returning a size (C-A2 hint: size_t).
SIZE_CALLS: frozenset[str] = frozenset({"strlen", "my_strlen", "sizeof"})


def _number_value(node: Node) -> str:
    """
        Text of a number literal, with a leading minus when it is negated.

        Parameters
        ----------
        node : Node
            A NUMBER_LITERAL node.

        Returns
        ----------
        str
            The value as written, e.g. "-1".
    """
    parent: Node | None = node.parent
    if parent is not None and parent.kind is NodeKind.UNARY_EXPRESSION and parent.fields["operator"] == "-":
        return "-" + node.fields["value"]
    return node.fields["value"]


class LiteralUsage(Primitive):
    """
        Number literals written inside function bodies that are not in an allowlist of trivial values (they
        should be named constants or macros).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "literal_usage".
    """

    kind = "literal_usage"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("allowed", ArgumentType.LIST, default=("0", "1"), description="Trivial values allowed anywhere."),
    )
    default_message = "{code}: '{value}' should be a named constant"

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
            for literal in unit.nodes(NodeKind.NUMBER_LITERAL):
                if literal.nearest(NodeKind.FUNCTION_DEFINITION) is None:
                    continue
                value: str = _number_value(literal)
                if value not in allowed and value.lower().rstrip("ul") not in allowed:
                    yield node_finding(unit.path, literal, name=value, value=value)


def _is_written(reference: Node) -> bool:
    """
        Whether the data a pointer points to is modified through this use (`*p = `, `p[i]++`, `p->f = `...).

        Parameters
        ----------
        reference : Node
            IDENTIFIER node naming the pointer.

        Returns
        ----------
        bool
            True when the pointed data may be written.
    """
    node: Node = reference
    dereferenced: bool = False
    while node.parent is not None:
        parent: Node = node.parent
        if parent.kind in ACCESS_KINDS and parent.children[0] is node:
            dereferenced = dereferenced or parent.kind is not NodeKind.PARENTHESIZED_EXPRESSION
            node = parent
            continue
        if parent.kind is NodeKind.UNARY_EXPRESSION and parent.fields["operator"] == "*":
            dereferenced = True
            node = parent
            continue
        break
    parent = node.parent  # type: ignore[assignment]
    if parent is None:
        return False
    if not dereferenced:
        return False
    if parent.kind in WRITE_PARENTS and parent.fields["left"] is node:
        return True
    if parent.kind is NodeKind.UPDATE_EXPRESSION:
        return True
    return parent.kind is NodeKind.UNARY_EXPRESSION and parent.fields["operator"] == "&"


def _escapes(reference: Node, project: ProjectContext) -> bool:
    """
        Whether the pointer itself leaves the function in a way that may modify its data: passed to a function
        that does not take a const pointer at that position, returned, stored, or used in arithmetic.

        Parameters
        ----------
        reference : Node
            IDENTIFIER node naming the pointer.
        project : ProjectContext
            Project context (facts of the prototypes and definitions of project functions).

        Returns
        ----------
        bool
            True when the pointer escapes.
    """
    node: Node = reference
    while node.parent is not None and node.parent.kind in (NodeKind.PARENTHESIZED_EXPRESSION, NodeKind.CAST_EXPRESSION):
        node = node.parent
    parent: Node | None = node.parent
    if parent is None:
        return False
    if parent.kind is NodeKind.CALL_EXPRESSION and parent.fields["function"] is not node:
        callee: str | None = parent.name
        position: int = list(parent.fields["arguments"]).index(node)
        candidates: tuple[Located[FunctionFact], ...] = project.function_prototypes.get(callee or "", ()) + project.function_definitions.get(callee or "", ())
        for candidate in candidates:
            if position < len(candidate.item.parameters):
                parameter: ParameterFact = candidate.item.parameters[position]
                if parameter.pointer_depth == 1 and "const" in parameter.qualifiers:
                    return False
        return True
    if parent.kind in (NodeKind.RETURN_STATEMENT, NodeKind.INIT_DECLARATOR, NodeKind.INITIALIZER_LIST):
        return True
    if parent.kind is NodeKind.ASSIGNMENT_EXPRESSION:
        return parent.fields["right"] is node
    if parent.kind is NodeKind.BINARY_EXPRESSION:
        return parent.fields["operator"] not in COMPARISONS
    if parent.kind is NodeKind.CONDITIONAL_EXPRESSION:
        return parent.fields["condition"] is not node
    return False


class ConstCorrectness(Primitive):
    """
        Pointer parameters of function definitions whose pointed data is never modified by the function (nor
        handed to code that may modify it) but is not declared `const`.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "const_correctness".
    """

    kind = "const_correctness"
    layer = Layer.PROJECT
    where_keys = frozenset({"name"})
    default_message = "{code}: the data pointed by '{name}' is never modified; make it const"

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
        for unit in run.units():
            for function in unit.functions:
                body: Node | None = function.body
                if body is None:
                    continue
                for parameter in function.parameters:
                    if parameter.name is None or parameter.pointer_depth != 1 or "const" in parameter.node.fields["qualifiers"]:
                        continue
                    if not run.selection.name_matches(parameter.name):
                        continue
                    uses: list[Node] = [node for node in body.descendants(NodeKind.IDENTIFIER) if node.name == parameter.name]
                    if not uses or any(_is_written(use) or _escapes(use, run.project) for use in uses):
                        continue
                    token: Token | None = parameter.node.fields.get("name_token")
                    if token is not None:
                        yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=parameter.name, node_key=id(parameter.node))


def _type_text(specifiers: object) -> str:
    """
        Basic type of declaration specifiers, e.g. "unsigned int".

        Parameters
        ----------
        specifiers : object
            Specifiers of a declaration (parser Specifiers).

        Returns
        ----------
        str
            The type words joined by spaces.
    """
    return " ".join(getattr(specifiers, "type_words", ()))


class TypeAccuracy(Primitive):
    """
        Hints that a more accurate type fits: plain integer types used for names that hold a size or a length,
        or initialised from a size (strlen, sizeof).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "type_accuracy".
    """

    kind = "type_accuracy"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name"})
    data_keys = frozenset({"type"})
    default_message = "{code}: '{name}' ({type}) could use a more accurate type such as size_t"

    def _hints(self, unit: CUnit) -> Iterator[tuple[Token, str]]:
        """
            Names declared with a plain integer type that hold a size.

            Parameters
            ----------
            unit : CUnit
                The file.

            Returns
            ----------
            Iterator[tuple[Token, str]]
                (name token, declared type) pairs.
        """
        for function in unit.functions:
            words: str = _type_text(function.node.fields["specifiers"])
            token: Token | None = function.declarator.fields.get("name_token")
            if token is not None and words in PLAIN_INTEGER_TYPES and SIZE_NAME_PATTERN.search(token.text) and not function.declarator.fields["pointer_depth"]:
                yield token, words
        for declaration in unit.nodes(NodeKind.DECLARATION):
            words = _type_text(declaration.fields["specifiers"]) if "specifiers" in declaration.fields else ""
            if words not in PLAIN_INTEGER_TYPES:
                continue
            for item in declaration.fields.get("declarators", ()):
                declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
                token = declarator.fields.get("name_token")
                if token is None or declarator.fields.get("declares_function") or declarator.fields.get("pointer_depth"):
                    continue
                value: Node | None = item.fields.get("value") if item.kind is NodeKind.INIT_DECLARATOR else None
                from_size: bool = value is not None and (
                    value.kind is NodeKind.SIZEOF_EXPRESSION or (value.kind is NodeKind.CALL_EXPRESSION and value.name in SIZE_CALLS)
                )
                if SIZE_NAME_PATTERN.search(token.text) or from_size:
                    yield token, words
        for parameter in unit.nodes(NodeKind.PARAMETER):
            words = _type_text(parameter.fields["specifiers"])
            token = parameter.fields.get("name_token")
            if token is not None and words in PLAIN_INTEGER_TYPES and not parameter.fields["pointer_depth"] and SIZE_NAME_PATTERN.search(token.text):
                yield token, words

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
        for unit in run.units():
            for token, words in self._hints(unit):
                if run.selection.name_matches(token.text):
                    yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=token.text, node_key=token.index, data={"type": words})
