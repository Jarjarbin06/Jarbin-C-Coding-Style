"""
    Layout and lexical primitives (plan 27, section 7.2): characters, escapes, quotes, numbers, indentation, braces,
    spacing, blank lines, semicolons, file structure, arrow parentheses.

    Each primitive is a thin wrapper around an `*_issues(unit, parameters)` function that returns `Issue`s: a position,
    a value, message data and the edits that resolve it. The fixers of `jccs_typescript.fixers.layout` call the same
    functions on the text they fix, so a fix always does exactly what the finding describes; the verifier of the
    frontend then proves it (whitespace or normalised-tree proof, plan 27, section 5.9).

    The models every primitive of the family reads (first token of each line, error regions, bracket pairs, comment
    lines, tagged template tokens) are built once per unit through `unit_memo` (plan 27, section 5.10). Walks are loops
    over the memoised node lists of the unit; nothing recurses.
"""
import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_typescript.constants import LANGUAGES, LAYOUT_KINDS, TEMPLATE_KINDS, TERMINATOR_ASI_BRACE, TERMINATOR_ASI_DO_WHILE, TERMINATOR_ASI_EOF, TERMINATOR_ASI_NEWLINE
from jccs_typescript.lexer import ESCAPE_PATTERN, TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit, unit_memo


__all__ = [
    "ArrowParens",
    "BlankLines",
    "BracePlacement",
    "Characters",
    "FileStructure",
    "Indentation",
    "Issue",
    "NumberLiterals",
    "PRIMITIVES",
    "Quotes",
    "Semicolons",
    "Spacing",
    "StringEscapes",
    "arrow_paren_issues",
    "blank_line_issues",
    "brace_placement_issues",
    "comment_indent_edits",
    "indentation_issues",
    "issues_at",
    "merged",
    "number_issues",
    "quote_issues",
    "requoted",
    "semicolon_issues",
    "spacing_issues",
    "string_escape_issues",
]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Trivia token kinds skipped when looking for the code token before or after another one.
SKIPPED_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment", "jsdoc", "directive", "hashbang"})

# Comment token kinds.
COMMENT_TOKEN_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive"})

# Comment node kinds placed in the tree by the frontend.
COMMENT_NODE_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Terminators set by automatic semicolon insertion (plan 27, section 5.4).
ASI_TERMINATORS: frozenset[str] = frozenset({TERMINATOR_ASI_NEWLINE, TERMINATOR_ASI_BRACE, TERMINATOR_ASI_EOF, TERMINATOR_ASI_DO_WHILE})

# Members of classes, interfaces, type literals and enums: their separators are not statement terminators.
MEMBER_KINDS: frozenset[str] = frozenset({
    "property_declaration", "method_declaration", "constructor", "accessor", "index_signature", "static_block",
    "semicolon_element", "property_signature", "method_signature", "call_signature", "construct_signature", "enum_member",
})

# Function-like node kinds whose body is a function body.
FUNCTION_KINDS: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "method_declaration", "constructor", "accessor", "arrow_function",
    "property_assignment",
})

# Node kinds that own a parameter list.
PARAMETER_OWNER_KINDS: frozenset[str] = FUNCTION_KINDS | {"function_type", "constructor_type", "method_signature", "call_signature", "construct_signature"}

# Control statements whose block or body follows a header.
CONTROL_KINDS: frozenset[str] = frozenset({
    "if", "else", "for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement", "try",
    "catch", "finally", "with_statement", "labeled_statement",
})

# Fields of a control statement that hold a body statement.
BODY_FIELDS: tuple[str, ...] = ("consequent", "body", "block")

# Class members that are methods for the blank-line and semicolon rules (an accessor is a method).
METHOD_KINDS: frozenset[str] = frozenset({"method_declaration", "accessor"})

# Kinds of an import at the top of a file (section `imports` of `typescript:file_structure`).
IMPORT_KINDS: frozenset[str] = frozenset({"import_declaration", "import_equals"})

# Sections of a file, in the order of the Google guide (`#source-file-structure`).
SECTIONS: tuple[str, ...] = ("license", "fileoverview", "imports", "code")

# Descriptions of the sections, for messages.
SECTION_LABELS: Mapping[str, str] = MappingProxyType({
    "license": "the license comment", "fileoverview": "the @fileoverview JSDoc", "imports": "an import", "code": "code",
})

# A license or copyright JSDoc tag.
LICENSE_TAG: re.Pattern[str] = re.compile(r"@(?:license|preserve)\b")

# The word copyright, which marks the first comment of a file as its license.
COPYRIGHT_WORD: re.Pattern[str] = re.compile(r"\bcopyright\b", re.IGNORECASE)

# The @fileoverview tag.
FILEOVERVIEW_TAG: re.Pattern[str] = re.compile(r"@fileoverview\b")

# Whitespace characters a source file may hold besides the space and the line terminators, with their names
# (parameter `allowed_whitespace` of `typescript:characters`).
WHITESPACE_NAMES: Mapping[str, str] = MappingProxyType({
    "\t": "tab", "\v": "vertical_tab", "\f": "form_feed", "\xa0": "no_break_space", "﻿": "byte_order_mark",
    "\x85": "next_line",
})

# Choices of `allowed_whitespace`: the space, the named characters above, and every other Unicode space separator.
WHITESPACE_CHOICES: tuple[str, ...] = ("space", *WHITESPACE_NAMES.values(), "unicode_space")

# Whitespace characters other than the space and the line terminators (ECMAScript WhiteSpace and Unicode spaces).
OTHER_WHITESPACE: re.Pattern[str] = re.compile("[\t\v\f\xa0﻿\x85  -   　]")

# Choices of `check` of `typescript:characters`.
CHARACTER_CHECKS: tuple[str, ...] = ("encoding", "whitespace")

# Choices of `check` of `typescript:string_escapes`.
ESCAPE_CHECKS: tuple[str, ...] = ("special", "legacy_octal", "printable_non_ascii", "non_printable_comment", "line_continuation")

# Special escape sequence of each character that has one (Google `#special-escape-sequences`), by code point.
SPECIAL_BY_CODE: Mapping[int, str] = MappingProxyType({
    0x08: "\\b", 0x09: "\\t", 0x0A: "\\n", 0x0B: "\\v", 0x0C: "\\f", 0x0D: "\\r", 0x22: '\\"', 0x27: "\\'", 0x5C: "\\\\",
})

# First and last UTF-16 high surrogates (the first half of a pair written as two escapes).
HIGH_SURROGATES: tuple[int, int] = (0xD800, 0xDBFF)

# First and last UTF-16 low surrogates (the second half of a pair).
LOW_SURROGATES: tuple[int, int] = (0xDC00, 0xDFFF)

# Unicode categories of characters that keep their escape (plan 28, T-06): combining marks join the character before
# them, format characters (bidi controls, zero-width characters) do not show.
UNWRITABLE_CATEGORIES: frozenset[str] = frozenset({"Mn", "Me", "Mc", "Cf"})

# Ranges of variation selectors (they change the look of the character before them).
VARIATION_SELECTORS: tuple[tuple[int, int], ...] = ((0x180B, 0x180F), (0xFE00, 0xFE0F), (0xE0100, 0xE01EF))

# Choices of `check` of `typescript:number_literals`.
NUMBER_CHECKS: tuple[str, ...] = ("prefix_case", "leading_zero")

# Upper-case radix prefixes and their lower-case form.
UPPER_PREFIXES: Mapping[str, str] = MappingProxyType({"X": "x", "O": "o", "B": "b"})

# Choices of `width` of `typescript:indentation` besides a number of spaces.
AUTO_WIDTH: str = "auto"

# Indentation step used by `width = auto` when a file has no indented item to measure.
DEFAULT_WIDTH: int = 4

# Choices of `lines` of `typescript:indentation`.
INDENT_LINES: tuple[str, ...] = ("statements",)

# Node kinds whose closing `}` or `]`, when it starts a line, is indented like the line of the opening token (fields
# `open` / `close` when the node has them, else its first and last tokens).
CLOSING_KINDS: frozenset[str] = frozenset({
    "block", "class_declaration", "class_expression", "interface_declaration", "enum_declaration", "switch", "type_literal",
    "object_literal", "array_literal",
})

# Texts of the code tokens a comment before them is not indented like: closing brackets, and the `case` and `default`
# keywords (a comment there may end the previous branch).
COMMENT_FOLLOWER_SKIPS: frozenset[str] = frozenset({"}", ")", "]", "case", "default"})

# Line breaks inside a token text.
LINE_BREAK: re.Pattern[str] = re.compile(r"\r\n|\r|\n")

# Opening and closing brackets of a node of CLOSING_KINDS.
CLOSING_PAIRS: frozenset[tuple[str, str]] = frozenset({("{", "}"), ("[", "]")})

# Choices of the brace placement.
PLACEMENTS: tuple[str, ...] = ("same_line", "next_line", "any")

# Constructs whose opening brace `typescript:brace_placement` checks; object and type literals are never checked.
BRACE_TARGETS: tuple[str, ...] = ("functions", "classes", "interfaces", "enums", "namespaces", "control", "case_blocks")

# Choices of the ignore-or-check parameters.
IGNORE_NONE: tuple[str, ...] = ("ignore", "none")
IGNORE_ONE: tuple[str, ...] = ("ignore", "one")
IGNORE_ATTACHED: tuple[str, ...] = ("ignore", "attached")
IGNORE_KEYWORD: tuple[str, ...] = ("ignore", "keyword")
IGNORE_FORBID: tuple[str, ...] = ("ignore", "forbid")
IGNORE_REQUIRE: tuple[str, ...] = ("ignore", "require")

# Choices of `single_parameter` of `typescript:arrow_parens`.
ARROW_CHOICES: tuple[str, ...] = ("as_needed", "always", "ignore")

# Memo keys of the models of this family.
LINE_FIRSTS_KEY: str = "typescript:layout:line_firsts"
ERRORS_KEY: str = "typescript:layout:errors"
BRACKETS_KEY: str = "typescript:layout:brackets"
COMMENT_LINES_KEY: str = "typescript:layout:comment_lines"
TAGGED_KEY: str = "typescript:layout:tagged"


# ---------------------------------------------------------------------------
# Issues and shared helpers
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Issue:
    """
        One problem: where it is, what was found, the message data, and the edits that resolve it.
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
            (start, end, replacement) character offsets in the text; empty when no fix exists.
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


def _choices(value: Any) -> frozenset[str]:
    """
        Items of a list parameter (a tuple, a list or one string).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        frozenset[str]
            The items.
    """
    if isinstance(value, str):
        return frozenset(item.strip() for item in value.split(",") if item.strip())
    return frozenset(str(item) for item in value or ())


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


def ts_units(run: CheckRun) -> Iterator[tuple[str, TypeScriptUnit]]:
    """
        The TypeScript units of the files of a check run.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        Iterator[tuple[str, TypeScriptUnit]]
            (path, unit) pairs.
    """
    view: Any = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, TypeScriptUnit):
            yield source.path, unit


def _report(primitive: Primitive, run: CheckRun, function: Any) -> Iterator[Finding]:
    """
        Findings of an issue function on every unit of a run, with the parameters bound once for the check.

        Parameters
        ----------
        primitive : Primitive
            The primitive (its parameter specs).
        run : CheckRun
            The run.
        function : Any
            `(unit, parameters) -> list[Issue]`.

        Returns
        ----------
        Iterator[Finding]
            The findings.
    """
    parameters: dict[str, Any] = merged(primitive.parameters, run.parameters)
    for path, unit in ts_units(run):
        for issue in function(unit, parameters):
            yield issue.finding(path)


def eol_of(unit: TypeScriptUnit) -> str:
    """
        End of line used by the file (the first one), `\\n` when it has none.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        str
            The end of line.
    """
    for line in unit.source.lines:
        if line.eol:
            return line.eol
    return "\n"


def leading(unit: TypeScriptUnit, line: int) -> str:
    """
        Spaces and tabs at the start of a line.

        Parameters
        ----------
        unit : TypeScriptUnit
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


