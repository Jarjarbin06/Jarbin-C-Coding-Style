"""
    Syntax tree of TypeScript files (plan 27, section 5.5): the node class, the node kinds by group, the code contexts,
    the aliases of the common kinds of plan 20 and the `Vocabulary` of the frontend. A node has the generic shape of
    `jccs_api.analysis.Node`: `kind`, `first` and `last` tokens, ordered `children` (a tuple), named `fields`, and
    positions derived from its tokens. Fields that most nodes lack live in one optional dict (plan 27, section 5.10).

    Names that rules report at have an `identifier` child at their exact position, besides the string field `name`:
    declarations, parameters, `type_parameter`, `infer_type`, `mapped_type` (the key), `namespace_declaration` (one per
    dotted part), `type_reference` (one per part of a qualified name `A.B`, before the type arguments) and the tag
    names of `jsx_element` (opening and closing tags) and `jsx_self_closing`. `this` is the expression and the
    binding of a `this` parameter (field `this_parameter` of `parameter`); `this_type` is the `this` type.
"""
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.frontend import Vocabulary
from jccs_typescript.constants import TOKEN_KINDS, TRIVIA_KINDS
from jccs_typescript.lexer import TsToken


__all__ = [
    "ALIASES",
    "CONTEXTS",
    "DECLARATION_KINDS",
    "EMPTY_FIELDS",
    "EXPRESSION_KINDS",
    "JSX_KINDS",
    "NODE_KINDS",
    "STATEMENT_KINDS",
    "TYPE_KINDS",
    "TsNode",
    "VOCABULARY",
]


# Shared empty fields of the nodes that have none (never mutated: `TsNode.set` replaces it by a dict).
EMPTY_FIELDS: Mapping[str, Any] = MappingProxyType({})

# Node kinds of files and modules.
MODULE_KINDS: frozenset[str] = frozenset({
    "file", "import_declaration", "import_specifier", "import_equals", "export_declaration", "export_specifier",
    "namespace_declaration", "triple_slash_directive",
})

# Node kinds of declarations.
DECLARATION_KINDS: frozenset[str] = frozenset({
    "variable_statement", "variable_declarator", "function_declaration", "class_declaration", "interface_declaration",
    "type_alias", "enum_declaration", "enum_member", "type_parameter", "parameter", "decorator", "binding_pattern",
    "binding_element",
})

# Node kinds of classes and their members.
CLASS_KINDS: frozenset[str] = frozenset({
    "class_expression", "property_declaration", "method_declaration", "constructor", "accessor", "index_signature",
    "static_block", "semicolon_element", "heritage_clause",
})

# Node kinds of statements.
STATEMENT_KINDS: frozenset[str] = frozenset({
    "block", "empty_statement", "expression_statement", "if", "else", "for_statement", "for_in_statement",
    "for_of_statement", "while_statement", "do_statement", "switch", "case", "default", "labeled_statement", "break",
    "continue", "return", "throw", "try", "catch", "finally", "with_statement", "debugger_statement",
})

# Node kinds of expressions (`instantiation_expression` is `f<T>` without a call, TypeScript 4.7).
EXPRESSION_KINDS: frozenset[str] = frozenset({
    "call", "new_expression", "member_access", "element_access", "identifier", "this", "super", "arrow_function",
    "function_expression", "object_literal", "property_assignment", "spread", "array_literal", "template_literal",
    "tagged_template", "string", "number", "bigint", "regex", "null", "boolean", "binary", "logical", "assignment",
    "unary", "update", "conditional", "parenthesized", "as_expression", "type_assertion", "satisfies_expression",
    "non_null", "await", "yield", "delete", "typeof", "void", "comma", "instantiation_expression",
})

# Node kinds of types.
TYPE_KINDS: frozenset[str] = frozenset({
    "type_reference", "array_type", "tuple_type", "union_type", "intersection_type", "function_type",
    "constructor_type", "type_literal", "property_signature", "method_signature", "call_signature",
    "construct_signature", "mapped_type", "conditional_type", "infer_type", "indexed_access_type", "type_operator",
    "type_query", "import_type", "literal_type", "template_literal_type", "type_predicate", "parenthesized_type",
    "keyword_type", "this_type",
})

# Node kinds of JSX (kind `typescript:tsx` only).
JSX_KINDS: frozenset[str] = frozenset({
    "jsx_element", "jsx_self_closing", "jsx_fragment", "jsx_attribute", "jsx_spread_attribute", "jsx_expression",
    "jsx_text",
})

# Other node kinds: comments, directives and unparseable regions.
OTHER_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "error"})

# Every node kind of the TypeScript frontend (plan 27, section 5.5).
NODE_KINDS: frozenset[str] = (MODULE_KINDS | DECLARATION_KINDS | CLASS_KINDS | STATEMENT_KINDS | EXPRESSION_KINDS
                              | TYPE_KINDS | JSX_KINDS | OTHER_KINDS)

# Code contexts a token or a node can be in (plan 27, section 5.5).
CONTEXTS: frozenset[str] = frozenset({
    "file_scope", "module_body", "namespace_body", "class_body", "interface_body", "type_literal", "function_header",
    "function_body", "arrow_body", "static_block", "control_header", "for_header", "condition", "initializer",
    "type_annotation", "decorator", "jsx", "template", "comment", "string",
})

