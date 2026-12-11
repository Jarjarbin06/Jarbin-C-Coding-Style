from collections.abc import Iterator

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import BLOCK_OWNERS, RECORD_KINDS
from sources.enums import ArgumentType, Layer, NodeKind
from sources.rules.arguments import ArgumentSpec
from sources.rules.primitives.base import CheckRun, Finding, Primitive
from sources.rules.primitives.layout import ends_line, next_code, starts_line


def _brace_finding(unit: CUnit, token: Token, reason: str) -> Finding:
    """
        Finding located on a brace.

        Parameters
        ----------
        unit : CUnit
            File of the brace.
        token : Token
            The brace.
        reason : str
            What is wrong.

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(unit.path, token.line, token.column, token.end_line, token.end_column, name=token.text, value=reason, node_key=token.index)


def _required_follower(compound: Node) -> str | None:
    """
        Keyword that must follow a closing brace on the same line (`else` after an if body that has an else
        branch, `while` after a do body).

        Parameters
        ----------
        compound : Node
            A COMPOUND_STATEMENT.

        Returns
        ----------
        str | None
            The keyword, or None when the brace must be alone.
    """
    parent: Node | None = compound.parent
    if parent is None:
        return None
    if parent.kind is NodeKind.IF_STATEMENT and parent.fields.get("consequence") is compound and parent.fields.get("alternative") is not None:
        return "else"
    if parent.kind is NodeKind.DO_STATEMENT and parent.fields.get("body") is compound:
        return "while"
    return None


class BracePlacement(Primitive):
    """
        Position of curly brackets: an opening bracket is at the end of the line of the content it follows, except
        for function definitions where it is alone on its line; a closing bracket is alone on its line, except
        before `else` / `while` (do-while) and at the end of struct, union and enum declarations. With
        `open_line = own`, opening brackets of blocks and of struct, union and enum bodies are alone on their line
        (a body written on one line is accepted); with `cuddle = false`, a closing bracket is alone on its line even
        before `else` / `while`.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "brace_placement".
    """

    kind = "brace_placement"
    layer = Layer.SYNTAX
    parameters = (
        ArgumentSpec("check_open", ArgumentType.BOOL, default=True, description="Check opening brackets."),
        ArgumentSpec("check_close", ArgumentType.BOOL, default=True, description="Check closing brackets."),
        ArgumentSpec("open_line", ArgumentType.ENUM, default="end", choices=("end", "own"), description="Opening brackets of blocks and records: at the end of the line, or alone on their own line."),
        ArgumentSpec("cuddle", ArgumentType.BOOL, default=True, description="A closing bracket is followed by `else` / `while` on its line (false: alone on its line)."),
    )
    default_message = "{code}: {value}"

    def _function_body(self, unit: CUnit, definition: Node, check_open: bool, check_close: bool) -> Iterator[Finding]:
        """
            Brackets of a function body.

            Parameters
            ----------
            unit : CUnit
                The file.
            definition : Node
                The FUNCTION_DEFINITION.
            check_open : bool
                Whether opening brackets are checked.
            check_close : bool
                Whether closing brackets are checked.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        body: Node = definition.fields["body"]
        opening: Token = body.first  # type: ignore[assignment]
        closing: Token = body.last  # type: ignore[assignment]
        if check_open and not (starts_line(unit, opening) and ends_line(unit, opening)):
            yield _brace_finding(unit, opening, "the opening bracket of a function must be alone on its line")
        if check_close and not (starts_line(unit, closing) and ends_line(unit, closing)):
            yield _brace_finding(unit, closing, "closing bracket must be alone on its line")

    def _block(self, unit: CUnit, compound: Node, check_open: bool, check_close: bool, own_line: bool = False, cuddle: bool = True) -> Iterator[Finding]:
        """
            Brackets of a block inside a function.

            Parameters
            ----------
            unit : CUnit
                The file.
            compound : Node
                The COMPOUND_STATEMENT.
            check_open : bool
                Whether opening brackets are checked.
            check_close : bool
                Whether closing brackets are checked.
            own_line : bool
                Whether an opening bracket is alone on its line instead of at the end of the line.
            cuddle : bool
                Whether a closing bracket is followed by `else` / `while` on its line.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        parent: Node | None = compound.parent
        opening: Token = compound.first  # type: ignore[assignment]
        closing: Token = compound.last  # type: ignore[assignment]
        if check_open and parent is not None and parent.kind in BLOCK_OWNERS:
            if own_line and not (starts_line(unit, opening) and ends_line(unit, opening)):
                yield _brace_finding(unit, opening, "opening bracket must be alone on its line")
            elif not own_line and (starts_line(unit, opening) or not ends_line(unit, opening)):
                yield _brace_finding(unit, opening, "opening bracket must be at the end of the line")
        if not check_close:
            return
        follower: str | None = _required_follower(compound) if cuddle else None
        following: Token | None = next_code(unit, closing)
        if not starts_line(unit, closing):
            yield _brace_finding(unit, closing, "closing bracket must be alone on its line")
        elif follower is not None:
            if following is None or following.text != follower or following.line != closing.line:
                yield _brace_finding(unit, closing, f"closing bracket must be followed by '{follower}' on the same line")
        elif not ends_line(unit, closing):
            yield _brace_finding(unit, closing, "closing bracket must be alone on its line")

    def _record(self, unit: CUnit, record: Node, check_open: bool, check_close: bool, own_line: bool = False) -> Iterator[Finding]:
        """
            Brackets of a struct, union or enum body.

            Parameters
            ----------
            unit : CUnit
                The file.
            record : Node
                The specifier node.
            check_open : bool
                Whether opening brackets are checked.
            check_close : bool
                Whether closing brackets are checked.
            own_line : bool
                Whether an opening bracket is alone on its line (a body written on one line is accepted).

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        opening: Token | None = record.fields.get("body_open")
        closing: Token | None = record.fields.get("body_close")
        if own_line:
            if opening is None or closing is None or opening.line == closing.line:
                return
            if check_open and not (starts_line(unit, opening) and ends_line(unit, opening)):
                yield _brace_finding(unit, opening, "opening bracket must be alone on its line")
            if check_close and not starts_line(unit, closing):
                yield _brace_finding(unit, closing, "closing bracket must be alone on its line")
            return
        if check_open and opening is not None and (starts_line(unit, opening) or not ends_line(unit, opening)):
            yield _brace_finding(unit, opening, "opening bracket must be at the end of the line")
        if check_close and closing is not None and not starts_line(unit, closing):
            yield _brace_finding(unit, closing, "closing bracket must be alone on its line")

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
        check_open: bool = run.parameters["check_open"]
        check_close: bool = run.parameters["check_close"]
        own_line: bool = run.parameters["open_line"] == "own"
        cuddle: bool = run.parameters["cuddle"]
        for unit in run.units():
            found: list[Finding] = []
            bodies: set[int] = set()
            for definition in unit.nodes(NodeKind.FUNCTION_DEFINITION):
                bodies.add(id(definition.fields["body"]))
                found.extend(self._function_body(unit, definition, check_open, check_close))
            for compound in unit.nodes(NodeKind.COMPOUND_STATEMENT):
                if id(compound) in bodies or (compound.parent is not None and compound.parent.kind is NodeKind.PARENTHESIZED_EXPRESSION):
                    continue
                found.extend(self._block(unit, compound, check_open, check_close, own_line, cuddle))
            for record in unit.nodes(*RECORD_KINDS):
                if record.fields.get("has_body"):
                    found.extend(self._record(unit, record, check_open, check_close, own_line))
            yield from sorted(found, key=lambda finding: (finding.line, finding.column))