def line_start(unit: TypeScriptUnit, line: int) -> int:
    """
        Character offset of the start of a line.

        Parameters
        ----------
        unit : TypeScriptUnit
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


def line_firsts(unit: TypeScriptUnit) -> dict[int, TsToken]:
    """
        First token of each line that holds one besides whitespace (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        dict[int, TsToken]
            Tokens by line.
    """

    def build() -> dict[int, TsToken]:
        """
            Build the map.

            Returns
            ----------
            dict[int, TsToken]
                Tokens by line.
        """
        firsts: dict[int, TsToken] = {}
        at_start: bool = True
        for token in unit.tokens:
            kind: str = token.kind
            if kind == "newline":
                at_start = True
            elif kind != "whitespace":
                if at_start:
                    firsts[token.line] = token
                at_start = False
        return firsts

    return unit_memo(unit, LINE_FIRSTS_KEY, build)


def starts_line(unit: TypeScriptUnit, token: TsToken) -> bool:
    """
        Whether only whitespace precedes a token on its line.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        bool
            True at the start of a line.
    """
    return line_firsts(unit).get(token.line) is token


def code_before(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        Closest code token before a token (no whitespace, newline, comment or directive).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = token.index - 1
    while index >= 0:
        if tokens[index].kind not in SKIPPED_KINDS:
            return tokens[index]
        index -= 1
    return None


def code_after(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        Closest code token after a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = token.index + 1
    while index < len(tokens):
        if tokens[index].kind not in SKIPPED_KINDS:
            return tokens[index]
        index += 1
    return None


def gap_text(unit: TypeScriptUnit, left: TsToken, right: TsToken) -> str | None:
    """
        Text between two tokens when it is whitespace and newlines only.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        left : TsToken
            First token.
        right : TsToken
            Second token, after the first.

        Returns
        ----------
        str | None
            The text, or None when a comment or code lies between them.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    for index in range(left.index + 1, right.index):
        if tokens[index].kind not in LAYOUT_KINDS:
            return None
    return unit.source.text[left.end_offset:right.offset]


def _newlines(text: str) -> int:
    """
        Line breaks in a whitespace text (CRLF counts once).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        int
            The count.
    """
    return text.count("\n") + text.count("\r") - text.count("\r\n")


def position(unit: TypeScriptUnit, offset: int) -> tuple[int, int]:
    """
        Line and column of a character offset.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        offset : int
            0-based offset.

        Returns
        ----------
        tuple[int, int]
            1-based line and column.
    """
    return unit.source.position(offset)


def _error_spans(unit: TypeScriptUnit) -> tuple[list[int], list[int]]:
    """
        Merged (start, end) offsets of the error nodes of a unit (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        tuple[list[int], list[int]]
            Sorted starts and their ends.
    """

    def build() -> tuple[list[int], list[int]]:
        """
            Merge the error regions.

            Returns
            ----------
            tuple[list[int], list[int]]
                Starts and ends.
        """
        starts: list[int] = []
        ends: list[int] = []
        for start, end in sorted(unit.error_regions):
            if starts and start <= ends[-1]:
                ends[-1] = max(ends[-1], end)
            else:
                starts.append(start)
                ends.append(end)
        return starts, ends

    return unit_memo(unit, ERRORS_KEY, build)


def in_error(unit: TypeScriptUnit, offset: int) -> bool:
    """
        Whether an offset lies in an error node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        offset : int
            0-based offset.

        Returns
        ----------
        bool
            True inside an error region.
    """
    if not unit.errors:
        return False
    starts, ends = _error_spans(unit)
    position_index: int = bisect_right(starts, offset) - 1
    return position_index >= 0 and offset < ends[position_index]


def _brackets(unit: TypeScriptUnit) -> tuple[dict[int, TsToken], dict[int, TsToken]]:
    """
        Bracket pairs of the code tokens and the innermost open bracket of every code token (memoised). Template
        substitutions (`${` ... `}`) are brackets too.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        tuple[dict[int, TsToken], dict[int, TsToken]]
            Matching token by token index (both directions), and the enclosing open bracket by token index.
    """

    def build() -> tuple[dict[int, TsToken], dict[int, TsToken]]:
        """
            Match the brackets in one pass.

            Returns
            ----------
            tuple[dict[int, TsToken], dict[int, TsToken]]
                Pairs and enclosing brackets.
        """
        pairs: dict[int, TsToken] = {}
        enclosing: dict[int, TsToken] = {}
        stack: list[TsToken] = []
        closers: dict[str, str] = {")": "(", "]": "[", "}": "{"}
        for token in unit.tokens:
            kind: str = token.kind
            if kind in SKIPPED_KINDS:
                continue
            if stack:
                enclosing[token.index] = stack[-1]
            text: str = token.text
            if kind == "punctuator" and text in ("(", "[", "{"):
                stack.append(token)
            elif kind == "punctuator" and text in closers:
                wanted: str = closers[text]
                depth: int = len(stack) - 1
                while depth >= 0 and stack[depth].text != wanted:
                    depth -= 1
                if depth >= 0:
                    pairs[stack[depth].index] = token
                    pairs[token.index] = stack[depth]
                    del stack[depth:]
            elif kind == "template_head":
                stack.append(token)
            elif kind == "template_middle":
                if stack and stack[-1].kind in ("template_head", "template_middle"):
                    stack[-1] = token
            elif kind == "template_tail":
                if stack and stack[-1].kind in ("template_head", "template_middle"):
                    stack.pop()
        return pairs, enclosing

    return unit_memo(unit, BRACKETS_KEY, build)


def _comment_lines(unit: TypeScriptUnit) -> frozenset[int]:
    """
        Lines that hold a comment (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        frozenset[int]
            The lines.
    """

    def build() -> frozenset[int]:
        """
            Collect the lines.

            Returns
            ----------
            frozenset[int]
                The lines.
        """
        lines: set[int] = set()
        for token in unit.tokens:
            if token.kind in COMMENT_TOKEN_KINDS:
                lines.update(range(token.line, token.end_line + 1))
        return frozenset(lines)

    return unit_memo(unit, COMMENT_LINES_KEY, build)


def _tagged_tokens(unit: TypeScriptUnit) -> frozenset[int]:
    """
        Indexes of the template tokens of tagged templates, whose raw text the tag reads (memoised).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        frozenset[int]
            Token indexes.
    """

    def build() -> frozenset[int]:
        """
            Collect the indexes.

            Returns
            ----------
            frozenset[int]
                Token indexes.
        """
        found: set[int] = set()
        tokens: tuple[TsToken, ...] = unit.tokens
        for node in unit.nodes("tagged_template"):
            template: Any = node.fields.get("template") if node.fields else None
            start_node: Any = template if isinstance(template, TsNode) else node
            if start_node.first is None or node.last is None:
                continue
            for index in range(start_node.first.index, node.last.index + 1):
                if tokens[index].kind in TEMPLATE_KINDS:
                    found.add(index)
        return frozenset(found)

    return unit_memo(unit, TAGGED_KEY, build)


def _field_node(node: TsNode, name: str) -> TsNode | None:
    """
        A node field of a node.

        Parameters
        ----------
        node : TsNode
            The node.
        name : str
            Field name.

        Returns
        ----------
        TsNode | None
            The node, or None.
    """
    value: Any = node.fields.get(name) if node.fields else None
    return value if isinstance(value, TsNode) else None


def _field_token(node: TsNode, name: str) -> TsToken | None:
    """
        A token field of a node.

        Parameters
        ----------
        node : TsNode
            The node.
        name : str
            Field name.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    value: Any = node.fields.get(name) if node.fields else None
    return value if isinstance(value, TsToken) else None


def _whitespace_edit(unit: TypeScriptUnit, left: TsToken, right: TsToken, replacement: str) -> tuple[tuple[int, int, str], ...]:
    """
        Edit that replaces the whitespace between two tokens (none when a comment lies between them or nothing changes).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        left : TsToken
            First token.
        right : TsToken
            Second token.
        replacement : str
            New whitespace.

        Returns
        ----------
        tuple[tuple[int, int, str], ...]
            The edit, or none.
    """
    text: str | None = gap_text(unit, left, right)
    if text is None or text == replacement:
        return ()
    return ((left.end_offset, right.offset, replacement),)


def _describe(whitespace: str) -> str:
    """
        Description of an indentation for messages (`4 spaces`, `1 tab`, `none`).

        Parameters
        ----------
        whitespace : str
            The indentation.

        Returns
        ----------
        str
            The description.
    """
    if not whitespace:
        return "none"
    tabs: int = whitespace.count("\t")
    spaces: int = whitespace.count(" ")
    parts: list[str] = []
    if spaces:
        parts.append(f"{spaces} space" + ("s" if spaces > 1 else ""))
    if tabs:
        parts.append(f"{tabs} tab" + ("s" if tabs > 1 else ""))
    return " and ".join(parts)


# ---------------------------------------------------------------------------
# typescript:characters
# ---------------------------------------------------------------------------

def _character_name(char: str) -> str:
    """
        Name of a whitespace character for `allowed_whitespace`.

        Parameters
        ----------
        char : str
            The character.

        Returns
        ----------
        str
            Its name.
    """
    return WHITESPACE_NAMES.get(char, "unicode_space")


def character_issues(source: Any, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Invalid UTF-8 and whitespace characters other than the space and the line terminators (`TSGOOGLE-B1`,
        `TSGOOGLE-B2`). Read from the text: comments, strings, templates and JSX text included.

        Parameters
        ----------
        source : Any
            The file (`SourceFile`).
        parameters : Mapping[str, Any]
            Parameters of `typescript:characters`.

        Returns
        ----------
        list[Issue]
            The issues: the first invalid byte, and the first forbidden whitespace character of each line.
    """
    issues: list[Issue] = []
    if source.binary or source.skipped is not None:
        return issues
    checks: frozenset[str] = _choices(parameters["check"])
    if "encoding" in checks and source.decode_error:
        try:
            source.raw.decode("utf-8")
        except UnicodeDecodeError as error:
            offset: int = source.char_offset_of_byte(error.start)
            line, column = source.position(offset)
            issues.append(Issue(line, column, "encoding", {"character": f"byte 0x{source.raw[error.start]:02X}"}))
    if "whitespace" in checks:
        allowed: frozenset[str] = _choices(parameters["allowed_whitespace"])
        for line_item in source.lines:
            for match in OTHER_WHITESPACE.finditer(line_item.text):
                char: str = match.group()
                if _character_name(char) in allowed:
                    continue
                name: str = _character_name(char).replace("_", " ")
                issues.append(Issue(line_item.number, match.start() + 1, "whitespace", {"character": f"{name} (U+{ord(char):04X})"}))
                break
    return issues


class Characters(Primitive):
    """
        File encoding and whitespace characters (`TSGOOGLE-B1`, `TSGOOGLE-B2`): a file that is not valid UTF-8, and
        whitespace characters other than the space and the line terminators anywhere in the file.
        (Primitive)

        Attributes
        ----------
        kind : str
            `characters`.
        layer : Layer
            TEXT.
    """

    kind = "characters"
    layer = Layer.TEXT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=("encoding",), item_type=ArgumentType.ENUM, choices=CHARACTER_CHECKS,
                     description="What is checked: encoding (valid UTF-8), whitespace (characters other than the space)."),
        ArgumentSpec("allowed_whitespace", ArgumentType.LIST, default=("space",), item_type=ArgumentType.ENUM, choices=WHITESPACE_CHOICES,
                     description="Whitespace characters allowed besides the line terminators."),
    )
    data_keys = frozenset({"character"})
    default_message = "{code}: {character} is not allowed"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every invalid file and forbidden whitespace character.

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
        for source in run.files:
            for issue in character_issues(source, parameters):
                yield issue.finding(source.path)


