"""
    Syntax tree of C++ files (plan 24, section 5.5): the node class (the node kinds, the code contexts and the aliases
    of the common kinds of plan 20 live in `jccs_cpp.constants`). A node has the generic shape of `jccs_api.analysis.Node`: `kind`, `first` and `last`
    tokens, ordered `children`, named `fields`, and positions derived from its tokens.
"""
from collections.abc import Iterable, Iterator
from typing import Any

from jccs_cpp.lexer import CppToken


__all__ = [
    "CONTAINER_KINDS",
    "CppNode",
]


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
            The node and every node below it, depth first, in source order (iterative: deep trees are safe). A stack of
            child iterators avoids pushing and reversing every child list (plan 26, SPEED-01).

            Returns
            ----------
            Iterator[CppNode]
                The nodes.
        """
        yield self
        stack: list[Iterator[CppNode]] = [iter(self.children)]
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
