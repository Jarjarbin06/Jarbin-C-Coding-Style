import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import C_LANGUAGE
from sources.enums import ArgumentType, Layer, NodeKind
from sources.languages.frontend import Vocabulary
from sources.rules.arguments import ArgumentSpec
from sources.rules.definition import CheckDefinition, ParameterValue
from sources.rules.primitives import generic
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding, unknown_vocabulary
from sources.rules.primitives import node_fields


# One `pattern.fields` condition: `<field><operator><value>`.
FIELD_CONDITION_PATTERN: re.Pattern[str] = re.compile(r"([a-z_]+)\s*(>=|<=|!=|=|>|<)\s*(.+)")

# Control statements whose header is followed by a body.
CONTROL_KINDS: frozenset[NodeKind] = frozenset({
    NodeKind.IF_STATEMENT, NodeKind.WHILE_STATEMENT, NodeKind.FOR_STATEMENT, NodeKind.SWITCH_STATEMENT,
})

# Node kinds through which an expression value is passed unchanged to the parent.
TRANSPARENT_KINDS: frozenset[NodeKind] = frozenset({NodeKind.PARENTHESIZED_EXPRESSION})


@dataclass(frozen=True, slots=True)
class FieldCondition:
    """
        One parsed `pattern.fields` condition.
        (dataclass)

        Attributes
        ----------
        field : str
            Field name (real node field or virtual field).
        operator : str
            Comparison operator.
        value : str
            Expected value, as written.
    """

    field: str
    operator: str
    value: str


def _value_used(node: Node) -> bool:
    """
        Whether the value of an expression is used (not discarded by an expression statement, a `for` init or
        update part, a non-last comma operand or a `(void)` cast).

        Parameters
        ----------
        node : Node
            An expression node.

        Returns
        ----------
        bool
            True when the value is used.
    """
    parent: Node | None = node.parent
    if parent is None:
        return False
    if parent.kind in (NodeKind.EXPRESSION_STATEMENT, NodeKind.FOR_INIT, NodeKind.FOR_UPDATE):
        return False
    if parent.kind is NodeKind.COMMA_EXPRESSION:
        return parent.children[-1] is node and _value_used(parent)
    if parent.kind in TRANSPARENT_KINDS:
        return _value_used(parent)
    if parent.kind is NodeKind.CAST_EXPRESSION:
        type_name: Node = parent.fields["type"]
        if type_name.fields["specifiers"].type_words == ["void"] and type_name.fields["declarator"] is None:
            return False
    return True


def _shares_line_with_previous(node: Node) -> bool:
    """
        Whether a block item starts on the line where the previous item of the same block ends.

        Parameters
        ----------
        node : Node
            A node.

        Returns
        ----------
        bool
            True for a second statement on the same line.
    """
    parent: Node | None = node.parent
    if parent is None or parent.kind is not NodeKind.COMPOUND_STATEMENT:
        return False
    index: int = next(position for position, child in enumerate(parent.children) if child is node)
    return index > 0 and parent.children[index - 1].end_line == node.line


def _close_paren(node: Node) -> Token | None:
    """
        Closing parenthesis of the header of a control statement.

        Parameters
        ----------
        node : Node
            A control statement.

        Returns
        ----------
        Token | None
            The token, or None.
    """
    if node.kind is NodeKind.FOR_STATEMENT:
        return node.fields.get("close_paren")
    condition: Node | None = node.fields.get("condition")
    return condition.fields.get("close_paren") if condition is not None else None