# ---------------------------------------------------------------------------
# typescript:string_escapes
# ---------------------------------------------------------------------------

def _escape_code(match: re.Match[str]) -> int | None:
    """
        Code point of a hexadecimal or unicode escape.

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN.

        Returns
        ----------
        int | None
            The code point, or None for another escape or an invalid one.
    """
    digits: str | None = match.group("code") or match.group("u4") or match.group("x2")
    if digits is None:
        return None
    number: int = int(digits, 16)
    return number if number <= 0x10FFFF else None


def _octal_replacement(match: re.Match[str], previous: re.Match[str] | None) -> str | None:
    """
        Escape that replaces a legacy octal escape at the same value (plan 28, T-05): the special escape of the
        character when it has one (`\\012` becomes `\\n`, `\\0` when no digit follows), else `\\xHH`; `\\8` and
        `\\9` become the digit itself.

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN whose kind is `legacy_octal`.
        previous : re.Match[str] | None
            The escape that ends where this one starts, or None.

        Returns
        ----------
        str | None
            The replacement, or None: a three-digit escape above `\\377` (JavaScript reads two digits then a
            character), and a digit that would follow a `\\0` escape (it would become a legacy octal escape).
    """
    digits: str = match.group("octal")
    if digits in ("8", "9"):
        if previous is not None and previous.group("octal") == "0":
            return None
        return digits
    if len(digits) == 3 and digits[0] not in "0123":
        return None
    code: int = int(digits, 8)
    if code == 0:
        return "\\x00" if _digit_after(match) else "\\0"
    return SPECIAL_BY_CODE.get(code, f"\\x{code:02x}")


def _digit_after(match: re.Match[str]) -> bool:
    """
        Whether a decimal digit follows an escape in the text it was found in.

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN.

        Returns
        ----------
        bool
            True when a digit follows.
    """
    text: str = match.string
    return match.end() < len(text) and text[match.end()].isdigit()


def _surrogate_pair(match: re.Match[str], following: re.Match[str] | None) -> int | None:
    """
        Code point of a UTF-16 surrogate pair written as two escapes (`\\ud83d\\ude00` is U+1F600, plan 28, TS3).

        Parameters
        ----------
        match : re.Match[str]
            A unicode escape.
        following : re.Match[str] | None
            The escape that starts where it ends, or None.

        Returns
        ----------
        int | None
            The code point, or None when the two escapes are not a high then a low surrogate.
    """
    high: int | None = _escape_code(match)
    if high is None or not HIGH_SURROGATES[0] <= high <= HIGH_SURROGATES[1] or following is None or following.start() != match.end():
        return None
    low: int | None = _escape_code(following)
    if low is None or match.group("x2") is not None or following.group("x2") is not None or not LOW_SURROGATES[0] <= low <= LOW_SURROGATES[1]:
        return None
    return 0x10000 + ((high - HIGH_SURROGATES[0]) << 10) + low - LOW_SURROGATES[0]


def writable_character(char: str) -> bool:
    """
        Whether a printable non-ASCII character can replace its escape without changing how the text reads (plan 28,
        T-06): never a combining mark (it would join the character before it), a format character (bidi controls,
        zero-width characters) or a variation selector.

        Parameters
        ----------
        char : str
            The character.

        Returns
        ----------
        bool
            True when the character can be written as itself.
    """
    code: int = ord(char)
    if any(start <= code <= end for start, end in VARIATION_SELECTORS):
        return False
    return char.isprintable() and unicodedata.category(char) not in UNWRITABLE_CATEGORIES


def string_escape_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Escape sequences of string literals and templates (`TSGOOGLE-B3` to `TSGOOGLE-B6`, `TSGOOGLE-P2`). The raw text
        of tagged templates is read by their tag: only line continuations are reported there, without an edit. A UTF-16
        surrogate pair written as two escapes is one character. Edits: the special escape (`special`), the escape at the
        same value (`legacy_octal`), the character itself (`printable_non_ascii`, not in a file with an invalid UTF-8
        sequence) and the removal of the backslash and the line break (`line_continuation`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:string_escapes`.

        Returns
        ----------
        list[Issue]
            The issues, at the backslash of each escape.
    """
    issues: list[Issue] = []
    checks: frozenset[str] = _choices(parameters["check"])
    tagged: frozenset[int] = _tagged_tokens(unit) if checks else frozenset()
    comments: frozenset[int] = _comment_lines(unit) if "non_printable_comment" in checks else frozenset()
    decodable: bool = not getattr(unit.source, "decode_error", None)
    for token in unit.tokens:
        kind: str = token.kind
        if (kind != "string" and kind not in TEMPLATE_KINDS) or "\\" not in token.text or in_error(unit, token.offset):
            continue
        escapes: tuple[tuple[str, str], ...] = token.escapes
        if not escapes:
            continue
        raw_only: bool = token.index in tagged
        commented: bool = bool(comments) and any(line in comments for line in range(token.line - 1, token.end_line + 1))
        matches: list[re.Match[str]] = list(ESCAPE_PATTERN.finditer(token.text))
        paired: int = -1
        for number, ((escape_kind, text), match) in enumerate(zip(escapes, matches)):
            if number == paired:
                continue
            offset: int = token.offset + match.start()
            found: tuple[str, dict[str, Any], tuple[tuple[int, int, str], ...]] | None = None
            if escape_kind == "line_continuation":
                if "line_continuation" in checks:
                    removal: tuple[tuple[int, int, str], ...] = () if raw_only else ((offset, offset + len(text), ""),)
                    found = ("line_continuation", {"escape": "\\", "expected": "a concatenation or a template literal", "character": "line break"}, removal)
            elif raw_only:
                continue
            elif escape_kind == "legacy_octal":
                if "legacy_octal" in checks:
                    previous: re.Match[str] | None = matches[number - 1] if number and matches[number - 1].end() == match.start() else None
                    replacement: str | None = _octal_replacement(match, previous)
                    found = ("legacy_octal", {"escape": text, "expected": "a hexadecimal or unicode escape", "character": text},
                             ((offset, offset + len(text), replacement),) if replacement is not None else ())
            elif escape_kind in ("hex", "unicode"):
                code: int | None = _escape_code(match)
                if code is None:
                    continue
                pair: int | None = _surrogate_pair(match, matches[number + 1] if number + 1 < len(matches) else None)
                if pair is not None:
                    code = pair
                    paired = number + 1
                    text = text + matches[number + 1].group()
                char: str = chr(code)
                if code in SPECIAL_BY_CODE:
                    if "special" in checks:
                        special: str = SPECIAL_BY_CODE[code]
                        found = ("special", {"escape": text, "expected": special, "character": f"U+{code:04X}"},
                                 ((offset, offset + len(text), special),))
                elif code >= 0x80 and char.isprintable():
                    if "printable_non_ascii" in checks:
                        written: tuple[tuple[int, int, str], ...] = ((offset, offset + len(text), char),) if decodable and writable_character(char) else ()
                        found = ("printable_non_ascii", {"escape": text, "expected": char, "character": f"U+{code:04X}"}, written)
                elif code >= 0x80 and "non_printable_comment" in checks and not commented:
                    found = ("non_printable_comment", {"escape": text, "expected": "an explanatory comment", "character": f"U+{code:04X}"}, ())
            if found is not None:
                line, column = position(unit, offset)
                issues.append(Issue(line, column, found[0], MappingProxyType(found[1]), found[2]))
    return issues


class StringEscapes(Primitive):
    """
        Escape sequences of strings and templates (`TSGOOGLE-B3` to `TSGOOGLE-B6`, `TSGOOGLE-P2`): numeric escapes of
        characters that have a special escape, legacy octal escapes, escapes of printable non-ASCII characters,
        escapes of non-printable characters without a comment, and line continuations.
        (Primitive)

        Attributes
        ----------
        kind : str
            `string_escapes`.
        layer : Layer
            TOKENS.
    """

    kind = "string_escapes"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=("special",), item_type=ArgumentType.ENUM, choices=ESCAPE_CHECKS,
                     description="Escapes reported: special, legacy_octal, printable_non_ascii, non_printable_comment, line_continuation."),
    )
    data_keys = frozenset({"escape", "expected", "character"})
    default_message = "{code}: escape '{escape}': use {expected}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every escape sequence the check forbids.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, string_escape_issues)


# ---------------------------------------------------------------------------
# typescript:quotes
# ---------------------------------------------------------------------------

def requoted(text: str, quote: str) -> str:
    """
        A string literal written with another quote: the escapes of the old quote are dropped, the new quote is escaped,
        every other escape is kept as written. The cooked value does not change.

        Parameters
        ----------
        text : str
            Text of a terminated string token.
        quote : str
            New quote (`'` or `"`).

        Returns
        ----------
        str
            The new text.
    """
    old: str = text[0]
    body: str = text[1:-1]
    parts: list[str] = [quote]
    index: int = 0
    while index < len(body):
        char: str = body[index]
        if char == "\\" and index + 1 < len(body):
            following: str = body[index + 1]
            parts.append(following if following == old and old != quote else "\\" + following)
            index += 2
            continue
        parts.append("\\" + char if char == quote else char)
        index += 1
    parts.append(quote)
    return "".join(parts)


def quote_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        String literals written with the other quote (`TSGOOGLE-P1`, `TSCORE-Q1`). A JSX attribute string has no
        escapes: its quotes are swapped only when its value does not hold the wanted quote.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:quotes`.

        Returns
        ----------
        list[Issue]
            The issues, at the opening quote.
    """
    issues: list[Issue] = []
    wanted: str = "'" if parameters["style"] == "single" else '"'
    avoid_escape: bool = bool(parameters["avoid_escape"])
    skip_jsx: bool = bool(parameters["skip_jsx_attributes"])
    label: str = "single" if wanted == "'" else "double"
    for token in unit.tokens:
        if token.kind != "string" or not token.terminated or len(token.text) < 2 or token.text[0] == wanted:
            continue
        jsx: bool = token.data is not None and bool(token.data.get("jsx"))
        if (jsx and skip_jsx) or in_error(unit, token.offset):
            continue
        if avoid_escape and wanted in str(token.value):
            continue
        if jsx:
            body: str = token.text[1:-1]
            edits: tuple[tuple[int, int, str], ...] = () if wanted in body else ((token.offset, token.end_offset, wanted + body + wanted),)
        else:
            edits = ((token.offset, token.end_offset, requoted(token.text, wanted)),)
        issues.append(Issue(token.line, token.column, "quote", MappingProxyType({"expected": label}), edits))
    return issues


class Quotes(Primitive):
    """
        Quote of string literals (`TSGOOGLE-P1`, `TSCORE-Q1`); templates are not string literals.
        (Primitive)

        Attributes
        ----------
        kind : str
            `quotes`.
        layer : Layer
            TOKENS.
    """

    kind = "quotes"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("style", ArgumentType.ENUM, default="single", choices=("single", "double"), description="Quote of string literals."),
        ArgumentSpec("avoid_escape", ArgumentType.BOOL, default=True, description="Allow the other quote when the string holds the wanted quote."),
        ArgumentSpec("skip_jsx_attributes", ArgumentType.BOOL, default=True, description="Leave the strings of JSX attributes alone."),
    )
    data_keys = frozenset({"expected"})
    default_message = "{code}: use {expected} quotes for string literals"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every string literal with the other quote.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, quote_issues)


