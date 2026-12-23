"""
    Primitives of the C++ addon: layout and lexical family (plan 24, section 7.2). Each primitive is a thin wrapper
    around an `*_issues(unit, parameters)` function that returns `Issue`s: a position, a value, message data and the
    whitespace edits that resolve it. The safe fixers of `jccs_cpp.fixers` call the same functions on the text they
    fix, so a fix always does exactly what the finding describes, and the verifier proves it changes whitespace only.
"""
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_cpp.constants import (ASSIGNMENT_OPERATORS, COMMENT_TARGETS, CV_QUALIFIERS, DIRECTIVE_COMMENT_PATTERN, INCLUDE_DIRECTIVES, LANGUAGE,
                                LAYOUT_KINDS, LOOP_AND_IF_KINDS, NOT_SYNTAX_KINDS, POINTER_OPERATORS, TARGET_LABELS)
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.settings import standard_of
from jccs_cpp.unit import CppUnit


__all__ = [
    "BlankLines",
    "BraceCheck",
    "BracePlacement",
    "BraceUsage",
    "CommentRegex",
    "CommentStyle",
    "DeclaratorLayout",
    "DirectiveLayout",
    "Indentation",
    "Issue",
    "LineLength",
    "LiteralForm",
    "NamespaceComment",
    "PRIMITIVES",
    "PrecedingComment",
    "Spacing",
    "StatementsPerLine",
    "blank_line_issues",
    "brace_placement_issues",
    "brace_usage_issues",
    "comment_anchor",
    "comment_candidates",
    "comment_style_of",
    "counted_comments",
    "declaration_start",
    "declarator_issues",
    "directive_issues",
    "has_preceding_comment",
    "indentation_issues",
    "issues_at",
    "longest_digit_run",
    "merged",
    "namespace_comment_issues",
    "spacing_issues",
    "statements_by_line",
]


# Control statements whose body (`body`, or `then` for `if`) is checked by the brace and indentation primitives.
CONTROL_KINDS: frozenset[str] = frozenset({"if", "for_statement", "range_for_statement", "while_statement", "do_statement", "switch"})

# Node kinds of directive lines (never indented by the indentation primitive: `cpp:directive_layout` checks them).
DIRECTIVE_NODE_KINDS: frozenset[str] = frozenset({"directive", "include", "macro_definition"})

# Labels of a switch body (their statements are one level deeper).
SWITCH_LABEL_KINDS: frozenset[str] = frozenset({"case", "default"})

# Keywords followed by a parenthesised header (`keyword_paren` of `cpp:spacing`).
PAREN_KEYWORDS: frozenset[str] = frozenset({"if", "for", "while", "switch", "catch"})

# Binary operators the spacing primitive leaves alone (member access, subscripts, scope, comma).
UNSPACED_OPERATORS: frozenset[str] = frozenset({".", "->", ".*", "->*", "[]", ",", "::"})

# Choices of the brace placement of one construct.
PLACEMENTS: tuple[str, ...] = ("same_line", "next_line", "any")

# Choices of the `namespace_indent` and `case_indent` levels of `cpp:indentation` (`any`: either level).
LEVEL_CHOICES: tuple[str, ...] = ("0", "1", "any")

# Choices of `access_specifier_offset` (spaces after the class indentation; `any`: up to one indentation step).
OFFSET_CHOICES: tuple[str, ...] = ("0", "1", "2", "3", "4", "any")

# Value of `width` that measures the indentation step of each file.
AUTO_WIDTH: str = "auto"

# Indentation step used for a new line when a fix cannot measure the one of the file.
DEFAULT_STEP: str = "    "

# Tab width used to measure visual columns (`cpp:line_length`, `measure = visual_columns`).
TAB_WIDTH: int = 8

# Exemptions of `cpp:line_length` (the cases the Google guide lists).
LINE_EXEMPTIONS: tuple[str, ...] = ("include", "guard", "url_comment", "string", "using")

# A URL in a comment (`url_comment` exemption).
URL_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S")

# Placeholder of the namespace name in the format of `cpp:namespace_comment`.
NAME_PLACEHOLDER: str = "{name}"

# Integer and floating literal suffix letters (`u`, `l`, `f`, `z`), stripped before counting digits.
LITERAL_SUFFIX: re.Pattern[str] = re.compile(r"(?:[uUlLfFzZ]+|_\w*|[A-Za-z_]\w*)$")


@dataclass(frozen=True, slots=True)
class Issue:
    """
        One layout problem: where it is, what was found, the message data, and the whitespace edits that resolve it.
        (dataclass)

        Attributes
        ----------
        line : int
            1-based line.
        column : int
            1-based column.
        value : str
            Kind of problem (also how a fixer finds the issue of a diagnostic again).
        data : Mapping[str, Any]
            Message placeholders.
        edits : tuple[tuple[int, int, str], ...]
            (start, end, replacement) character offsets in the text; empty when no safe edit exists.
        name : str | None
            Name of the item, for `{name}`.
    """

    line: int
    column: int
    value: str
    data: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    edits: tuple[tuple[int, int, str], ...] = ()
    name: str | None = None

    def finding(self, path: str) -> Finding:
        """
            The finding of this issue.

            Parameters
            ----------
            path : str
                File of the issue.

            Returns
            ----------
            Finding
                The finding.
        """
        return Finding(path, self.line, self.column, name=self.name, value=self.value, data=self.data)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def merged(specs: Sequence[ArgumentSpec], given: Mapping[str, Any]) -> dict[str, Any]:
    """
        Parameters of a check with the defaults of a primitive for the keys it does not give.

        Parameters
        ----------
        specs : Sequence[ArgumentSpec]
            Parameters of the primitive.
        given : Mapping[str, Any]
            Bound values (a check run or a fix context).

        Returns
        ----------
        dict[str, Any]
            Every parameter.
    """
    values: dict[str, Any] = {spec.name: spec.default for spec in specs}
    values.update({key: value for key, value in given.items() if value is not None})
    return values


def issues_at(issues: Sequence[Issue], line: int, column: int, value: Any = None) -> Issue | None:
    """
        The issue at a position (and of a kind, when given): how a fixer finds the issue of its diagnostic.

        Parameters
        ----------
        issues : Sequence[Issue]
            Issues of the file.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        value : Any
            Kind of issue (the `value` of the diagnostic), or None.

        Returns
        ----------
        Issue | None
            The issue, or None.
    """
    fallback: Issue | None = None
    for issue in issues:
        if issue.line == line and issue.column == column:
            if value is None or issue.value == value:
                return issue
            fallback = fallback or issue
    return fallback


def cpp_units(run: CheckRun) -> Iterator[tuple[str, CppUnit]]:
    """
        The C++ units of the files of a check run.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        Iterator[tuple[str, CppUnit]]
            (path, unit) pairs.
    """
    view: Any = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, CppUnit):
            yield source.path, unit


def eol_of(unit: CppUnit) -> str:
    """
        End of line used by the file (the first one), `\\n` when it has none.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        str
            The end of line.
    """
    for token in unit.tokens:
        if token.kind == "newline":
            return token.text
    return "\n"


def line_starts(unit: CppUnit) -> dict[int, CppToken]:
    """
        First token of each line that begins with a token (only whitespace before it on its line).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        dict[int, CppToken]
            Tokens by line.
    """
    starts: dict[int, CppToken] = {}
    at_start: bool = True
    for token in unit.tokens:
        if token.kind == "newline":
            at_start = True
        elif token.kind != "whitespace":
            if at_start:
                starts[token.line] = token
            at_start = False
    return starts


def leading(unit: CppUnit, line: int) -> str:
    """
        Spaces and tabs at the start of a line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        line : int
            1-based line.

        Returns
        ----------
        str
            The whitespace ("" for a line that does not exist).
    """
    lines: Any = unit.source.lines
    if not 1 <= line <= len(lines):
        return ""
    text: str = lines[line - 1].text
    return text[:len(text) - len(text.lstrip(" \t"))]


def line_start_offset(unit: CppUnit, line: int) -> int:
    """
        Character offset of the start of a line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        line : int
            1-based line.

        Returns
        ----------
        int
            The offset (the end of the text for a line that does not exist).
    """
    lines: Any = unit.source.lines
    if not 1 <= line <= len(lines):
        return len(unit.source.text)
    return lines[line - 1].start


def starts_line(unit: CppUnit, token: CppToken) -> bool:
    """
        Whether only whitespace precedes a token on its line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        bool
            True at the start of a line.
    """
    index: int = token.index - 1
    while index >= 0 and unit.tokens[index].kind == "whitespace":
        index -= 1
    return index < 0 or unit.tokens[index].kind == "newline"


def syntax_before(unit: CppUnit, token: CppToken) -> CppToken | None:
    """
        Closest token of the C++ syntax before a token (no trivia, no line splice, no directive line).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    index: int = token.index - 1
    while index >= 0:
        candidate: CppToken = unit.tokens[index]
        if candidate.kind not in NOT_SYNTAX_KINDS and not candidate.in_directive:
            return candidate
        index -= 1
    return None


def syntax_after(unit: CppUnit, token: CppToken) -> CppToken | None:
    """
        Closest token of the C++ syntax after a token.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    index: int = token.index + 1
    while index < len(unit.tokens):
        candidate: CppToken = unit.tokens[index]
        if candidate.kind not in NOT_SYNTAX_KINDS and not candidate.in_directive:
            return candidate
        index += 1
    return None


def gap(unit: CppUnit, left: CppToken, right: CppToken) -> str | None:
    """
        Text between two tokens when it is whitespace and newlines only.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        left : CppToken
            First token.
        right : CppToken
            Later token.

        Returns
        ----------
        str | None
            The text (possibly empty), or None when a comment, a directive or a line splice lies between.
    """
    parts: list[str] = []
    for index in range(left.index + 1, right.index):
        token: CppToken = unit.tokens[index]
        if token.kind not in LAYOUT_KINDS:
            return None
        parts.append(token.text)
    return "".join(parts)


def describe(whitespace: str) -> str:
    """
        Human description of an indentation (`4 spaces`, `1 tab`, `1 tab and 2 spaces`, `no indentation`).

        Parameters
        ----------
        whitespace : str
            Spaces and tabs.

        Returns
        ----------
        str
            The description.
    """
    tabs: int = whitespace.count("\t")
    spaces: int = whitespace.count(" ")
    parts: list[str] = []
    if tabs:
        parts.append(f"{tabs} tab" + ("s" if tabs > 1 else ""))
    if spaces:
        parts.append(f"{spaces} space" + ("s" if spaces > 1 else ""))
    return " and ".join(parts) if parts else "no indentation"