def _body_on_header_line(node: Node) -> bool:
    """
        Whether the first statement of a control structure body is on the line of its condition
        (`if (c) return;`, `if (c) {return;}`), or an `else` statement on the `else` line.

        Parameters
        ----------
        node : Node
            A control statement.

        Returns
        ----------
        bool
            True when a condition and a statement share a line.
    """
    if node.kind not in CONTROL_KINDS:
        return False
    closing: Token | None = _close_paren(node)
    body: Node | None = node.fields.get("consequence") if node.kind is NodeKind.IF_STATEMENT else node.fields.get("body")
    if closing is None or body is None:
        return False
    first: Node | None = body.children[0] if body.kind is NodeKind.COMPOUND_STATEMENT and body.children else body
    if first is not None and first.kind is not NodeKind.COMPOUND_STATEMENT and first.line == closing.end_line:
        return True
    if node.kind is NodeKind.IF_STATEMENT:
        alternative: Node | None = node.fields.get("alternative")
        else_token: Token | None = node.fields.get("else_token")
        if alternative is not None and else_token is not None and alternative.kind is not NodeKind.IF_STATEMENT:
            inner: Node | None = alternative.children[0] if alternative.kind is NodeKind.COMPOUND_STATEMENT and alternative.children else alternative
            if inner is not None and inner.kind is not NodeKind.COMPOUND_STATEMENT and inner.line == else_token.line:
                return True
    return False


def _misplaced_declaration(node: Node) -> bool:
    """
        Whether a declaration inside a function is not at the beginning of the function: it is in a nested block,
        or a statement precedes it in the function body (`for` init declarations are allowed).

        Parameters
        ----------
        node : Node
            A DECLARATION or TYPE_DEFINITION node.

        Returns
        ----------
        bool
            True for a misplaced declaration.
    """
    parent: Node | None = node.parent
    if parent is None or parent.kind is NodeKind.FOR_INIT or node.nearest(NodeKind.FUNCTION_DEFINITION) is None:
        return False
    if parent.kind is not NodeKind.COMPOUND_STATEMENT or parent.parent is None or parent.parent.kind is not NodeKind.FUNCTION_DEFINITION:
        return True
    for sibling in parent.children:
        if sibling is node:
            return False
        if sibling.kind not in (NodeKind.DECLARATION, NodeKind.TYPE_DEFINITION):
            return True
    return False


def _record_by_copy(node: Node, project: ProjectContext) -> bool:
    """
        Whether a parameter is a structure or union passed by copy (its type, or the typedef it uses, is a
        struct/union, without pointer or array).

        Parameters
        ----------
        node : Node
            A PARAMETER node.
        project : ProjectContext
            Project context (typedef facts of every file).

        Returns
        ----------
        bool
            True for a struct/union passed by copy.
    """
    if node.kind is not NodeKind.PARAMETER:
        return False
    declarator: Node | None = node.fields.get("declarator")
    if node.fields["pointer_depth"] or (declarator is not None and declarator.fields.get("suffixes")):
        return False
    specifiers = node.fields["specifiers"]
    if specifiers.type_node is not None:
        return specifiers.type_node.kind in (NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER)
    for word in specifiers.type_words:
        for typedef in project.typedefs.get(word, ()):
            if typedef.item.record_kind in ("struct", "union"):
                return True
    return False


# Virtual fields usable in `pattern.fields`, computed from the node and the project.
VIRTUAL_FIELDS: dict[str, Callable[[Node, ProjectContext], Any]] = {
    "value_used": lambda node, project: _value_used(node),
    "declarator_count": lambda node, project: len(node.fields.get("declarators", ())),
    "shares_line_with_previous": lambda node, project: _shares_line_with_previous(node),
    "body_on_header_line": lambda node, project: _body_on_header_line(node),
    "misplaced_declaration": lambda node, project: _misplaced_declaration(node),
    "record_by_copy": lambda node, project: _record_by_copy(node, project),
    "in_function": lambda node, project: node.nearest(NodeKind.FUNCTION_DEFINITION) is not None,
    "has_else": lambda node, project: node.fields.get("alternative") is not None,
    "if_branch": lambda node, project: node_fields.if_branch(node),
    "split_else_if": lambda node, project: node_fields.split_else_if(node),
    "condition_of": lambda node, project: node_fields.condition_of(node),
    "line_count": lambda node, project: node_fields.line_count(node),
    "defines_struct_tag": lambda node, project: node_fields.defines_struct_tag(node),
    "declares_function": lambda node, project: node_fields.declares_function(node),
    "after_function_definition": lambda node, project: node_fields.after_function_definition(node),
    "has_type": lambda node, project: node_fields.has_type(node),
}