# ---------------------------------------------------------------------------
# typescript:number_literals
# ---------------------------------------------------------------------------

def without_leading_zero(token: TsToken) -> str | None:
    """
        A number literal with a leading zero written without it, at the same value (plan 28, T-04): a legacy octal
        literal gets the `0o` prefix (`010` becomes `0o10`, `00` becomes `0`), a decimal one loses its leading zeros
        (`08` becomes `8`, `08.5` becomes `8.5`).

        Parameters
        ----------
        token : TsToken
            A number token whose text starts with `0` and a digit.

        Returns
        ----------
        str | None
            The new text, or None for a BigInt, a literal with a numeric separator next to the zeros or an invalid one.
    """
    text: str = token.text
    if token.kind != "number" or token.value is None:
        return None
    if token.legacy_octal:
        digits: str = text.lstrip("0")
        return "0o" + digits if digits else "0"
    rest: str = text.lstrip("0")
    if not rest or not rest[0].isdigit() or not text[:len(text) - len(rest)].isdigit():
        return None
    return rest


def number_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Upper-case radix prefixes and leading zeros of number literals (`TSGOOGLE-P4`, `TSGOOGLE-P5`). `0`, `0.5`,
        `0e1` and `0n` have no leading zero (TS-27).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:number_literals`.

        Returns
        ----------
        list[Issue]
            The issues, at the literal.
    """
    issues: list[Issue] = []
    checks: frozenset[str] = _choices(parameters["check"])
    for token in unit.tokens:
        if token.kind not in ("number", "bigint"):
            continue
        text: str = token.text
        if len(text) < 2 or text[0] != "0" or in_error(unit, token.offset):
            continue
        second: str = text[1]
        if second in UPPER_PREFIXES and "prefix_case" in checks:
            expected: str = "0" + UPPER_PREFIXES[second]
            issues.append(Issue(token.line, token.column, "prefix_case", MappingProxyType({"expected": expected}),
                                ((token.offset + 1, token.offset + 2, UPPER_PREFIXES[second]),), text))
        elif second.isdigit() and "leading_zero" in checks:
            fixed: str | None = without_leading_zero(token)
            edits: tuple[tuple[int, int, str], ...] = ((token.offset, token.end_offset, fixed),) if fixed is not None else ()
            issues.append(Issue(token.line, token.column, "leading_zero", MappingProxyType({"expected": "0o for an octal number, or no leading zero"}), edits, text))
    return issues


class NumberLiterals(Primitive):
    """
        Form of number literals (`TSGOOGLE-P4`, `TSGOOGLE-P5`): lower-case `0x`, `0o`, `0b` prefixes, and no leading
        zero before a digit.
        (Primitive)

        Attributes
        ----------
        kind : str
            `number_literals`.
        layer : Layer
            TOKENS.
    """

    kind = "number_literals"
    layer = Layer.TOKENS
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=("prefix_case",), item_type=ArgumentType.ENUM, choices=NUMBER_CHECKS,
                     description="What is checked: prefix_case (0x, 0o, 0b in lower case), leading_zero (017, 08)."),
    )
    data_keys = frozenset({"expected"})
    default_message = "{code}: number literal '{name}': use {expected}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every literal the check forbids.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, number_issues)


# ---------------------------------------------------------------------------
# typescript:indentation
# ---------------------------------------------------------------------------

def _statement_items(node: TsNode) -> list[TsNode]:
    """
        Children of a container that are statements or members (comments and error nodes excluded).

        Parameters
        ----------
        node : TsNode
            The container.

        Returns
        ----------
        list[TsNode]
            The items.
    """
    return [child for child in node.children if child.kind not in COMMENT_NODE_KINDS and child.kind != "error" and child.first is not None]


def _indent_pairs(unit: TypeScriptUnit) -> list[tuple[TsNode, int, int]]:
    """
        Lines whose indentation is one level deeper than another line: (item, item line, owner line), in source order,
        owners first. Items are statements, class, interface, type-literal and enum members, `case` clauses, and the
        bodies of control statements without braces; `else`, `catch` and `finally` on their own line are at the level
        of their statement (owner line given as negative).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[tuple[TsNode, int, int]]
            The pairs; a negative owner line means "same level as that line".
    """
    pairs: list[tuple[TsNode, int, int]] = []
    for node in unit.nodes():
        kind: str = node.kind
        if node.first is None:
            continue
        items: list[TsNode] = []
        owner_line: int = 0
        if kind == "block":
            opening: TsToken | None = _field_token(node, "open")
            if opening is None:
                continue
            owner_line = opening.line
            items = _statement_items(node)
        elif kind in ("class_declaration", "class_expression", "interface_declaration", "enum_declaration", "switch"):
            opening = _field_token(node, "open")
            if opening is None:
                continue
            owner_line = opening.line
            members: Any = node.fields.get("members")
            items = [member for member in members if isinstance(member, TsNode)] if isinstance(members, tuple) else [
                child for child in _statement_items(node) if child.kind in ("case", "default")]
        elif kind == "type_literal":
            owner_line = node.first.line
            members = node.fields.get("members") if node.fields else None
            items = [member for member in members if isinstance(member, TsNode)] if isinstance(members, tuple) else []
        elif kind in ("case", "default"):
            owner_line = node.first.line
            test: TsNode | None = _field_node(node, "test")
            items = [child for child in _statement_items(node) if child is not test]
        elif kind in CONTROL_KINDS:
            owner_line = node.first.line
            for name in BODY_FIELDS:
                body: TsNode | None = _field_node(node, name)
                if body is not None and body.kind != "block" and kind != "labeled_statement":
                    items.append(body)
            if kind == "if":
                alternate: TsNode | None = _field_node(node, "alternate")
                if alternate is not None:
                    pairs.append((alternate, alternate.first.line if alternate.first else 0, -owner_line))
            elif kind == "try":
                for name in ("handler", "finalizer"):
                    clause: TsNode | None = _field_node(node, name)
                    if clause is not None and clause.first is not None:
                        pairs.append((clause, clause.first.line, -owner_line))
        else:
            continue
        for item in items:
            if item.first is not None and item.kind != "error":
                pairs.append((item, item.first.line, owner_line))
    return pairs


def _closing_pairs(unit: TypeScriptUnit) -> list[tuple[int, int]]:
    """
        Closing brackets that start a line: (closing line, opening line) of the blocks, class, interface, enum and
        `switch` bodies, type literals, object and array literals whose `}` or `]` is the first token of its line and
        whose opening bracket is on an earlier line.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[tuple[int, int]]
            The pairs, in source order of the closing brackets.
    """
    pairs: list[tuple[int, int, int]] = []
    for node in unit.nodes():
        if node.kind not in CLOSING_KINDS or node.first is None:
            continue
        opening: TsToken | None = _field_token(node, "open") or node.first
        closing: TsToken | None = _field_token(node, "close") or node.last
        if opening is None or closing is None or (opening.text, closing.text) not in CLOSING_PAIRS or closing.line <= opening.line:
            continue
        if starts_line(unit, closing) and not in_error(unit, closing.offset) and not in_error(unit, opening.offset):
            pairs.append((closing.offset, closing.line, opening.line))
    pairs.sort()
    return [(line, opening_line) for _, line, opening_line in pairs]


def _measure_width(unit: TypeScriptUnit, pairs: Sequence[tuple[TsNode, int, int]]) -> int:
    """
        Most frequent indentation step of a file (`width = auto`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        pairs : Sequence[tuple[TsNode, int, int]]
            Items and owner lines.

        Returns
        ----------
        int
            The step in spaces.
    """
    counts: Counter[int] = Counter()
    for item, line, owner in pairs:
        if owner <= 0 or line == owner or item.first is None or not starts_line(unit, item.first):
            continue
        inner: str = leading(unit, line)
        outer: str = leading(unit, owner)
        if "\t" not in inner + outer and len(inner) > len(outer):
            counts[len(inner) - len(outer)] += 1
    return counts.most_common(1)[0][0] if counts else DEFAULT_WIDTH


def comment_indent_edits(unit: TypeScriptUnit, token: TsToken, wanted: str) -> tuple[tuple[int, int, str], ...] | None:
    """
        Edits that indent an own-line comment by `wanted`: the whitespace before it, and for a multi-line JSDoc the
        leading spaces of its continuation lines, shifted by the same number of columns (the tree proof compares JSDoc
        by content). `//` comments and JSDoc only (plan 28, T-02 and T-82).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            A `comment` or `jsdoc` token.
        wanted : str
            The indentation the comment line gets.

        Returns
        ----------
        tuple[tuple[int, int, str], ...] | None
            The edits (empty when the comment is already indented so); None when the comment cannot be moved: it
            does not start its line, it is a multi-line `/* */` comment, or a JSDoc continuation line holds a tab or
            too few spaces to shift.
    """
    start: int = line_start(unit, token.line)
    actual: str = leading(unit, token.line)
    if start + len(actual) != token.offset or token.kind not in ("comment", "jsdoc"):
        return None
    multi_line: bool = token.end_line > token.line
    if multi_line and token.kind == "comment":
        return None
    if actual == wanted:
        return ()
    edits: list[tuple[int, int, str]] = [(start, token.offset, wanted)]
    if not multi_line:
        return tuple(edits)
    if "\t" in actual + wanted:
        return None
    delta: int = len(wanted) - len(actual)
    text: str = token.text
    for match in LINE_BREAK.finditer(text):
        position: int = match.end()
        end: int = position
        while end < len(text) and text[end] in " \t":
            end += 1
        lead: str = text[position:end]
        if "\t" in lead:
            return None
        if end >= len(text) or text[end] in "\r\n":
            continue
        if delta > 0:
            edits.append((token.offset + position, token.offset + position, " " * delta))
        elif len(lead) < -delta:
            return None
        else:
            edits.append((token.offset + position, token.offset + position - delta, ""))
    return tuple(edits)


def indentation_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Indentation of the first line of statements and members (`TSCORE-S9`): one step per block level, relative to
        the expected indentation of the owner line (its actual one when that line is not checked). A closing `}` or
        `]` that starts a line is indented like the line of its opening bracket. An own-line `//` comment or JSDoc is
        indented like the statement or member line that follows it (not before a closing bracket, `case` or
        `default`); a multi-line JSDoc moves as a whole. Lines are checked in order, so a line is always measured
        against the expected indentation of the earlier lines. Continuation lines are not checked; lines in error nodes
        are skipped.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:indentation`.

        Returns
        ----------
        list[Issue]
            The issues, at column 1 of the misindented line.
    """
    pairs: list[tuple[TsNode, int, int]] = _indent_pairs(unit)
    width_value: str = str(parameters["width"]).strip()
    if bool(parameters["use_tabs"]):
        step: str = "\t"
    else:
        step = " " * (_measure_width(unit, pairs) if width_value == AUTO_WIDTH else int(width_value))
    expected: dict[int, str] = {}
    tokens: tuple[TsToken, ...] = unit.tokens
    issues: list[Issue] = []

    def indent_of(line: int) -> str:
        """
            Indentation a nested line is relative to.

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            str
                The expected indentation of the line, else its actual one.
        """
        return expected.get(line, leading(unit, line))

    def check_line(line: int) -> None:
        """
            Record an issue when a line is not indented as expected.

            Parameters
            ----------
            line : int
                1-based line, with its expected indentation already in `expected`.

            Returns
            ----------
            None
                Nothing.
        """
        actual: str = leading(unit, line)
        wanted: str = expected[line]
        if actual != wanted:
            start: int = line_start(unit, line)
            data: dict[str, Any] = {"expected": _describe(wanted), "actual": _describe(actual)}
            issues.append(Issue(line, 1, "indent", MappingProxyType(data), ((start, start + len(actual), wanted),)))

    events: list[tuple[int, int, TsNode | None, int]] = [(line, 0, item, owner) for item, line, owner in pairs]
    events.extend((line, 1, None, -opening_line) for line, opening_line in _closing_pairs(unit))
    events.sort(key=lambda event: (event[0], event[1]))
    for line, _, item, owner in events:
        if item is None:
            if line not in expected:
                expected[line] = indent_of(-owner)
                check_line(line)
            continue
        first: TsToken | None = item.first
        if first is None or line == abs(owner) or line in expected or in_error(unit, first.offset):
            continue
        wanted: str = indent_of(-owner) if owner < 0 else indent_of(owner) + step
        lines: list[int] = []
        if starts_line(unit, first):
            lines.append(first.line)
        decorators: Any = item.fields.get("decorators") if item.fields else None
        if isinstance(decorators, tuple) and decorators and isinstance(decorators[-1], TsNode) and decorators[-1].last is not None:
            index: int = decorators[-1].last.index + 1
            while index < len(tokens) and tokens[index].kind in SKIPPED_KINDS:
                index += 1
            if index < len(tokens) and starts_line(unit, tokens[index]) and tokens[index].line not in lines:
                lines.append(tokens[index].line)
        for checked in lines:
            if checked in expected:
                continue
            expected[checked] = wanted
            check_line(checked)
    firsts: dict[int, TsToken] = line_firsts(unit)
    for token in tokens:
        if token.kind not in ("comment", "jsdoc") or (token.kind == "comment" and token.block) or firsts.get(token.line) is not token:
            continue
        following: TsToken | None = code_after(unit, token)
        if following is None or following.line == token.end_line or following.line not in expected or firsts.get(following.line) is not following \
                or following.text in COMMENT_FOLLOWER_SKIPS or in_error(unit, token.offset):
            continue
        wanted = expected[following.line]
        actual: str = leading(unit, token.line)
        if actual == wanted:
            continue
        edits: tuple[tuple[int, int, str], ...] | None = comment_indent_edits(unit, token, wanted)
        data: dict[str, Any] = {"expected": _describe(wanted), "actual": _describe(actual)}
        issues.append(Issue(token.line, 1, "indent", MappingProxyType(data), edits or ()))
    issues.sort(key=lambda issue: issue.line)
    return issues


