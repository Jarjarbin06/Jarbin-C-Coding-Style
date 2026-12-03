from collections.abc import Iterable, Iterator
from typing import Any

from sources.analysis.tokens import Token
from sources.enums import NodeKind


class Node:
    """
        Node of the syntax tree of a C or H file. Structural parts are reachable both as ordered `children`
        and by name in `fields` (e.g. `fields["body"]`); scalar facts (names, operators, storage) live in
        `fields` too.

        Attributes
        ----------
        kind : NodeKind
            Kind of the node.
        first : Token | None
            First token of the node (None only for the root of an empty file).
        last : Token | None
            Last token of the node (None only for the root of an empty file).
        children : list[Node]
            Child nodes, in source order.
        parent : Node | None
            Parent node, or None for the root.
        fields : dict[str, Any]
            Named parts and facts of the node.
    """

    __slots__ = ("kind", "first", "last", "children", "parent", "fields")

    def __init__(self, kind: NodeKind, first: Token | None, last: Token | None, children: Iterable["Node | None"] = (), **fields: Any) -> None:
        """
            Create a node and attach its children.

            Parameters
            ----------
            kind : NodeKind
                Kind of the node.
            first : Token | None
                First token of the node.
            last : Token | None
                Last token of the node.
            children : Iterable[Node | None]
                Child nodes in source order (None entries are dropped).
            **fields : Any
                Named parts and facts of the node.

            Returns
            ----------
            None
                Nothing.
        """
        self.kind: NodeKind = kind
        self.first: Token | None = first
        self.last: Token | None = last
        self.children: list[Node] = [child for child in children if child is not None]
        self.parent: Node | None = None
        self.fields: dict[str, Any] = fields
        for child in self.children:
            child.parent = self

    def __repr__(self) -> str:
        """
            Short debug representation, e.g. `<if_statement 3:5-5:6>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<{self.kind.value} {self.line}:{self.column}-{self.end_line}:{self.end_column}>"

    @property
    def name(self) -> str | None:
        """
            Name carried by the node (function, variable, tag, called function...), if any.

            Returns
            ----------
            str | None
                The name, or None.
        """
        return self.fields.get("name")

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
                True when the offset is between the first and the last token (inclusive).
        """
        return self.start_offset <= offset < self.end_offset

    def walk(self) -> Iterator["Node"]:
        """
            Iterate over the node and all its descendants, in pre-order.

            Returns
            ----------
            Iterator[Node]
                The nodes.
        """
        stack: list[Node] = [self]
        while stack:
            node: Node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def ancestors(self) -> Iterator["Node"]:
        """
            Iterate over the parents of the node, nearest first.

            Returns
            ----------
            Iterator[Node]
                The ancestors.
        """
        node: Node | None = self.parent
        while node is not None:
            yield node
            node = node.parent

    def nearest(self, *kinds: NodeKind) -> "Node | None":
        """
            Nearest ancestor of one of the given kinds.

            Parameters
            ----------
            *kinds : NodeKind
                Accepted kinds.

            Returns
            ----------
            Node | None
                The ancestor, or None.
        """
        for ancestor in self.ancestors():
            if ancestor.kind in kinds:
                return ancestor
        return None

    def descendants(self, *kinds: NodeKind) -> Iterator["Node"]:
        """
            Iterate over the descendants (the node excluded) of the given kinds, in pre-order.

            Parameters
            ----------
            *kinds : NodeKind
                Accepted kinds (all kinds when none is given).

            Returns
            ----------
            Iterator[Node]
                The matching descendants.
        """
        for node in self.walk():
            if node is not self and (not kinds or node.kind in kinds):
                yield node