def walk_valid(root: CppNode) -> Iterator[CppNode]:
    """
        Every node of a tree outside error nodes, depth first.

        Parameters
        ----------
        root : CppNode
            The root.

        Returns
        ----------
        Iterator[CppNode]
            The nodes.
    """
    stack: list[CppNode] = [root]
    while stack:
        node: CppNode = stack.pop()
        if node.kind == "error":
            continue
        yield node
        stack.extend(reversed(node.children))


def token_field(node: CppNode, name: str) -> CppToken | None:
    """
        A token field of a node.

        Parameters
        ----------
        node : CppNode
            The node.
        name : str
            Field name (`open`, `close`, `open_paren`...).

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    value: Any = node.fields.get(name)
    return value if isinstance(value, CppToken) else None


def node_field(node: CppNode, name: str) -> CppNode | None:
    """
        A node field of a node.

        Parameters
        ----------
        node : CppNode
            The node.
        name : str
            Field name (`body`, `then`, `else_`...).

        Returns
        ----------
        CppNode | None
            The node, or None.
    """
    value: Any = node.fields.get(name)
    return value if isinstance(value, CppNode) else None


def control_bodies(node: CppNode) -> list[CppNode]:
    """
        Controlled statements of a control statement (`then` and the `else` part of an `if`, `body` of the others).

        Parameters
        ----------
        node : CppNode
            An `if`, loop, `switch`, `else`, `try` or `catch` node.

        Returns
        ----------
        list[CppNode]
            The statements.
    """
    if node.kind == "if":
        then: CppNode | None = node_field(node, "then")
        return [then] if then is not None else []
    body: CppNode | None = node_field(node, "body")
    return [body] if body is not None else []


def offset_position(unit: CppUnit, offset: int) -> tuple[int, int]:
    """
        Line and column of a character offset.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        offset : int
            0-based character offset.

        Returns
        ----------
        tuple[int, int]
            (line, column), 1-based.
    """
    lines: Any = unit.source.lines
    low: int = 0
    high: int = len(lines) - 1
    while low < high:
        middle: int = (low + high + 1) // 2
        if lines[middle].start <= offset:
            low = middle
        else:
            high = middle - 1
    if not lines:
        return 1, offset + 1
    return low + 1, offset - lines[low].start + 1


# ---------------------------------------------------------------------------
# cpp:indentation
# ---------------------------------------------------------------------------

class _Indenter:
    """
        Walk of the tree that computes the expected indentation of every line that starts a declaration, a statement,
        a member, a label, an access specifier or a brace. The indentation of a nested construct is relative to the
        expected indentation of the line where its owner starts (or to the actual one when that line is not checked),
        so one misplaced line gives one finding.

        Attributes
        ----------
        unit : CppUnit
            The unit.
        step : str
            Indentation of one level ("" while sampling).
        expected : dict[int, str]
            Expected leading whitespace by line.
        samples : list[int]
            While sampling: differences in spaces between a one-level item and its owner line.
    """

    def __init__(self, unit: CppUnit, step: str, parameters: Mapping[str, Any], sampling: bool = False) -> None:
        """
            Prepare the walk.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            step : str
                One indentation level.
            parameters : Mapping[str, Any]
                Parameters of `cpp:indentation`.
            sampling : bool
                Whether to measure the step of the file instead of checking.

            Returns
            ----------
            None
                Nothing.
        """
        self.unit: CppUnit = unit
        self.step: str = step
        self.namespace_indent: str = str(parameters["namespace_indent"])
        self.access_offset: str = str(parameters["access_specifier_offset"])
        self.case_indent: str = str(parameters["case_indent"])
        self.continuation: int = int(parameters["continuation"])
        self.sampling: bool = sampling
        self.starts: dict[int, CppToken] = line_starts(unit)
        self.expected: dict[int, str] = {}
        self.samples: list[int] = []

    def actual(self, line: int) -> str:
        """
            Actual leading whitespace of a line.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            str
                The whitespace.
        """
        return leading(self.unit, line)

    def indent_of(self, line: int) -> str:
        """
            Indentation a nested construct is relative to: the expected one of the line, else its actual one.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            str
                The whitespace.
        """
        return self.expected.get(line, self.actual(line))

    def levels(self, base: str, count: int) -> str:
        """
            An indentation some levels deeper than another.

            Parameters
            ----------
            base : str
                The base indentation.
            count : int
                Levels.

            Returns
            ----------
            str
                The whitespace.
        """
        return base + self.step * count

    def expect(self, token: CppToken | None, choices: Sequence[str], base: str | None = None) -> None:
        """
            Record the expected indentation of the line a token starts (nothing when it does not start its line).
            The first choice is the expected one; another choice that the line already has is accepted and kept.

            Parameters
            ----------
            token : CppToken | None
                First token of the construct.
            choices : Sequence[str]
                Accepted indentations, preferred first.
            base : str | None
                Indentation of the owner line, when the construct is one level deeper (for sampling).

            Returns
            ----------
            None
                Nothing.
        """
        if token is None or self.starts.get(token.line) is not token or token.line in self.expected:
            return
        actual: str = self.actual(token.line)
        if self.sampling:
            if base is not None and actual.strip(" ") == "" and base.strip(" ") == "" and len(actual) > len(base):
                self.samples.append(len(actual) - len(base))
            return
        self.expected[token.line] = actual if actual in choices else choices[0]

    def level_choices(self, base: str, setting: str) -> list[str]:
        """
            Indentations accepted for a level setting (`0`, `1` or `any`).

            Parameters
            ----------
            base : str
                Owner indentation.
            setting : str
                The setting.

            Returns
            ----------
            list[str]
                The choices, preferred first.
        """
        if setting == "any":
            return [self.levels(base, 1), base]
        return [self.levels(base, int(setting))]

    def access_choices(self, base: str) -> list[str]:
        """
            Indentations accepted for an access specifier.

            Parameters
            ----------
            base : str
                Indentation of the class line.

            Returns
            ----------
            list[str]
                The choices, preferred first.
        """
        if self.access_offset == "any":
            return [base + " " * count for count in range(0, max(len(self.step), 1) + 1)] + [self.levels(base, 1)]
        return [base + " " * int(self.access_offset)]

    def visit(self, node: CppNode) -> None:
        """
            Record the expected indentation inside a node.

            Parameters
            ----------
            node : CppNode
                The node.

            Returns
            ----------
            None
                Nothing.
        """
        kind: str = node.kind
        if kind == "error":
            return
        if kind == "file":
            self.items(node.children, [""], "", False)
        elif kind == "namespace_definition":
            self.braced(node, "namespace")
        elif kind in ("class_definition", "enum_definition"):
            self.braced(node, "class")
        elif kind == "linkage_specification" and node.fields.get("braced"):
            self.braced(node, "linkage")
        elif kind == "block":
            self.block(node, self.indent_of(node.line))
        elif kind == "function_definition":
            self.function(node)
        elif kind in CONTROL_KINDS or kind in ("try", "catch", "else"):
            self.control(node)
        elif kind == "lambda":
            body: CppNode | None = node_field(node, "body")
            for child in node.children:
                if child is body:
                    self.block(child, self.indent_of(node.line))
                else:
                    self.visit(child)
        elif kind == "template_declaration":
            header_end: CppToken | None = token_field(node, "header_end")
            base: str = self.indent_of(node.line)
            for child in node.children:
                if header_end is not None and child.start_offset > header_end.offset:
                    self.expect(child.first, [base])
                self.visit(child)
        else:
            for child in node.children:
                self.visit(child)

    def braced(self, node: CppNode, construct: str) -> None:
        """
            A namespace, class, enumeration or linkage block: braces at the owner indentation, items one level deeper
            (namespaces and linkage blocks: per `namespace_indent`, or either level).

            Parameters
            ----------
            node : CppNode
                The node.
            construct : str
                `namespace`, `class` or `linkage`.

            Returns
            ----------
            None
                Nothing.
        """
        opening: CppToken | None = token_field(node, "open")
        closing: CppToken | None = token_field(node, "close")
        base: str = self.indent_of(node.line)
        if opening is None:
            for child in node.children:
                self.visit(child)
            return
        self.expect(opening, [base])
        self.expect(closing, [base])
        inside: list[CppNode] = [child for child in node.children if child.start_offset > opening.offset
                                 and (closing is None or child.start_offset < closing.offset)]
        for child in node.children:
            if child not in inside:
                self.visit(child)
        if construct == "namespace":
            choices: list[str] = self.level_choices(base, self.namespace_indent)
        elif construct == "linkage":
            choices = [base, self.levels(base, 1)]
        else:
            choices = [self.levels(base, 1)]
        access: list[str] | None = self.access_choices(base) if node.kind == "class_definition" else None
        self.items(inside, choices, base, construct == "class" or (construct == "namespace" and self.namespace_indent == "1"), access)

    def items(self, items: Sequence[CppNode], choices: list[str], base: str, one_level: bool, access: list[str] | None = None) -> None:
        """
            Expected indentation of the items of a scope, then of their insides.

            Parameters
            ----------
            items : Sequence[CppNode]
                The items.
            choices : list[str]
                Accepted indentations of an item.
            base : str
                Owner indentation.
            one_level : bool
                Whether the items are one level deeper than the owner (they are sampled for `width = auto`).
            access : list[str] | None
                Accepted indentations of an access specifier (classes only).

            Returns
            ----------
            None
                Nothing.
        """
        for item in items:
            if item.kind in DIRECTIVE_NODE_KINDS or item.kind == "error":
                continue
            if item.kind == "label":
                self.visit(item)
                continue
            if item.kind == "access_specifier" and access is not None:
                self.expect(item.first, access)
            else:
                self.expect(item.first, choices, base if one_level else None)
            self.visit(item)

    def block(self, node: CppNode, base: str, switch: bool = False) -> None:
        """
            A block: braces at the owner indentation, statements one level deeper; in a switch body, labels per
            `case_indent` and the statements after a label one level deeper than it.

            Parameters
            ----------
            node : CppNode
                The `block` node.
            base : str
                Owner indentation.
            switch : bool
                Whether the block is the body of a switch.

            Returns
            ----------
            None
                Nothing.
        """
        if node.kind != "block":
            self.expect(node.first, [self.levels(base, 1)], base)
            self.visit(node)
            return
        self.expect(token_field(node, "open"), [base])
        self.expect(token_field(node, "close"), [base])
        if not switch:
            self.items(node.children, [self.levels(base, 1)], base, True)
            return
        label: CppNode | None = None
        for item in node.children:
            if item.kind in DIRECTIVE_NODE_KINDS or item.kind == "error":
                continue
            if item.kind in SWITCH_LABEL_KINDS:
                self.expect(item.first, self.level_choices(base, self.case_indent))
                label = item
            elif item.kind == "label":
                pass
            elif label is not None:
                self.expect(item.first, [self.levels(self.indent_of(label.line), 1)])
            else:
                self.expect(item.first, [self.levels(base, 1)], base)
            self.visit(item)

    def function(self, node: CppNode) -> None:
        """
            A function definition: body like a block, the `:` of a wrapped initialiser list `continuation` spaces
            deeper, `catch` clauses of a function-try-block at the function indentation.

            Parameters
            ----------
            node : CppNode
                The `function_definition` node.

            Returns
            ----------
            None
                Nothing.
        """
        base: str = self.indent_of(node.line)
        body: CppNode | None = node_field(node, "body")
        catches: tuple[Any, ...] = tuple(node.fields.get("catches") or ())
        initializers: list[CppNode] = [child for child in node.children if child.kind == "member_initializer"]
        if initializers and initializers[0].first is not None:
            colon: CppToken | None = syntax_before(self.unit, initializers[0].first)
            if colon is not None and colon.text == ":":
                self.expect(colon, [base + " " * self.continuation])
        for child in node.children:
            if child is body:
                self.block(child, base)
            elif child in catches:
                self.expect(child.first, [base])
                self.visit(child)
            else:
                self.visit(child)

    def control(self, node: CppNode) -> None:
        """
            A control statement: a block body like a block, a statement body one level deeper, `else` and `catch` at
            the indentation of their statement.

            Parameters
            ----------
            node : CppNode
                The node.

            Returns
            ----------
            None
                Nothing.
        """
        base: str = self.indent_of(node.line)
        bodies: list[CppNode] = control_bodies(node)
        if node.kind == "try":
            bodies = [child for child in node.children if child.kind == "block"][:1]
        for child in node.children:
            if child in bodies:
                if node.kind == "else" and child.kind == "if" and child.line == node.line:
                    self.visit(child)
                else:
                    self.block(child, base, switch=node.kind == "switch")
            elif child.kind in ("else", "catch"):
                self.expect(child.first, [base])
                self.visit(child)
            else:
                self.visit(child)


def _indent_step(unit: CppUnit, parameters: Mapping[str, Any]) -> str | None:
    """
        One indentation level of a file: `width` spaces or a tab, or, for `width = auto`, the dominant character of
        the indented lines and the most frequent step of one-level items (None when the file has none).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:indentation`.

        Returns
        ----------
        str | None
            The step, or None.
    """
    width: str = str(parameters["width"]).strip()
    if width != AUTO_WIDTH:
        return "\t" if parameters["use_tabs"] else " " * int(width)
    tabs: int = 0
    spaces: int = 0
    for line in line_starts(unit):
        whitespace: str = leading(unit, line)
        if whitespace.startswith("\t"):
            tabs += 1
        elif whitespace.startswith(" "):
            spaces += 1
    if tabs > spaces:
        return "\t"
    sampler: _Indenter = _Indenter(unit, "", parameters, sampling=True)
    sampler.visit(unit.tree)
    if not sampler.samples:
        return None
    counts: Counter[int] = Counter(sampler.samples)
    best: int = max(counts.values())
    return " " * min(size for size, count in counts.items() if count == best)


def indentation_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Lines whose indentation differs from the one their nesting gives (plan 24, section 7.2, `cpp:indentation`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:indentation`.

        Returns
        ----------
        list[Issue]
            The issues, by line.
    """
    step: str | None = _indent_step(unit, parameters)
    if step is None:
        return []
    indenter: _Indenter = _Indenter(unit, step, parameters)
    indenter.visit(unit.tree)
    skipped: set[int] = {line for node in unit.errors for line in range(node.line, node.end_line + 1)}
    issues: list[Issue] = []
    for line in sorted(indenter.expected):
        expected: str = indenter.expected[line]
        actual: str = leading(unit, line)
        if line in skipped or actual == expected:
            continue
        start: int = line_start_offset(unit, line)
        issues.append(Issue(line, 1, "indentation", {"expected": describe(expected), "actual": describe(actual)},
                            ((start, start + len(actual), expected),)))
    return issues


class Indentation(Primitive):
    """
        Indentation of declarations, statements, members, labels and braces by nesting level (`CPPCORE-NL4`, `CPPGOOGLE-L4`).
        Continuation lines are not checked, except the `:` of a wrapped constructor initialiser list.
        (Primitive)

        Attributes
        ----------
        kind : str
            `indentation`.
        layer : Layer
            SYNTAX.
    """

    kind = "indentation"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("width", ArgumentType.STR, default=AUTO_WIDTH, description="Spaces per level, or auto: the most frequent step of each file."),
        ArgumentSpec("use_tabs", ArgumentType.BOOL, default=False, description="Indent with one tab per level (with a numeric width)."),
        ArgumentSpec("namespace_indent", ArgumentType.ENUM, default="1", choices=LEVEL_CHOICES, description="Levels of the items of a namespace (any: 0 or 1)."),
        ArgumentSpec("access_specifier_offset", ArgumentType.ENUM, default="0", choices=OFFSET_CHOICES,
                     description="Spaces between the class indentation and an access specifier (any: up to one level)."),
        ArgumentSpec("case_indent", ArgumentType.ENUM, default="0", choices=LEVEL_CHOICES, description="Levels of case labels inside the switch body (any: 0 or 1)."),
        ArgumentSpec("continuation", ArgumentType.INT, default=4, minimum=0, description="Spaces before the ':' of a wrapped constructor initialiser list."),
    )
    data_keys = frozenset({"expected", "actual"})
    default_message = "{code}: indentation is {actual}, expected {expected}"

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse a width that is neither `auto` nor a positive number.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound values.
            check : Any
                The check.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                The width is invalid.
        """
        width: str = str(parameters.get("width", AUTO_WIDTH)).strip()
        if width != AUTO_WIDTH and (not width.isdigit() or int(width) < 1 or int(width) > 16):
            raise ValueError(f"width must be 'auto' or a number of spaces from 1 to 16, not '{width}'")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misindented line.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in indentation_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:brace_placement
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BraceCheck:
    """
        One braced construct: its kind, the node its header starts with, and its braces.
        (dataclass)

        Attributes
        ----------
        construct : str
            `function`, `class`, `namespace`, `control` or `lambda`.
        owner : CppNode
            Node whose first token starts the header.
        opening : CppToken
            The `{`.
        closing : CppToken
            The `}`.
    """

    construct: str
    owner: CppNode
    opening: CppToken
    closing: CppToken