class Indentation(Primitive):
    """
        Indentation of the first line of statements and members (`TSCORE-S9`): one step per block level, no tab
        unless `use_tabs`; own-line `//` comments and JSDoc like the statement they precede. Continuation lines are not
        checked.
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
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("width", ArgumentType.STR, default="4", description="Spaces per level (1 to 16), or auto: the most frequent step of each file."),
        ArgumentSpec("use_tabs", ArgumentType.BOOL, default=False, description="Indent with one tab per level."),
        ArgumentSpec("lines", ArgumentType.ENUM, default="statements", choices=INDENT_LINES, description="Lines checked: the first line of statements and members."),
    )
    data_keys = frozenset({"expected", "actual"})
    default_message = "{code}: indentation is {actual}, expected {expected}"

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse a width that is neither `auto` nor a number of spaces from 1 to 16.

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
        width: str = str(parameters.get("width", "4")).strip()
        if width != AUTO_WIDTH and (not width.isdigit() or not 1 <= int(width) <= 16):
            raise ValueError(f"width must be 'auto' or a number of spaces from 1 to 16, not '{width}'")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misindented statement or member line.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, indentation_issues)


# ---------------------------------------------------------------------------
# typescript:brace_placement
# ---------------------------------------------------------------------------

def _brace_target(block: TsNode) -> str | None:
    """
        Construct a block belongs to, for `targets`.

        Parameters
        ----------
        block : TsNode
            A `block` node.

        Returns
        ----------
        str | None
            The target, or None for a block that nothing necessitates (a standalone block).
    """
    parent: TsNode | None = block.parent
    if parent is None:
        return None
    kind: str = parent.kind
    if kind in FUNCTION_KINDS:
        return "functions"
    if kind in CONTROL_KINDS and kind != "labeled_statement":
        return "control"
    if kind in ("case", "default"):
        return "case_blocks"
    if kind == "namespace_declaration":
        return "namespaces"
    if kind == "static_block":
        return "classes"
    return None


def _braces(unit: TypeScriptUnit) -> Iterator[tuple[TsNode, TsToken, str]]:
    """
        Opening braces of the constructs of `typescript:brace_placement`: (owner, brace, target).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        Iterator[tuple[TsNode, TsToken, str]]
            The braces, in source order.
    """
    owners: Mapping[str, str] = {"class_declaration": "classes", "class_expression": "classes", "interface_declaration": "interfaces",
                                 "enum_declaration": "enums", "switch": "control"}
    for node in unit.nodes("block", *owners):
        opening: TsToken | None = _field_token(node, "open")
        if opening is None:
            continue
        if node.kind == "block":
            target: str | None = _brace_target(node)
            if target is not None and node.parent is not None:
                yield node.parent, opening, target
        else:
            yield node, opening, owners[node.kind]


def brace_placement_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Opening braces on the line of their header (or on their own line), and `else` after a closing brace
        (`TSCORE-S4`, `TSCORE-S8`). Object and type literals are never checked.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:brace_placement`.

        Returns
        ----------
        list[Issue]
            The issues, at the brace or at `else`.
    """
    issues: list[Issue] = []
    placement: str = str(parameters["open"])
    targets: frozenset[str] = _choices(parameters["targets"])
    hanging: bool = bool(parameters["allow_hanging"])
    eol: str = eol_of(unit)
    if placement != "any":
        for owner, opening, target in _braces(unit):
            if target not in targets or in_error(unit, opening.offset):
                continue
            previous: TsToken | None = code_before(unit, opening)
            if previous is None or owner.first is None or previous.offset < owner.first.offset:
                continue
            if placement == "same_line" and opening.line != previous.end_line:
                if hanging and owner.first.line != previous.end_line and starts_line(unit, opening):
                    continue
                issues.append(Issue(opening.line, opening.column, "open_same_line", MappingProxyType({"detail": "put '{' on the line of its header"}),
                                    _whitespace_edit(unit, previous, opening, " ")))
            elif placement == "next_line" and opening.line == previous.end_line:
                issues.append(Issue(opening.line, opening.column, "open_next_line", MappingProxyType({"detail": "put '{' on its own line"}),
                                    _whitespace_edit(unit, previous, opening, eol + leading(unit, owner.first.line))))
    else_placement: str = str(parameters["else"])
    if else_placement != "any":
        for node in unit.nodes("else"):
            keyword: TsToken | None = node.first
            if keyword is None or in_error(unit, keyword.offset):
                continue
            previous = code_before(unit, keyword)
            if previous is None or previous.text != "}":
                continue
            if else_placement == "next_line" and keyword.line == previous.end_line:
                statement: TsNode | None = node.parent
                indent_line: int = previous.line if starts_line(unit, previous) else (statement.line if statement is not None else previous.line)
                issues.append(Issue(keyword.line, keyword.column, "else_next_line", MappingProxyType({"detail": "put 'else' on its own line after '}'"}),
                                    _whitespace_edit(unit, previous, keyword, eol + leading(unit, indent_line))))
            elif else_placement == "same_line" and keyword.line != previous.end_line:
                issues.append(Issue(keyword.line, keyword.column, "else_same_line", MappingProxyType({"detail": "put 'else' on the line of '}'"}),
                                    _whitespace_edit(unit, previous, keyword, " ")))
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class BracePlacement(Primitive):
    """
        Placement of opening braces and of `else` (`TSCORE-S4`, `TSCORE-S8`).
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
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("open", ArgumentType.ENUM, default="same_line", choices=PLACEMENTS, description="Line of an opening brace: the line of its header, its own line, or any."),
        ArgumentSpec("targets", ArgumentType.LIST, default=BRACE_TARGETS, item_type=ArgumentType.ENUM, choices=BRACE_TARGETS,
                     description="Constructs whose opening brace is checked (object and type literals never are)."),
        ArgumentSpec("else", ArgumentType.ENUM, default="any", choices=("any", "next_line", "same_line"), description="Line of 'else' after a closing brace."),
        ArgumentSpec("allow_hanging", ArgumentType.BOOL, default=False, description="Allow a brace on its own line after a header of several lines."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every misplaced brace or `else`.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, brace_placement_issues)


# ---------------------------------------------------------------------------
# typescript:spacing
# ---------------------------------------------------------------------------

def _construct_parens(unit: TypeScriptUnit) -> set[int]:
    """
        Indexes of the `(` of parameter lists, argument lists and `for` headers.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        set[int]
            Token indexes.
    """
    pairs, enclosing = _brackets(unit)
    found: set[int] = set()
    for node in unit.nodes("parameter", "call", "new_expression", "for_statement", "for_in_statement", "for_of_statement"):
        kind: str = node.kind
        if kind == "parameter":
            parent: TsNode | None = node.parent
            if parent is None or parent.kind not in PARAMETER_OWNER_KINDS or node.first is None:
                continue
            if parent.kind == "arrow_function" and not parent.fields.get("parenthesized_parameters"):
                continue
            opening: TsToken | None = enclosing.get(node.first.index)
            if opening is not None and opening.text == "(":
                found.add(opening.index)
        elif kind in ("call", "new_expression"):
            last: TsToken | None = node.last
            if last is not None and last.text == ")" and last.index in pairs:
                found.add(pairs[last.index].index)
        else:
            paren: TsToken | None = _field_token(node, "open_paren")
            if paren is not None:
                found.add(paren.index)
    return found


def _for_parens(unit: TypeScriptUnit) -> set[int]:
    """
        Indexes of the `(` of classic `for` headers.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        set[int]
            Token indexes.
    """
    found: set[int] = set()
    for node in unit.nodes("for_statement"):
        paren: TsToken | None = _field_token(node, "open_paren")
        if paren is not None:
            found.add(paren.index)
    return found


def _after_separator(unit: TypeScriptUnit, token: TsToken, issues: list[Issue], label: str) -> None:
    """
        Check that one space or a line break follows a separator.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The separator.
        issues : list[Issue]
            Receives the issue.
        label : str
            Description of the separator.

        Returns
        ----------
        None
            Nothing.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = token.index + 1
    if index >= len(tokens) or tokens[index].kind == "newline":
        return
    following: TsToken = tokens[index]
    if following.kind == "whitespace":
        if following.text == " " or index + 1 >= len(tokens) or tokens[index + 1].kind == "newline":
            return
        issues.append(Issue(token.line, token.column, "after_separator", MappingProxyType({"detail": f"one space after {label}"}),
                            ((following.offset, following.end_offset, " "),)))
        return
    if token.text in (",", ";") and following.text in (")", ";"):
        return
    issues.append(Issue(token.line, token.column, "after_separator", MappingProxyType({"detail": f"one space after {label}"}),
                        ((token.end_offset, token.end_offset, " "),)))


