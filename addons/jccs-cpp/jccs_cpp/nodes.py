"""
    Syntax tree of C++ files (plan 24, section 5.5): the node class, the node kinds, the code contexts and the aliases
    of the common kinds of plan 20. A node has the generic shape of `jccs_api.analysis.Node`: `kind`, `first` and `last`
    tokens, ordered `children`, named `fields`, and positions derived from its tokens.
"""
from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import Any

from jccs_cpp.lexer import CppToken


__all__ = [
    "ALIASES",
    "CONTAINER_KINDS",
    "CONTEXTS",
    "CppNode",
    "NODE_KINDS",
]


# Node kinds of files, scopes and top-level declarations.
SCOPE_KINDS: frozenset[str] = frozenset({
    "file", "namespace_definition", "linkage_specification", "using_directive", "using_declaration",
    "alias_declaration", "typedef", "static_assert", "module_declaration", "import_declaration",
})

# Node kinds of templates.
TEMPLATE_KINDS: frozenset[str] = frozenset({
    "template_declaration", "template_parameter", "requires_clause", "concept_definition", "explicit_instantiation",
})

# Node kinds of classes and enumerations.
CLASS_KINDS: frozenset[str] = frozenset({
    "class_definition", "class_declaration", "base_specifier", "access_specifier", "field_declaration",
    "friend_declaration", "enum_definition", "enumerator",
})

# Node kinds of functions.
FUNCTION_KINDS: frozenset[str] = frozenset({
    "function_definition", "function_declaration", "parameter", "member_initializer", "lambda",
})

# Node kinds of declarations.
DECLARATION_KINDS: frozenset[str] = frozenset({
    "variable_declaration", "declarator", "initializer", "attribute", "macro_invocation", "macro_specifier",
})

# Node kinds of statements.
STATEMENT_KINDS: frozenset[str] = frozenset({
    "block", "if", "else", "for_statement", "range_for_statement", "while_statement", "do_statement", "switch", "case",
    "default", "break", "continue", "return", "goto", "label", "try", "catch", "throw", "co_return",
    "expression_statement",
})

# Node kinds of expressions.
EXPRESSION_KINDS: frozenset[str] = frozenset({
    "call", "new_expression", "delete_expression", "cast", "identifier", "qualified_name", "template_id", "number",
    "string", "char", "binary", "unary", "conditional", "braced_init",
})

# Other node kinds: comments, directives and unparseable regions.
OTHER_KINDS: frozenset[str] = frozenset({"comment", "directive", "include", "macro_definition", "error"})

# Every node kind of the C++ frontend (plan 24, section 5.5).
NODE_KINDS: frozenset[str] = (SCOPE_KINDS | TEMPLATE_KINDS | CLASS_KINDS | FUNCTION_KINDS | DECLARATION_KINDS
                              | STATEMENT_KINDS | EXPRESSION_KINDS | OTHER_KINDS)

# Code contexts a token or a node can be in (plan 24, section 5.5).
CONTEXTS: frozenset[str] = frozenset({
    "file_scope", "namespace_scope", "class_body", "template_header", "function_header", "function_body",
    "lambda_body", "control_header", "for_header", "condition", "initializer", "attribute", "preprocessor",
    "macro_body", "comment", "string",
})

# Common kinds of plan 20 that stand for several C++ kinds (the others are used as they are), and the structural
# contexts that the generic primitives of JCCS derive from the kinds of the ancestors of a node.
ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({"for_statement", "range_for_statement", "while_statement", "do_statement"}),
    "import": frozenset({"include", "import_declaration"}),
    "string": frozenset({"char", "header_name"}),
    "operator": frozenset({"punctuator"}),
    "function_body": frozenset({"function_definition"}),
    "lambda_body": frozenset({"lambda"}),
    "class_body": frozenset({"class_definition"}),
    "namespace_scope": frozenset({"namespace_definition"}),
})

# Node kinds whose children are a sequence of items: comments and directives are placed into the deepest of them.
CONTAINER_KINDS: frozenset[str] = frozenset({
    "file", "namespace_definition", "linkage_specification", "class_definition", "block", "enum_definition", "error",
})