def _compare(actual: Any, operator: str, expected: str) -> bool:
    """
        Compare a field value with a condition value (numbers numerically, booleans as true/false, else text).

        Parameters
        ----------
        actual : Any
            Field value.
        operator : str
            Comparison operator.
        expected : str
            Expected value, as written.

        Returns
        ----------
        bool
            True when the condition holds.
    """
    if isinstance(actual, bool):
        text: str = "true" if actual else "false"
        return (text == expected) == (operator == "=") if operator in ("=", "!=") else False
    if isinstance(actual, int) and re.fullmatch(r"-?\d+", expected):
        number: int = int(expected)
        return {
            "=": actual == number, "!=": actual != number, ">": actual > number,
            "<": actual < number, ">=": actual >= number, "<=": actual <= number,
        }[operator]
    text = "" if actual is None else str(actual)
    if operator == "=":
        return text == expected
    if operator == "!=":
        return text != expected
    return False


def parse_field_conditions(items: tuple[str, ...]) -> tuple[FieldCondition, ...]:
    """
        Parse `pattern.fields` items.

        Parameters
        ----------
        items : tuple[str, ...]
            Items such as "empty=true", "declarator_count>1", "operator=&&".

        Returns
        ----------
        tuple[FieldCondition, ...]
            The conditions.

        Raises
        ----------
        ValueError
            An item is malformed.
    """
    conditions: list[FieldCondition] = []
    for item in items:
        match: re.Match[str] | None = FIELD_CONDITION_PATTERN.fullmatch(item.strip())
        if match is None:
            raise ValueError(f"invalid field condition '{item}' (expected <field><op><value>)")
        conditions.append(FieldCondition(match.group(1), match.group(2), match.group(3).strip()))
    return tuple(conditions)