def _attach(unit: TypeScriptUnit, left: TsToken, right: TsToken, value: str, detail: str, issues: list[Issue]) -> None:
    """
        Report whitespace between two tokens that must touch.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        left : TsToken
            First token.
        right : TsToken
            Second token.
        value : str
            Kind of issue.
        detail : str
            Message detail.
        issues : list[Issue]
            Receives the issue.

        Returns
        ----------
        None
            Nothing.
    """
    if right.index == left.index + 1:
        return
    issues.append(Issue(left.line, left.column, value, MappingProxyType({"detail": detail}), _whitespace_edit(unit, left, right, "")))


def _generator_star(unit: TypeScriptUnit, keyword: TsToken, issues: list[Issue]) -> None:
    """
        Check that the `*` of a generator or of `yield*` is attached to its keyword, with one space after it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        keyword : TsToken
            `function` or `yield`.
        issues : list[Issue]
            Receives the issue.

        Returns
        ----------
        None
            Nothing.
    """
    star: TsToken | None = code_after(unit, keyword)
    if star is None or star.text != "*" or star.index == keyword.index + 1:
        return
    edits: list[tuple[int, int, str]] = list(_whitespace_edit(unit, keyword, star, ""))
    following: TsToken | None = code_after(unit, star)
    if edits and following is not None and following.index == star.index + 1 and following.text not in ("(", "<"):
        edits.append((star.end_offset, star.end_offset, " "))
    issues.append(Issue(star.line, star.column, "generator_star", MappingProxyType({"detail": f"attach '*' to '{keyword.text}': '{keyword.text}*'"}), tuple(edits)))


