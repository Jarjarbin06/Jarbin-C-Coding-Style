"""
    Comment and JSDoc primitives (plan 27, section 7.2): comment forms, JSDoc model checks, preceding comments, call
    comments, comment directives. They read the tokens and the JSDoc model of `jccs_typescript` through
    `project_view(run)` and serve both rulesets through their parameters (TS-11). Each primitive scans one unit at a
    time (`scan`), so that it can be tested without a project; the arguments of a check are compiled once per run
    (`ScanContext`), never per file (plan 27, section 5.10).

    `ScanContext` and `UnitPrimitive` are shared with the naming family (`jccs_typescript.primitives.naming`).
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_typescript.constants import ADDON_NAME, LANGUAGE, LANGUAGES
from jccs_typescript.facts import glob_pattern
from jccs_typescript.jsdoc import AFTER_DECORATORS, JsdocBlock, JsdocLine, JsdocModel, JsdocTag, jsdoc_model
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.settings import test_files_of
from jccs_typescript.unit import TypeScriptUnit


__all__ = [
    "PRIMITIVES",
    "ScanContext",
    "TsCallComments",
    "TsCommentDirectives",
    "TsCommentForm",
    "TsJsdoc",
    "TsPrecedingComment",
    "UnitPrimitive",
    "comment_before",
    "is_test_path",
    "name_node",
    "next_significant",
    "own_line",
    "previous_significant",
    "token_report",
    "top_level_declarations",
    "trailing_block",
]


# Token kinds that are only layout.
LAYOUT_KINDS: frozenset[str] = frozenset({"whitespace", "newline"})

# Token kinds skipped when looking for the code next to a comment.
NOT_CODE_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment", "jsdoc", "directive", "hashbang"})

# Characters a comment box or a separator line is drawn with (Google `#multi-line-comments`).
BOX_CHARACTERS: frozenset[str] = frozenset("*-=#_~+/\\|")

# Fewest drawing characters on one comment line for it to be a box line (`---` stays a Markdown rule).
BOX_MIN_LENGTH: int = 4

# Tokens that close a bracket: the code they start is not the code a comment before them documents.
CLOSING_TEXTS: frozenset[str] = frozenset({"}", ")", "]"})

# Keywords whose line a comment of the previous branch may precede at another indentation.
BRANCH_KEYWORDS: frozenset[str] = frozenset({"case", "default"})

# Checks of `typescript:comment_form`.
COMMENT_FORM_CHECKS: tuple[str, ...] = ("block_comments", "boxes", "indent", "jsdoc_multi_line_form", "jsdoc_wrap_indent", "fileoverview_wrap")

# Tags whose wrapped text is not indented (Google `#line-wrapping`: `@desc` and `@fileoverview`).
UNINDENTED_TAGS: frozenset[str] = frozenset({"fileoverview", "file", "overview", "desc", "description"})

# Tags whose continuation lines are code or free text, never checked for their wrap indentation.
FREE_LAYOUT_TAGS: frozenset[str] = frozenset({"example"})

# Opening and closing line of a Markdown code fence.
FENCE_PATTERN: re.Pattern[str] = re.compile(r"^\s*(```|~~~)")

# Checks of `typescript:jsdoc`.
JSDOC_CHECKS: tuple[str, ...] = (
    "attached", "well_formed", "markdown_lists", "tag_lines", "no_types", "redundant_tags", "parameter_properties",
    "before_decorators", "third_person", "deprecated_text", "license_form",
)

# Tags `typescript:jsdoc` can report as redundant with a TypeScript keyword (`redundant`).
REDUNDANT_TAGS: tuple[str, ...] = ("implements", "enum", "private", "protected", "public", "override", "extends", "abstract", "template", "readonly")

# Default of `redundant` (Google `#jsdoc-type-annotations`: the four tags it names and its "etc.").
DEFAULT_REDUNDANT: tuple[str, ...] = ("implements", "enum", "private", "override", "extends", "abstract", "template")

# Tags whose `{type}` repeats the TypeScript type (Google `#jsdoc-type-annotations`).
TYPED_TAGS: frozenset[str] = frozenset({"param", "arg", "argument", "return", "returns"})

# Tags that name a parameter.
PARAMETER_TAG_NAMES: frozenset[str] = frozenset({"param", "arg", "argument"})

# Block tags recognised in the middle of a line (`@param left @param right` combines two tags).
KNOWN_BLOCK_TAGS: frozenset[str] = frozenset({
    "param", "arg", "argument", "return", "returns", "throws", "exception", "deprecated", "see", "template", "example",
    "fileoverview", "license", "override", "implements", "enum", "private", "protected", "public", "const", "define",
    "export", "extends", "nocollapse", "suppress", "type", "typedef", "desc", "author", "since", "todo", "abstract",
    "readonly", "internal", "remarks", "defaultValue", "default", "yields", "property", "prop",
})

# A block tag written after other text on its line.
INNER_TAG_PATTERN: re.Pattern[str] = re.compile(r"(?<=\s)@([A-Za-z][\w-]*)\b")

# Inline code spans, removed before looking for tags in a line.
CODE_SPAN_PATTERN: re.Pattern[str] = re.compile(r"`[^`]*`")

# A plain-text list item of a JSDoc line.
LIST_ITEM_PATTERN: re.Pattern[str] = re.compile(r"^(?:[-*+]|\d+[.)])\s")

# Node kinds that a JSDoc documents for its users: declarations, members, signatures, parameters, enum members and
# object-literal properties. A JSDoc attached to any other node (a statement) is an implementation comment.
DOCUMENTED_KINDS: frozenset[str] = frozenset({
    "import_declaration", "import_equals", "export_declaration", "namespace_declaration", "variable_statement",
    "variable_declarator", "function_declaration", "class_declaration", "interface_declaration", "type_alias",
    "enum_declaration", "enum_member", "type_parameter", "parameter", "class_expression", "property_declaration",
    "method_declaration", "constructor", "accessor", "index_signature", "property_signature", "method_signature",
    "call_signature", "construct_signature", "property_assignment", "arrow_function", "function_expression",
    "parenthesized",
})

# Function-like declarations whose JSDoc starts with a third-person verb phrase (Google
# `#method-and-function-comments`).
VERB_PHRASE_KINDS: frozenset[str] = frozenset({"function_declaration", "method_declaration", "method_signature"})

# Base forms of verbs that a description in the imperative starts with ("Return the sum" instead of "Returns the sum").
IMPERATIVE_VERBS: frozenset[str] = frozenset({
    "add", "append", "apply", "build", "calculate", "call", "check", "clear", "close", "compare", "compute", "convert",
    "copy", "create", "delete", "determine", "dispatch", "emit", "ensure", "fetch", "filter", "find", "format",
    "generate", "get", "handle", "hide", "initialize", "initialise", "insert", "load", "log", "make", "merge", "move",
    "open", "parse", "print", "process", "push", "read", "register", "remove", "render", "reset", "resolve", "retrieve",
    "return", "run", "save", "select", "send", "set", "show", "sort", "start", "stop", "store", "toggle", "update",
    "validate", "write",
})

# Words of a `@deprecated` text that give directions to the callers.
DIRECTION_WORDS: frozenset[str] = frozenset({
    "use", "instead", "replace", "replaced", "replacement", "migrate", "see", "call", "switch", "prefer", "pass",
    "import", "removed", "remove", "superseded", "favor", "favour",
})

# Words of a comment that hold license or copyright information.
LICENSE_PATTERN: re.Pattern[str] = re.compile(r"\b(?:copyright|licen[cs]ed?|spdx-license-identifier)\b|\(c\)|©", re.IGNORECASE)

# Choices of `require` of `typescript:preceding_comment`.
REQUIRE_CHOICES: tuple[str, ...] = ("jsdoc", "any", "none")

# Choices of `forbid_style`.
STYLE_CHOICES: tuple[str, ...] = ("line", "block")

# Choices of `skip`.
SKIP_CHOICES: tuple[str, ...] = ("reexports", "framework_decorated")

# Choices of `exported` and of the other three-valued filters.
TRISTATE: tuple[str, ...] = ("any", "true", "false")

# Choices of `scope` of `typescript:preceding_comment`.
DECLARATION_SCOPES: tuple[str, ...] = ("top_level", "any")

# Default node kinds of `typescript:preceding_comment`.
DEFAULT_DECLARATION_KINDS: tuple[str, ...] = (
    "class_declaration", "interface_declaration", "enum_declaration", "function_declaration", "type_alias",
    "variable_statement", "namespace_declaration",
)

# Comments read by tools, never documentation (`// eslint-disable-next-line`, `// prettier-ignore`...).
PRAGMA_PATTERN: re.Pattern[str] = re.compile(r"^(?://|/\*)\s*(?:eslint|tslint:|prettier-ignore|istanbul|c8\b|jccs:|@ts-|global\b|jshint)", re.IGNORECASE)

# A parameter-name comment (`/* name= */` or the legacy `/* name */`).
CALL_COMMENT_PATTERN: re.Pattern[str] = re.compile(r"^/\*\s*([A-Za-z_$][\w$]*)\s*(=?)\s*\*/$")

# Node kinds whose argument lists take parameter-name comments.
CALL_KINDS: tuple[str, ...] = ("call", "new_expression")

# Comment directives `typescript:comment_directives` knows.
DIRECTIVE_CHOICES: tuple[str, ...] = ("ts-ignore", "ts-expect-error", "ts-nocheck", "ts-check")


@dataclass(frozen=True, slots=True)
class ScanContext:
    """
        What a primitive needs besides the unit: the bound parameters of the check, its selection, the addon settings
        and the module index, with the values derived from them compiled once per run.
        (dataclass)

        Attributes
        ----------
        parameters : Mapping[str, Any]
            Bound parameter values (missing keys take the primitive default).
        selection : Any
            `target` and `where.*` of the check (None: no selection).
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values.
        index : Any
            The module index of the project (`ModuleIndex`), or None.
        test_patterns : tuple[re.Pattern[str], ...]
            Compiled globs of `[addon:typescript] test_files`.
    """

    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    selection: Any = None
    settings: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    index: Any = None
    test_patterns: tuple[re.Pattern[str], ...] = ()

    @classmethod
    def build(cls, parameters: Mapping[str, Any], selection: Any = None, settings: Mapping[str, Any] | None = None, index: Any = None) -> "ScanContext":
        """
            Context with the test-file globs compiled.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            selection : Any
                Selection of the check.
            settings : Mapping[str, Any] | None
                `[addon:typescript]` values (None: the defaults).
            index : Any
                The module index, or None.

            Returns
            ----------
            ScanContext
                The context.
        """
        values: Mapping[str, Any] = settings if settings is not None else MappingProxyType({})
        patterns: tuple[re.Pattern[str], ...] = tuple(glob_pattern(glob) for glob in test_files_of(values))
        return cls(parameters, selection, values, index, patterns)

    def is_test(self, path: str) -> bool:
        """
            Whether a file is a test file (`[addon:typescript] test_files`).

            Parameters
            ----------
            path : str
                Relative path.

            Returns
            ----------
            bool
                True for a test file.
        """
        return is_test_path(path, self.test_patterns)


def is_test_path(path: str, patterns: Sequence[re.Pattern[str]]) -> bool:
    """
        Whether a path matches one of the compiled test-file globs.

        Parameters
        ----------
        path : str
            Relative POSIX path.
        patterns : Sequence[re.Pattern[str]]
            Compiled globs.

        Returns
        ----------
        bool
            True when one matches.
    """
    return any(pattern.match(path) for pattern in patterns)


class UnitPrimitive(Primitive):
    """
        Base of the primitives of the comment and naming families: `run` builds one ScanContext per check run and hands
        every TypeScript unit of the check to `scan`.
        (Primitive)

        Attributes
        ----------
        languages : tuple[str, ...]
            `typescript` only.
        needs_index : bool
            Whether `scan` reads the module index of the project (only then is it built for the check).
    """

    languages = LANGUAGES
    needs_index: bool = False

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Scan every TypeScript unit of the files of the check.

            Parameters
            ----------
            run : CheckRun
                Project, files, parameters and selection.

            Returns
            ----------
            Iterator[Finding]
                The findings of every file.
        """
        view: Any = project_view(run)
        settings: Mapping[str, Any] = view.settings(ADDON_NAME)
        index: Any = view.index(LANGUAGE) if self.needs_index else None
        context: ScanContext = ScanContext.build(self.bound(run.parameters), run.selection, settings, index)
        for source in run.files:
            unit: Any = view.unit(source.path)
            if isinstance(unit, TypeScriptUnit):
                yield from self.scan(source.path, unit, context)

    def bound(self, parameters: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Parameter values with every default filled in, so that `scan` reads them without lookups.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound values of the check.

            Returns
            ----------
            Mapping[str, Any]
                Every parameter of the primitive with its value.
        """
        values: dict[str, Any] = {spec.name: spec.default for spec in self.parameters}
        values.update({key: value for key, value in parameters.items() if value is not None})
        return MappingProxyType(values)

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Findings of one unit (overridden by every primitive).

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return iter(())

    def value(self, context: ScanContext, key: str) -> Any:
        """
            Bound value of a parameter, or its declared default.

            Parameters
            ----------
            context : ScanContext
                The context.
            key : str
                Parameter name.

            Returns
            ----------
            Any
                The value.
        """
        if key in context.parameters and context.parameters[key] is not None:
            return context.parameters[key]
        spec: ArgumentSpec | None = self.parameter(key)
        return spec.default if spec is not None else None


def token_report(path: str, token: TsToken, name: str | None = None, line: int | None = None, column: int | None = None, **data: Any) -> Finding:
    """
        Finding at a token (or at a position inside it).

        Parameters
        ----------
        path : str
            Relative path.
        token : TsToken
            The token.
        name : str | None
            Name of the item (`{name}`).
        line : int | None
            Line of the finding (None: the token's).
        column : int | None
            Column of the finding (None: the token's).
        **data : Any
            Message data.

        Returns
        ----------
        Finding
            The finding.
    """
    at_line: int = token.line if line is None else line
    at_column: int = token.column if column is None else column
    return Finding(path, at_line, at_column, name=name, node_key=(token.offset, at_line, at_column), data=MappingProxyType(dict(data)))


def node_report(path: str, node: TsNode, name: str | None = None, **data: Any) -> Finding:
    """
        Finding at the first token of a node.

        Parameters
        ----------
        path : str
            Relative path.
        node : TsNode
            The node.
        name : str | None
            Name of the item.
        **data : Any
            Message data.

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(path, node.line, node.column, node.end_line, node.end_column, name=name if name is not None else node.name,
                   node_key=id(node), data=MappingProxyType(dict(data)))


def previous_significant(tokens: Sequence[TsToken], index: int, skipped: frozenset[str] = NOT_CODE_KINDS) -> TsToken | None:
    """
        The closest token before a position whose kind is not skipped.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        index : int
            Index to start before.
        skipped : frozenset[str]
            Kinds skipped.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    position: int = index - 1
    while position >= 0:
        if tokens[position].kind not in skipped:
            return tokens[position]
        position -= 1
    return None


def next_significant(tokens: Sequence[TsToken], index: int, skipped: frozenset[str] = NOT_CODE_KINDS) -> TsToken | None:
    """
        The closest token after a position whose kind is not skipped.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        index : int
            Index to start after.
        skipped : frozenset[str]
            Kinds skipped.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    position: int = index + 1
    count: int = len(tokens)
    while position < count:
        if tokens[position].kind not in skipped:
            return tokens[position]
        position += 1
    return None


def own_line(tokens: Sequence[TsToken], token: TsToken) -> bool:
    """
        Whether a token stands alone on its lines: only whitespace before it on its first line and after it on its
        last line.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        token : TsToken
            The token (a comment).

        Returns
        ----------
        bool
            True when alone.
    """
    before: TsToken | None = previous_significant(tokens, token.index, frozenset({"whitespace"}))
    if before is not None and before.kind != "newline" and before.end_line == token.line:
        return False
    after: TsToken | None = next_significant(tokens, token.index, frozenset({"whitespace"}))
    return after is None or after.kind == "newline"


def trailing_block(tokens: Sequence[TsToken], token: TsToken) -> bool:
    """
        Whether a `/* */` comment ends a line of code (plan 28, T-77): one line, code before it on that line, only the
        line end after it. Parameter-name comments (`/* name= */`, `TSGOOGLE-J19`), tool pragmas and `/*!` comments
        are not.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        token : TsToken
            The comment.

        Returns
        ----------
        bool
            True for such a trailing comment.
    """
    text: str = token.text
    if not token.block or token.line != token.end_line or text.startswith("/*!") or CALL_COMMENT_PATTERN.match(text) or PRAGMA_PATTERN.match(text):
        return False
    before: TsToken | None = previous_significant(tokens, token.index, frozenset({"whitespace"}))
    if before is None or before.kind == "newline" or before.end_line != token.line:
        return False
    after: TsToken | None = next_significant(tokens, token.index, frozenset({"whitespace"}))
    return after is None or after.kind == "newline"


def _fenced_lines(lines: Sequence[JsdocLine]) -> frozenset[int]:
    """
        Numbers of the JSDoc lines inside Markdown code fences (the fences included).

        Parameters
        ----------
        lines : Sequence[JsdocLine]
            The lines of a block.

        Returns
        ----------
        frozenset[int]
            The line numbers (`JsdocLine.number`).
    """
    inside: bool = False
    fenced: set[int] = set()
    for line in lines:
        if FENCE_PATTERN.match(line.content):
            fenced.add(line.number)
            inside = not inside
        elif inside:
            fenced.add(line.number)
    return frozenset(fenced)


def wrap_issues(block: JsdocBlock, check: str, wrap_indent: int) -> list[tuple[JsdocLine, int]]:
    """
        Continuation lines of block tags with a wrong indentation: `jsdoc_wrap_indent` wants `wrap_indent` spaces for the
        tags other than `@fileoverview` and `@desc` (and their aliases) and `@example`; `fileoverview_wrap` wants none
        for `@fileoverview` and `@desc`. Lines without `*` and lines in code fences are not checked. Shared with the
        `typescript:jsdoc_layout` fixer.

        Parameters
        ----------
        block : JsdocBlock
            The block.
        check : str
            `jsdoc_wrap_indent` or `fileoverview_wrap`.
        wrap_indent : int
            Indentation of wrapped tag text.

        Returns
        ----------
        list[tuple[JsdocLine, int]]
            (line, expected indentation) pairs.
    """
    if block.single_line or not block.terminated:
        return []
    fenced: frozenset[int] = _fenced_lines(block.lines)
    last: int = len(block.lines) - 1
    issues: list[tuple[JsdocLine, int]] = []
    tag: JsdocTag
    for tag in block.tags:
        if tag.name in FREE_LAYOUT_TAGS:
            continue
        unindented: bool = tag.name in UNINDENTED_TAGS
        if unindented != (check == "fileoverview_wrap"):
            continue
        wanted: int = 0 if unindented else wrap_indent
        for line in tag.continuations:
            if not line.star or line.number in fenced or line.number == last or not line.text:
                continue
            if line.indent != wanted or (line.content[:line.indent].strip(" ") != ""):
                issues.append((line, wanted))
    return issues


class TsCommentForm(UnitPrimitive):
    """
        Form of comments (Google `#multi-line-comments`, `#jsdoc-general-form`, `#line-wrapping`,
        `#fileoverview-jsdoc`): `/* */` comments on their own lines or at the end of a code line (`trailing_block`),
        boxes drawn with characters, comments indented
        unlike the code they precede, JSDoc not in the multi-line form, wrapped tag text not indented by `wrap_indent`,
        wrapped `@fileoverview` text indented.
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `comment_form`.
        layer : Layer
            TOKENS.
        data_keys : frozenset[str]
            `expected` (what the comment should look like).
        parameters : tuple[ArgumentSpec, ...]
            `check`, `wrap_indent`.
        default_message : str
            Message when the check sets none.
    """

    kind = "comment_form"
    layer = Layer.TOKENS
    data_keys = frozenset({"expected"})
    default_message = "{code}: comment must be {expected}"
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="block_comments", choices=COMMENT_FORM_CHECKS, description="What is checked."),
        ArgumentSpec("wrap_indent", ArgumentType.INT, default=4, minimum=0, maximum=16, description="Spaces before wrapped block-tag text (`jsdoc_wrap_indent`)."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every comment of the unit that breaks the check.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = self.value(context, "check")
        tokens: tuple[TsToken, ...] = unit.tokens
        if check in ("jsdoc_multi_line_form", "jsdoc_wrap_indent", "fileoverview_wrap"):
            model: JsdocModel = jsdoc_model(unit)
            for block in model.blocks:
                if check == "jsdoc_multi_line_form":
                    if not block.single_line and block.terminated and not block.multi_line_form:
                        yield token_report(path, block.token, "/**", expected="in the multi-line form: '/**' and '*/' alone on their lines, ' * ' before every line")
                    continue
                wrap: int = int(self.value(context, "wrap_indent"))
                for line, wanted in wrap_issues(block, check, wrap):
                    yield token_report(path, block.token, line.text.split(" ", 1)[0], line.line, line.column + line.indent,
                                       expected=f"indented by {wanted} space(s) when wrapped" if wanted else "wrapped without indentation")
            return
        for token in tokens:
            kind: str = token.kind
            if kind != "comment" and kind != "jsdoc":
                continue
            if check == "block_comments":
                # A tool pragma keeps its block form: ESLint reads `eslint-disable` and `eslint-enable` in `/* */` only.
                if kind == "comment" and token.block and not PRAGMA_PATTERN.match(token.text) and (own_line(tokens, token) or trailing_block(tokens, token)):
                    yield token_report(path, token, token.text[:2], expected="written with // line comments, not /* */")
            elif check == "boxes":
                if self._box(token):
                    yield token_report(path, token, token.text[:3], expected="free of boxes and lines drawn with characters")
            elif check == "indent":
                wanted_column: int | None = self._indent_issue(tokens, token)
                if wanted_column is not None:
                    yield token_report(path, token, token.text[:2], expected=f"indented like the code it precedes (column {wanted_column})")

    @staticmethod
    def _box(token: TsToken) -> bool:
        """
            Whether a comment draws a box or a separator line with characters.

            Parameters
            ----------
            token : TsToken
                A comment or JSDoc token.

            Returns
            ----------
            bool
                True when it does.
        """
        text: str = token.text
        if not token.block:
            body: str = text[2:].strip()
            return len(body) >= BOX_MIN_LENGTH and set(body) <= BOX_CHARACTERS
        for number, raw in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
            line: str = raw.strip()
            if number == 0:
                line = line[3:] if line.startswith("/**") else line[2:]
            if line.endswith("*/"):
                line = line[:-2]
            line = line.strip()
            if number > 0 and line.startswith("*") and len(set(line)) > 1:
                line = line[1:].strip()
            if len(line) >= BOX_MIN_LENGTH and set(line) <= BOX_CHARACTERS:
                return True
        return False

    @staticmethod
    def _indent_issue(tokens: Sequence[TsToken], token: TsToken) -> int | None:
        """
            Column the comment should start at when it is on its own line and the code after it starts elsewhere.

            Parameters
            ----------
            tokens : Sequence[TsToken]
                The token stream.
            token : TsToken
                The comment.

            Returns
            ----------
            int | None
                The expected column, or None when the comment is fine or cannot be judged.
        """
        if not own_line(tokens, token):
            return None
        following: TsToken | None = next_significant(tokens, token.index)
        if following is None or following.line == token.end_line or following.text in CLOSING_TEXTS or following.text in BRANCH_KEYWORDS:
            return None
        return following.column if following.column != token.column else None


class TsJsdoc(UnitPrimitive):
    """
        Content of JSDoc comments, read from the JSDoc model of the frontend (Google `#jsdoc-versus-comments`,
        `#jsdoc-general-form`, `#markdown`, `#jsdoc-tags`, `#jsdoc-type-annotations`, `#parameter-property-comments`,
        `#place-documentation-prior-to-decorators`, `#method-and-function-comments`, `#deprecation`,
        `#copyright-information`).
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `jsdoc`.
        layer : Layer
            SYNTAX.
        data_keys : frozenset[str]
            `problem` (what is wrong).
        parameters : tuple[ArgumentSpec, ...]
            `check`, `redundant`.
        default_message : str
            Message when the check sets none.
    """

    kind = "jsdoc"
    layer = Layer.SYNTAX
    data_keys = frozenset({"problem"})
    default_message = "{code}: {problem}"
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="attached", choices=JSDOC_CHECKS, description="What is checked."),
        ArgumentSpec("redundant", ArgumentType.LIST, default=DEFAULT_REDUNDANT, item_type=ArgumentType.ENUM, choices=REDUNDANT_TAGS,
                     description="Tags reported when the declaration uses the matching keyword (`redundant_tags`), without `@`."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every JSDoc problem of the check.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        check: str = self.value(context, "check")
        if check == "license_form":
            yield from self._license(path, unit)
            return
        if check == "parameter_properties":
            yield from self._parameter_properties(path, unit)
            return
        model: JsdocModel = jsdoc_model(unit)
        redundant: frozenset[str] = frozenset(self.value(context, "redundant"))
        for block in model.blocks:
            for line, column, name, problem in self._block_issues(check, block, redundant):
                yield token_report(path, block.token, name, line, column, problem=problem)

    def _block_issues(self, check: str, block: JsdocBlock, redundant: frozenset[str]) -> Iterator[tuple[int, int, str, str]]:
        """
            Problems of one block for a check.

            Parameters
            ----------
            check : str
                The check.
            block : JsdocBlock
                The block.
            redundant : frozenset[str]
                Tags of `redundant`.

            Returns
            ----------
            Iterator[tuple[int, int, str, str]]
                (line, column, name, problem) of every problem.
        """
        token: TsToken = block.token
        target: TsNode | None = block.target
        if check == "attached":
            if block.file_level or block.trailing:
                return
            if target is None:
                yield token.line, token.column, "/**", "JSDoc that documents no declaration: use // comments for implementation notes"
            elif target.kind not in DOCUMENTED_KINDS:
                yield token.line, token.column, "/**", f"JSDoc on a {target.kind.replace('_', ' ')}: use // comments for implementation notes"
        elif check == "before_decorators":
            if block.position == AFTER_DECORATORS:
                yield token.line, token.column, "/**", "JSDoc between the decorators and the declaration: place it before the decorators"
        elif check == "no_types":
            for tag in block.tags:
                if tag.name in TYPED_TAGS and tag.type is not None:
                    yield tag.line, tag.column, f"@{tag.name}", f"@{tag.name} repeats the type {{{tag.type}}}: TypeScript gives it"
        elif check == "redundant_tags":
            if target is not None:
                for tag in block.tags:
                    if tag.name in redundant and _keyword_used(tag.name, target):
                        yield tag.line, tag.column, f"@{tag.name}", f"@{tag.name} repeats what the TypeScript keyword already says"
        elif check == "well_formed":
            yield from self._malformed(block)
        elif check == "markdown_lists":
            yield from self._plain_lists(block)
        elif check == "tag_lines":
            yield from self._tag_lines(block)
        elif check == "third_person":
            if target is not None and target.kind in VERB_PHRASE_KINDS and block.description_lines:
                first: JsdocLine = block.description_lines[0]
                word: str = re.split(r"[^A-Za-z]", first.text, maxsplit=1)[0]
                if word.lower() in IMPERATIVE_VERBS:
                    yield first.line, first.column + first.indent, word, f"description starts with '{word}': start it with a third-person verb ('{_third_person(word)}')"
        elif check == "deprecated_text":
            for tag in block.tags_named("deprecated"):
                words: set[str] = {item.lower() for item in re.findall(r"[A-Za-z]+", tag.text)}
                if not words & DIRECTION_WORDS and "{@link" not in tag.text:
                    yield tag.line, tag.column, "@deprecated", "@deprecated gives no directions to fix the call sites"

    @staticmethod
    def _malformed(block: JsdocBlock) -> Iterator[tuple[int, int, str, str]]:
        """
            Parts of a block that JSDoc tools cannot read: no closing `*/`, a type without `}`, an inline tag without
            `}`, a `@param` without a name or naming no parameter of the documented function.

            Parameters
            ----------
            block : JsdocBlock
                The block.

            Returns
            ----------
            Iterator[tuple[int, int, str, str]]
                (line, column, name, problem) of every problem.
        """
        token: TsToken = block.token
        if not block.terminated:
            yield token.line, token.column, "/**", "JSDoc without its closing */"
            return
        opened: int = token.text.count("{@")
        if opened > len(block.inline_tags):
            yield token.line, token.column, "{@", "inline tag without its closing }"
        names: frozenset[str] | None = _parameter_names(block.target)
        for tag in block.tags:
            if tag.type is not None and not tag.type_closed:
                yield tag.line, tag.column, f"@{tag.name}", f"type of @{tag.name} without its closing }}"
            elif tag.name in PARAMETER_TAG_NAMES:
                if not tag.parameter:
                    yield tag.line, tag.column, f"@{tag.name}", f"@{tag.name} without a parameter name"
                elif names is not None and "." not in tag.parameter and tag.parameter not in names:
                    yield tag.line, tag.column, tag.parameter, f"@{tag.name} names '{tag.parameter}', which is not a parameter"

    @staticmethod
    def _plain_lists(block: JsdocBlock) -> Iterator[tuple[int, int, str, str]]:
        """
            Lists written as plain text in a description: an item that follows a text line without a blank line, or
            indented lines after a text line, which Markdown joins into one paragraph.

            Parameters
            ----------
            block : JsdocBlock
                The block.

            Returns
            ----------
            Iterator[tuple[int, int, str, str]]
                (line, column, name, problem) of the first line of every such list.
        """
        if block.single_line:
            return
        fenced: frozenset[int] = _fenced_lines(block.lines)
        first_tag: int = min((tag.first.number for tag in block.tags), default=len(block.lines))
        previous: JsdocLine | None = None
        in_list: bool = False
        for line in block.lines[:first_tag]:
            if line.number in fenced or not line.text:
                previous, in_list = None, False
                continue
            item: bool = LIST_ITEM_PATTERN.match(line.text) is not None
            if previous is not None and not in_list:
                if item or (line.indent >= 2 and line.indent > previous.indent and previous.text.endswith(":")):
                    yield line.line, line.column + line.indent, line.text.split(" ", 1)[0], "list written as plain text: Markdown joins these lines; put a blank line before a Markdown list"
                    in_list = True
                    previous = line
                    continue
            in_list = in_list and (item or line.indent > 0)
            if item and previous is None:
                in_list = True
            previous = line

    @staticmethod
    def _tag_lines(block: JsdocBlock) -> Iterator[tuple[int, int, str, str]]:
        """
            Block tags that do not start their own line: a second tag after text on one line, or a tag indented.

            Parameters
            ----------
            block : JsdocBlock
                The block.

            Returns
            ----------
            Iterator[tuple[int, int, str, str]]
                (line, column, name, problem) of every such tag.
        """
        fenced: frozenset[int] = _fenced_lines(block.lines)
        example_lines: set[int] = set()
        for tag in block.tags:
            if tag.name in FREE_LAYOUT_TAGS:
                example_lines.update(line.number for line in tag.continuations)
            elif tag.first.indent > 0 and tag.first.number not in fenced and not block.single_line and tag.first.number > 0:
                yield tag.line, tag.column, f"@{tag.name}", f"@{tag.name} must start its line, without indentation"
        for line in block.lines:
            if line.number in fenced or line.number in example_lines:
                continue
            text: str = CODE_SPAN_PATTERN.sub(lambda match: " " * len(match.group(0)), line.content)
            for match in INNER_TAG_PATTERN.finditer(text):
                name: str = match.group(1)
                if name not in KNOWN_BLOCK_TAGS or text[:match.start()].strip() == "" or "{" in text[:match.start()].rsplit("}", 1)[-1]:
                    continue
                yield line.line, line.column + match.start(), f"@{name}", f"@{name} must be on its own line, not after other text"

    @staticmethod
    def _parameter_properties(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Parameter properties documented on the parameter itself (a JSDoc or a comment in the parameter list)
            instead of with `@param` in the JSDoc of the class or of the constructor.

            Parameters
            ----------
            path : str
                Relative path.
            unit : TypeScriptUnit
                The unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the comments.
        """
        model: JsdocModel = jsdoc_model(unit)
        tokens: tuple[TsToken, ...] = unit.tokens
        for constructor in unit.nodes("constructor"):
            for parameter in constructor.children:
                if parameter.kind != "parameter" or not parameter.fields.get("property_modifiers") or parameter.first is None:
                    continue
                name: str = parameter.name or "parameter"
                comment: TsToken | None = None
                if model.docs_of(parameter):
                    comment = model.docs_of(parameter)[-1].token
                else:
                    before: TsToken | None = previous_significant(tokens, parameter.first.index, LAYOUT_KINDS)
                    if before is not None and before.kind in ("comment", "jsdoc") and not PRAGMA_PATTERN.match(before.text):
                        comment = before
                if comment is not None:
                    yield token_report(path, comment, name, problem=f"parameter property '{name}' is documented in the parameter list: use @param {name} in the JSDoc of the class or the constructor")

    @staticmethod
    def _license(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            License or copyright text in a comment at the top of the file that is not a JSDoc.

            Parameters
            ----------
            path : str
                Relative path.
            unit : TypeScriptUnit
                The unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for token in unit.tokens:
            if token.kind in ("whitespace", "newline", "hashbang", "jsdoc", "directive"):
                continue
            if token.kind != "comment":
                return
            if LICENSE_PATTERN.search(token.text):
                yield token_report(path, token, token.text[:2], problem="license or copyright text belongs in a JSDoc at the top of the file (/** @license ... */)")
                return


def _keyword_used(tag: str, node: TsNode) -> bool:
    """
        Whether a declaration uses the TypeScript keyword a JSDoc tag repeats.

        Parameters
        ----------
        tag : str
            Tag name without `@`.
        node : TsNode
            The documented node.

        Returns
        ----------
        bool
            True when the keyword is there.
    """
    fields: Mapping[str, Any] = node.fields
    if tag in ("implements", "extends"):
        return any(child.kind == "heritage_clause" and child.fields.get("token") == tag for child in node.children)
    if tag == "enum":
        return node.kind == "enum_declaration"
    if tag == "private":
        return fields.get("visibility") == "private" or bool(fields.get("private_name"))
    if tag in ("protected", "public"):
        return fields.get("visibility") == tag
    if tag in ("override", "abstract", "readonly"):
        return bool(fields.get(tag))
    if tag == "template":
        return bool(fields.get("type_parameters"))
    return False


def _parameter_names(node: TsNode | None) -> frozenset[str] | None:
    """
        Names of the plain parameters of a documented function (None when they cannot be listed: not a function, or a
        destructured parameter).

        Parameters
        ----------
        node : TsNode | None
            The documented node.

        Returns
        ----------
        frozenset[str] | None
            The names, or None.
    """
    if node is None:
        return None
    function: TsNode | None = node
    if node.kind == "variable_statement":
        declarators: list[TsNode] = [child for child in node.children if child.kind == "variable_declarator"]
        initializer: Any = declarators[0].fields.get("initializer") if len(declarators) == 1 else None
        function = initializer if isinstance(initializer, TsNode) else None
    elif node.kind in ("property_declaration", "property_assignment"):
        value: Any = node.fields.get("initializer") or node.fields.get("value")
        function = value if isinstance(value, TsNode) else (node if node.fields.get("method") else None)
    if function is None or (function.kind not in FUNCTION_LIKE_KINDS and function.kind not in ("method_signature", "property_assignment")):
        return None
    names: set[str] = set()
    for child in function.children:
        if child.kind != "parameter":
            continue
        name: Any = child.fields.get("name")
        if not isinstance(name, str):
            return None
        names.add(name)
    return frozenset(names)


def _third_person(word: str) -> str:
    """
        Third-person form of an imperative verb (`Return` -> `Returns`, `Fetch` -> `Fetches`).

        Parameters
        ----------
        word : str
            The verb as written.

        Returns
        ----------
        str
            The third-person form.
    """
    if word.endswith(("s", "sh", "ch", "x", "z")):
        return word + "es"
    if len(word) > 1 and word.endswith("y") and word[-2].lower() not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


class TsPrecedingComment(UnitPrimitive):
    """
        The comment before a declaration (Google `#document-all-top-level-exports-of-modules`, TypeScript wiki
        `#comments`): a required JSDoc (`require = jsdoc`), a required comment of any style (`require = any`), and
        forbidden styles of the comment directly before it (`forbid_style`). Overloads after the first one, and
        declarations decorated with a framework decorator (`skip = framework_decorated`), are skipped; re-exports are
        not declarations and are never reported.
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `preceding_comment`.
        layer : Layer
            SYNTAX.
        vocabulary_parameters : Mapping[str, str]
            `kinds` takes node kinds of the vocabulary.
        data_keys : frozenset[str]
            `problem` (what is wrong).
        parameters : tuple[ArgumentSpec, ...]
            `kinds`, `scope`, `exported`, `require`, `forbid_style`, `skip`, `framework_decorators`.
        default_message : str
            Message when the check sets none.
    """

    kind = "preceding_comment"
    layer = Layer.SYNTAX
    vocabulary_parameters = MappingProxyType({"kinds": "node"})
    data_keys = frozenset({"problem"})
    default_message = "{code}: '{name}' {problem}"
    parameters = (
        ArgumentSpec("kinds", ArgumentType.LIST, default=DEFAULT_DECLARATION_KINDS, description="Node kinds of the declarations checked."),
        ArgumentSpec("scope", ArgumentType.ENUM, default="top_level", choices=DECLARATION_SCOPES, description="Top-level declarations only, or every one."),
        ArgumentSpec("exported", ArgumentType.ENUM, default="any", choices=TRISTATE, description="Only exported declarations (`true`), only others (`false`), or both."),
        ArgumentSpec("require", ArgumentType.ENUM, default="jsdoc", choices=REQUIRE_CHOICES, description="Comment required before the declaration (`none`: not required)."),
        ArgumentSpec("forbid_style", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=STYLE_CHOICES,
                     description="Styles the comment directly before the declaration must not have (`line`: //, `block`: /* */)."),
        ArgumentSpec("skip", ArgumentType.LIST, default=SKIP_CHOICES, item_type=ArgumentType.ENUM, choices=SKIP_CHOICES, description="Declarations never reported."),
        ArgumentSpec("framework_decorators", ArgumentType.LIST, default=("NgModule",), description="Decorators of symbols exported only for tooling (`framework_decorated`)."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the declarations whose preceding comment breaks the check.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        kinds: frozenset[str] = frozenset(self.value(context, "kinds"))
        top_level: bool = self.value(context, "scope") == "top_level"
        exported_filter: str = self.value(context, "exported")
        require: str = self.value(context, "require")
        styles: frozenset[str] = frozenset(self.value(context, "forbid_style"))
        skip: frozenset[str] = frozenset(self.value(context, "skip"))
        framework: frozenset[str] = frozenset(self.value(context, "framework_decorators"))
        model: JsdocModel = jsdoc_model(unit)
        exported_names: frozenset[str] = _locally_exported(unit.tree)
        tokens: tuple[TsToken, ...] = unit.tokens
        candidates: Sequence[TsNode] = top_level_declarations(unit.tree) if top_level else unit.nodes(*kinds)
        previous: TsNode | None = None
        for node in candidates:
            last: TsNode | None = previous
            previous = node
            if node.kind not in kinds or node.first is None:
                continue
            if _continues_overload(node, last):
                continue
            exported: bool = _is_exported(node, exported_names)
            if exported_filter == "true" and not exported or exported_filter == "false" and exported:
                continue
            if "framework_decorated" in skip and any(decorator.fields.get("name") in framework for decorator in node.fields.get("decorators", ()) or ()):
                continue
            outer: TsNode = node.parent if node.parent is not None and node.parent.kind == "export_declaration" else node
            label: str = _declaration_name(node)
            has_jsdoc: bool = bool(model.docs_of(node))
            comment: TsToken | None = comment_before(tokens, outer)
            if require == "jsdoc" and not has_jsdoc:
                yield node_report(path, name_node(node), label, problem="has no JSDoc: document every top-level export with /** ... */")
                continue
            if require == "any" and not has_jsdoc and comment is None:
                yield node_report(path, name_node(node), label, problem="has no comment before it")
                continue
            if has_jsdoc or comment is None:
                continue
            style: str = "block" if comment.block else "line"
            if style in styles:
                written: str = "/* */" if style == "block" else "//"
                yield token_report(path, comment, label, problem=f"is documented with a {written} comment: use a JSDoc comment /** ... */")


def top_level_declarations(tree: TsNode) -> list[TsNode]:
    """
        Declarations at the top level of a file: its statements, with the declaration of `export <declaration>`.

        Parameters
        ----------
        tree : TsNode
            The `file` node.

        Returns
        ----------
        list[TsNode]
            The declarations, in source order (comments left out).
    """
    found: list[TsNode] = []
    for child in tree.children:
        if child.kind == "export_declaration":
            declaration: Any = child.fields.get("declaration")
            if isinstance(declaration, TsNode):
                found.append(declaration)
        elif child.kind not in ("comment", "jsdoc", "directive", "triple_slash_directive"):
            found.append(child)
    return found


def _locally_exported(tree: TsNode) -> frozenset[str]:
    """
        Names a file exports with a local export list or `export default <name>` (`export { a, b as c }`).

        Parameters
        ----------
        tree : TsNode
            The `file` node.

        Returns
        ----------
        frozenset[str]
            The local names.
    """
    names: set[str] = set()
    for child in tree.children:
        if child.kind != "export_declaration" or child.fields.get("module") is not None or child.fields.get("declaration") is not None:
            continue
        for specifier in child.fields.get("specifiers", ()) or ():
            local: Any = specifier.fields.get("local") or specifier.fields.get("name")
            if isinstance(local, str):
                names.add(local)
        expression: Any = child.fields.get("expression")
        if isinstance(expression, TsNode) and expression.kind == "identifier" and expression.name:
            names.add(expression.name)
    return frozenset(names)


def _is_exported(node: TsNode, local_exports: frozenset[str]) -> bool:
    """
        Whether a declaration is exported: `export` before it, or its name in a local export list.

        Parameters
        ----------
        node : TsNode
            The declaration.
        local_exports : frozenset[str]
            Names exported by local export lists.

        Returns
        ----------
        bool
            True when exported.
    """
    if node.fields.get("exported") or (node.parent is not None and node.parent.kind == "export_declaration"):
        return True
    if node.kind == "variable_statement":
        return any(child.kind == "variable_declarator" and child.name in local_exports for child in node.children)
    return node.name in local_exports if node.name else False


def _continues_overload(node: TsNode, previous: TsNode | None) -> bool:
    """
        Whether a function declaration follows another signature of the same function (only the first one is
        documented).

        Parameters
        ----------
        node : TsNode
            The declaration.
        previous : TsNode | None
            The declaration before it in the same list.

        Returns
        ----------
        bool
            True for a later overload or the implementation after overloads.
    """
    return (previous is not None and node.kind in ("function_declaration", "method_declaration") and previous.kind == node.kind
            and previous.name is not None and previous.name == node.name and not isinstance(previous.fields.get("body"), TsNode))


def _declaration_name(node: TsNode) -> str:
    """
        Name of a declaration for messages (the declarators of a variable statement, `default` for an anonymous
        default export).

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        str
            The name.
    """
    if node.name:
        return node.name
    if node.kind == "variable_statement":
        names: list[str] = [child.name for child in node.children if child.kind == "variable_declarator" and child.name]
        if names:
            return ", ".join(names)
    return "default" if node.fields.get("default_export") else node.kind.replace("_", " ")


def name_node(node: TsNode) -> TsNode:
    """
        Node a finding about a declaration is placed at: its name, else the declaration.

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        TsNode
            The node.
    """
    if node.kind == "variable_statement":
        for child in node.children:
            if child.kind == "variable_declarator":
                return name_node(child)
        return node
    name: str | None = node.name
    for child in node.children:
        if child.kind == "identifier" and (name is None or child.name == name):
            return child
        if child.kind not in ("decorator", "comment", "jsdoc"):
            break
    return node


def comment_before(tokens: Sequence[TsToken], node: TsNode) -> TsToken | None:
    """
        The comment directly before a node: on its own line, ending on the line before the node (no blank line), not a
        tool pragma.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        node : TsNode
            The node (with its `export` and decorators).

        Returns
        ----------
        TsToken | None
            The comment token, or None.
    """
    first: TsToken | None = node.first
    if first is None:
        return None
    before: TsToken | None = previous_significant(tokens, first.index, LAYOUT_KINDS)
    if before is None or before.kind not in ("comment", "jsdoc") or before.end_line != first.line - 1:
        return None
    if before.kind == "jsdoc" or PRAGMA_PATTERN.match(before.text) or not own_line(tokens, before):
        return None
    return before


class TsCallComments(UnitPrimitive):
    """
        Parameter-name comments in call arguments (Google `#comments-when-calling-a-function`): written before the
        value with `=` (`/* shouldRender= */ true`). The legacy form after the value (`true /* shouldRender */`) is
        accepted in a file that uses it for all its parameter-name comments when `allow_legacy_when_consistent` is
        set.
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `call_comments`.
        layer : Layer
            TOKENS.
        data_keys : frozenset[str]
            `expected` (the form to write).
        parameters : tuple[ArgumentSpec, ...]
            `form`, `allow_legacy_when_consistent`.
        default_message : str
            Message when the check sets none.
    """

    kind = "call_comments"
    layer = Layer.TOKENS
    data_keys = frozenset({"expected"})
    default_message = "{code}: parameter-name comment for '{name}' must be written {expected}"
    parameters = (
        ArgumentSpec("form", ArgumentType.ENUM, default="before_value", choices=("before_value",), description="Form required: `/* name= */ value`."),
        ArgumentSpec("allow_legacy_when_consistent", ArgumentType.BOOL, default=True, description="Accept `value /* name */` in a file that only uses that form."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every parameter-name comment not in the required form.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        tokens: tuple[TsToken, ...] = unit.tokens
        spans: list[tuple[int, int]] = []
        for call in unit.nodes(*CALL_KINDS):
            callee: Any = call.fields.get("callee") or call.fields.get("expression")
            if call.fields.get("arguments") and isinstance(callee, TsNode):
                spans.append((callee.end_offset, call.end_offset))
        if not spans:
            return
        found: list[tuple[TsToken, str, bool, bool]] = []
        for token in tokens:
            if token.kind != "comment" or not token.block:
                continue
            match: re.Match[str] | None = CALL_COMMENT_PATTERN.match(token.text)
            if match is None or not any(start <= token.offset < end for start, end in spans):
                continue
            before: TsToken | None = previous_significant(tokens, token.index)
            after: TsToken | None = next_significant(tokens, token.index)
            leading: bool = before is not None and before.text in ("(", ",")
            trailing: bool = not leading and after is not None and after.text in (",", ")")
            if leading or trailing:
                found.append((token, match.group(1), leading, bool(match.group(2))))
        legacy_ok: bool = bool(self.value(context, "allow_legacy_when_consistent")) and all(not leading and not equals for _, _, leading, equals in found)
        for token, name, leading, equals in found:
            if leading and equals:
                continue
            if not leading and not equals and legacy_ok:
                continue
            yield token_report(path, token, name, expected=f"before the value, as /* {name}= */")


class TsCommentDirectives(UnitPrimitive):
    """
        TypeScript comment directives (Google `#ts-ignore`): `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck` are
        forbidden; the directives of `allow_in_tests` are accepted in test files (`[addon:typescript] test_files`).
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `comment_directives`.
        layer : Layer
            TOKENS.
        parameters : tuple[ArgumentSpec, ...]
            `forbid`, `allow_in_tests`.
        default_message : str
            Message when the check sets none.
    """

    kind = "comment_directives"
    layer = Layer.TOKENS
    default_message = "{code}: do not use @{name}"
    parameters = (
        ArgumentSpec("forbid", ArgumentType.LIST, default=("ts-ignore", "ts-expect-error", "ts-nocheck"), item_type=ArgumentType.ENUM, choices=DIRECTIVE_CHOICES,
                     description="Directives reported."),
        ArgumentSpec("allow_in_tests", ArgumentType.LIST, default=("ts-expect-error",), item_type=ArgumentType.ENUM, choices=DIRECTIVE_CHOICES,
                     description="Directives accepted in test files."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every forbidden directive.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters and test-file globs.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        forbidden: set[str] = set(self.value(context, "forbid"))
        if context.is_test(path):
            forbidden -= set(self.value(context, "allow_in_tests"))
        if not forbidden:
            return
        for token in unit.tokens:
            if token.kind == "directive" and token.directive in forbidden:
                position: int = token.text.find("@")
                yield token_report(path, token, token.directive, token.line, token.column + max(position, 0))


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (TsCommentForm(), TsJsdoc(), TsPrecedingComment(), TsCallComments(), TsCommentDirectives())
