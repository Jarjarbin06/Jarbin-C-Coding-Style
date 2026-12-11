"""
    Shared helpers of the C++ fixers: the analysis of the text a fixer receives (a `FixContext` carries no unit for the
    files of an addon language), whitespace-only edit checks, and the search of tokens and nodes at the position of a
    diagnostic.
"""
from collections import OrderedDict
from collections.abc import Iterable, Iterator
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit


__all__ = ["LANGUAGES", "analysed", "diagnostic_position", "innermost", "line_tokens", "whitespace_edits"]


# Languages the C++ fixers fix.
LANGUAGES: tuple[str, ...] = ("cpp",)

# Most analysed texts kept in memory: a fix pass asks the fixers once per diagnostic of the same text.
CACHE_SIZE: int = 16

# Characters a safe edit may remove or insert.
WHITESPACE: frozenset[str] = frozenset(" \t\r\n\f\v")

# Analysed texts, by (path, text), most recent last.
_UNITS: "OrderedDict[tuple[str, str], CppUnit]" = OrderedDict()


def analysed(context: FixContext) -> CppUnit:
    """
        Unit of the file of a fix context (analysed alone with its own names, at the default standard; cached).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        CppUnit
            The unit.
    """
    key: tuple[str, str] = (context.source.path, context.source.text)
    unit: CppUnit | None = _UNITS.get(key)
    if unit is not None:
        _UNITS.move_to_end(key)
        return unit
    frontend: CppFrontend = CppFrontend()
    unit = frontend.analyse(context.source, frontend.hints((context.source,), {}))
    _UNITS[key] = unit
    while len(_UNITS) > CACHE_SIZE:
        _UNITS.popitem(last=False)
    return unit


def diagnostic_position(context: FixContext) -> tuple[int, int]:
    """
        Line and column of the diagnostic of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        tuple[int, int]
            (line, column), 1-based.
    """
    location: Any = context.diagnostic.location
    return int(location.line), int(location.column)


def whitespace_edits(text: str, edits: Iterable[tuple[int, int, str]]) -> tuple[Edit, ...]:
    """
        Edits of a safe fix, when every one replaces whitespace by whitespace (else none: the fix is not safe).

        Parameters
        ----------
        text : str
            Text of the file.
        edits : Iterable[tuple[int, int, str]]
            (start, end, replacement) offsets.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, sorted; empty when one is not whitespace-only or changes nothing.
    """
    result: list[Edit] = []
    for start, end, replacement in edits:
        if not 0 <= start <= end <= len(text) or not set(text[start:end]) <= WHITESPACE or not set(replacement) <= WHITESPACE:
            return ()
        if text[start:end] != replacement:
            result.append(Edit(start, end, replacement))
    return tuple(sorted(result))


def line_tokens(unit: CppUnit, line: int, column: int = 1) -> Iterator[CppToken]:
    """
        Tokens that start on a line at or after a column.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        Iterator[CppToken]
            The tokens.
    """
    for token in unit.tokens:
        if token.line > line:
            return
        if token.line == line and token.column >= column:
            yield token


def innermost(unit: CppUnit, kinds: Iterable[str], line: int, column: int) -> CppNode | None:
    """
        Smallest node of some kinds that holds a position (or, when none holds it, the first one that starts on its
        line).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        kinds : Iterable[str]
            Node kinds.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        CppNode | None
            The node.
    """
    wanted: frozenset[str] = frozenset(kinds)
    holding: CppNode | None = None
    on_line: CppNode | None = None
    for node in unit.tree.walk():
        if node.kind not in wanted or node.first is None:
            continue
        if (node.line, node.column) <= (line, column) <= (node.end_line, node.end_column):
            if holding is None or node.end_offset - node.start_offset <= holding.end_offset - holding.start_offset:
                holding = node
        if on_line is None and node.line == line:
            on_line = node
    return holding or on_line
