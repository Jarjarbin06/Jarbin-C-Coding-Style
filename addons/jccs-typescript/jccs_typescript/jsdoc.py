"""
    JSDoc model of a TypeScript file (plan 27, section 5.5, last paragraph): each `jsdoc` token (`/** ... */`) parsed
    into its lines without the ` * ` prefix, its description, its block tags and inline tags, with their positions; and
    its attachment to the declaration it documents, as the TypeScript compiler attaches it.

    Attachment: a JSDoc documents the node that starts at the next significant token after it (blank lines and other
    comments between them do not break it, another statement does), skipping `export` and `export default` (the
    declaration is the target) and with decorators and `declare` included in the declaration (they start it). A JSDoc
    between the decorators of a declaration and the declaration itself is attached too, with position
    AFTER_DECORATORS (Google `#place-documentation-prior-to-decorators`). Any other JSDoc is DETACHED: before a `}`, at
    the end of the file, or before a node that takes no documentation. A file-level JSDoc (`@fileoverview`,
    `@license`) keeps the attachment TypeScript gives it (the first statement) and is flagged `file_level`; `docs_of`
    leaves it out unless asked.

    The plan names a `doc` field of the token: the model lives in the unit memo instead (key JSDOC_KEY), so the tokens
    stay immutable and the model is released with the unit (plan 27, section 5.10). `parse_jsdoc(token)` parses one
    token without the tree.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import unit_memo


__all__ = [
    "AFTER_DECORATORS",
    "ATTACHED",
    "DETACHED",
    "InlineTag",
    "JSDOC_KEY",
    "JsdocBlock",
    "JsdocLine",
    "JsdocModel",
    "JsdocTag",
    "attached_docs",
    "doc_of",
    "docs_of",
    "jsdoc_blocks",
    "jsdoc_model",
    "parse_jsdoc",
]


# Memo key of the JSDoc model of a unit (`unit_memo`).
JSDOC_KEY: str = "typescript:jsdoc"

# Position of a JSDoc directly before its declaration (or before the decorators that start it).
ATTACHED: str = "attached"

# Position of a JSDoc between the decorators of a declaration and the declaration.
AFTER_DECORATORS: str = "after_decorators"

# Position of a JSDoc that documents nothing.
DETACHED: str = "detached"

# Line terminators of TypeScript (plan 27, section 5.2): LF, CRLF, CR, U+2028, U+2029.
LINE_BREAK: re.Pattern[str] = re.compile("\r\n|[\n\r  ]")

# A block tag at the start of the text of a line: `@name`.
TAG_PATTERN: re.Pattern[str] = re.compile(r"@([A-Za-z][\w-]*)")

# An inline tag: `{@link target text}`, `{@inheritDoc}`.
INLINE_TAG_PATTERN: re.Pattern[str] = re.compile(r"\{@([A-Za-z][\w-]*)([^}]*)\}")

# Block tags whose first word after the type is a name (`@param {T} name text`, `@template T`).
PARAMETER_TAGS: frozenset[str] = frozenset({"param", "arg", "argument", "property", "prop", "template"})

# Trivia between a JSDoc and the node it documents (comments included: they do not break the attachment).
SKIPPED_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment", "jsdoc", "directive", "hashbang"})

# Node kinds a JSDoc can document: statements, declarations, members, signatures, enum members, object-literal
# properties, parameters, type parameters, function, class and parenthesised expressions (TypeScript's JSDoc
# containers).
ATTACHABLE_KINDS: frozenset[str] = frozenset({
    "import_declaration", "import_equals", "export_declaration", "namespace_declaration", "variable_statement",
    "variable_declarator", "function_declaration", "class_declaration", "interface_declaration", "type_alias",
    "enum_declaration", "enum_member", "type_parameter", "parameter", "class_expression", "property_declaration",
    "method_declaration", "constructor", "accessor", "index_signature", "static_block", "semicolon_element", "block",
    "empty_statement", "expression_statement", "if", "for_statement", "for_in_statement", "for_of_statement",
    "while_statement", "do_statement", "switch", "case", "default", "labeled_statement", "break", "continue", "return",
    "throw", "try", "with_statement", "debugger_statement", "property_signature", "method_signature", "call_signature",
    "construct_signature", "property_assignment", "arrow_function", "function_expression", "parenthesized",
})

# Nodes whose decorators come first: a JSDoc between them and the rest is AFTER_DECORATORS.
DECORATED_KINDS: frozenset[str] = frozenset({
    "class_declaration", "class_expression", "property_declaration", "method_declaration", "accessor", "constructor",
    "export_declaration",
})

# Block tags that make a JSDoc a file-level comment (Google `#fileoverview-jsdoc`, `#copyright-information`): it
# keeps the attachment TypeScript gives it, but `docs_of` leaves it out by default.
FILE_LEVEL_TAGS: frozenset[str] = frozenset({"fileoverview", "file", "overview", "license", "preserve"})

# Comment-like nodes, ignored when looking for the first part of a declaration after its decorators.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})


@dataclass(frozen=True, slots=True)
class JsdocLine:
    """
        One line of a JSDoc.
        (dataclass)

        Attributes
        ----------
        number : int
            0-based index of the line in the block.
        line : int
            1-based line in the file.
        column : int
            1-based column of `content` in the file.
        raw : str
            The line as written (without its terminator).
        content : str
            The line without its prefix (the `/**` of the first line, the leading whitespace and one `*` of the other
            lines, then one space) and without the closing `*/`; its own indentation is kept (a continuation line
            `*     text` has content `    text`).
        indent : int
            Number of spaces and tabs at the start of `content`.
        text : str
            `content` without leading and trailing whitespace.
        star : bool
            Whether the line has its `*` prefix (always True for the first line).
    """

    number: int
    line: int
    column: int
    raw: str
    content: str
    indent: int
    text: str
    star: bool


@dataclass(frozen=True, slots=True)
class JsdocTag:
    """
        One block tag of a JSDoc (`@param {T} name text`).
        (dataclass)

        Attributes
        ----------
        name : str
            Tag name without `@` (`param`, `return`, `fileoverview`...).
        line : int
            1-based line of the `@`.
        column : int
            1-based column of the `@`.
        type : str | None
            Content of the `{...}` type expression after the name (None without one).
        type_closed : bool
            Whether the type expression has its closing `}`.
        parameter : str | None
            The name after the type for PARAMETER_TAGS (`x` of `[x=1]` too), else None.
        optional : bool
            Whether the parameter is written `[name]` or `[name=default]`.
        default : str | None
            The default of `[name=default]`.
        text : str
            Rest of the tag: its first line and its continuation lines, joined with `\\n`.
        first : JsdocLine
            The line of the tag.
        continuations : tuple[JsdocLine, ...]
            Following non-blank lines up to the next tag (wrap lines: rules check their `indent`).
    """

    name: str
    line: int
    column: int
    type: str | None
    type_closed: bool
    parameter: str | None
    optional: bool
    default: str | None
    text: str
    first: JsdocLine
    continuations: tuple[JsdocLine, ...]


@dataclass(frozen=True, slots=True)
class InlineTag:
    """
        One inline tag of a JSDoc (`{@link Target text}`).
        (dataclass)

        Attributes
        ----------
        name : str
            Tag name without `@` (`link`, `linkcode`, `inheritDoc`...).
        text : str
            What follows the name inside the braces, stripped.
        line : int
            1-based line of the `{`.
        column : int
            1-based column of the `{`.
    """

    name: str
    text: str
    line: int
    column: int


@dataclass(slots=True, eq=False)
class JsdocBlock:
    """
        One JSDoc comment, parsed, with its attachment.
        (dataclass)

        Attributes
        ----------
        token : TsToken
            The `jsdoc` token.
        lines : tuple[JsdocLine, ...]
            Every line, the first (`/**`) and the last (`*/`) included.
        description : str
            Text before the first block tag: the texts of its non-blank lines joined with `\\n`.
        description_lines : tuple[JsdocLine, ...]
            The non-blank lines of the description.
        tags : tuple[JsdocTag, ...]
            Block tags, in order.
        inline_tags : tuple[InlineTag, ...]
            Inline tags of the whole comment, in order.
        node : TsNode | None
            The `jsdoc` node of the tree (None for a block parsed without the tree).
        target : TsNode | None
            The node it documents (None when DETACHED or parsed without the tree).
        position : str
            ATTACHED, AFTER_DECORATORS or DETACHED.
        trailing : bool
            Whether code precedes it on its first line.
    """

    token: TsToken
    lines: tuple[JsdocLine, ...]
    description: str
    description_lines: tuple[JsdocLine, ...]
    tags: tuple[JsdocTag, ...]
    inline_tags: tuple[InlineTag, ...]
    node: TsNode | None = None
    target: TsNode | None = None
    position: str = DETACHED
    trailing: bool = False

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<JsdocBlock 3:1 attached>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<JsdocBlock {self.token.line}:{self.token.column} {self.position}>"

    @property
    def terminated(self) -> bool:
        """
            Whether the comment has its closing `*/`.

            Returns
            ----------
            bool
                True when closed.
        """
        return self.token.terminated

    @property
    def single_line(self) -> bool:
        """
            Whether the comment is on one line (`/** text */`).

            Returns
            ----------
            bool
                True on one line.
        """
        return len(self.lines) == 1

    @property
    def opening_alone(self) -> bool:
        """
            Whether the first line holds `/**` and nothing else.

            Returns
            ----------
            bool
                True when it does.
        """
        return not self.lines[0].text

    @property
    def closing_alone(self) -> bool:
        """
            Whether the last line of a multi-line comment holds `*/` and nothing else (False on one line).

            Returns
            ----------
            bool
                True when it does.
        """
        return len(self.lines) > 1 and self.terminated and not self.lines[-1].text and not self.lines[-1].star

    @property
    def starred(self) -> bool:
        """
            Whether every line between the first and the last one has its `*` prefix.

            Returns
            ----------
            bool
                True when they do.
        """
        return all(line.star for line in self.lines[1:-1])

    @property
    def multi_line_form(self) -> bool:
        """
            Whether the comment has the multi-line form: `/**` alone on its line, ` * ` on every line, `*/` alone on
            the last line (Google `#jsdoc-general-form`).

            Returns
            ----------
            bool
                True for the multi-line form.
        """
        return len(self.lines) > 2 and self.opening_alone and self.closing_alone and self.starred

    @property
    def attached(self) -> bool:
        """
            Whether the comment documents a node (ATTACHED or AFTER_DECORATORS).

            Returns
            ----------
            bool
                True when attached.
        """
        return self.target is not None

    @property
    def file_level(self) -> bool:
        """
            Whether the comment is a file-level comment (a FILE_LEVEL_TAGS tag: `@fileoverview`, `@license`...).

            Returns
            ----------
            bool
                True for a file-level comment.
        """
        return any(tag.name in FILE_LEVEL_TAGS for tag in self.tags)

    def has_tag(self, name: str) -> bool:
        """
            Whether a block tag is present.

            Parameters
            ----------
            name : str
                Tag name without `@`.

            Returns
            ----------
            bool
                True when present.
        """
        return any(tag.name == name for tag in self.tags)

    def tags_named(self, name: str) -> tuple[JsdocTag, ...]:
        """
            The block tags of a name.

            Parameters
            ----------
            name : str
                Tag name without `@`.

            Returns
            ----------
            tuple[JsdocTag, ...]
                The tags, in order.
        """
        return tuple(tag for tag in self.tags if tag.name == name)


def _lines(token: TsToken) -> tuple[JsdocLine, ...]:
    """
        The lines of a JSDoc token without their prefixes.

        Parameters
        ----------
        token : TsToken
            The `jsdoc` token.

        Returns
        ----------
        tuple[JsdocLine, ...]
            The lines.
    """
    raws: list[str] = LINE_BREAK.split(token.text)
    last: int = len(raws) - 1
    result: list[JsdocLine] = []
    for number, raw in enumerate(raws):
        start: int = 0
        end: int = len(raw)
        star: bool = True
        if number == last and token.terminated and raw.endswith("*/"):
            end -= 2
            if number == 0 and end < 3:
                end = 3
        if number == 0:
            start = 3 if raw.startswith("/**") else 0
        else:
            while start < end and raw[start] in " \t":
                start += 1
            if start < end and raw[start] == "*":
                start += 1
            else:
                star = False
        if start < end and raw[start] == " ":
            start += 1
        content: str = raw[start:end].rstrip()
        stripped: str = content.lstrip(" \t")
        column: int = (token.column if number == 0 else 1) + start
        result.append(JsdocLine(number, token.line + number, column, raw, content, len(content) - len(stripped), stripped.strip(), star))
    return tuple(result)


def _type_expression(body: str) -> tuple[str | None, bool, str]:
    """
        A leading `{...}` type expression of a tag body, with nested braces.

        Parameters
        ----------
        body : str
            The tag body after its name.

        Returns
        ----------
        tuple[str | None, bool, str]
            The type (None without one), whether it is closed, and the rest of the body.
    """
    text: str = body.lstrip()
    if not text.startswith("{"):
        return None, True, body
    depth: int = 0
    for position, character in enumerate(text):
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return text[1:position].strip(), True, text[position + 1:]
    return text[1:].strip(), False, ""


def _parameter(body: str) -> tuple[str | None, bool, str | None, str]:
    """
        The name of a parameter tag: `name`, `[name]` or `[name=default]`.

        Parameters
        ----------
        body : str
            The tag body after its type.

        Returns
        ----------
        tuple[str | None, bool, str | None, str]
            The name, whether it is optional, its default, and the rest of the body.
    """
    text: str = body.lstrip()
    if not text:
        return None, False, None, ""
    if text.startswith("["):
        closing: int = text.find("]")
        inside: str = text[1:closing] if closing >= 0 else text[1:]
        rest: str = text[closing + 1:] if closing >= 0 else ""
        name, _, default = inside.partition("=")
        return name.strip() or None, True, default.strip() if _ else None, rest
    parts: list[str] = text.split(None, 1)
    return parts[0], False, None, parts[1] if len(parts) > 1 else ""


def _tag(first: JsdocLine, continuations: list[JsdocLine]) -> JsdocTag:
    """
        Parse one block tag from its line and its continuation lines.

        Parameters
        ----------
        first : JsdocLine
            The line that starts with `@name`.
        continuations : list[JsdocLine]
            The following non-blank lines up to the next tag.

        Returns
        ----------
        JsdocTag
            The tag.
    """
    match: re.Match[str] | None = TAG_PATTERN.match(first.text)
    name: str = match.group(1) if match is not None else ""
    head: str = first.text[match.end():] if match is not None else first.text
    body: str = "\n".join([head, *(line.text for line in continuations)])
    type_text, closed, rest = _type_expression(body)
    parameter: str | None = None
    optional: bool = False
    default: str | None = None
    if name in PARAMETER_TAGS:
        parameter, optional, default, rest = _parameter(rest)
    text: str = "\n".join(part.strip() for part in rest.strip().split("\n"))
    column: int = first.column + first.indent
    return JsdocTag(name, first.line, column, type_text, closed, parameter, optional, default, text, first, tuple(continuations))


def parse_jsdoc(token: TsToken, node: TsNode | None = None) -> JsdocBlock:
    """
        Parse one JSDoc token (no attachment: `jsdoc_model` gives it). Never raises.

        Parameters
        ----------
        token : TsToken
            The `jsdoc` token.
        node : TsNode | None
            Its node in the tree, if known.

        Returns
        ----------
        JsdocBlock
            The block (position DETACHED, no target).
    """
    lines: tuple[JsdocLine, ...] = _lines(token)
    description: list[JsdocLine] = []
    tags: list[JsdocTag] = []
    current: JsdocLine | None = None
    continuations: list[JsdocLine] = []
    inline: list[InlineTag] = []
    for line in lines:
        for match in INLINE_TAG_PATTERN.finditer(line.content):
            inline.append(InlineTag(match.group(1), match.group(2).strip(), line.line, line.column + match.start()))
        if TAG_PATTERN.match(line.text):
            if current is not None:
                tags.append(_tag(current, continuations))
            current = line
            continuations = []
        elif not line.text:
            continue
        elif current is not None:
            continuations.append(line)
        else:
            description.append(line)
    if current is not None:
        tags.append(_tag(current, continuations))
    return JsdocBlock(token, lines, "\n".join(line.text for line in description), tuple(description), tuple(tags), tuple(inline), node)


class JsdocModel:
    """
        Every JSDoc of a unit, parsed and attached.

        Attributes
        ----------
        blocks : tuple[JsdocBlock, ...]
            The blocks, in source order.
        failure : str
            Reason of an internal failure of the attachment ("" when it went through; the blocks are then DETACHED).
    """

    __slots__ = ("blocks", "failure", "_by_token", "_by_target")

    def __init__(self, blocks: tuple[JsdocBlock, ...], failure: str = "") -> None:
        """
            Index the blocks.

            Parameters
            ----------
            blocks : tuple[JsdocBlock, ...]
                The blocks, attached.
            failure : str
                Reason of an internal failure.

            Returns
            ----------
            None
                Nothing.
        """
        self.blocks: tuple[JsdocBlock, ...] = blocks
        self.failure: str = failure
        self._by_token: dict[int, JsdocBlock] = {id(block.token): block for block in blocks}
        self._by_target: dict[int, list[JsdocBlock]] = {}
        for block in blocks:
            if block.target is not None:
                self._by_target.setdefault(id(block.target), []).append(block)

    def block_of(self, item: TsNode | TsToken) -> JsdocBlock | None:
        """
            The block of a `jsdoc` node or token.

            Parameters
            ----------
            item : TsNode | TsToken
                The node or the token.

            Returns
            ----------
            JsdocBlock | None
                The block, or None.
        """
        token: Any = item.first if isinstance(item, TsNode) else item
        return self._by_token.get(id(token))

    def doc_of(self, item: TsNode | TsToken | JsdocBlock) -> TsNode | None:
        """
            The node a JSDoc documents.

            Parameters
            ----------
            item : TsNode | TsToken | JsdocBlock
                The `jsdoc` node, its token or its block.

            Returns
            ----------
            TsNode | None
                The documented node, or None when detached.
        """
        block: JsdocBlock | None = item if isinstance(item, JsdocBlock) else self.block_of(item)
        return block.target if block is not None else None

    def docs_of(self, node: TsNode, file_level: bool = False) -> tuple[JsdocBlock, ...]:
        """
            The JSDoc blocks that document a node (several when several JSDoc comments precede it; the last one is
            the closest).

            Parameters
            ----------
            node : TsNode
                The node (a declaration; for `export <declaration>`, the declaration).
            file_level : bool
                Whether file-level comments (`@fileoverview`, `@license`) attached to it are included.

            Returns
            ----------
            tuple[JsdocBlock, ...]
                The blocks, in source order.
        """
        return tuple(block for block in self._by_target.get(id(node), ()) if file_level or not block.file_level)

    def attached(self) -> tuple[tuple[TsNode, tuple[JsdocBlock, ...]], ...]:
        """
            Every documented node with its blocks.

            Returns
            ----------
            tuple[tuple[TsNode, tuple[JsdocBlock, ...]], ...]
                (node, blocks) pairs, in source order of the first block.
        """
        result: list[tuple[TsNode, tuple[JsdocBlock, ...]]] = []
        for block in self.blocks:
            target: TsNode | None = block.target
            if target is not None:
                blocks: list[JsdocBlock] = self._by_target[id(target)]
                if blocks[0] is block:
                    result.append((target, tuple(blocks)))
        return tuple(result)


def _after_decorators(node: TsNode) -> TsNode | None:
    """
        The declaration a JSDoc node sits in, between its decorators and the rest (AFTER_DECORATORS), if any.

        Parameters
        ----------
        node : TsNode
            The `jsdoc` node.

        Returns
        ----------
        TsNode | None
            The declaration, or None.
    """
    parent: TsNode | None = node.parent
    if parent is None or parent.kind not in DECORATED_KINDS:
        return None
    offset: int = node.start_offset
    decorated: bool = False
    for child in parent.children:
        if child is node or child.kind in COMMENT_KINDS:
            continue
        if child.kind == "decorator":
            if child.end_offset > offset:
                return None
            decorated = True
        elif child.start_offset < offset:
            return None
        else:
            break
    if not decorated:
        return None
    declaration: Any = parent.fields.get("declaration") if parent.kind == "export_declaration" else None
    return declaration if isinstance(declaration, TsNode) else parent


def _attach(unit: Any, blocks: list[JsdocBlock]) -> None:
    """
        Attach the blocks of a unit to the nodes they document (see the module documentation).

        Parameters
        ----------
        unit : Any
            The unit (`TypeScriptUnit`).
        blocks : list[JsdocBlock]
            Its blocks, in source order.

        Returns
        ----------
        None
            Nothing.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    starts: dict[int, TsNode] = {}
    for node in unit.nodes():
        first: TsToken | None = node.first
        if first is not None and node.kind in ATTACHABLE_KINDS and id(first) not in starts:
            starts[id(first)] = node
    wanted: dict[int, JsdocBlock] = {block.token.index: block for block in blocks}
    following: TsToken | None = None
    for position in range(len(tokens) - 1, -1, -1):
        token: TsToken = tokens[position]
        block: JsdocBlock | None = wanted.get(position)
        if block is not None and block.token is token:
            target: TsNode | None = _after_decorators(block.node) if block.node is not None else None
            if target is not None:
                block.target = target
                block.position = AFTER_DECORATORS
            elif following is not None:
                node = starts.get(id(following))
                if node is not None and node.kind == "export_declaration" and isinstance(node.fields.get("declaration"), TsNode):
                    node = node.fields["declaration"]
                if node is not None:
                    block.target = node
                    block.position = ATTACHED
        if token.kind not in SKIPPED_KINDS:
            following = token
    for block in blocks:
        index: int = block.token.index - 1
        while index >= 0 and tokens[index].kind == "whitespace":
            index -= 1
        block.trailing = index >= 0 and tokens[index].kind not in SKIPPED_KINDS and tokens[index].end_line == block.token.line


