from collections.abc import Iterator

from sources.analysis.source import Line
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import ArgumentType, Layer, NodeKind, TokenKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.rules.primitives.layout import first_code_of_line, starts_line


# Control statements whose body is indented one level deeper when it is not a block.
BODY_OWNERS: frozenset[NodeKind] = frozenset({NodeKind.WHILE_STATEMENT, NodeKind.FOR_STATEMENT, NodeKind.DO_STATEMENT, NodeKind.SWITCH_STATEMENT})

# Tokens that may close a construct at the indentation of the statement that opened it.
CLOSING_TEXTS: frozenset[str] = frozenset({"}", ")", "]"})


def _leading(line: Line) -> str:
    """
        Leading whitespace of a line.

        Parameters
        ----------
        line : Line
            The line.

        Returns
        ----------
        str
            The whitespace.
    """
    return line.text[:len(line.text) - len(line.text.lstrip(" \t"))]


class _Layout:
    """
        Expected indentation of the lines of a file, computed from its syntax tree: exact levels for lines
        that start a block item, minimum levels for continuation lines.

        Attributes
        ----------
        unit : CUnit
            The file.
        width : int
            Spaces per level.
        exact : dict[int, tuple[int, int]]
            Accepted level range of lines that start an item, by line.
        spans : list[tuple[int, int, int]]
            (start offset, end offset, level) of every item, for continuation lines.
        brace_levels : int
            Extra levels of the brackets of a control statement body.
        split_heads : bool
            Whether a function name or a record opening bracket that starts its line is at the declaration level.
    """

    def __init__(self, unit: CUnit, width: int, brace_levels: int = 0, split_heads: bool = False) -> None:
        """
            Compute the layout.

            Parameters
            ----------
            unit : CUnit
                The file.
            width : int
                Spaces per level.
            brace_levels : int
                Extra levels of the brackets of a control statement body (their content is one level deeper).
            split_heads : bool
                Whether a function name or a record opening bracket that starts its line is at the level of its
                declaration.

            Returns
            ----------
            None
                Nothing.
        """
        self.unit: CUnit = unit
        self.width: int = width
        self.brace_levels: int = brace_levels
        self.split_heads: bool = split_heads
        self.exact: dict[int, tuple[int, int]] = {}
        self.spans: list[tuple[int, int, int]] = []
        for child in unit.tree.children:
            self._item(child, 0)

    def _actual(self, line: int) -> int | None:
        """
            Indentation level actually used on a line.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            int | None
                The level, or None when the indentation is not a whole number of levels.
        """
        leading: str = _leading(self.unit.source.line(line))
        if "\t" in leading or len(leading) % self.width:
            return None
        return len(leading) // self.width

    def _expect(self, token: Token | None, low: int, high: int | None = None) -> None:
        """
            Record the accepted levels of the line of a token, when the token starts its line.

            Parameters
            ----------
            token : Token | None
                The token.
            low : int
                Lowest accepted level.
            high : int | None
                Highest accepted level (default: low).

            Returns
            ----------
            None
                Nothing.
        """
        if token is not None and starts_line(self.unit, token):
            self.exact.setdefault(token.line, (low, low if high is None else high))

    def _item(self, node: Node, depth: int, high: int | None = None) -> None:
        """
            Record a block item and its content.

            Parameters
            ----------
            node : Node
                The item.
            depth : int
                Expected level of its first line.
            high : int | None
                Highest accepted level when several are accepted (the actual one is then used for the content).

            Returns
            ----------
            None
                Nothing.
        """
        if node.kind is NodeKind.ERROR:
            return
        if high is not None and node.first is not None and starts_line(self.unit, node.first):
            actual: int | None = self._actual(node.first.line)
            if actual is not None and depth <= actual <= high:
                depth, high = actual, None
        if node.kind is not NodeKind.LABELED_STATEMENT:
            self._expect(node.first, depth, high)
        self.spans.append((node.start_offset, node.end_offset, depth))
        self._content(node, depth)

    def _compound(self, compound: Node, depth: int, children: int | None = None, children_high: int | None = None) -> None:
        """
            Record a block whose brackets are at `depth`.

            Parameters
            ----------
            compound : Node
                The COMPOUND_STATEMENT.
            depth : int
                Level of its brackets.
            children : int | None
                Level of its items (default: depth + 1).
            children_high : int | None
                Highest accepted level of its items.

            Returns
            ----------
            None
                Nothing.
        """
        self._expect(compound.first, depth)
        self._expect(compound.last, depth)
        for child in compound.children:
            self._item(child, depth + 1 if children is None else children, children_high)

    def _body(self, body: Node | None, depth: int) -> None:
        """
            Record the body of a control statement at `depth`.

            Parameters
            ----------
            body : Node | None
                The body.
            depth : int
                Level of the control statement.

            Returns
            ----------
            None
                Nothing.
        """
        if body is None:
            return
        if body.kind is NodeKind.COMPOUND_STATEMENT:
            self._compound(body, depth + self.brace_levels)
        else:
            self._item(body, depth + 1)

    def _record(self, record: Node | None, depth: int) -> None:
        """
            Record a struct, union or enum body declared at `depth`.

            Parameters
            ----------
            record : Node | None
                The specifier.
            depth : int
                Level of the declaration.

            Returns
            ----------
            None
                Nothing.
        """
        if record is None or not record.fields.get("has_body"):
            return
        if self.split_heads:
            self._expect(record.fields.get("body_open"), depth)
        self._expect(record.fields.get("body_close"), depth)
        for member in record.children:
            self._item(member, depth + 1)

    def _content(self, node: Node, depth: int) -> None:
        """
            Record the nested items of a node.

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
        kind: NodeKind = node.kind
        if kind is NodeKind.FUNCTION_DEFINITION:
            if self.split_heads:
                self._expect(node.fields["declarator"].fields.get("name_token"), depth)
            self._compound(node.fields["body"], depth)
        elif kind is NodeKind.COMPOUND_STATEMENT:
            self._compound(node, depth)
        elif kind is NodeKind.IF_STATEMENT:
            self._body(node.fields["consequence"], depth)
            self._expect(node.fields.get("else_token"), depth)
            alternative: Node | None = node.fields.get("alternative")
            if alternative is not None and alternative.kind is NodeKind.IF_STATEMENT:
                self.spans.append((alternative.start_offset, alternative.end_offset, depth))
                self._content(alternative, depth)
            else:
                self._body(alternative, depth)
        elif kind is NodeKind.SWITCH_STATEMENT:
            body: Node = node.fields["body"]
            if body.kind is NodeKind.COMPOUND_STATEMENT:
                braces: int = depth + self.brace_levels
                self._compound(body, braces, braces, braces + 1)
            else:
                self._item(body, depth + 1)
        elif kind in BODY_OWNERS:
            self._body(node.fields.get("body"), depth)
            self._expect(node.fields.get("while_token"), depth)
        elif kind is NodeKind.CASE_STATEMENT:
            statement: Node | None = node.fields.get("statement")
            if statement is not None:
                self._item(statement, depth + 1)
        elif kind is NodeKind.LABELED_STATEMENT:
            statement = node.fields.get("statement")
            if statement is not None:
                self._item(statement, depth)
        elif kind in (NodeKind.DECLARATION, NodeKind.TYPE_DEFINITION, NodeKind.FIELD_DECLARATION):
            self._record(node.fields.get("type_node"), depth)

    def expected(self, token: Token) -> tuple[int, int | None, bool]:
        """
            Accepted levels of the line starting with a token.

            Parameters
            ----------
            token : Token
                First code token of the line.

            Returns
            ----------
            tuple[int, int | None, bool]
                (lowest level, highest level or None for "at least", whether the line starts an item).
        """
        if token.line in self.exact:
            low, high = self.exact[token.line]
            return low, high, True
        depth: int = 0
        for start, end, level in self.spans:
            if start < token.offset < end:
                depth = level
        if token.text in CLOSING_TEXTS:
            return depth, None, False
        return depth + 1, None, False


class Indentation(Primitive):
    """
        Leading whitespace of lines. Modes: `tabs` (no tab in the indentation), `multiple_of` (whole number of
        `unit` spaces), `block` (level of each line from the syntax tree; continuation lines one level deeper at
        least), `preprocessor` (directives indented by their conditional nesting depth, independently of the code).
        Block comment bodies and string continuations are never checked. In `block` mode, `brace_levels` indents
        the brackets of control statement bodies (GNU: one level of 2 spaces, content one level deeper), and
        `split_heads` accepts a function name or a record opening bracket on its own line at the declaration level.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "indentation".
    """

    kind = "indentation"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, required=True, choices=("tabs", "multiple_of", "block", "preprocessor"), description="What is checked."),
        ArgumentSpec("unit", ArgumentType.INT, default=4, minimum=1, description="Spaces per indentation level."),
        ArgumentSpec("brace_levels", ArgumentType.INT, default=0, minimum=0, description="Extra levels of the brackets of a control statement body, whose content is one level deeper (block mode)."),
        ArgumentSpec("split_heads", ArgumentType.BOOL, default=False, description="A function name or a record opening bracket that starts its line is at the level of its declaration (block mode)."),
    )
    default_message = "{code}: bad indentation"

    def _code_lines(self, unit: CUnit) -> Iterator[tuple[Line, Token]]:
        """
            Lines whose first token is code (not a comment, not a directive, not inside a comment or string).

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
            if token is None or token.kind is TokenKind.COMMENT or token.in_directive or unit.in_error(token.offset):
                continue
            yield line, token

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
        width: int = run.parameters["unit"]
        for unit in run.units():
            if mode == "tabs":
                for line in unit.source.lines:
                    leading: str = _leading(line)
                    if "\t" in leading:
                        yield Finding(unit.path, line.number, leading.index("\t") + 1, value="tab", node_key=line.number)
            elif mode == "multiple_of":
                for line, token in self._code_lines(unit):
                    leading = _leading(line)
                    if "\t" not in leading and len(leading) % width:
                        yield Finding(unit.path, line.number, 1, value=len(leading), limit=width, node_key=line.number)
            elif mode == "preprocessor":
                for directive in unit.directives:
                    leading = _leading(unit.source.line(directive.line))
                    expected: int = directive.depth * width
                    if leading != " " * expected:
                        yield Finding(unit.path, directive.line, 1, name=directive.name, value=len(leading), limit=expected, node_key=directive.line)
            else:
                layout: _Layout = _Layout(unit, width, run.parameters["brace_levels"], run.parameters["split_heads"])
                for line, token in self._code_lines(unit):
                    leading = _leading(line)
                    if "\t" in leading:
                        continue
                    low, high, exact = layout.expected(token)
                    level: float = len(leading) / width
                    if (exact and high is not None and not low <= level <= high) or (high is None and level < low) or (exact and high is not None and level != int(level)):
                        yield Finding(unit.path, line.number, 1, value=len(leading), limit=low * width, node_key=line.number)
