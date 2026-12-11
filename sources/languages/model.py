from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, Self, TypeAlias, runtime_checkable


# What `LanguageFrontend.hints` returns and `analyse` receives: free data of the lexical pre-pass, by name.
ProjectHints: TypeAlias = Mapping[str, Any]


@dataclass(frozen=True, slots=True, order=True)
class Position:
    """
        A place in the decoded text of a file (plan 19, section 5.1).
        (dataclass)

        Attributes
        ----------
        line : int
            1-based line.
        column : int
            1-based column, in code points.
        offset : int
            0-based character offset (-1 when unknown).
    """

    line: int
    column: int
    offset: int = -1


@runtime_checkable
class Token(Protocol):
    """
        Generic shape of a token (plan 20, section 5.1): what every frontend's tokens provide. The C tokens of
        `sources/analysis/tokens.py` implement it; their kinds are `StrEnum` values, so plain strings.
        (Protocol)

        Attributes
        ----------
        kind : str
            Kind of the token (`identifier`, `comment`, ...).
        text : str
            Exact text, so that joining every token gives the file back.
        index : int
            Position in the token stream.
        offset : int
            0-based character offset of the first character.
        line : int
            1-based line of the first character.
        column : int
            1-based column of the first character.
        end_line : int
            1-based line of the last character.
        end_column : int
            1-based column just after the last character.
    """

    kind: str
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int


@runtime_checkable
class Node(Protocol):
    """
        Generic shape of a syntax tree node (plan 20, section 5.1). The C nodes of `sources/analysis/syntax.py`
        implement it.
        (Protocol)

        Attributes
        ----------
        kind : str
            Kind of the node (`function_definition`, ...).
        first : Any
            First token, or None for the root of an empty file.
        last : Any
            Last token, or None for the root of an empty file.
        children : Sequence[Any]
            Child nodes, in source order.
        fields : Mapping[str, Any]
            Named parts and facts of the node.
    """

    kind: str
    first: Any
    last: Any
    children: Sequence[Any]
    fields: Mapping[str, Any]

    @property
    def line(self) -> int:
        """
            1-based line of the first token.

            Returns
            ----------
            int
                The line.
        """

    @property
    def column(self) -> int:
        """
            1-based column of the first token.

            Returns
            ----------
            int
                The column.
        """

    @property
    def end_line(self) -> int:
        """
            1-based line of the last token.

            Returns
            ----------
            int
                The line.
        """

    @property
    def end_column(self) -> int:
        """
            1-based column just after the last token.

            Returns
            ----------
            int
                The column.
        """

    def walk(self) -> Iterator[Any]:
        """
            The node and every node below it, depth first.

            Returns
            ----------
            Iterator[Any]
                The nodes.
        """

    def descendants(self, *kinds: str) -> Iterator[Any]:
        """
            Nodes below this one, optionally of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every kind).

            Returns
            ----------
            Iterator[Any]
                The nodes.
        """

    def nearest(self, *kinds: str) -> Any:
        """
            Closest enclosing node of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds looked for.

            Returns
            ----------
            Any
                The node, or None.
        """


@runtime_checkable
class Facts(Protocol):
    """
        JSON-serialisable summary of a unit, cached by content and hints, from which `LanguageFrontend.link` builds
        the cross-file index (plan 20, section 5.1).
        (Protocol)
    """

    def to_dict(self) -> dict[str, Any]:
        """
            JSON-compatible form.

            Returns
            ----------
            dict[str, Any]
                The data.
        """

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """
            Rebuild facts from `to_dict`.

            Parameters
            ----------
            data : Mapping[str, Any]
                The data.

            Returns
            ----------
            Self
                The facts.
        """

    def names_defined(self) -> frozenset[str]:
        """
            Names the file defines.

            Returns
            ----------
            frozenset[str]
                The names.
        """

    def names_used(self) -> frozenset[str]:
        """
            Names the file uses.

            Returns
            ----------
            frozenset[str]
                The names.
        """
