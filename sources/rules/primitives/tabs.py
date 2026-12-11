from collections.abc import Iterator

from sources.analysis.source import Line, visual_width
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import CLOSING_TEXTS
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive, node_finding
from sources.rules.primitives.indentation import _Layout, _leading
from sources.rules.primitives.layout import first_code_of_line


# Modes of `tab_indentation`: spaces in the indentation, level of each line, deepest level of a function.
TAB_INDENTATION_MODES: tuple[str, ...] = ("spaces", "levels", "depth")


class _TabLayout(_Layout):
    """
        Expected indentation levels of a file indented with one tab per level: `case` labels are aligned with
        their `switch`, the statements under them are one level deeper. Every item is recorded with its level.
        (_Layout)

        Attributes
        ----------
        items : list[tuple[Node, int]]
            Every block item and its expected level, in visiting order.
    """

    def __init__(self, unit: CUnit) -> None:
        """
            Compute the layout.

            Parameters
            ----------
            unit : CUnit
                The file.

            Returns
            ----------
            None
                Nothing.
        """
        self.items: list[tuple[Node, int]] = []
        super().__init__(unit, 1)

    def _actual(self, line: int) -> int | None:
        """
            Number of tabs indenting a line.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            int | None
                The level, or None when the indentation holds a space.
        """
        leading: str = _leading(self.unit.source.line(line))
        return None if " " in leading else len(leading)

    def _item(self, node: Node, depth: int, high: int | None = None) -> None:
        """
            Record a block item, its level and its content.

            Parameters
            ----------
            node : Node
                The item.
            depth : int
                Expected level of its first line.
            high : int | None
                Highest accepted level (unused: levels are exact).

            Returns
            ----------
            None
                Nothing.
        """
        if node.kind is not NodeKind.ERROR:
            self.items.append((node, depth))
        super()._item(node, depth, high)

    def _content(self, node: Node, depth: int) -> None:
        """
            Record the nested items of a node; a `switch` body keeps its `case` labels (and a label that follows
            another one) at the level of the switch.

            Parameters
            ----------
            node : Node
                The node.
            depth : int
                Its level.

            Returns
            ----------
            None
                Nothing.
        """
        if node.kind is NodeKind.CASE_STATEMENT:
            statement: Node | None = node.fields.get("statement")
            if statement is not None:
                self._item(statement, depth if statement.kind is NodeKind.CASE_STATEMENT else depth + 1)
            return
        body: Node | None = node.fields.get("body") if node.kind is NodeKind.SWITCH_STATEMENT else None
        if body is None or body.kind is not NodeKind.COMPOUND_STATEMENT:
            super()._content(node, depth)
            return
        self._expect(body.first, depth)
        self._expect(body.last, depth)
        for child in body.children:
            self._item(child, depth if child.kind is NodeKind.CASE_STATEMENT else depth + 1)


def _label_lines(unit: CUnit) -> frozenset[int]:
    """
        Lines that start with a goto label (labels are not indented like statements).

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        frozenset[int]
            The lines.
    """
    lines: set[int] = set()
    for label in unit.nodes(NodeKind.LABELED_STATEMENT):
        token: Token | None = label.fields.get("name_token")
        if token is not None:
            lines.add(token.line)
    return frozenset(lines)


def _code_lines(unit: CUnit) -> Iterator[tuple[Line, Token]]:
    """
        Lines whose first token is code: not a comment, not a directive, not in a comment, a string or a part of
        the file that does not parse.

        Parameters
        ----------
        unit : CUnit
            The file.

        Returns
        ----------
        Iterator[tuple[Line, Token]]
            (line, first token) pairs.
    """
    for line in unit.source.lines:
        token: Token | None = first_code_of_line(unit, line.number)
        if token is None or token.kind is TokenKind.COMMENT or token.in_directive or token.line != line.number or unit.in_error(token.offset):
            continue
        yield line, token


class TabIndentation(Primitive):
    """
        Indentation made of tabs, one per level. Modes: `spaces` (no space before a tab and never a whole tab
        width of spaces in the indentation of a code line), `levels` (a line that starts a statement or a
        declaration starts at the column of its level, `case` labels at the level of their `switch`; a
        continuation line starts to the right of its statement, a closing bracket at least at its level), and
        `depth` (the first item of each block deeper than `max` levels inside a function). Comments,
        directives, goto labels and unparsed regions are not checked.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "tab_indentation".
    """

    kind = "tab_indentation"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, required=True, choices=TAB_INDENTATION_MODES, description="What is checked."),
        ArgumentSpec("tab_width", ArgumentType.INT, default=8, minimum=1, description="Columns between two tab stops."),
        ArgumentSpec("max", ArgumentType.INT, default=3, minimum=1, description="Deepest accepted level inside a function (depth mode)."),
    )
    default_message = "{code}: bad indentation"

    def _spaces(self, unit: CUnit, tab_width: int) -> Iterator[Finding]:
        """
            Spaces used where tabs are expected.

            Parameters
            ----------
            unit : CUnit
                The file.
            tab_width : int
                Columns between two tab stops.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for line, token in _code_lines(unit):
            leading: str = _leading(line)
            position: int = leading.find(" \t")
            if position < 0:
                position = leading.find(" " * tab_width)
            if position >= 0:
                yield Finding(unit.path, line.number, position + 1, value=visual_width(leading, tab_width), node_key=line.number)

    def _levels(self, unit: CUnit, tab_width: int) -> Iterator[Finding]:
        """
            Indentation level of every code line.

            Parameters
            ----------
            unit : CUnit
                The file.
            tab_width : int
                Columns between two tab stops.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        layout: _TabLayout = _TabLayout(unit)
        labels: frozenset[int] = _label_lines(unit)
        for line, token in _code_lines(unit):
            if line.number in labels:
                continue
            leading: str = _leading(line)
            width: int = visual_width(leading, tab_width)
            low, high, exact = layout.expected(token)
            if exact:
                if width != low * tab_width:
                    yield Finding(unit.path, line.number, 1, value=width, limit=low * tab_width, node_key=line.number)
                continue
            minimum: int = low * tab_width if token.text in CLOSING_TEXTS else (low - 1) * tab_width + 1
            if width < minimum:
                yield Finding(unit.path, line.number, 1, value=width, limit=minimum, node_key=line.number)

    def _depth(self, unit: CUnit, limit: int) -> Iterator[Finding]:
        """
            First item of each block that is deeper than the limit inside a function.

            Parameters
            ----------
            unit : CUnit
                The file.
            limit : int
                Deepest accepted level.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        layout: _TabLayout = _TabLayout(unit)
        reported: set[int] = set()
        for node, depth in layout.items:
            if depth != limit + 1 or node.nearest(NodeKind.FUNCTION_DEFINITION) is None:
                continue
            group: int = id(node.parent)
            if group not in reported:
                reported.add(group)
                yield node_finding(unit.path, node, value=depth, limit=limit)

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
        mode: str = run.parameters["mode"]
        tab_width: int = run.parameters["tab_width"]
        for unit in run.units():
            if mode == "spaces":
                yield from self._spaces(unit, tab_width)
            elif mode == "levels":
                yield from self._levels(unit, tab_width)
            else:
                yield from sorted(self._depth(unit, run.parameters["max"]), key=lambda finding: (finding.line, finding.column))