def braced_constructs(unit: CppUnit) -> list[BraceCheck]:
    """
        Every braced construct of a file: function bodies, classes and enumerations, namespaces and linkage blocks,
        block bodies of control statements, lambda bodies.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[BraceCheck]
            The constructs, in source order.
    """
    found: list[BraceCheck] = []

    def add(construct: str, owner: CppNode, holder: CppNode | None) -> None:
        if holder is None:
            return
        opening: CppToken | None = token_field(holder, "open")
        closing: CppToken | None = token_field(holder, "close")
        if opening is not None and closing is not None and opening.value == "{":
            found.append(BraceCheck(construct, owner, opening, closing))

    for node in walk_valid(unit.tree):
        kind: str = node.kind
        if kind == "function_definition":
            add("function", node, node_field(node, "body"))
        elif kind == "lambda":
            add("lambda", node, node_field(node, "body"))
        elif kind in ("class_definition", "enum_definition"):
            add("class", node, node)
        elif kind == "namespace_definition" or (kind == "linkage_specification" and node.fields.get("braced")):
            add("namespace", node, node)
        elif kind in CONTROL_KINDS or kind in ("else", "catch"):
            for body in control_bodies(node):
                if body.kind == "block":
                    add("control", node, body)
        elif kind == "try":
            for body in [child for child in node.children if child.kind == "block"][:1]:
                add("control", node, body)
    found.sort(key=lambda item: item.opening.offset)
    return found


def _inner_indent(unit: CppUnit, owner_indent: str, opening: CppToken) -> str:
    """
        Indentation of a statement moved to its own line after an opening brace: the one of the next line that starts
        deeper than the owner, else the owner one plus a default step.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        owner_indent : str
            Indentation of the owner line.
        opening : CppToken
            The brace.

        Returns
        ----------
        str
            The whitespace.
    """
    starts: dict[int, CppToken] = line_starts(unit)
    for line in sorted(item for item in starts if item > opening.line):
        whitespace: str = leading(unit, line)
        if whitespace.startswith(owner_indent) and len(whitespace) > len(owner_indent):
            return whitespace
        break
    return owner_indent + DEFAULT_STEP