def _build(unit: Any) -> JsdocModel:
    """
        Parse and attach every JSDoc of a unit. Never raises.

        Parameters
        ----------
        unit : Any
            The unit (`TypeScriptUnit`).

        Returns
        ----------
        JsdocModel
            The model.
    """
    blocks: list[JsdocBlock] = []
    try:
        nodes: dict[int, TsNode] = {id(node.first): node for node in unit.nodes("jsdoc") if node.first is not None}
        blocks = [parse_jsdoc(token, nodes.get(id(token))) for token in unit.tokens if token.kind == "jsdoc"]
    except Exception as error:  # noqa: BLE001 - the model never raises (plan 20, section 4.1)
        return JsdocModel(tuple(blocks), f"{type(error).__name__}: {error}")
    failure: str = ""
    if blocks:
        try:
            _attach(unit, blocks)
        except Exception as error:  # noqa: BLE001 - the model never raises
            failure = f"{type(error).__name__}: {error}"
    return JsdocModel(tuple(blocks), failure)


def jsdoc_model(unit: Any) -> JsdocModel:
    """
        The JSDoc model of a unit, built once and shared through the unit memo (JSDOC_KEY).

        Parameters
        ----------
        unit : Any
            The unit (`TypeScriptUnit`).

        Returns
        ----------
        JsdocModel
            The model.
    """
    return unit_memo(unit, JSDOC_KEY, lambda: _build(unit))