# Kinds of the functions that may have a body (`function_definition` alias and `function_body` context). A
# `function_declaration` or `method_declaration` without body (an overload) keeps its kind: its field `body` is None.
FUNCTION_LIKE_KINDS: frozenset[str] = frozenset({
    "function_declaration", "method_declaration", "constructor", "accessor", "function_expression", "arrow_function",
})

# Common kinds of plan 20 that stand for several TypeScript kinds (the others are used as they are), and the
# structural contexts that the generic primitives of JCCS derive from the kinds of the ancestors of a node.
ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "loop": frozenset({"for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement"}),
    "import": frozenset({"import_declaration", "import_equals"}),
    "class_definition": frozenset({"class_declaration", "class_expression"}),
    "function_definition": FUNCTION_LIKE_KINDS,
    "type_assertion": frozenset({"as_expression"}),
    "operator": frozenset({"punctuator"}),
    "function_body": FUNCTION_LIKE_KINDS - {"arrow_function"},
    "arrow_body": frozenset({"arrow_function"}),
    "class_body": frozenset({"class_declaration", "class_expression"}),
    "interface_body": frozenset({"interface_declaration"}),
    "namespace_body": frozenset({"namespace_declaration"}),
    "jsx": JSX_KINDS,
    "template": frozenset({"template_literal", "tagged_template", "template_literal_type"}),
})


@dataclass(slots=True, eq=False)
class TsNode:
    """
        Node of the syntax tree of a TypeScript file. Structural parts are reachable as ordered `children` and by name in
        `fields` (`fields["body"]`); scalar facts (names, modifiers, the statement terminator) live in `fields` too.
        The parent links are set once, when the node is created.
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind of the node (one of NODE_KINDS).
        first : TsToken | None
            First token (None only for the root of an empty file).
        last : TsToken | None
            Last token (None only for the root of an empty file).
        children : tuple[TsNode, ...]
            Child nodes, in source order.
        fields : Mapping[str, Any]
            Named parts and facts of the node (`EMPTY_FIELDS` when it has none).
        parent : TsNode | None
            Parent node, None for the root.
    """

    kind: str
    first: TsToken | None
    last: TsToken | None
    children: tuple["TsNode", ...] = ()
    fields: Mapping[str, Any] = EMPTY_FIELDS
    parent: "TsNode | None" = field(default=None, repr=False)

    def __post_init__(self) -> None:
        """
            Set the parent link of every child.

            Returns
            ----------
            None
                Nothing.
        """
        for child in self.children:
            child.parent = self

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<function_declaration 3:1-5:2>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<{self.kind} {self.line}:{self.column}-{self.end_line}:{self.end_column}>"

    def set(self, key: str, value: Any) -> None:
        """
            Set one field (the shared empty fields become a dict of the node).

            Parameters
            ----------
            key : str
                Field name.
            value : Any
                Its value.

            Returns
            ----------
            None
                Nothing.
        """
        if self.fields is EMPTY_FIELDS:
            self.fields = {key: value}
        else:
            self.fields[key] = value  # type: ignore[index]

    @property
    def name(self) -> str | None:
        """
            Name carried by the node (declaration, member, identifier, parameter...), if any. An `identifier` node
            without a `name` field is named by its token (unicode escapes decoded).

            Returns
            ----------
            str | None
                The name, or None.
        """
        value: Any = self.fields.get("name")
        if value is None and self.kind == "identifier" and self.first is not None:
            return self.first.name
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
        return self.last.offset + len(self.last.text) if self.last is not None else 0

    def walk(self) -> Iterator["TsNode"]:
        """
            The node and every node below it, depth first, in source order. Iterative, with a stack of child
            iterators: deep trees are safe and no child tuple is copied (plan 27, section 5.10).

            Returns
            ----------
            Iterator[TsNode]
                The nodes.
        """
        yield self
        stack: list[Iterator[TsNode]] = [iter(self.children)]
        push: Any = stack.append
        pop: Any = stack.pop
        while stack:
            for node in stack[-1]:
                yield node
                if node.children:
                    push(iter(node.children))
                    break
            else:
                pop()

    def descendants(self, *kinds: str) -> Iterator["TsNode"]:
        """
            Nodes below this one, optionally of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every kind).

            Returns
            ----------
            Iterator[TsNode]
                The nodes, in source order.
        """
        wanted: frozenset[str] = frozenset(kinds)
        walker: Iterator[TsNode] = self.walk()
        next(walker)
        for node in walker:
            if not wanted or node.kind in wanted:
                yield node

    def nearest(self, *kinds: str) -> "TsNode | None":
        """
            Closest enclosing node of some kinds (the node itself excluded).

            Parameters
            ----------
            *kinds : str
                Kinds looked for.

            Returns
            ----------
            TsNode | None
                The node, or None.
        """
        node: TsNode | None = self.parent
        while node is not None:
            if node.kind in kinds:
                return node
            node = node.parent
        return None


# What the frontend produces (plan 27, section 5.5).
VOCABULARY: Vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, node_kinds=NODE_KINDS, contexts=CONTEXTS,
                                    aliases=ALIASES)