class NodeForbid(Primitive):
    """
        Forbid syntax nodes that match a structural pattern: node kind, parent / ancestor constraints, and
        conditions on node fields (real ones such as `operator` or `empty`, or virtual ones such as
        `value_used`, `declarator_count`, `body_on_header_line`, `misplaced_declaration`, `record_by_copy`).
        It accepts every language whose frontend gives a syntax tree: on a language other than C, the kinds are node
        kinds of its vocabulary (or common kinds aliased to them), the fields are the `fields` of its nodes, the
        virtual fields (C only) are refused, and the check needs SYNTAX instead of PROJECT.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "node_forbid".
    """

    kind = "node_forbid"
    layer = Layer.PROJECT
    parameters = (
        ArgumentSpec("node", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="Forbidden node kinds."),
        ArgumentSpec("pattern.parent", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="The direct parent must be one of these kinds."),
        ArgumentSpec("pattern.not_parent", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="The direct parent must not be one of these kinds."),
        ArgumentSpec("pattern.ancestor", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="Some ancestor must be one of these kinds."),
        ArgumentSpec("pattern.not_ancestor", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="No ancestor may be one of these kinds."),
        ArgumentSpec("pattern.fields", ArgumentType.LIST, default=(), description="Conditions on fields, e.g. empty=true, declarator_count>1, operator=&&."),
        ArgumentSpec("location", ArgumentType.ENUM, default="node", choices=("node", "operator", "name"), description="Where the finding is reported."),
    )
    where_keys = frozenset({"name", "storage", "context", "not_context"})
    default_message = "{code}: forbidden construct"
    languages = ("*",)
    vocabulary_parameters = MappingProxyType({key: "node" for key in ("node", "pattern.parent", "pattern.not_parent", "pattern.ancestor", "pattern.not_ancestor")})

    def required_layer(self, check: CheckDefinition) -> Layer:
        """
            PROJECT when a field condition may use a virtual field (they read the project indexes), else SYNTAX.

            Parameters
            ----------
            check : CheckDefinition
                The check.

            Returns
            ----------
            Layer
                The layer.
        """
        written: ParameterValue | None = check.parameters.get("pattern.fields")
        if written is None:
            return Layer.SYNTAX
        if written.reference is not None:
            return self.layer
        try:
            conditions: tuple[FieldCondition, ...] = parse_field_conditions(written.value or ())
        except ValueError:
            return self.layer
        return self.layer if any(condition.field in VIRTUAL_FIELDS for condition in conditions) else Layer.SYNTAX

    def check_vocabulary(self, check: CheckDefinition, parameters: Mapping[str, Any], language: str, vocabulary: Vocabulary) -> None:
        """
            Also require the node kinds of the parameters to be node names of the language, and refuse the virtual
            fields (C analyses) on another language.

            Parameters
            ----------
            check : CheckDefinition
                The check.
            parameters : Mapping[str, Any]
                Bound parameter values.
            language : str
                Language of the rule.
            vocabulary : Vocabulary
                Vocabulary of its frontend.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                A kind is unknown to the language, or a virtual field is used on a language other than C.
        """
        super().check_vocabulary(check, parameters, language, vocabulary)
        for key in self.vocabulary_parameters:
            unknown_vocabulary("node kind", parameters[key], vocabulary.node_names, language)
        if language != C_LANGUAGE:
            virtual: list[str] = sorted({condition.field for condition in parse_field_conditions(parameters["pattern.fields"]) if condition.field in VIRTUAL_FIELDS})
            if virtual:
                raise ValueError(f"the virtual field '{virtual[0]}' exists for C only (language {language} has the fields of its nodes)")

    def validate(self, parameters: Mapping[str, Any], check: CheckDefinition) -> None:
        """
            Check the field conditions.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : CheckDefinition
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                A field condition is malformed.
        """
        parse_field_conditions(parameters["pattern.fields"])

    def _matches(self, node: Node, parameters: Mapping[str, Any], conditions: tuple[FieldCondition, ...], project: ProjectContext) -> bool:
        """
            Whether a node matches the pattern.

            Parameters
            ----------
            node : Node
                The node.
            parameters : Mapping[str, Any]
                Bound parameters.
            conditions : tuple[FieldCondition, ...]
                Field conditions.
            project : ProjectContext
                Project context.

            Returns
            ----------
            bool
                True on a match.
        """
        parent_kind: str | None = node.parent.kind.value if node.parent is not None else None
        if parameters["pattern.parent"] and parent_kind not in parameters["pattern.parent"]:
            return False
        if parameters["pattern.not_parent"] and parent_kind in parameters["pattern.not_parent"]:
            return False
        ancestors: set[str] = {ancestor.kind.value for ancestor in node.ancestors()}
        if parameters["pattern.ancestor"] and not ancestors & set(parameters["pattern.ancestor"]):
            return False
        if ancestors & set(parameters["pattern.not_ancestor"]):
            return False
        for condition in conditions:
            getter: Callable[[Node, ProjectContext], Any] | None = VIRTUAL_FIELDS.get(condition.field)
            actual: Any = getter(node, project) if getter is not None else node.fields.get(condition.field)
            if not _compare(actual, condition.operator, condition.value):
                return False
        return True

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
        conditions: tuple[FieldCondition, ...] = parse_field_conditions(run.parameters["pattern.fields"])
        location: str = run.parameters["location"]
        yield from self._generic(run, conditions, location)
        units: list[CUnit] = list(run.units())
        if not units:
            return
        kinds: list[NodeKind] = [NodeKind(kind) for kind in run.parameters["node"]]
        for unit in units:
            for node in unit.nodes(*kinds):
                if not self._matches(node, run.parameters, conditions, run.project) or not run.node_selected(unit, node):
                    continue
                token: Token | None = node.fields.get("operator_token") if location == "operator" else node.fields.get("name_token") if location == "name" else None
                if token is not None:
                    yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=node.name or token.text, value=node.fields.get("operator"), node_key=id(node))
                else:
                    yield node_finding(unit.path, node, value=node.fields.get("operator"))

    def _generic(self, run: CheckRun, conditions: tuple[FieldCondition, ...], location: str) -> Iterator[Finding]:
        """
            The check on the files of a language other than C, through the generic `Node` protocol.

            Parameters
            ----------
            run : CheckRun
                Project context, files and parameters.
            conditions : tuple[FieldCondition, ...]
                Field conditions (real fields only).
            location : str
                Where the finding is reported (`node`, `operator`, `name`).

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        parameters: Mapping[str, Any] = run.parameters
        for unit, vocabulary in run.language_units():
            if unit.tree is None:
                continue
            kinds: frozenset[str] = generic.expand_nodes(vocabulary, parameters["node"])
            parent: frozenset[str] = generic.expand_nodes(vocabulary, parameters["pattern.parent"])
            not_parent: frozenset[str] = generic.expand_nodes(vocabulary, parameters["pattern.not_parent"])
            ancestor: frozenset[str] = generic.expand_nodes(vocabulary, parameters["pattern.ancestor"])
            not_ancestor: frozenset[str] = generic.expand_nodes(vocabulary, parameters["pattern.not_ancestor"])
            for node, ancestors in generic.walk_nodes(unit.tree):
                if node.kind not in kinds:
                    continue
                parent_kind: str | None = str(ancestors[-1].kind) if ancestors else None
                above: set[str] = {str(item.kind) for item in ancestors}
                if (parameters["pattern.parent"] and parent_kind not in parent) or (parameters["pattern.not_parent"] and parent_kind in not_parent):
                    continue
                if (parameters["pattern.ancestor"] and not above & ancestor) or above & not_ancestor:
                    continue
                if not all(_compare(node.fields.get(condition.field), condition.operator, condition.value) for condition in conditions):
                    continue
                if not generic.node_selected(run, vocabulary, node, ancestors):
                    continue
                token: Any = node.fields.get("operator_token") if location == "operator" else generic.name_token(node) if location == "name" else None
                if token is not None:
                    yield Finding(unit.source.path, token.line, token.column, token.end_line, token.end_column, name=generic.node_name(node) or token.text,
                                  value=node.fields.get("operator"), node_key=id(node))
                else:
                    yield generic.node_finding(unit.source.path, node, value=node.fields.get("operator"))


class NestingDepth(Primitive):
    """
        Depth of nested node kinds: a node of a counted kind is at depth 1 + the number of its ancestors of a
        counted kind (inside the same function). The first node deeper than `max` on each branch is reported.
        An `else if` is an `if` inside the `else`, so it is one level deeper than its `if`.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "nesting_depth".
    """

    kind = "nesting_depth"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("counted", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=tuple(kind.value for kind in NodeKind), description="Node kinds that count as one level."),
        ArgumentSpec("max", ArgumentType.INT, required=True, minimum=0, description="Deepest allowed level."),
    )
    default_message = "{code}: nesting depth {value} (max {limit})"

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
        counted: frozenset[NodeKind] = frozenset(NodeKind(kind) for kind in run.parameters["counted"])
        limit: int = run.parameters["max"]
        for unit in run.units():
            for node in unit.nodes(*counted):
                depth: int = 1
                for ancestor in node.ancestors():
                    if ancestor.kind is NodeKind.FUNCTION_DEFINITION:
                        break
                    if ancestor.kind in counted:
                        depth += 1
                if depth == limit + 1:
                    yield node_finding(unit.path, node, value=depth, limit=limit)


def _item_categories(node: Node) -> list[tuple[str, Node]]:
    """
        Categories of a top-level item (plan 03, C-H1).

        Parameters
        ----------
        node : Node
            A child of the translation unit.

        Returns
        ----------
        list[tuple[str, Node]]
            (category, node to report on) pairs.
    """
    if node.kind is NodeKind.FUNCTION_DEFINITION:
        storage: frozenset[str] = node.fields["storage"]
        return [("static_inline_function" if {"static", "inline"} <= storage else "function_definition", node)]
    if node.kind is NodeKind.TYPE_DEFINITION:
        return [("typedef", node)]
    if node.kind is not NodeKind.DECLARATION:
        return []
    categories: list[tuple[str, Node]] = []
    type_node: Node | None = node.fields.get("type_node")
    declarators: tuple[Node, ...] = node.fields.get("declarators", ())
    if type_node is not None and type_node.kind in (NodeKind.STRUCT_SPECIFIER, NodeKind.UNION_SPECIFIER, NodeKind.ENUM_SPECIFIER):
        if type_node.fields.get("has_body") or not declarators:
            categories.append(("record_declaration", type_node))
    for item in declarators:
        declarator: Node = item.fields["declarator"] if item.kind is NodeKind.INIT_DECLARATOR else item
        if declarator.fields.get("declares_function"):
            categories.append(("prototype", item))
        elif "extern" in node.fields["storage"] and item.kind is not NodeKind.INIT_DECLARATOR:
            categories.append(("extern_variable", item))
        else:
            categories.append(("variable_definition", item))
    return categories


class TopLevelItems(Primitive):
    """
        Kinds of top-level items allowed or forbidden in a file: function_definition, static_inline_function,
        prototype, typedef, record_declaration, extern_variable, variable_definition, macro, conditional_directive.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "top_level_items".
    """

    kind = "top_level_items"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("forbidden", ArgumentType.LIST, required=True, item_type=ArgumentType.ENUM, choices=(
            "function_definition", "static_inline_function", "prototype", "typedef", "record_declaration",
            "extern_variable", "variable_definition", "macro", "conditional_directive",
        ), description="Forbidden item categories."),
    )
    default_message = "{code}: {value} not allowed in this file"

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
        forbidden: frozenset[str] = frozenset(run.parameters["forbidden"])
        for unit in run.units():
            found: list[Finding] = []
            for item in unit.tree.children:
                for category, node in _item_categories(item):
                    if category in forbidden:
                        found.append(node_finding(unit.path, node, value=category))
            for directive in unit.directives:
                category = "macro" if directive.name == "define" else "conditional_directive" if directive.name in ("if", "ifdef", "ifndef", "elif", "else", "endif", "elifdef", "elifndef") else ""
                if category in forbidden:
                    found.append(Finding(unit.path, directive.line, directive.column, name=directive.name, value=category, node_key=id(directive)))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))


class GlobalMutability(Primitive):
    """
        Report global variables that are not constant: file-scope variables and (optionally) `static` local
        variables whose own top-level declarator is not `const` (`char *const p` is constant, `const char *p`
        is not).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "global_mutability".
    """

    kind = "global_mutability"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("include_static_locals", ArgumentType.BOOL, default=True, description="Also report static local variables."),
    )
    where_keys = frozenset({"name"})
    default_message = "{code}: '{name}' is a global variable"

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
            for variable in unit.variables:
                if variable.is_constant or (variable.local and not run.parameters["include_static_locals"]):
                    continue
                if not run.selection.name_matches(variable.name):
                    continue
                declarator: Node = variable.node.fields["declarator"] if variable.node.kind is NodeKind.INIT_DECLARATOR else variable.node
                token: Token | None = declarator.fields.get("name_token")
                if token is not None:
                    yield Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=variable.name, node_key=id(variable.node))