class CppNode:
    """
        Node of the syntax tree of a C++ file. Structural parts are reachable as ordered `children` and by name in
        `fields` (`fields["body"]`); scalar facts (names, specifiers, roles) live in `fields` too.

        Attributes
        ----------
        kind : str
            Kind of the node (one of NODE_KINDS).
        first : CppToken | None
            First token (None only for the root of an empty file).
        last : CppToken | None
            Last token (None only for the root of an empty file).
        children : list[CppNode]
            Child nodes, in source order.
        parent : CppNode | None
            Parent node, None for the root.
        fields : dict[str, Any]
            Named parts and facts of the node.
    """

    __slots__ = ("kind", "first", "last", "children", "parent", "fields")

    def __init__(self, kind: str, first: CppToken | None, last: CppToken | None, children: Iterable["CppNode | None"] = (), **fields: Any) -> None:
        """
            Create a node and attach its children.

            Parameters
            ----------
            kind : str
                Kind of the node.
            first : CppToken | None
                First token.
            last : CppToken | None
                Last token.
            children : Iterable[CppNode | None]
                Child nodes in source order (None entries are dropped).
            **fields : Any
                Named parts and facts of the node.

            Returns
            ----------
            None
                Nothing.
        """
        self.kind: str = kind
        self.first: CppToken | None = first
        self.last: CppToken | None = last
        self.children: list[CppNode] = [child for child in children if child is not None]
        self.parent: CppNode | None = None
        self.fields: dict[str, Any] = fields
        for child in self.children:
            child.parent = self

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<function_definition 3:1-5:2>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<{self.kind} {self.line}:{self.column}-{self.end_line}:{self.end_column}>"

    def adopt(self, child: "CppNode | None") -> "CppNode | None":
        """
            Append a child node.

            Parameters
            ----------
            child : CppNode | None
                The child (None is ignored).

            Returns
            ----------
            CppNode | None
                The child.
        """
        if child is not None:
            child.parent = self
            self.children.append(child)
        return child

    @property
    def name(self) -> str | None:
        """
            Name carried by the node (function, class, variable, called function...), if any.

            Returns
            ----------
            str | None
                The name, or None.
        """
        value: Any = self.fields.get("name")
        return value if isinstance(value, str) else None

    @property
    def line(self) -> int:
        """
            1-based line of the first token.

            Returns
            ----------
            int
                The line.
        """
        return self.first.line if self.first is not None else 1

    @property
    def column(self) -> int:
        """
            1-based column of the first token.

            Returns
            ----------
            int
                The column.
        """
        return self.first.column if self.first is not None else 1

    @property
    def end_line(self) -> int:
        """
            1-based line of the last token.

            Returns
            ----------
            int
                The line.
        """
        return self.last.end_line if self.last is not None else 1

    @property
    def end_column(self) -> int:
        """
            1-based column just after the last token.

            Returns
            ----------
            int
                The column.
        """
        return self.last.end_column if self.last is not None else 1

    @property
    def start_offset(self) -> int:
        """
            0-based character offset of the first token.

            Returns
            ----------
            int
                The offset.
        """
        return self.first.offset if self.first is not None else 0

    @property
    def end_offset(self) -> int:
        """
            0-based character offset just after the last token.

            Returns
            ----------
            int
                The offset.
        """
        return self.last.end_offset if self.last is not None else 0

    def contains_offset(self, offset: int) -> bool:
        """
            Whether a character offset lies inside the node.

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            bool
                True between the first and the last token (inclusive).
        """
        return self.start_offset <= offset < self.end_offset

    def walk(self) -> Iterator["CppNode"]:
        """
            The node and every node below it, depth first, in source order (iterative: deep trees are safe).

            Returns
            ----------
            Iterator[CppNode]
                The nodes.
        """
        stack: list[CppNode] = [self]
        while stack:
            node: CppNode = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def descendants(self, *kinds: str) -> Iterator["CppNode"]:
        """
            Nodes below this one, optionally of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every kind).

            Returns
            ----------
            Iterator[CppNode]
                The nodes, in source order.
        """
        wanted: frozenset[str] = frozenset(kinds)
        walker: Iterator[CppNode] = self.walk()
        next(walker)
        for node in walker:
            if not wanted or node.kind in wanted:
                yield node

    def nearest(self, *kinds: str) -> "CppNode | None":
        """
            Closest enclosing node of some kinds (the node itself excluded).

            Parameters
            ----------
            *kinds : str
                Kinds looked for.

            Returns
            ----------
            CppNode | None
                The node, or None.
        """
        node: CppNode | None = self.parent
        while node is not None:
            if node.kind in kinds:
                return node
            node = node.parent
        return None