def jsdoc_blocks(unit: Any) -> tuple[JsdocBlock, ...]:
    """
        Every JSDoc of a unit, parsed and attached, in source order.

        Parameters
        ----------
        unit : Any
            The unit.

        Returns
        ----------
        tuple[JsdocBlock, ...]
            The blocks.
    """
    return jsdoc_model(unit).blocks


def doc_of(unit: Any, item: TsNode | TsToken | JsdocBlock) -> TsNode | None:
    """
        The node a JSDoc of a unit documents (`JsdocModel.doc_of`).

        Parameters
        ----------
        unit : Any
            The unit.
        item : TsNode | TsToken | JsdocBlock
            The `jsdoc` node, its token or its block.

        Returns
        ----------
        TsNode | None
            The documented node, or None.
    """
    return jsdoc_model(unit).doc_of(item)


def docs_of(unit: Any, node: TsNode, file_level: bool = False) -> tuple[JsdocBlock, ...]:
    """
        The JSDoc blocks that document a node of a unit (`JsdocModel.docs_of`).

        Parameters
        ----------
        unit : Any
            The unit.
        node : TsNode
            The node.
        file_level : bool
            Whether file-level comments are included.

        Returns
        ----------
        tuple[JsdocBlock, ...]
            The blocks.
    """
    return jsdoc_model(unit).docs_of(node, file_level)


def attached_docs(unit: Any) -> Mapping[TsNode, tuple[JsdocBlock, ...]]:
    """
        Every documented node of a unit with its blocks.

        Parameters
        ----------
        unit : Any
            The unit.

        Returns
        ----------
        Mapping[TsNode, tuple[JsdocBlock, ...]]
            Blocks by node (nodes hash by identity), in source order of their first block.
    """
    return dict(jsdoc_model(unit).attached())