def brace_placement_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Opening braces on the wrong line, code after an opening brace, closing braces that do not start their line
        (plan 24, section 7.2, `cpp:brace_placement`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:brace_placement`.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    eol: str = eol_of(unit)
    issues: list[Issue] = []
    for item in braced_constructs(unit):
        opening, closing = item.opening, item.closing
        single: bool = opening.line == closing.line
        if single and parameters["allow_single_line"]:
            continue
        owner_indent: str = leading(unit, item.owner.line)
        data: dict[str, Any] = {"construct": item.construct}
        placement: str = str(parameters[item.construct])
        header: CppToken | None = syntax_before(unit, opening)
        if header is not None and placement != "any":
            between: str | None = gap(unit, header, opening)
            if placement == "same_line" and header.end_line != opening.line:
                edits: tuple[tuple[int, int, str], ...] = ((header.end_offset, opening.offset, " "),) if between is not None else ()
                issues.append(Issue(opening.line, opening.column, "same_line", {**data, "expected": "on the line of its header"}, edits))
            elif placement == "next_line" and not starts_line(unit, opening):
                edits = ((header.end_offset, opening.offset, eol + owner_indent),) if between is not None else ()
                issues.append(Issue(opening.line, opening.column, "next_line", {**data, "expected": "on its own line"}, edits))
        if single:
            continue
        index: int = opening.index + 1
        while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
            index += 1
        following: CppToken | None = unit.tokens[index] if index < len(unit.tokens) else None
        if following is not None and following.kind not in ("newline", "comment") and following is not closing:
            edits = ((opening.end_offset, following.offset, eol + _inner_indent(unit, owner_indent, opening)),)
            issues.append(Issue(opening.line, opening.column, "code_after_open", {**data, "expected": "at the end of its line"}, edits))
        if not starts_line(unit, closing):
            index = closing.index - 1
            while index >= 0 and unit.tokens[index].kind == "whitespace":
                index -= 1
            previous: CppToken | None = unit.tokens[index] if index >= 0 else None
            start: int = previous.end_offset if previous is not None else closing.offset
            issues.append(Issue(closing.line, closing.column, "close_not_first", {**data, "expected": "at the start of its line"},
                                ((start, closing.offset, eol + owner_indent),)))
    return issues


class BracePlacement(Primitive):
    """
        Placement of the braces of functions, classes, namespaces, control statements and lambdas (`CPPCORE-NL17`,
        `CPPGOOGLE-L5`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `brace_placement`.
        layer : Layer
            SYNTAX.
    """

    kind = "brace_placement"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("function", ArgumentType.ENUM, default="next_line", choices=PLACEMENTS, description="Opening brace of a function body."),
        ArgumentSpec("class", ArgumentType.ENUM, default="same_line", choices=PLACEMENTS, description="Opening brace of a class, struct, union or enum."),
        ArgumentSpec("namespace", ArgumentType.ENUM, default="same_line", choices=PLACEMENTS, description="Opening brace of a namespace or linkage block."),
        ArgumentSpec("control", ArgumentType.ENUM, default="same_line", choices=PLACEMENTS, description="Opening brace of a control statement body."),
        ArgumentSpec("lambda", ArgumentType.ENUM, default="same_line", choices=PLACEMENTS, description="Opening brace of a lambda body."),
        ArgumentSpec("allow_single_line", ArgumentType.BOOL, default=True, description="Accept a body whose braces are on one line."),
    )
    data_keys = frozenset({"construct", "expected"})
    default_message = "{code}: brace of the {construct} must be {expected}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misplaced brace.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in brace_placement_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:brace_usage
# ---------------------------------------------------------------------------

def _header_end(unit: CppUnit, node: CppNode, body: CppNode) -> CppToken | None:
    """
        Last token of the header of a control statement before its body (`)`, `else`, `do`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The control statement (or `else`).
        body : CppNode
            Its body.

        Returns
        ----------
        CppToken | None
            The token.
    """
    return syntax_before(unit, body.first) if body.first is not None else None


def brace_usage_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Control statements whose body has no braces although the statement spans more than the accepted lines
        (plan 24, section 7.2, `cpp:brace_usage`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:brace_usage`.

        Returns
        ----------
        list[Issue]
            The issues, at the first token of each unbraced body.
    """
    if not parameters["require_braces"]:
        return []
    issues: list[Issue] = []
    for node in walk_valid(unit.tree):
        if node.kind not in LOOP_AND_IF_KINDS and node.kind != "else":
            continue
        for body in control_bodies(node):
            if body.kind == "block" or body.first is None or (node.kind == "else" and body.kind == "if"):
                continue
            if body.kind == "expression_statement" and body.fields.get("empty"):
                continue
            header: CppToken | None = _header_end(unit, node, body)
            if header is None:
                continue
            start_line: int = node.line
            lines: int = body.end_line - start_line + 1
            if lines == 1 and parameters["allow_single_line_body"]:
                continue
            if (lines == 2 and parameters["allow_two_line_body"] and header.end_line == start_line and body.line == header.end_line + 1
                    and body.end_line == body.line):
                continue
            issues.append(Issue(body.line, body.column, "braces", {"statement": node.kind.replace("_statement", "")}))
    return issues


class BraceUsage(Primitive):
    """
        Braces around the body of `if`, `else`, loops and `do` when the statement does not fit on one line or on two
        lines (header, then body) (`CPPGOOGLE-L6`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `brace_usage`.
        layer : Layer
            SYNTAX.
    """

    kind = "brace_usage"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("require_braces", ArgumentType.BOOL, default=True, description="Require braces outside the accepted short forms."),
        ArgumentSpec("allow_single_line_body", ArgumentType.BOOL, default=True, description="Accept a statement on one line without braces."),
        ArgumentSpec("allow_two_line_body", ArgumentType.BOOL, default=True, description="Accept a header line and a one-line body without braces."),
    )
    data_keys = frozenset({"statement"})
    default_message = "{code}: put the body of this {statement} in braces"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every unbraced multi-line body.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in brace_usage_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:spacing
# ---------------------------------------------------------------------------

def _operator_token(unit: CppUnit, node: CppNode) -> CppToken | None:
    """
        Token of the operator of a binary node: the first token between its operands that spells the operator.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `binary` node.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    left: CppNode | None = node_field(node, "left")
    right: CppNode | None = node_field(node, "right")
    if left is None or right is None or left.last is None or right.first is None:
        return None
    operator: str = str(node.fields.get("operator", ""))
    for index in range(left.last.index + 1, right.first.index):
        token: CppToken = unit.tokens[index]
        if token.kind not in NOT_SYNTAX_KINDS and not token.in_directive and token.value == operator:
            return token
    return None


def _space_edit(unit: CppUnit, left: CppToken, right: CppToken, wanted: str) -> tuple[tuple[int, int, str], ...]:
    """
        Edit that makes the text between two tokens `wanted` (nothing when a comment or directive lies between).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        left : CppToken
            First token.
        right : CppToken
            Second token.
        wanted : str
            Replacement whitespace.

        Returns
        ----------
        tuple[tuple[int, int, str], ...]
            The edit, or none.
    """
    if gap(unit, left, right) is None:
        return ()
    return ((left.end_offset, right.offset, wanted),)


def spacing_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Horizontal spacing between tokens (plan 24, section 7.2, `cpp:spacing`): keyword and call parentheses, inside
        parentheses, around binary operators, inside template brackets, after commas and `for` semicolons, `&` of
        lambda captures.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:spacing`.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    significant: tuple[CppToken, ...] = unit.significant
    regions: list[tuple[int, int]] = list(unit.error_regions)

    def in_error(token: CppToken) -> bool:
        return any(start <= token.offset < end for start, end in regions)

    def add(token: CppToken, value: str, what: str, edits: tuple[tuple[int, int, str], ...]) -> None:
        if not in_error(token):
            issues.append(Issue(token.line, token.column, value, {"what": what}, edits, token.text))

    keyword_paren: str = str(parameters["keyword_paren"])
    for position, token in enumerate(significant):
        nxt: CppToken | None = significant[position + 1] if position + 1 < len(significant) else None
        previous: CppToken | None = significant[position - 1] if position > 0 else None
        if keyword_paren != "any" and token.kind == "keyword" and token.text in PAREN_KEYWORDS and nxt is not None:
            paren: CppToken | None = nxt
            anchor: CppToken = token
            if nxt.text in ("constexpr", "consteval", "!") and position + 2 < len(significant):
                anchor = nxt
                paren = significant[position + 2] if nxt.text != "!" else None
            if paren is not None and paren.value == "(":
                between: str | None = gap(unit, anchor, paren)
                if between is not None and "\n" not in between and "\r" not in between:
                    if keyword_paren == "space" and between != " ":
                        add(paren, "keyword_paren", f"one space between '{anchor.text}' and '('", _space_edit(unit, anchor, paren, " "))
                    elif keyword_paren == "none" and between:
                        add(paren, "keyword_paren", f"no space between '{anchor.text}' and '('", _space_edit(unit, anchor, paren, ""))
        if parameters["inside_parens"] == "none" and token.value == "(" and nxt is not None:
            between = gap(unit, token, nxt)
            if between and "\n" not in between and "\r" not in between:
                add(token, "inside_open", "no space after '('", _space_edit(unit, token, nxt, ""))
        if parameters["inside_parens"] == "none" and token.value == ")" and previous is not None and previous.value != "(":
            between = gap(unit, previous, token)
            if between and "\n" not in between and "\r" not in between:
                add(token, "inside_close", "no space before ')'", _space_edit(unit, previous, token, ""))
        if parameters["comma"] == "after" and token.value == "," and nxt is not None and previous is not None and previous.text != "operator":
            before: str | None = gap(unit, previous, token)
            if before and "\n" not in before and "\r" not in before:
                add(token, "comma_before", "no space before ','", _space_edit(unit, previous, token, ""))
            after: str | None = gap(unit, token, nxt)
            if after == "" and nxt.value not in (")", "]", "}", ">", ">>"):
                add(token, "comma_after", "one space after ','", _space_edit(unit, token, nxt, " "))
    for node in walk_valid(unit.tree):
        kind: str = node.kind
        if kind == "call" and parameters["call_paren"] == "none":
            callee: CppNode | None = node_field(node, "callee")
            if callee is not None and callee.last is not None:
                paren = syntax_after(unit, callee.last)
                if paren is not None and paren.value == "(" and paren.offset < node.end_offset:
                    between = gap(unit, callee.last, paren)
                    if between and "\n" not in between:
                        add(paren, "call_paren", "no space between the function name and '('", _space_edit(unit, callee.last, paren, ""))
        elif kind in ("function_definition", "function_declaration") and parameters["call_paren"] == "none":
            name: Any = node.fields.get("name_token")
            if isinstance(name, CppToken) and name.kind == "identifier" and node.fields.get("role") not in ("operator", "conversion", "literal_operator"):
                paren = syntax_after(unit, name)
                if paren is not None and paren.value == "(":
                    between = gap(unit, name, paren)
                    if between and "\n" not in between:
                        add(paren, "call_paren", "no space between the function name and '('", _space_edit(unit, name, paren, ""))
        elif kind == "binary" and parameters["binary_operators"] != "any":
            operator: str = str(node.fields.get("operator", ""))
            if operator in UNSPACED_OPERATORS or node.fields.get("fold"):
                continue
            token = _operator_token(unit, node)  # type: ignore[assignment]
            if token is None or token.kind == "keyword":
                continue
            _operator_spacing(unit, token, operator in ASSIGNMENT_OPERATORS or bool(node.fields.get("assignment")), str(parameters["binary_operators"]), add)
        elif kind == "initializer" and node.fields.get("style") == "=" and parameters["binary_operators"] != "any" and node.first is not None:
            _operator_spacing(unit, node.first, True, str(parameters["binary_operators"]), add)
        elif kind == "template_id" and parameters["template_brackets"] == "none":
            _template_spacing(unit, node, add)
        elif kind == "for_statement" and parameters["semicolon_in_for"] == "after":
            _for_spacing(unit, node, add)
        elif kind == "lambda" and parameters["lambda_capture_ref"] == "attached" and node.first is not None:
            _capture_spacing(unit, node, add)
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


def _operator_spacing(unit: CppUnit, token: CppToken, assignment: bool, mode: str, add: Callable[..., None]) -> None:
    """
        Spaces around one binary operator: always on both sides (`space`, and assignments), or the same on both sides
        (`assignment` mode for the other operators).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The operator.
        assignment : bool
            Whether it is an assignment operator.
        mode : str
            `space` or `assignment`.
        add : Callable[..., None]
            Records an issue.

        Returns
        ----------
        None
            Nothing.
    """
    previous: CppToken | None = syntax_before(unit, token)
    nxt: CppToken | None = syntax_after(unit, token)
    if previous is None or nxt is None:
        return
    before: str | None = gap(unit, previous, token)
    after: str | None = gap(unit, token, nxt)
    if before is None or after is None:
        return
    if mode == "space" or assignment:
        edits: list[tuple[int, int, str]] = []
        if before == "":
            edits.append((previous.end_offset, token.offset, " "))
        if after == "":
            edits.append((token.end_offset, nxt.offset, " "))
        if edits:
            add(token, "operator", f"spaces around '{token.text}'", tuple(edits))
    elif (before == "") != (after == "") and "\n" not in before + after and "\r" not in before + after:
        edits = [(previous.end_offset, token.offset, " ")] if before == "" else [(token.end_offset, nxt.offset, " ")]
        add(token, "operator", f"the same spacing on both sides of '{token.text}'", tuple(edits))


def _template_spacing(unit: CppUnit, node: CppNode, add: Callable[..., None]) -> None:
    """
        No space after the `<` and before the `>` of a template argument list.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `template_id` node.
        add : Callable[..., None]
            Records an issue.

        Returns
        ----------
        None
            Nothing.
    """
    if node.first is None or node.last is None:
        return
    opening: CppToken | None = None
    for index in range(node.first.index, node.last.index + 1):
        token: CppToken = unit.tokens[index]
        if token.kind == "punctuator" and token.value == "<" and not token.in_directive:
            opening = token
            break
    if opening is None:
        return
    after: CppToken | None = syntax_after(unit, opening)
    if after is not None and after is not node.last:
        between: str | None = gap(unit, opening, after)
        if between and "\n" not in between:
            add(opening, "template_open", "no space after '<'", _space_edit(unit, opening, after, ""))
    if node.last.value == ">":
        before: CppToken | None = syntax_before(unit, node.last)
        if before is not None and before is not opening:
            between = gap(unit, before, node.last)
            if between and "\n" not in between:
                add(node.last, "template_close", "no space before '>'", _space_edit(unit, before, node.last, ""))


def _for_spacing(unit: CppUnit, node: CppNode, add: Callable[..., None]) -> None:
    """
        No space before the semicolons of a `for` header and one after them, unless the next part is empty.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `for_statement` node.
        add : Callable[..., None]
            Records an issue.

        Returns
        ----------
        None
            Nothing.
    """
    opening: CppToken | None = token_field(node, "open_paren")
    closing: CppToken | None = token_field(node, "close_paren")
    if opening is None or closing is None:
        return
    depth: int = 0
    for index in range(opening.index + 1, closing.index):
        token: CppToken = unit.tokens[index]
        if token.in_directive or token.kind in NOT_SYNTAX_KINDS:
            continue
        if token.value in ("(", "[", "{"):
            depth += 1
        elif token.value in (")", "]", "}"):
            depth -= 1
        elif token.value == ";" and depth == 0:
            previous: CppToken | None = syntax_before(unit, token)
            nxt: CppToken | None = syntax_after(unit, token)
            if previous is not None and previous is not opening and previous.value != ";":
                before: str | None = gap(unit, previous, token)
                if before and "\n" not in before:
                    add(token, "for_semicolon_before", "no space before ';'", _space_edit(unit, previous, token, ""))
            if nxt is not None and nxt.value not in (";", ")"):
                after: str | None = gap(unit, token, nxt)
                if after == "":
                    add(token, "for_semicolon_after", "one space after ';'", _space_edit(unit, token, nxt, " "))


def _capture_spacing(unit: CppUnit, node: CppNode, add: Callable[..., None]) -> None:
    """
        No space between `&` and the name it captures in a lambda capture list.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `lambda` node.
        add : Callable[..., None]
            Records an issue.

        Returns
        ----------
        None
            Nothing.
    """
    first: CppToken | None = node.first
    if first is None or first.value != "[":
        return
    depth: int = 0
    index: int = first.index
    while index < len(unit.tokens):
        token: CppToken = unit.tokens[index]
        if token.value == "[":
            depth += 1
        elif token.value == "]":
            depth -= 1
            if depth == 0:
                return
        elif token.value == "&" and depth == 1:
            nxt: CppToken | None = syntax_after(unit, token)
            if nxt is not None and nxt.kind in ("identifier", "keyword") and nxt.value != "]":
                between: str | None = gap(unit, token, nxt)
                if between and "\n" not in between:
                    add(token, "capture_ref", "no space between '&' and the captured name", _space_edit(unit, token, nxt, ""))
        index += 1


class Spacing(Primitive):
    """
        Horizontal whitespace between tokens (`CPPCORE-NL17`, `CPPGOOGLE-L12`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `spacing`.
        layer : Layer
            SYNTAX.
    """

    kind = "spacing"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("keyword_paren", ArgumentType.ENUM, default="space", choices=("space", "none", "any"), description="Between if, for, while, switch, catch and '('."),
        ArgumentSpec("call_paren", ArgumentType.ENUM, default="none", choices=("none", "any"), description="Between a function name and '(' (calls, declarations)."),
        ArgumentSpec("inside_parens", ArgumentType.ENUM, default="none", choices=("none", "any"), description="After '(' and before ')'."),
        ArgumentSpec("binary_operators", ArgumentType.ENUM, default="space", choices=("space", "assignment", "any"),
                     description="space: around every binary operator; assignment: around assignments, the same on both sides of the others."),
        ArgumentSpec("template_brackets", ArgumentType.ENUM, default="none", choices=("none", "any"), description="After '<' and before '>' of template arguments."),
        ArgumentSpec("comma", ArgumentType.ENUM, default="after", choices=("after", "any"), description="No space before a comma, one after."),
        ArgumentSpec("semicolon_in_for", ArgumentType.ENUM, default="after", choices=("after", "any"), description="No space before the ';' of a for header, one after."),
        ArgumentSpec("lambda_capture_ref", ArgumentType.ENUM, default="attached", choices=("attached", "any"), description="'&' attached to the captured name."),
    )
    data_keys = frozenset({"what"})
    default_message = "{code}: {what}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every spacing problem.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in spacing_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:declarator_layout
# ---------------------------------------------------------------------------

def _name_start(unit: CppUnit, name: CppToken) -> CppToken:
    """
        First token of a possibly qualified declarator name (`Foo::bar`, `ns::Foo<T>::bar`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : CppToken
            Token of the last component.

        Returns
        ----------
        CppToken
            The first token.
    """
    start: CppToken = name
    while True:
        previous: CppToken | None = syntax_before(unit, start)
        if previous is None or previous.value != "::":
            return start
        before: CppToken | None = syntax_before(unit, previous)
        if before is None or before.kind not in ("identifier",) and before.value != ">":
            return previous
        if before.value == ">":
            depth: int = 0
            token: CppToken | None = before
            while token is not None:
                if token.value == ">":
                    depth += 1
                elif token.value == ">>":
                    depth += 2
                elif token.value == "<":
                    depth -= 1
                if depth <= 0:
                    break
                token = syntax_before(unit, token)
            if token is None:
                return start
            before = syntax_before(unit, token)
            if before is None or before.kind != "identifier":
                return start
        start = before


def _declarator_names(unit: CppUnit) -> Iterator[CppToken]:
    """
        Name tokens of the declarators that may carry pointer operators: first declarator of each declaration,
        parameters, functions (their return type).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        Iterator[CppToken]
            The name tokens.
    """
    for node in walk_valid(unit.tree):
        kind: str = node.kind
        if kind in ("variable_declaration", "field_declaration", "typedef"):
            declarators: list[CppNode] = [child for child in node.children if child.kind == "declarator"]
            if declarators and declarators[0].fields.get("pointer") and not declarators[0].fields.get("function_pointer"):
                token: Any = declarators[0].fields.get("name_token")
                if isinstance(token, CppToken):
                    yield token
        elif kind == "parameter" and node.fields.get("pointer") and not node.fields.get("function"):
            token = node.fields.get("name_token")
            if isinstance(token, CppToken):
                yield token
        elif kind in ("function_definition", "function_declaration") and node.fields.get("pointer") and node.fields.get("role") != "conversion":
            token = node.fields.get("name_token")
            if isinstance(token, CppToken):
                yield token


def declarator_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Pointer and reference operators of declarators attached to the type (`T* p`) or to the name (`T *p`) (plan 24,
        section 7.2, `cpp:declarator_layout`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:declarator_layout`.

        Returns
        ----------
        list[Issue]
            The issues, at the first pointer operator of each declarator.
    """
    attach: str = str(parameters["pointer_attach"])
    if attach == "any":
        return []
    issues: list[Issue] = []
    seen: set[int] = set()
    for name in _declarator_names(unit):
        start: CppToken = _name_start(unit, name)
        run: list[CppToken] = []
        token: CppToken | None = syntax_before(unit, start)
        while token is not None and (token.value in POINTER_OPERATORS or (token.text in CV_QUALIFIERS and run)):
            run.insert(0, token)
            token = syntax_before(unit, token)
        while run and run[0].text in CV_QUALIFIERS:
            run.pop(0)
        if not run or token is None or token.value in (",", "(", "<", "{", ";") or run[0].index in seen:
            continue
        if token.kind not in ("identifier", "keyword") and token.value not in (">", ">>", "]", ")"):
            continue
        seen.add(run[0].index)
        edits: list[tuple[int, int, str]] = []
        wrong: bool = False
        layout: list[tuple[CppToken, CppToken, str]] = [(token, run[0], "" if attach == "type" else " ")]
        for left, right in zip(run, run[1:]):
            layout.append((left, right, " " if right.text in CV_QUALIFIERS or left.text in CV_QUALIFIERS else ""))
        layout.append((run[-1], start, " " if attach == "type" or run[-1].text in CV_QUALIFIERS else ""))
        for left, right, wanted in layout:
            between: str | None = gap(unit, left, right)
            if between is None or "\n" in between or "\r" in between:
                continue
            if (between == "") != (wanted == ""):
                wrong = True
                edits.append((left.end_offset, right.offset, wanted))
        if wrong:
            expected: str = "attached to the type" if attach == "type" else "attached to the name"
            issues.append(Issue(run[0].line, run[0].column, "pointer_attach", {"expected": expected}, tuple(edits), name.text))
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class DeclaratorLayout(Primitive):
    """
        Placement of `*`, `&` and `&&` in declarations, parameters and return types (`CPPCORE-NL18`, `CPPGOOGLE-L7`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `declarator_layout`.
        layer : Layer
            SYNTAX.
    """

    kind = "declarator_layout"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("pointer_attach", ArgumentType.ENUM, default="type", choices=("type", "name", "any"), description="Where '*', '&' and '&&' go."),
    )
    data_keys = frozenset({"expected"})
    default_message = "{code}: '*' or '&' of '{name}' must be {expected}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misplaced pointer or reference operator.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in declarator_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:statements_per_line
# ---------------------------------------------------------------------------

def statements_by_line(block: CppNode) -> dict[int, list[CppNode]]:
    """
        Statements of a block that count for `cpp:statements_per_line`, by the line they start on: labels (`case`,
        `default`, goto labels), empty statements, comments, directives and error nodes do not count.

        Parameters
        ----------
        block : CppNode
            A `block` node.

        Returns
        ----------
        dict[int, list[CppNode]]
            The statements of each line, in source order.
    """
    by_line: dict[int, list[CppNode]] = {}
    for item in block.children:
        if item.kind in DIRECTIVE_NODE_KINDS or item.kind in ("comment", "error", "label") or item.kind in SWITCH_LABEL_KINDS:
            continue
        if item.kind == "expression_statement" and item.fields.get("empty"):
            continue
        by_line.setdefault(item.line, []).append(item)
    return by_line


class StatementsPerLine(Primitive):
    """
        At most `max` statements of a block on one line; a statement after a `case`, `default` or goto label on its
        line does not count, nor does an empty statement (`CPPCORE-NL20`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `statements_per_line`.
        layer : Layer
            SYNTAX.
    """

    kind = "statements_per_line"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (ArgumentSpec("max", ArgumentType.INT, default=1, minimum=1, description="Statements allowed on one line."),)
    default_message = "{code}: {value} statements on one line (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report each statement beyond the limit of its line.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        limit: int = int(merged(self.parameters, run.parameters)["max"])
        for path, unit in cpp_units(run):
            for block in walk_valid(unit.tree):
                if block.kind != "block":
                    continue
                for items in statements_by_line(block).values():
                    for count, item in enumerate(items[limit:], limit + 1):
                        yield Finding(path, item.line, item.column, item.end_line, item.end_column, value=count, limit=limit, node_key=id(item))


# ---------------------------------------------------------------------------
# cpp:blank_lines
# ---------------------------------------------------------------------------

def _blank_run(unit: CppUnit, start: int, step: int) -> tuple[int, CppToken | None]:
    """
        Newlines in the run of whitespace tokens from an index, and the token after the run.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        start : int
            First index.
        step : int
            1 forwards, -1 backwards.

        Returns
        ----------
        tuple[int, CppToken | None]
            (newlines, the token that ends the run or None).
    """
    newlines: int = 0
    index: int = start
    while 0 <= index < len(unit.tokens) and unit.tokens[index].kind in LAYOUT_KINDS:
        if unit.tokens[index].kind == "newline":
            newlines += 1
        index += step
    return newlines, unit.tokens[index] if 0 <= index < len(unit.tokens) else None


def _collapse(unit: CppUnit, left: CppToken, right: CppToken) -> tuple[int, int, str]:
    """
        Edit that leaves exactly one line break between two tokens, keeping the indentation of the second one.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        left : CppToken
            First token.
        right : CppToken
            Second token.

        Returns
        ----------
        tuple[int, int, str]
            The edit.
    """
    text: str = unit.source.text[left.end_offset:right.offset]
    tail: str = re.split(r"\r\n|\n|\r", text)[-1]
    return left.end_offset, right.offset, eol_of(unit) + tail


def blank_line_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Blank lines at the edges of blocks and around access specifiers (plan 24, section 7.2, `cpp:blank_lines`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:blank_lines`.

        Returns
        ----------
        list[Issue]
            The issues, at the first blank line or at the access specifier.
    """
    issues: list[Issue] = []
    eol: str = eol_of(unit)
    for node in walk_valid(unit.tree):
        if node.kind == "block" and (parameters["blocks"] == "any" or node.fields.get("context") == "function_body"):
            opening: CppToken | None = token_field(node, "open")
            closing: CppToken | None = token_field(node, "close")
            if opening is None or closing is None or opening.line == closing.line:
                continue
            if parameters["at_block_start"] == "forbid":
                newlines, after = _blank_run(unit, opening.index + 1, 1)
                if newlines >= 2 and after is not None:
                    issues.append(Issue(opening.line + 1, 1, "block_start", {"where": "at the start of a block"}, (_collapse(unit, opening, after),)))
            if parameters["at_block_end"] == "forbid":
                newlines, before = _blank_run(unit, closing.index - 1, -1)
                if newlines >= 2 and before is not None and before is not opening:
                    issues.append(Issue(before.end_line + 1, 1, "block_end", {"where": "at the end of a block"}, (_collapse(unit, before, closing),)))
        elif node.kind == "class_definition":
            first_specifier: bool = True
            for child in node.children:
                if child.kind != "access_specifier" or child.first is None or child.last is None:
                    continue
                if parameters["before_access_specifier"] == "require" and not first_specifier:
                    target: CppToken = child.first
                    while True:
                        newlines, before = _blank_run(unit, target.index - 1, -1)
                        if newlines >= 2 or before is None or before.value == "{":
                            break
                        if before.kind == "comment" and newlines == 1 and starts_line(unit, before):
                            target = before
                            continue
                        start: int = line_start_offset(unit, target.line)
                        issues.append(Issue(child.line, child.column, "before_access", {"where": f"before '{child.first.text}:'"}, ((start, start, eol),),
                                            child.first.text))
                        break
                first_specifier = False
                if parameters["after_access_specifier"] == "forbid":
                    newlines, after = _blank_run(unit, child.last.index + 1, 1)
                    if newlines >= 2 and after is not None and after is not token_field(node, "close"):
                        issues.append(Issue(child.last.line + 1, 1, "after_access", {"where": f"after '{child.first.text}:'"},
                                            (_collapse(unit, child.last, after),), child.first.text))
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class BlankLines(Primitive):
    """
        Blank lines at the start and end of blocks, before and after access specifiers (`CPPGOOGLE-L11`, `CPPGOOGLE-L14`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `blank_lines`.
        layer : Layer
            SYNTAX.
    """

    kind = "blank_lines"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("at_block_start", ArgumentType.ENUM, default="forbid", choices=("forbid", "ignore"), description="Blank lines after the '{' of a block."),
        ArgumentSpec("at_block_end", ArgumentType.ENUM, default="forbid", choices=("forbid", "ignore"), description="Blank lines before the '}' of a block."),
        ArgumentSpec("before_access_specifier", ArgumentType.ENUM, default="ignore", choices=("ignore", "require"),
                     description="A blank line before every access specifier but the first of the class."),
        ArgumentSpec("after_access_specifier", ArgumentType.ENUM, default="ignore", choices=("ignore", "forbid"), description="Blank lines after an access specifier."),
        ArgumentSpec("blocks", ArgumentType.ENUM, default="any", choices=("any", "function"), description="Blocks whose edges are checked: every block, or function bodies."),
    )
    data_keys = frozenset({"where"})
    default_message = "{code}: blank line {where}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misplaced or missing blank line.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in blank_line_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:line_length
# ---------------------------------------------------------------------------

def _guard_lines(unit: CppUnit) -> set[int]:
    """
        Lines of the include guard of a file: its first `#ifndef X` (before any code) with the next `#define X`, and
        its last `#endif`.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        set[int]
            The lines.
    """
    directives: list[CppToken] = [token for token in unit.tokens if token.kind == "directive"]
    code: list[CppToken] = [token for token in unit.tokens if token.is_significant]
    if len(directives) < 3:
        return set()
    first, second = directives[0], directives[1]
    if first.text.lstrip("#%: \t") != "ifndef" or second.text.lstrip("#%: \t") != "define" or (code and code[0].offset < first.offset):
        return set()
    last: CppToken = directives[-1]
    if last.text.lstrip("#%: \t") != "endif":
        return set()
    return {first.line, second.line, last.line}


class LineLength(Primitive):
    """
        Length of the lines, with the exemptions of the Google guide: `#include` lines, the include guard, comments
        holding a URL, string literals that cross the limit, using-declarations (`CPPGOOGLE-L1`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `line_length`.
        layer : Layer
            TOKENS.
    """

    kind = "line_length"
    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("max", ArgumentType.INT, default=80, minimum=1, description="Longest accepted line."),
        ArgumentSpec("measure", ArgumentType.ENUM, default="characters", choices=("characters", "visual_columns"), description="How a line is measured."),
        ArgumentSpec("exempt", ArgumentType.LIST, default=LINE_EXEMPTIONS, item_type=ArgumentType.ENUM, choices=LINE_EXEMPTIONS, description="Lines that may be longer."),
    )
    default_message = "{code}: line is {value} characters long (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every line longer than the limit and not exempt.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        limit: int = int(parameters["max"])
        exempt: frozenset[str] = frozenset(parameters["exempt"])
        for path, unit in cpp_units(run):
            exempt_lines: set[int] = _guard_lines(unit) if "guard" in exempt else set()
            starts: dict[int, CppToken] = line_starts(unit)
            for token in unit.tokens:
                if token.kind == "directive" and "include" in exempt and token.text.lstrip("#%: \t") in INCLUDE_DIRECTIVES:
                    exempt_lines.add(token.line)
                elif token.kind == "comment" and "url_comment" in exempt and URL_PATTERN.search(token.text):
                    exempt_lines.update(range(token.line, token.end_line + 1))
                elif token.kind == "string" and "string" in exempt and (token.end_line > token.line or token.end_column > limit + 1):
                    exempt_lines.update(range(token.line, token.end_line + 1))
            if "using" in exempt:
                for line, token in starts.items():
                    nxt: CppToken | None = syntax_after(unit, token) if token.text == "using" else None
                    if nxt is not None and nxt.text != "namespace":
                        exempt_lines.add(line)
            for line in unit.source.lines:
                text: str = line.text
                width: int = len(text.expandtabs(TAB_WIDTH)) if parameters["measure"] == "visual_columns" else len(text)
                if width > limit and line.number not in exempt_lines:
                    yield Finding(path, line.number, limit + 1, value=width, limit=limit)


# ---------------------------------------------------------------------------
# cpp:directive_layout
# ---------------------------------------------------------------------------

def directive_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Preprocessor directives whose `#` is not at the expected column (plan 24, section 7.2,
        `cpp:directive_layout`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:directive_layout`.

        Returns
        ----------
        list[Issue]
            The issues, at the `#` of each directive.
    """
    column: int = int(parameters["hash_column"])
    issues: list[Issue] = []
    for token in unit.tokens:
        if token.kind != "directive" or token.column == column or not starts_line(unit, token):
            continue
        start: int = line_start_offset(unit, token.line)
        issues.append(Issue(token.line, token.column, "hash_column", {"expected": str(column)}, ((start, token.offset, " " * (column - 1)),), token.text))
    return issues


class DirectiveLayout(Primitive):
    """
        Column of the `#` of preprocessor directives (`CPPGOOGLE-L10`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `directive_layout`.
        layer : Layer
            TOKENS.
    """

    kind = "directive_layout"
    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    parameters = (ArgumentSpec("hash_column", ArgumentType.INT, default=1, minimum=1, description="Column of the '#' of a directive."),)
    data_keys = frozenset({"expected"})
    default_message = "{code}: '#' of a directive at column {expected}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misplaced `#`.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in directive_issues(unit, parameters):
                yield issue.finding(path)


# ---------------------------------------------------------------------------
# cpp:literal_form
# ---------------------------------------------------------------------------

def longest_digit_run(text: str) -> int:
    """
        Longest run of digits without separator in a number literal (prefix, exponent and suffix excluded).

        Parameters
        ----------
        text : str
            The literal.

        Returns
        ----------
        int
            The length.
    """
    lowered: str = text.lower()
    if lowered.startswith(("0x", "0b")):
        body: str = text[2:]
        digits: str = "0123456789abcdefABCDEF" if lowered.startswith("0x") else "01"
        body = re.split(r"[pP]", body)[0]
    else:
        digits = "0123456789"
        body = re.split(r"[eE]", text)[0]
    longest: int = 0
    current: int = 0
    for character in body:
        if character in digits:
            current += 1
            longest = max(longest, current)
        elif character in "'.":
            current = 0
        else:
            break
    return longest


def _is_decimal_float(text: str) -> bool:
    """
        Whether a number literal is a decimal floating-point literal.

        Parameters
        ----------
        text : str
            The literal.

        Returns
        ----------
        bool
            True for `1.0`, `1e5`, `.5`, `2.f`.
    """
    lowered: str = text.lower()
    if lowered.startswith(("0x", "0b")):
        return False
    body: str = re.sub(r"_\w*$", "", text)
    return "." in body or bool(re.match(r"^[0-9']+[eE][+-]?[0-9]", body))


class LiteralForm(Primitive):
    """
        Readable number literals: digit separators in long digit runs (from C++14) and floating-point literals with
        digits on both sides of a radix point (`CPPCORE-NL11`, `CPPGOOGLE-L15`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `literal_form`.
        layer : Layer
            TOKENS.
    """

    kind = "literal_form"
    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("max_digits_without_separator", ArgumentType.INT, default=7, minimum=0,
                     description="Longest run of digits without a separator (0: not checked; never below C++14)."),
        ArgumentSpec("float_radix_point", ArgumentType.ENUM, default="ignore", choices=("ignore", "require"),
                     description="require: a decimal floating-point literal has digits on both sides of a '.'."),
    )
    data_keys = frozenset({"problem"})
    default_message = "{code}: literal '{name}': {problem}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every unreadable literal.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        limit: int = int(parameters["max_digits_without_separator"])
        if standard_of(project_view(run).settings(LANGUAGE)) < 14:
            limit = 0
        for path, unit in cpp_units(run):
            for token in unit.tokens:
                if token.kind != "number":
                    continue
                if limit and longest_digit_run(token.text) > limit:
                    yield Finding(path, token.line, token.column, token.end_line, token.end_column, name=token.text, value=token.text,
                                  limit=limit, data={"problem": f"use digit separators (') in runs of more than {limit} digits"})
                if parameters["float_radix_point"] == "require" and _is_decimal_float(token.text):
                    body: str = re.split(r"[eE]", token.text)[0]
                    if not re.search(r"[0-9]\.[0-9]", body):
                        yield Finding(path, token.line, token.column, token.end_line, token.end_column, name=token.text, value=token.text,
                                      data={"problem": "write digits on both sides of a radix point"})


# ---------------------------------------------------------------------------
# cpp:comment_style
# ---------------------------------------------------------------------------

def _inline_comment(unit: CppUnit, token: CppToken) -> bool:
    """
        Whether a block comment is followed by code on its line (`f(/*verbose=*/true)`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            A comment token.

        Returns
        ----------
        bool
            True for an inline block comment.
    """
    index: int = token.index + 1
    while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
        index += 1
    return index < len(unit.tokens) and unit.tokens[index].kind not in ("newline", "comment") and unit.tokens[index].line == token.end_line


# Compiled DIRECTIVE_COMMENT_PATTERN.
DIRECTIVE_COMMENT: re.Pattern[str] = re.compile(DIRECTIVE_COMMENT_PATTERN)


def directive_comment(token: CppToken) -> bool:
    """
        Whether a comment is a directive (a JCCS directive or a clang-tidy NOLINT form), which the comment rules leave
        alone (plan 37, HARDEN-16).

        Parameters
        ----------
        token : CppToken
            The comment.

        Returns
        ----------
        bool
            True for a directive.
    """
    return DIRECTIVE_COMMENT.search(token.text) is not None


def counted_comments(unit: CppUnit) -> list[tuple[CppToken, str]]:
    """
        Comments `cpp:comment_style` counts, with their style (`line` or `block`): every comment but the inline block
        comments followed by code on their line and the directive comments (`directive_comment`).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[tuple[CppToken, str]]
            (comment, style), in source order.
    """
    return [(token, "line" if token.text.startswith("//") else "block") for token in unit.tokens
            if token.kind == "comment" and not (token.text.startswith("/*") and _inline_comment(unit, token)) and not directive_comment(token)]


def comment_style_of(unit: CppUnit, style: str = "consistent") -> str:
    """
        Comment style a file must use: `style` itself, or with `consistent` the style most counted comments use (the
        style of the first one on a tie, `line` when the file has none).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        style : str
            `consistent`, `line` or `block`.

        Returns
        ----------
        str
            `line` or `block`.
    """
    if style != "consistent":
        return style
    comments: list[tuple[CppToken, str]] = counted_comments(unit)
    if not comments:
        return "line"
    counts: Counter[str] = Counter(kind for _, kind in comments)
    return comments[0][1] if counts["line"] == counts["block"] else max(counts, key=lambda kind: counts[kind])


class CommentStyle(Primitive):
    """
        One comment style per file: `//` or `/* */` (`consistent`: the style most comments of the file use; inline
        block comments followed by code on their line and directive comments are not counted nor reported)
        (`CPPGOOGLE-D1`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `comment_style`.
        layer : Layer
            TOKENS.
    """

    kind = "comment_style"
    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    parameters = (ArgumentSpec("style", ArgumentType.ENUM, default="consistent", choices=("consistent", "line", "block"), description="Required comment style."),)
    data_keys = frozenset({"expected"})
    default_message = "{code}: use {expected} comments"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every comment of the other style.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        style: str = str(merged(self.parameters, run.parameters)["style"])
        for path, unit in cpp_units(run):
            comments: list[tuple[CppToken, str]] = counted_comments(unit)
            if not comments:
                continue
            wanted: str = comment_style_of(unit, style)
            label: str = "//" if wanted == "line" else "/* */"
            for token, kind in comments:
                if kind != wanted:
                    yield Finding(path, token.line, token.column, value=kind, data={"expected": label})


# ---------------------------------------------------------------------------
# cpp:comment_regex
# ---------------------------------------------------------------------------

class CommentRegex(Primitive):
    """
        A pattern searched in the comments: forbidden in every comment, or required in one comment (`anchor = any`)
        or in the comments that open the file (`anchor = file_start`) (`CPPGOOGLE-D2`). Directive comments are not
        searched (plan 37, HARDEN-16).
        (Primitive)

        Attributes
        ----------
        kind : str
            `comment_regex`.
        layer : Layer
            TOKENS.
    """

    kind = "comment_regex"
    layer = Layer.TOKENS
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("pattern", ArgumentType.STR, required=True, description="Regular expression searched in the text of each comment."),
        ArgumentSpec("mode", ArgumentType.ENUM, default="forbid", choices=("forbid", "require"), description="Forbid the pattern, or require it."),
        ArgumentSpec("anchor", ArgumentType.ENUM, default="any", choices=("any", "file_start"), description="Every comment, or the comments that open the file."),
    )
    default_message = "{code}: comment '{name}'"

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Compile the pattern.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound values.
            check : Any
                The check.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                The pattern is not a valid regular expression.
        """
        try:
            re.compile(str(parameters.get("pattern", "")))
        except re.error as error:
            raise ValueError(f"invalid pattern: {error}") from error

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report matches (forbid) or files without a match (require).

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        pattern: re.Pattern[str] = re.compile(str(parameters["pattern"]))
        for path, unit in cpp_units(run):
            comments: list[CppToken] = [token for token in unit.tokens if token.kind == "comment" and not directive_comment(token)]
            if parameters["anchor"] == "file_start":
                opening: list[CppToken] = []
                for token in unit.tokens:
                    if token.kind in LAYOUT_KINDS:
                        continue
                    if token.kind != "comment":
                        break
                    opening.append(token)
                comments = opening
            matches: list[tuple[CppToken, re.Match[str]]] = [(token, match) for token in comments if (match := pattern.search(token.text)) is not None]
            if parameters["mode"] == "forbid":
                for token, match in matches:
                    line, column = offset_position(unit, token.offset + match.start())
                    yield Finding(path, line, column, name=match.group(0), value=match.group(0))
            elif not matches:
                yield Finding(path, 1, 1, name=str(parameters["pattern"]), value="missing")


# ---------------------------------------------------------------------------
# cpp:preceding_comment
# ---------------------------------------------------------------------------

def declaration_start(node: CppNode) -> CppNode:
    """
        The node a declaration starts with: its template declarations when it has some, and the `extern "C"` without
        braces in front of it.

        Parameters
        ----------
        node : CppNode
            The declaration.

        Returns
        ----------
        CppNode
            The node.
    """
    while node.parent is not None and (node.parent.kind == "template_declaration"
                                       or (node.parent.kind == "linkage_specification" and not node.parent.fields.get("braced"))):
        node = node.parent
    return node


def has_preceding_comment(unit: CppUnit, node: CppNode, trailing: bool) -> bool:
    """
        Whether a comment ends on the line before a node (no blank line between), or, with `trailing`, follows it on
        its last line.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The node.
        trailing : bool
            Whether a comment after the node on its line counts.

        Returns
        ----------
        bool
            True when the node is commented.
    """
    start: CppNode = declaration_start(node)
    if start.first is None:
        return True
    newlines, before = _blank_run(unit, start.first.index - 1, -1)
    if before is not None and before.kind == "comment" and newlines <= 1:
        return True
    if trailing and node.last is not None:
        newlines, after = _blank_run(unit, node.last.index + 1, 1)
        if after is not None and after.kind == "comment" and newlines == 0:
            return True
    return False


def _accessor(node: CppNode, members: frozenset[str]) -> bool:
    """
        Whether a method looks like an accessor: named like a data member of its class without its trailing `_`, or
        `set_<member>`, or a body that only returns a name or only assigns one.

        Parameters
        ----------
        node : CppNode
            A function node.
        members : frozenset[str]
            Data members of the enclosing class.

        Returns
        ----------
        bool
            True for an accessor.
    """
    name: str = node.name or ""
    if name in members or f"{name}_" in members or (name.startswith("set_") and (name[4:] in members or f"{name[4:]}_" in members)):
        return True
    body: CppNode | None = node_field(node, "body")
    if body is None:
        return False
    statements: list[CppNode] = [child for child in body.children if child.kind != "comment"]
    if len(statements) != 1:
        return False
    statement: CppNode = statements[0]
    if statement.kind == "return":
        value: CppNode | None = node_field(statement, "value")
        return value is not None and value.kind in ("identifier", "qualified_name") or (value is not None and value.kind == "binary" and value.fields.get("operator") in (".", "->"))
    expression: CppNode | None = node_field(statement, "expression")
    return statement.kind == "expression_statement" and expression is not None and expression.kind == "binary" and expression.fields.get("operator") == "="


def comment_candidates(unit: CppUnit, target: str, parameters: Mapping[str, Any]) -> Iterator[CppNode]:
    """
        Nodes that need a comment for a target of `cpp:preceding_comment` (commented or not).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        target : str
            The target.
        parameters : Mapping[str, Any]
            Parameters of the check (`skip_overrides`, `skip_accessors`).

        Returns
        ----------
        Iterator[CppNode]
            The nodes.
    """
    for node in walk_valid(unit.tree):
        if target == "class_definition":
            if node.kind == "class_definition" and node.name and node.nearest("function_definition", "lambda") is None:
                yield node
        elif target == "variable_declaration":
            if node.kind == "variable_declaration" and node.fields.get("scope") in ("file", "namespace"):
                yield node
        elif node.kind in ("function_declaration", "function_definition"):
            if node.kind == "function_definition" and "::" in str(node.fields.get("qualified_name", "")):
                continue
            if node.fields.get("friend") or node.fields.get("default") or node.fields.get("delete") or node.nearest("function_definition", "lambda"):
                continue
            if parameters["skip_overrides"] and (node.fields.get("override") or node.fields.get("final")):
                continue
            owner: CppNode | None = node.parent if node.parent is not None and node.parent.kind == "class_definition" else None
            if owner is None and node.parent is not None and node.parent.kind == "template_declaration" and node.parent.parent is not None:
                owner = node.parent.parent if node.parent.parent.kind == "class_definition" else None
            if parameters["skip_accessors"] and owner is not None:
                members: frozenset[str] = frozenset(name for child in owner.children if child.kind == "field_declaration"
                                                    for name in child.fields.get("names", ()))
                if _accessor(node, members):
                    continue
            yield node


def comment_anchor(node: CppNode) -> CppToken | None:
    """
        Token a `cpp:preceding_comment` finding points at: the name of the item (of its first declarator for a
        variable), else its first token.

        Parameters
        ----------
        node : CppNode
            The item.

        Returns
        ----------
        CppToken | None
            The token.
    """
    name_token: Any = node.fields.get("name_token")
    declarators: list[CppNode] = [child for child in node.children if child.kind == "declarator"]
    if not isinstance(name_token, CppToken) and declarators:
        name_token = declarators[0].fields.get("name_token")
    return name_token if isinstance(name_token, CppToken) else node.first


class PrecedingComment(Primitive):
    """
        A comment right before every function declaration (in-class definitions included; overrides and accessors may
        be skipped), every named class, or every namespace-scope variable (`CPPGOOGLE-D4`, `CPPGOOGLE-D5`, `CPPGOOGLE-D6`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `preceding_comment`.
        layer : Layer
            SYNTAX.
    """

    kind = "preceding_comment"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    targets = COMMENT_TARGETS
    where_keys = frozenset({"name"})
    parameters = (
        ArgumentSpec("skip_overrides", ArgumentType.BOOL, default=True, description="Do not ask for a comment on an override or final method."),
        ArgumentSpec("skip_accessors", ArgumentType.BOOL, default=True, description="Do not ask for a comment on an accessor or a setter."),
    )
    data_keys = frozenset({"item"})
    default_message = "{code}: {item} '{name}' has no comment before it"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every item without a preceding comment.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        target: str = str(run.selection.target or COMMENT_TARGETS[0])
        for path, unit in cpp_units(run):
            for node in comment_candidates(unit, target, parameters):
                if has_preceding_comment(unit, node, target == "variable_declaration") or not run.selection.name_matches(node.name):
                    continue
                anchor: Any = comment_anchor(node)
                yield Finding(path, anchor.line, anchor.column, name=node.name, value=target, node_key=id(node), data={"item": TARGET_LABELS[target]})


# ---------------------------------------------------------------------------
# cpp:namespace_comment
# ---------------------------------------------------------------------------

def expected_namespace_comment(node: CppNode, template: str) -> str:
    """
        Comment expected after the closing brace of a namespace.

        Parameters
        ----------
        node : CppNode
            A `namespace_definition` node.
        template : str
            The format (`// namespace {name}`).

        Returns
        ----------
        str
            The comment (`// namespace` for an unnamed namespace).
    """
    name: str = node.name or ""
    if name:
        return template.replace(NAME_PLACEHOLDER, name)
    return re.sub(r"\s+", " ", template.replace(NAME_PLACEHOLDER, "")).strip()


def namespace_comment_issues(unit: CppUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Multi-line namespaces whose closing brace is not followed by the expected comment (plan 24, section 7.2,
        `cpp:namespace_comment`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `cpp:namespace_comment`.

        Returns
        ----------
        list[Issue]
            The issues, at the closing brace; the edits add or replace the comment.
    """
    issues: list[Issue] = []
    template: str = str(parameters["format"])
    for node in walk_valid(unit.tree):
        if node.kind != "namespace_definition":
            continue
        closing: CppToken | None = token_field(node, "close")
        if closing is None or closing.line - node.line + 1 < int(parameters["min_lines"]):
            continue
        expected: str = expected_namespace_comment(node, template)
        index: int = closing.index + 1
        while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
            index += 1
        following: CppToken | None = unit.tokens[index] if index < len(unit.tokens) else None
        if following is not None and following.kind == "comment" and following.line == closing.line:
            if re.sub(r"\s+", " ", following.text).strip() == re.sub(r"\s+", " ", expected).strip():
                continue
            issues.append(Issue(closing.line, closing.column, "wrong_comment", {"expected": expected},
                                ((closing.end_offset, following.end_offset, "  " + expected),), node.name or ""))
        else:
            issues.append(Issue(closing.line, closing.column, "missing_comment", {"expected": expected},
                                ((closing.end_offset, closing.end_offset, "  " + expected),), node.name or ""))
    return issues


class NamespaceComment(Primitive):
    """
        Closing comment of multi-line namespaces: `}  // namespace name` (`CPPGOOGLE-S6`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `namespace_comment`.
        layer : Layer
            SYNTAX.
    """

    kind = "namespace_comment"
    layer = Layer.SYNTAX
    languages = (LANGUAGE,)
    parameters = (
        ArgumentSpec("min_lines", ArgumentType.INT, default=2, minimum=1, description="Namespaces of at least this many lines need the comment."),
        ArgumentSpec("format", ArgumentType.STR, default="// namespace {name}", description="Expected comment; {name} is the namespace name."),
    )
    data_keys = frozenset({"expected"})
    default_message = "{code}: end the namespace with '{expected}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every namespace without its closing comment.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: dict[str, Any] = merged(self.parameters, run.parameters)
        for path, unit in cpp_units(run):
            for issue in namespace_comment_issues(unit, parameters):
                yield issue.finding(path)


# Primitive instances of this family, registered by `jccs_cpp.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Primitive, ...] = (
    Indentation(), BracePlacement(), BraceUsage(), Spacing(), DeclaratorLayout(), StatementsPerLine(), BlankLines(), LineLength(),
    DirectiveLayout(), LiteralForm(), CommentStyle(), CommentRegex(), PrecedingComment(), NamespaceComment(),
)