def spacing_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Spaces inside parentheses, after separators of parameter lists, argument lists and `for` headers, after `...`
        and around the `*` of generators (`TSCORE-S5`, `TSCORE-S6`, `TSGOOGLE-F17`, `TSGOOGLE-F18`). Tokens in error
        nodes are skipped.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:spacing`.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    tokens: tuple[TsToken, ...] = unit.tokens
    if parameters["inside_parens"] == "none":
        for token in unit.significant:
            if token.kind != "punctuator" or token.text not in ("(", ")") or in_error(unit, token.offset):
                continue
            if token.text == "(":
                index: int = token.index + 1
                if index + 1 < len(tokens) and tokens[index].kind == "whitespace" and tokens[index + 1].kind != "newline":
                    after: TsToken = tokens[index + 1]
                    if not (after.kind in COMMENT_TOKEN_KINDS and after.text.startswith("//")):
                        issues.append(Issue(tokens[index].line, tokens[index].column, "inside_parens", MappingProxyType({"detail": "no space after '('"}),
                                            ((tokens[index].offset, tokens[index].end_offset, ""),)))
            else:
                index = token.index - 1
                if index >= 1 and tokens[index].kind == "whitespace" and tokens[index - 1].kind != "newline":
                    before: TsToken = tokens[index - 1]
                    if before.text != "(":
                        issues.append(Issue(tokens[index].line, tokens[index].column, "inside_parens", MappingProxyType({"detail": "no space before ')'"}),
                                          ((tokens[index].offset, tokens[index].end_offset, ""),)))
    if parameters["after_separators"] == "one":
        constructs: set[int] = _construct_parens(unit)
        for_parens: set[int] = _for_parens(unit)
        enclosing: dict[int, TsToken] = _brackets(unit)[1]
        for token in unit.significant:
            if token.kind != "punctuator" or token.text not in (",", ";") or in_error(unit, token.offset):
                continue
            opening: TsToken | None = enclosing.get(token.index)
            if opening is None:
                continue
            if token.text == "," and opening.index in constructs:
                _after_separator(unit, token, issues, "','")
            elif token.text == ";" and opening.index in for_parens:
                _after_separator(unit, token, issues, "';'")
        for node in unit.nodes("parameter"):
            annotation: TsNode | None = _field_node(node, "type")
            if annotation is None or annotation.first is None or node.parent is None or node.parent.kind not in PARAMETER_OWNER_KINDS:
                continue
            colon: TsToken | None = code_before(unit, annotation.first)
            if colon is not None and colon.text == ":" and not in_error(unit, colon.offset):
                _after_separator(unit, colon, issues, "':'")
    if parameters["spread"] == "attached":
        for token in unit.significant:
            if token.text == "..." and token.kind == "punctuator" and not in_error(unit, token.offset):
                following: TsToken | None = code_after(unit, token)
                if following is not None:
                    _attach(unit, token, following, "spread", "no space after '...'", issues)
    if parameters["generator_star"] == "keyword":
        for node in unit.nodes("function_declaration", "function_expression", "yield"):
            if node.first is None or in_error(unit, node.first.offset):
                continue
            if node.kind == "yield":
                if node.fields.get("delegate"):
                    _generator_star(unit, node.first, issues)
                continue
            if not node.fields.get("generator"):
                continue
            keyword: TsToken | None = node.first
            while keyword is not None and keyword.text != "function" and keyword.offset < node.end_offset:
                keyword = code_after(unit, keyword)
            if keyword is not None and keyword.text == "function":
                _generator_star(unit, keyword, issues)
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class Spacing(Primitive):
    """
        Spaces inside parentheses, after separators, after `...` and around generator `*` (`TSCORE-S5`, `TSCORE-S6`,
        `TSGOOGLE-F17`, `TSGOOGLE-F18`).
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
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("inside_parens", ArgumentType.ENUM, default="ignore", choices=IGNORE_NONE, description="Spaces after '(' and before ')' on the same line."),
        ArgumentSpec("after_separators", ArgumentType.ENUM, default="ignore", choices=IGNORE_ONE,
                     description="One space or a line break after ',' and ':' of parameter and argument lists and ';' of for headers."),
        ArgumentSpec("spread", ArgumentType.ENUM, default="ignore", choices=IGNORE_ATTACHED, description="No space after '...' of rest and spread syntax."),
        ArgumentSpec("generator_star", ArgumentType.ENUM, default="ignore", choices=IGNORE_KEYWORD, description="'*' attached to 'function' and 'yield'."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every spacing problem the check enables.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, spacing_issues)


# ---------------------------------------------------------------------------
# typescript:blank_lines
# ---------------------------------------------------------------------------

def _run_before(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        Token before the run of whitespace and newlines that precedes a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None at the start of the file.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = token.index - 1
    while index >= 0 and tokens[index].kind in LAYOUT_KINDS:
        index -= 1
    return tokens[index] if index >= 0 else None


def _run_after(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        Token after the run of whitespace and newlines that follows a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None at the end of the file.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = token.index + 1
    while index < len(tokens) and tokens[index].kind in LAYOUT_KINDS:
        index += 1
    return tokens[index] if index < len(tokens) else None


def _lines_edit(unit: TypeScriptUnit, left: TsToken, right: TsToken, breaks: int, indent_line: int) -> tuple[tuple[int, int, str], ...]:
    """
        Edit that leaves a number of line breaks between two tokens, the second one indented like a line.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        left : TsToken
            First token.
        right : TsToken
            Second token.
        breaks : int
            Line breaks wanted.
        indent_line : int
            Line whose indentation the second token gets.

        Returns
        ----------
        tuple[tuple[int, int, str], ...]
            The edit, or none.
    """
    return _whitespace_edit(unit, left, right, eol_of(unit) * breaks + leading(unit, indent_line))


def _lead(unit: TypeScriptUnit, first: TsToken) -> TsToken:
    """
        First token of an item with the comments directly above it (no blank line between them).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        first : TsToken
            First token of the item.

        Returns
        ----------
        TsToken
            The first comment of the lead, or the item token.
    """
    lead: TsToken = first
    while True:
        before: TsToken | None = _run_before(unit, lead)
        if before is None or before.kind not in COMMENT_TOKEN_KINDS or not starts_line(unit, before):
            return lead
        text: str | None = gap_text(unit, before, lead)
        if text is None or _newlines(text) != 1:
            return lead
        lead = before


def _section_issues(unit: TypeScriptUnit, issues: list[Issue]) -> None:
    """
        Exactly one blank line between the sections of a file: license, `@fileoverview`, imports, implementation
        (`TSGOOGLE-S2`). A comment or directive that is not a section belongs to the section after it; sections out of
        order are left to `typescript:file_structure`.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        issues : list[Issue]
            Receives the issues.

        Returns
        ----------
        None
            Nothing.
    """
    previous_rank: int = -1
    previous_last: TsToken | None = None
    pending: TsToken | None = None
    for index, item in enumerate(unit.tree.children):
        if item.first is None or item.last is None:
            continue
        rank: int = _section_of(unit, item, index)
        if rank < 0:
            pending = pending or item.first
            continue
        start: TsToken = pending or item.first
        pending = None
        if rank < previous_rank:
            previous_last = None
            continue
        if previous_last is not None and rank > previous_rank:
            text: str | None = gap_text(unit, previous_last, start)
            if text is not None and _newlines(text) != 2:
                detail: str = f"exactly one blank line before {SECTION_LABELS[SECTIONS[rank]]}"
                issues.append(Issue(start.line, start.column, "file_sections", MappingProxyType({"detail": detail}),
                                    _lines_edit(unit, previous_last, start, 2, start.line if starts_line(unit, start) else 0)))
        previous_rank = rank
        previous_last = item.last


def _section_of(unit: TypeScriptUnit, item: TsNode, index: int) -> int:
    """
        Section rank of a top-level item: 0 license, 1 `@fileoverview`, 2 import, 3 code, -1 another comment or a
        directive (part of the section after it).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        item : TsNode
            A child of the `file` node.
        index : int
            Its position among the children.

        Returns
        ----------
        int
            The rank.
    """
    kind: str = item.kind
    if kind in ("comment", "jsdoc"):
        text: str = item.first.text if item.first is not None else ""
        if LICENSE_TAG.search(text) or (index == 0 and item.first is not None and item.first.block and COPYRIGHT_WORD.search(text)):
            return 0
        if kind == "jsdoc" and FILEOVERVIEW_TAG.search(text):
            return 1
        return -1
    if kind in ("directive", "triple_slash_directive"):
        return -1
    if kind in IMPORT_KINDS:
        return 2
    return 3


def _member_roles(members: Sequence[TsNode]) -> list[str]:
    """
        Role of each class member for the blank-line rule: `method` (a method or accessor with a body, or an overload
        signature of a method that has one), `constructor` (likewise), or `other` (fields, index signatures, static
        blocks, and the bodiless signatures of ambient and abstract classes).

        Parameters
        ----------
        members : Sequence[TsNode]
            Members of a class, without `;` elements.

        Returns
        ----------
        list[str]
            The roles, in order.
    """
    roles: list[str] = ["other"] * len(members)
    implemented: bool = False
    for index in range(len(members) - 1, -1, -1):
        member: TsNode = members[index]
        kind: str = member.kind
        if kind not in METHOD_KINDS and kind != "constructor":
            implemented = False
            continue
        following: TsNode | None = members[index + 1] if index + 1 < len(members) else None
        same_group: bool = following is not None and following.kind == kind and following.name == member.name
        implemented = member.fields.get("body") is not None or (same_group and implemented)
        if implemented:
            roles[index] = "constructor" if kind == "constructor" else "method"
    return roles


def _class_member_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any], issues: list[Issue]) -> None:
    """
        One blank line between a method (with its comments and decorators) and the members around it, and around the
        constructor (`TSGOOGLE-C5`). Lines next to the class braces are free; consecutive overloads are one method; a
        class on one line is not checked.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:blank_lines`.
        issues : list[Issue]
            Receives the issues.

        Returns
        ----------
        None
            Nothing.
    """
    methods: bool = parameters["between_methods"] == "one"
    constructor: bool = parameters["around_constructor"] == "one"
    for node in unit.nodes("class_declaration", "class_expression"):
        opening: TsToken | None = _field_token(node, "open")
        closing: TsToken | None = _field_token(node, "close")
        members: Any = node.fields.get("members")
        if opening is None or closing is None or opening.line == closing.line or not isinstance(members, tuple):
            continue
        items: list[TsNode] = [member for member in members if isinstance(member, TsNode) and member.kind != "semicolon_element" and member.first is not None]
        roles: list[str] = _member_roles(items)
        for index in range(1, len(items)):
            previous: TsNode = items[index - 1]
            member: TsNode = items[index]
            if not in_error(unit, member.first.offset):
                kinds: set[str] = {roles[index - 1], roles[index]}
                same_method: bool = (previous.kind == member.kind and previous.kind in ("method_declaration", "constructor")
                                     and previous.name == member.name and previous.fields.get("body") is None)
                if not same_method and ((methods and "method" in kinds) or (constructor and "constructor" in kinds)):
                    lead: TsToken = _lead(unit, member.first)
                    before: TsToken | None = _run_before(unit, lead)
                    if before is not None and before is not opening:
                        text: str | None = gap_text(unit, before, lead)
                        if text is not None and _newlines(text) != 2:
                            what: str = "the constructor" if "constructor" in kinds else "methods"
                            issues.append(Issue(lead.line, lead.column, "class_members", MappingProxyType({"detail": f"one blank line around {what}"}),
                                                _lines_edit(unit, before, lead, 2, lead.line if starts_line(unit, lead) else previous.line)))


def _function_body_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any], issues: list[Issue]) -> None:
    """
        Blank lines at the edges of function bodies and runs of blank lines inside them (`TSGOOGLE-F16`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:blank_lines`.
        issues : list[Issue]
            Receives the issues.

        Returns
        ----------
        None
            Nothing.
    """
    edges: bool = parameters["function_edges"] == "forbid"
    maximum: int = int(parameters["max_consecutive_in_functions"])
    bodies: list[tuple[TsToken, TsToken]] = []
    for node in unit.nodes("block"):
        if node.fields.get("role") != "function_body" and _brace_target(node) != "functions":
            continue
        opening: TsToken | None = _field_token(node, "open")
        closing: TsToken | None = _field_token(node, "close")
        if opening is None or closing is None or in_error(unit, opening.offset):
            continue
        bodies.append((opening, closing))
    edge_tokens: set[int] = {token.index for pair in bodies for token in pair}
    reported: set[int] = set()
    if edges:
        for opening, closing in bodies:
            after: TsToken | None = _run_after(unit, opening)
            if after is not None:
                text: str | None = gap_text(unit, opening, after)
                if text is not None and _newlines(text) >= 2:
                    reported.add(opening.end_offset)
                    issues.append(Issue(opening.line + 1, 1, "function_start", MappingProxyType({"detail": "no blank line at the start of a function body"}),
                                        _lines_edit(unit, opening, after, 1, after.line)))
            before: TsToken | None = _run_before(unit, closing)
            if before is not None and before is not opening:
                text = gap_text(unit, before, closing)
                if text is not None and _newlines(text) >= 2:
                    reported.add(before.end_offset)
                    issues.append(Issue(before.end_line + 1, 1, "function_end", MappingProxyType({"detail": "no blank line at the end of a function body"}),
                                        _lines_edit(unit, before, closing, 1, closing.line)))
    if maximum <= 0 or not bodies:
        return
    spans: list[tuple[int, int]] = sorted((opening.offset, closing.offset) for opening, closing in bodies)
    tokens: tuple[TsToken, ...] = unit.tokens
    index: int = 0
    while index < len(tokens):
        if tokens[index].kind not in LAYOUT_KINDS:
            index += 1
            continue
        start: int = index
        breaks: int = 0
        while index < len(tokens) and tokens[index].kind in LAYOUT_KINDS:
            breaks += tokens[index].kind == "newline"
            index += 1
        if breaks <= maximum + 1 or start == 0 or index >= len(tokens):
            continue
        left: TsToken = tokens[start - 1]
        right: TsToken = tokens[index]
        if left.end_offset in reported or left.index in edge_tokens or right.index in edge_tokens or in_error(unit, left.offset):
            continue
        position_index: int = bisect_right(spans, (left.offset, len(unit.source.text))) - 1
        inside: bool = any(start_offset <= left.offset and right.offset <= end_offset for start_offset, end_offset in spans[:position_index + 1])
        if inside:
            issues.append(Issue(left.end_line + 1, 1, "consecutive", MappingProxyType({"detail": f"at most {maximum} blank line{'s' if maximum > 1 else ''} in a row in a function body"}),
                                _lines_edit(unit, left, right, maximum + 1, right.line)))


def _decorator_issues(unit: TypeScriptUnit, issues: list[Issue]) -> None:
    """
        No blank line between a decorator and what it decorates (`TSGOOGLE-X6`), comments between them included.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        issues : list[Issue]
            Receives the issues.

        Returns
        ----------
        None
            Nothing.
    """
    for node in unit.nodes("decorator"):
        cursor: TsToken | None = node.last
        if cursor is None or in_error(unit, cursor.offset):
            continue
        while True:
            right: TsToken | None = _run_after(unit, cursor)
            if right is None:
                break
            text: str | None = gap_text(unit, cursor, right)
            if text is not None and _newlines(text) >= 2:
                issues.append(Issue(cursor.end_line + 1, 1, "after_decorator", MappingProxyType({"detail": "no blank line after a decorator"}),
                                    _lines_edit(unit, cursor, right, 1, right.line)))
            if right.kind not in COMMENT_TOKEN_KINDS:
                break
            cursor = right


def blank_line_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Blank lines between file sections, around methods and constructors, in function bodies and after decorators
        (`TSGOOGLE-S2`, `TSGOOGLE-C5`, `TSGOOGLE-F16`, `TSGOOGLE-X6`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:blank_lines`.

        Returns
        ----------
        list[Issue]
            The issues.
    """
    issues: list[Issue] = []
    if parameters["file_sections"] == "one":
        _section_issues(unit, issues)
    if parameters["between_methods"] == "one" or parameters["around_constructor"] == "one":
        _class_member_issues(unit, parameters, issues)
    if parameters["function_edges"] == "forbid" or int(parameters["max_consecutive_in_functions"]) > 0:
        _function_body_issues(unit, parameters, issues)
    if parameters["after_decorator"] == "forbid":
        _decorator_issues(unit, issues)
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class BlankLines(Primitive):
    """
        Blank lines between file sections, around methods and constructors, in function bodies and after decorators
        (`TSGOOGLE-S2`, `TSGOOGLE-C5`, `TSGOOGLE-F16`, `TSGOOGLE-X6`).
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
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("file_sections", ArgumentType.ENUM, default="ignore", choices=IGNORE_ONE,
                     description="Exactly one blank line between license, @fileoverview, imports and implementation."),
        ArgumentSpec("between_methods", ArgumentType.ENUM, default="ignore", choices=IGNORE_ONE, description="One blank line between a method and the members around it."),
        ArgumentSpec("around_constructor", ArgumentType.ENUM, default="ignore", choices=IGNORE_ONE, description="One blank line around the constructor."),
        ArgumentSpec("function_edges", ArgumentType.ENUM, default="ignore", choices=IGNORE_FORBID, description="Blank lines after '{' and before '}' of a function body."),
        ArgumentSpec("max_consecutive_in_functions", ArgumentType.INT, default=0, minimum=0, description="Most blank lines in a row in a function body (0: not checked)."),
        ArgumentSpec("after_decorator", ArgumentType.ENUM, default="ignore", choices=IGNORE_FORBID, description="Blank lines between a decorator and what it decorates."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every missing or extra blank line.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, blank_line_issues)


# ---------------------------------------------------------------------------
# typescript:semicolons
# ---------------------------------------------------------------------------

def _semicolon_removal(unit: TypeScriptUnit, semicolon: TsToken) -> tuple[tuple[int, int, str], ...]:
    """
        Edit that removes a `;` token: its whole line when it is alone on it, else the `;` and the spaces before it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        semicolon : TsToken
            The token.

        Returns
        ----------
        tuple[tuple[int, int, str], ...]
            The edit.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    after: int = semicolon.index + 1
    while after < len(tokens) and tokens[after].kind == "whitespace":
        after += 1
    if starts_line(unit, semicolon) and (after >= len(tokens) or tokens[after].kind == "newline"):
        start: int = line_start(unit, semicolon.line)
        end: int = tokens[after].end_offset if after < len(tokens) else len(unit.source.text)
        return ((start, end, ""),)
    before: int = semicolon.index - 1
    while before >= 0 and tokens[before].kind == "whitespace":
        before -= 1
    start = tokens[before].end_offset if before >= 0 and tokens[before].kind != "newline" else semicolon.offset
    return ((start, semicolon.end_offset, ""),)


def _class_expression_ends(unit: TypeScriptUnit) -> set[int]:
    """
        Indexes of the closing braces of class expressions.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        set[int]
            Token indexes.
    """
    found: set[int] = set()
    for node in unit.nodes("class_expression"):
        closing: TsToken | None = _field_token(node, "close")
        if closing is not None:
            found.add(closing.index)
    return found


def semicolon_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Statement terminators (`TSGOOGLE-X8`, `TSGOOGLE-C1`, `TSGOOGLE-C2`, `TSGOOGLE-C4`): statements ended by
        automatic semicolon insertion (class, interface and type-literal members excluded), `;` after a class
        declaration, a missing `;` after a statement that ends with a class expression, and `;` class elements after a
        method.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:semicolons`.

        Returns
        ----------
        list[Issue]
            The issues: at the insertion point of a missing `;`, at an extra `;`.
    """
    issues: list[Issue] = []
    asi: bool = parameters["asi"] == "forbid"
    expression_statement: bool = parameters["after_class_expression_statement"] == "require"
    if asi or expression_statement:
        class_ends: set[int] = _class_expression_ends(unit) if expression_statement else set()
        for node in unit.nodes():
            fields: Any = node.fields
            if not fields or fields.get("terminator") not in ASI_TERMINATORS or node.kind in MEMBER_KINDS:
                continue
            offset: Any = fields.get("terminator_offset")
            if not isinstance(offset, int) or node.first is None or in_error(unit, node.first.offset):
                continue
            line, column = position(unit, offset)
            edits: tuple[tuple[int, int, str], ...] = ((offset, offset, ";"),)
            if expression_statement and node.last is not None and node.last.index in class_ends:
                issues.append(Issue(line, column, "class_expression", MappingProxyType({"detail": "end the statement that holds a class expression with ';'"}), edits))
            elif asi:
                issues.append(Issue(line, column, "asi", MappingProxyType({"detail": "end the statement with ';' instead of relying on automatic semicolon insertion"}), edits))
    if parameters["after_class_declaration"] == "forbid":
        for node in unit.nodes("empty_statement"):
            parent: TsNode | None = node.parent
            if parent is None or node.first is None or in_error(unit, node.first.offset):
                continue
            siblings: list[TsNode] = [child for child in parent.children if child.kind not in COMMENT_NODE_KINDS]
            position_index: int = next((index for index, child in enumerate(siblings) if child is node), -1)
            if position_index <= 0:
                continue
            previous: TsNode = siblings[position_index - 1]
            declaration: TsNode | None = _field_node(previous, "declaration") if previous.kind == "export_declaration" else previous
            if declaration is None or declaration.kind != "class_declaration":
                continue
            issues.append(Issue(node.first.line, node.first.column, "class_declaration", MappingProxyType({"detail": "no ';' after a class declaration"}),
                                _semicolon_removal(unit, node.first)))
    if parameters["between_methods"] == "forbid":
        for node in unit.nodes("class_declaration", "class_expression"):
            members: Any = node.fields.get("members")
            if not isinstance(members, tuple):
                continue
            previous_member: TsNode | None = None
            for member in members:
                if not isinstance(member, TsNode):
                    continue
                if member.kind != "semicolon_element":
                    previous_member = member
                    continue
                if previous_member is None or member.first is None or in_error(unit, member.first.offset):
                    continue
                if previous_member.kind in ("method_declaration", "constructor", "accessor", "static_block") and previous_member.fields.get("body") is not None:
                    issues.append(Issue(member.first.line, member.first.column, "between_methods", MappingProxyType({"detail": "no ';' after a method declaration"}),
                                        _semicolon_removal(unit, member.first)))
    issues.sort(key=lambda issue: (issue.line, issue.column))
    return issues


class Semicolons(Primitive):
    """
        Statement terminators and semicolons around classes and methods (`TSGOOGLE-X8`, `TSGOOGLE-C1`, `TSGOOGLE-C2`,
        `TSGOOGLE-C4`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `semicolons`.
        layer : Layer
            SYNTAX.
    """

    kind = "semicolons"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("asi", ArgumentType.ENUM, default="ignore", choices=IGNORE_FORBID, description="Statements ended by automatic semicolon insertion."),
        ArgumentSpec("after_class_declaration", ArgumentType.ENUM, default="ignore", choices=IGNORE_FORBID, description="A ';' after a class declaration."),
        ArgumentSpec("after_class_expression_statement", ArgumentType.ENUM, default="ignore", choices=IGNORE_REQUIRE,
                     description="A ';' after a statement that ends with a class expression."),
        ArgumentSpec("between_methods", ArgumentType.ENUM, default="ignore", choices=IGNORE_FORBID, description="';' class elements after a method."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every missing or extra semicolon the check enables.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, semicolon_issues)


# ---------------------------------------------------------------------------
# typescript:file_structure
# ---------------------------------------------------------------------------

def file_structure_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Order of the sections of a file (`TSGOOGLE-S1`): an import after code, a license or `@fileoverview` JSDoc after
        what comes after it in `order`.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:file_structure`.

        Returns
        ----------
        list[Issue]
            The issues, at the item out of order.
    """
    issues: list[Issue] = []
    order: Any = parameters["order"]
    names: list[str] = [str(item).strip() for item in (order.split(",") if isinstance(order, str) else order)]
    rank_of: dict[str, int] = {name: index for index, name in enumerate(names)}
    highest: int = -1
    highest_name: str = ""
    for index, item in enumerate(unit.tree.children):
        section_index: int = _section_of(unit, item, index)
        if section_index < 0 or item.first is None or item.kind == "error":
            continue
        name: str = SECTIONS[section_index]
        if name not in rank_of:
            continue
        rank: int = rank_of[name]
        if rank < highest:
            issues.append(Issue(item.first.line, item.first.column, name, MappingProxyType({"section": SECTION_LABELS[name], "after": SECTION_LABELS[highest_name]})))
        elif rank > highest:
            highest = rank
            highest_name = name
    return issues


class FileStructure(Primitive):
    """
        Order of the sections of a file (`TSGOOGLE-S1`): license, `@fileoverview`, imports, implementation.
        (Primitive)

        Attributes
        ----------
        kind : str
            `file_structure`.
        layer : Layer
            SYNTAX.
    """

    kind = "file_structure"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("order", ArgumentType.LIST, default=SECTIONS, item_type=ArgumentType.ENUM, choices=SECTIONS, description="Order of the sections of a file."),
    )
    data_keys = frozenset({"section", "after"})
    default_message = "{code}: {section} must come before {after}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every item out of order.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, file_structure_issues)


# ---------------------------------------------------------------------------
# typescript:arrow_parens
# ---------------------------------------------------------------------------

def _plain_parameter(arrow: TsNode) -> TsNode | None:
    """
        The single parameter of an arrow function when it is a plain identifier (no type, default, rest,
        destructuring, `?` or decorator), and the arrow has no type parameters and no return type.

        Parameters
        ----------
        arrow : TsNode
            An `arrow_function` node.

        Returns
        ----------
        TsNode | None
            The parameter, or None.
    """
    fields: Any = arrow.fields
    parameters: Any = fields.get("parameters")
    if not isinstance(parameters, tuple) or len(parameters) != 1 or fields.get("type_parameters") or fields.get("return_type") is not None:
        return None
    parameter: Any = parameters[0]
    if not isinstance(parameter, TsNode):
        return None
    own: Any = parameter.fields
    binding: Any = own.get("binding")
    if (not isinstance(binding, TsNode) or binding.kind != "identifier" or own.get("type") is not None or own.get("initializer") is not None
            or own.get("rest") or own.get("optional") or own.get("decorators") or own.get("this_parameter") or own.get("property_modifiers")):
        return None
    if parameter.first is not binding.first or parameter.last is not binding.last:
        return None
    return parameter


def arrow_paren_issues(unit: TypeScriptUnit, parameters: Mapping[str, Any]) -> list[Issue]:
    """
        Parentheses around the single plain parameter of arrow functions (`TSCORE-S2`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameters : Mapping[str, Any]
            Parameters of `typescript:arrow_parens`.

        Returns
        ----------
        list[Issue]
            The issues, at the parameter (or its `(`).
    """
    issues: list[Issue] = []
    mode: str = str(parameters["single_parameter"])
    if mode == "ignore":
        return issues
    pairs: dict[int, TsToken] = _brackets(unit)[0]
    text: str = unit.source.text
    for node in unit.nodes("arrow_function"):
        parameter: TsNode | None = _plain_parameter(node)
        if parameter is None or parameter.first is None or in_error(unit, parameter.first.offset):
            continue
        name: TsToken = parameter.first
        parenthesized: bool = bool(node.fields.get("parenthesized_parameters"))
        if mode == "as_needed" and parenthesized:
            opening: TsToken | None = code_before(unit, name)
            closing: TsToken | None = pairs.get(opening.index) if opening is not None else None
            if opening is None or closing is None or opening.text != "(" or code_after(unit, name) is not closing:
                continue
            edits: tuple[tuple[int, int, str], ...] = ()
            if gap_text(unit, opening, name) is not None and gap_text(unit, name, closing) is not None:
                joined: bool = opening.offset > 0 and (text[opening.offset - 1].isalnum() or text[opening.offset - 1] in "_$")
                edits = ((opening.offset, name.offset, " " if joined else ""), (name.end_offset, closing.end_offset, ""))
            issues.append(Issue(opening.line, opening.column, "remove_parens", MappingProxyType({"detail": f"remove the parentheses around '{name.text}'"}), edits, name.text))
        elif mode == "always" and not parenthesized:
            issues.append(Issue(name.line, name.column, "add_parens", MappingProxyType({"detail": f"put '{name.text}' in parentheses"}),
                                ((name.offset, name.offset, "("), (name.end_offset, name.end_offset, ")")), name.text))
    return issues


class ArrowParens(Primitive):
    """
        Parentheses around the single parameter of arrow functions (`TSCORE-S2`): only when necessary (`as_needed`) or
        always.
        (Primitive)

        Attributes
        ----------
        kind : str
            `arrow_parens`.
        layer : Layer
            SYNTAX.
    """

    kind = "arrow_parens"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("single_parameter", ArgumentType.ENUM, default="as_needed", choices=ARROW_CHOICES,
                     description="Parentheses around a single plain parameter: as_needed (none), always, or ignore."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report every arrow function whose parameter parentheses do not follow the check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return _report(self, run, arrow_paren_issues)


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Primitive, ...] = (
    Characters(), StringEscapes(), Quotes(), NumberLiterals(), Indentation(), BracePlacement(), Spacing(), BlankLines(),
    Semicolons(), FileStructure(), ArrowParens(),
)
