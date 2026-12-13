"""
    Comment fixers (plan 27, section 8). `typescript:jsdoc_layout` (safe) rewrites a JSDoc in the multi-line form
    (`TSGOOGLE-J5`) or sets the indentation of a wrapped tag line (`TSGOOGLE-J10`, `TSGOOGLE-S4`): only the layout of
    the comment changes, its content (lines without leading whitespace and one `*`) stays the same, which the
    normalised-tree proof of the verifier checks (`proof = "tree"`, plan 27, section 5.9).

    The documentation fixers are unsafe (`fix = unsafe`, applied by `jccs check --fix --unsafe-fixes` only) because
    they write or move documentation a human must review:

    - `typescript:jsdoc_template` (`TSGOOGLE-J11`) inserts a JSDoc template above an undocumented export, built from
      the code: a description placeholder, one `@param` per parameter of a function-like export, and `@return` only
      when the function returns a value. The template follows the Google guide, so that it brings no new finding:
      no types (`J16`), no tags that repeat keywords (`J17`), one tag per line (`J9`), the multi-line form when there
      are tags (`J5`), a third-person placeholder (`J14`), and it goes above the decorators (`J20`) and above the tool
      pragmas of the declaration. An implementation comment right above the export becomes its description.
    - `typescript:comment_to_jsdoc` turns the `//` or `/* */` comment before a declaration into a JSDoc
      (`TSCORE-C1`), or a license comment into a `@license` JSDoc (`TSGOOGLE-S3`).
    - `typescript:line_comments` rewrites a `/* */` comment on its own lines as `//` lines (`TSGOOGLE-J3`).
    - `typescript:remove_jsdoc_types` removes the `{type}` of a `@param` or `@return` tag (`TSGOOGLE-J16`).
    - `typescript:parameter_property_doc` moves the comment of a parameter property into an `@param` of the
      constructor JSDoc (`TSGOOGLE-J15`).
    - `typescript:jsdoc_before_decorators` moves a JSDoc from between the decorators and the declaration to above the
      decorators (`TSGOOGLE-J20`).

    - `typescript:explain_empty_catch` writes `// Describe why the error is ignored.` in an empty `catch` block
      (`TSGOOGLE-K14`; plan 28, T-67), through the code comment template base (`comment_in_block`, plan 28 TS8).
    - `typescript:remove_jsdoc_tags` removes a tag that repeats a TypeScript keyword (`@private`, `@override`,
      `@implements`...) and a JSDoc left empty (`TSGOOGLE-J17`; plan 28, T-68).
    - plan 28, milestone M4: `typescript:split_jsdoc_tags` (`TSGOOGLE-J9`, T-69), `typescript:third_person`
      (`TSGOOGLE-J14`, T-70), `typescript:parameter_name_comment` (`TSGOOGLE-J19`, T-71), `typescript:unbox_comment`
      (`TSGOOGLE-J4`, T-72); `typescript:line_comments` also rewrites a JSDoc that documents nothing (`TSGOOGLE-J1`,
      T-73) and a one-line block comment that ends a line of code (T-77).

    JCCS checks only the health of an unsafe fix, so each documentation fixer proves its own edits before proposing
    them: `TypeScriptVerifier.comments_proof` on the fixed text (same code tokens and directives, same parse shape,
    `//` comments still ending their lines, no new error node). An edit that fails the proof is never proposed.
"""
import re
from collections.abc import Mapping, Sequence
from typing import Any

from jccs_api.analysis import SourceFile, build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES, PROOF_TREE
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.jsdoc import AFTER_DECORATORS, JsdocBlock, JsdocLine, JsdocModel, jsdoc_model
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.comments import (BOX_CHARACTERS, BOX_MIN_LENGTH, CALL_COMMENT_PATTERN, CODE_SPAN_PATTERN, FREE_LAYOUT_TAGS, IMPERATIVE_VERBS,
                                                 INNER_TAG_PATTERN, KNOWN_BLOCK_TAGS, LAYOUT_KINDS, LICENSE_PATTERN, PARAMETER_TAG_NAMES, PRAGMA_PATTERN,
                                                 _fenced_lines, _parameter_names, _third_person, comment_before, name_node, next_significant, own_line, previous_significant,
                                                 top_level_declarations, trailing_block, wrap_issues)
from jccs_typescript.primitives.layout import string_escape_issues
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier, jsdoc_content


__all__ = [
    "CommentToJsdoc",
    "ExplainEmptyCatch",
    "ExplainEscape",
    "FIXERS",
    "FixParamNames",
    "JsdocBeforeDecorators",
    "JsdocLayout",
    "JsdocTemplate",
    "LineComments",
    "MarkdownList",
    "ParameterNameComment",
    "ParameterPropertyDoc",
    "RemoveJsdocTags",
    "RemoveJsdocTypes",
    "SplitJsdocTags",
    "ThirdPerson",
    "UnboxComment",
    "comment_in_block",
    "comment_lines",
    "jsdoc_text",
    "multi_line_text",
    "returns_value",
    "split_tag_lines",
    "template_lines",
    "template_parameters",
]


# Indentation of wrapped tag text when the check does not give `wrap_indent` (Google `#line-wrapping`).
DEFAULT_WRAP_INDENT: int = 4

# Description placeholder of a JSDoc template. A third-person verb phrase, as Google `#method-and-function-comments`
# wants (`TSGOOGLE-J14`), ending with a period; it names the symbol in a Markdown code span (`TSGOOGLE-J7`) and is
# not a `TODO`, whose format the guide does not define.
TEMPLATE_DESCRIPTION: str = "Describes {names}."

# Description placeholder of an anonymous default export.
TEMPLATE_DEFAULT_DESCRIPTION: str = "Describes the default export."

# Placeholder text of the `@param` tag of a named parameter (or of a property of a destructured parameter).
TEMPLATE_PARAMETER: str = "Describes `{name}`."

# Placeholder text of the `@param` tag of a destructured parameter.
TEMPLATE_DESTRUCTURED: str = "Describes the destructured parameter."

# Placeholder text of the `@return` tag.
TEMPLATE_RETURN: str = "Describes the returned value."

# Name of the n-th destructured parameter in a template (the convention of the TypeScript "Add JSDoc comment" fix:
# `root0`, then `root0.name` for its shorthand properties).
DESTRUCTURED_NAME: str = "root{index}"

# Keyword return types after which a template has no `@return` (no value: Google says to omit what adds nothing).
NO_VALUE_TYPES: frozenset[str] = frozenset({"void", "undefined", "never"})

# Node kinds whose `return` statements belong to another function or class.
OWN_SCOPE_KINDS: frozenset[str] = FUNCTION_LIKE_KINDS | {"class_declaration", "class_expression"}

# Initializer kinds that make a `const x = ...` export function-like in a template.
FUNCTION_INITIALIZER_KINDS: frozenset[str] = frozenset({"arrow_function", "function_expression"})

# Tags whose text opens a license JSDoc as written.
LICENSE_TAGS: tuple[str, ...] = ("@license", "@preserve")

# Sentence `explain_empty_catch` writes in an empty `catch` block (plan 28, T-67): it names what to describe, passes
# the comment rules of the Google set (capital, period, `//` form) and is never a `TODO`.
EMPTY_CATCH_SENTENCE: str = "// Describe why the error is ignored."

# Indentation step of a code comment when the file shows none (the Google guide indents by two spaces).
COMMENT_STEP: str = "  "

# Line breaks inside a comment token, kept by the split (`remove_jsdoc_tags`).
LINE_BREAKS: re.Pattern[str] = re.compile(r"(\r\n|\r|\n)")

# Tags of a JSDoc that tools read even when it documents no declaration (plan 28, T-73): a type cast, type
# definitions, compiler and JSX pragmas, a license.
TOOL_TAG_PATTERN: re.Pattern[str] = re.compile(r"@(?:type|typedef|callback|satisfies|template|import|enum|overload|license|preserve|jsx\w*|ts-[\w-]+)\b")

# Characters a boxed comment draws its left and right borders with (plan 28, T-72).
BORDER_CHARACTERS: frozenset[str] = frozenset("*|#=+")

# Opening of a block comment drawn as a box (`/*****`): the lexer reads it as a JSDoc, `unbox_comment` as a box.
BOX_OPENING: str = "/***"

# A run of drawing characters inside the text of a comment: an ASCII diagram, which `unbox_comment` leaves alone.
DIAGRAM_PATTERN: re.Pattern[str] = re.compile(r"[-=+|_~#*/\\]{3,}|[+|].*[+|]")

# Value of `check` of `typescript:jsdoc` for license comments (`TSGOOGLE-S3`).
LICENSE_CHECK: str = "license_form"


def _analysed(context: FixContext) -> TypeScriptUnit:
    """
        Unit of the file of a fix context (a `FixContext` carries no unit for the files of an addon language). Never
        cached: a fix pass analyses the text it fixes.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    frontend: TypeScriptFrontend = TypeScriptFrontend()
    return frontend.analyse(context.source, frontend.hints((context.source,), {}))


def _line_starts(text: str) -> list[int]:
    """
        Offset of the first character of every line of a text (`\\n`, `\\r\\n` and `\\r` end a line).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[int]
            Offsets, the first line first.
    """
    starts: list[int] = [0]
    position: int = 0
    length: int = len(text)
    while position < length:
        char: str = text[position]
        if char == "\r" and position + 1 < length and text[position + 1] == "\n":
            position += 1
            starts.append(position + 1)
        elif char in "\r\n":
            starts.append(position + 1)
        position += 1
    return starts


def multi_line_text(block: JsdocBlock, indent: str, eol: str) -> str:
    """
        A JSDoc rewritten in the multi-line form: `/**` alone, ` * ` before every line of content (kept with its own
        indentation), `*/` alone; the empty first and last lines are dropped.

        Parameters
        ----------
        block : JsdocBlock
            The block.
        indent : str
            Leading whitespace of the comment's lines.
        eol : str
            Line break.

        Returns
        ----------
        str
            The new text of the token.
    """
    contents: list[str] = [line.content.rstrip() for line in block.lines]
    while contents and not contents[0].strip():
        contents.pop(0)
    while contents and not contents[-1].strip():
        contents.pop()
    lines: list[str] = ["/**"]
    lines += [f"{indent} * {content}" if content.strip() else f"{indent} *" for content in contents]
    lines.append(f"{indent} */")
    return eol.join(lines)


class JsdocLayout(Fixer):
    """
        Fix the layout of a JSDoc: the multi-line form for `jsdoc_multi_line_form`, the indentation of one wrapped tag
        line for `jsdoc_wrap_indent` and `fileoverview_wrap` (`typescript:comment_form`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `jsdoc_layout`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
        proof : str
            `tree`: the JSDoc compares by content.
    """

    kind = "jsdoc_layout"
    description = "Rewrite the layout of the JSDoc comment."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the JSDoc at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        parameters: Mapping[str, Any] = context.parameters
        check: str = str(parameters.get("check") or "")
        location: Any = context.diagnostic.location
        line: int = int(location.line)
        unit: TypeScriptUnit = _analysed(context)
        block: JsdocBlock | None = next((item for item in jsdoc_model(unit).blocks if item.token.line <= line <= item.token.end_line), None)
        if block is None or not block.terminated:
            return ()
        text: str = context.source.text
        if check == "jsdoc_multi_line_form":
            if block.single_line or block.multi_line_form or block.token.text.startswith(BOX_OPENING):
                return ()
            starts: list[int] = _line_starts(text)
            start: int = starts[block.token.line - 1]
            prefix: str = text[start:block.token.offset]
            indent: str = prefix if not prefix.strip() else prefix[:len(prefix) - len(prefix.lstrip(" \t"))]
            replacement: str = multi_line_text(block, indent, context.eol)
            return (Edit(block.token.offset, block.token.end_offset, replacement),) if replacement != block.token.text else ()
        if check not in ("jsdoc_wrap_indent", "fileoverview_wrap"):
            return ()
        wrap: Any = parameters.get("wrap_indent")
        issues: list[tuple[JsdocLine, int]] = wrap_issues(block, check, int(wrap) if wrap is not None else DEFAULT_WRAP_INDENT)
        for item, wanted in issues:
            if item.line != line:
                continue
            offset: int = _line_starts(text)[item.line - 1] + item.column - 1
            return (Edit(offset, offset + item.indent, " " * wanted),)
        return ()


def _line_start(text: str, offset: int) -> int:
    """
        Offset of the first character of the line that holds an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            The offset.

        Returns
        ----------
        int
            The start of its line.
    """
    return max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1


def _next_line(text: str, offset: int) -> int:
    """
        Offset just after the line break that ends the line holding an offset (the end of the text on the last line).

        Parameters
        ----------
        text : str
            The text.
        offset : int
            The offset.

        Returns
        ----------
        int
            The start of the next line.
    """
    position: int = offset
    length: int = len(text)
    while position < length and text[position] not in "\r\n":
        position += 1
    if text.startswith("\r\n", position):
        return position + 2
    return position + 1 if position < length else position


def _indent_before(text: str, offset: int) -> str | None:
    """
        Indentation of the line of an offset when only spaces and tabs come before the offset on its line.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            The offset.

        Returns
        ----------
        str | None
            The indentation, or None when code comes before the offset.
    """
    prefix: str = text[_line_start(text, offset):offset]
    return prefix if prefix.strip(" \t") == "" else None


def _removal(text: str, tokens: Sequence[TsToken], token: TsToken) -> Edit:
    """
        Edit that removes a comment: its whole lines when it stands alone on them, else the comment and the spaces
        that separate it from the code.

        Parameters
        ----------
        text : str
            The text.
        tokens : Sequence[TsToken]
            The token stream.
        token : TsToken
            The comment.

        Returns
        ----------
        Edit
            The edit.
    """
    if own_line(tokens, token):
        return Edit(_line_start(text, token.offset), _next_line(text, token.end_offset), "")
    start: int = token.offset
    end: int = token.end_offset
    while end < len(text) and text[end] in " \t":
        end += 1
    if end >= len(text) or text[end] in "\r\n":
        end = token.end_offset
        while start > 0 and text[start - 1] in " \t":
            start -= 1
    return Edit(start, end, "")


def _insert_above(text: str, anchor: TsToken, comment: str, indent: str, eol: str) -> Edit:
    """
        Edit that puts a new comment on its own line above the line of an anchor token, at its indentation. The edit
        spans the anchor token (rewritten as it is), so that two fixes that insert above the same token conflict and
        are applied in two passes instead of piling up.

        Parameters
        ----------
        text : str
            The text.
        anchor : TsToken
            The token the comment goes above (first on its line).
        comment : str
            The comment, without its indentation.
        indent : str
            Indentation of the anchor line.
        eol : str
            Line break.

        Returns
        ----------
        Edit
            The edit.
    """
    start: int = _line_start(text, anchor.offset)
    return Edit(start, anchor.end_offset, indent + comment + eol + text[start:anchor.end_offset])


def _apply(text: str, edits: Sequence[Edit]) -> str:
    """
        Text after non-overlapping edits.

        Parameters
        ----------
        text : str
            The text.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        str
            The new text.
    """
    result: str = text
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        result = result[:edit.start] + edit.replacement + result[edit.end:]
    return result


def _proven(context: FixContext, unit: TypeScriptUnit, edits: Sequence[Edit]) -> tuple[Edit, ...]:
    """
        The edits of a documentation fixer when the comments-only proof holds on the fixed text, else none (JCCS only
        checks the health of an unsafe fix: the fixer proves itself that only comments changed).

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    original: SourceFile = context.source
    fixed: str = _apply(original.text, edits)
    if fixed == original.text:
        return ()
    raw: bytes = (("\ufeff" if original.has_bom else "") + fixed).encode("utf-8", "surrogateescape")
    after: TypeScriptUnit = analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))
    return tuple(edits) if TypeScriptVerifier().comments_proof(unit, after) is None else ()


def _position(context: FixContext) -> tuple[int, int]:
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


def _comment_at(unit: TypeScriptUnit, line: int, column: int, kinds: frozenset[str] = frozenset({"comment"})) -> TsToken | None:
    """
        Comment token starting at a position.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        line : int
            1-based line.
        column : int
            1-based column.
        kinds : frozenset[str]
            Token kinds looked for.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    return next((token for token in unit.tokens if token.kind in kinds and token.line == line and token.column == column), None)


def jsdoc_text(lines: Sequence[str], indent: str, eol: str) -> str:
    """
        Text of a new JSDoc: the one-line form `/** text */` for one line of description, else the multi-line form
        (`TSGOOGLE-J5`): `/**` alone, ` * ` before every line (` *` for an empty one), `*/` alone. The first line has no
        indentation (it continues the line where the comment starts).

        Parameters
        ----------
        lines : Sequence[str]
            Content lines (description lines, then tag lines).
        indent : str
            Indentation of the comment.
        eol : str
            Line break.

        Returns
        ----------
        str
            The comment.
    """
    if len(lines) == 1 and not lines[0].startswith("@"):
        return f"/** {lines[0]} */"
    body: list[str] = [f"{indent} * {line}" if line.strip() else f"{indent} *" for line in lines]
    return eol.join(["/**", *body, f"{indent} */"])


def comment_lines(tokens: Sequence[TsToken], tags: bool = False) -> list[str] | None:
    """
        Text lines of a run of `//` comments or of one `/* */` comment: without the delimiters, the leading `*` of block
        lines and one space after them (deeper indentation is kept), trailing whitespace and empty first and last lines.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The comment tokens, in order.
        tags : bool
            Whether a line may start with `@` (in a JSDoc it would start a block tag).

        Returns
        ----------
        list[str] | None
            The lines, or None when there is no text or a line cannot go into a JSDoc (`*/`, or `@` when not allowed).
    """
    lines: list[str] = []
    for token in tokens:
        text: str = token.text
        if not token.block:
            body: str = text[2:]
            lines.append((body[1:] if body.startswith(" ") else body).rstrip())
            continue
        if not text.endswith("*/") or len(text) < 4:
            return None
        parts: list[str] = text[2:-2].replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for number, part in enumerate(parts):
            if number == 0:
                lines.append(part.strip())
                continue
            stripped: str = part.lstrip()
            if stripped.startswith("*"):
                stripped = stripped[1:]
                stripped = stripped[1:] if stripped.startswith(" ") else stripped
            lines.append(stripped.rstrip())
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or any("*/" in line for line in lines) or (not tags and any(line.lstrip().startswith("@") for line in lines)):
        return None
    return lines


def _continues(tokens: Sequence[TsToken], token: TsToken, other: TsToken | None, line: int) -> bool:
    """
        Whether a token continues the `//` comment of another line: a `//` comment on a given line, at the same column,
        alone on its line, not a tool pragma.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        token : TsToken
            The `//` comment being extended.
        other : TsToken | None
            The candidate.
        line : int
            The line the candidate must be on.

        Returns
        ----------
        bool
            True when it continues the comment.
    """
    return (other is not None and other.kind == "comment" and not other.block and other.line == line and other.column == token.column
            and own_line(tokens, other) and PRAGMA_PATTERN.match(other.text) is None)


def _line_run(tokens: Sequence[TsToken], token: TsToken) -> list[TsToken]:
    """
        A `//` comment with the `//` comments on the lines just above and below it, at the same column and alone on
        their lines (one comment written on several lines); a `/* */` comment alone.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        token : TsToken
            The comment.

        Returns
        ----------
        list[TsToken]
            The comments, in order.
    """
    run: list[TsToken] = [token]
    if token.block:
        return run
    while True:
        before: TsToken | None = previous_significant(tokens, run[0].index, LAYOUT_KINDS)
        if not _continues(tokens, token, before, run[0].line - 1):
            break
        run.insert(0, before)
    index: int = run[-1].index + 1
    while True:
        while index < len(tokens) and tokens[index].kind in LAYOUT_KINDS:
            index += 1
        after: TsToken | None = tokens[index] if index < len(tokens) else None
        if not _continues(tokens, token, after, run[-1].line + 1):
            break
        run.append(after)
        index += 1
    return run


def _comment_run_before(tokens: Sequence[TsToken], node: TsNode) -> list[TsToken]:
    """
        The implementation comment right above a declaration (`comment_before`: alone on its lines, no blank line, not a
        tool pragma), with the `//` lines above it that continue it.

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        node : TsNode
            The declaration (with its `export` and decorators).

        Returns
        ----------
        list[TsToken]
            The comments, in order (empty when there is none).
    """
    last: TsToken | None = comment_before(tokens, node)
    if last is None:
        return []
    return [item for item in _line_run(tokens, last) if item.offset <= last.offset]


def _anchor(tokens: Sequence[TsToken], first: TsToken) -> TsToken:
    """
        Token above which a JSDoc goes: the first token of the declaration, or the highest of the tool pragmas and
        comment directives on the lines right above it (`// eslint-disable-next-line`, `// @ts-ignore` apply to the
        next line and must stay next to the code).

        Parameters
        ----------
        tokens : Sequence[TsToken]
            The token stream.
        first : TsToken
            First token of the declaration (its decorators or `export` included).

        Returns
        ----------
        TsToken
            The anchor.
    """
    anchor: TsToken = first
    while True:
        before: TsToken | None = previous_significant(tokens, anchor.index, LAYOUT_KINDS)
        if before is None or before.kind not in ("comment", "directive") or before.end_line != anchor.line - 1 or not own_line(tokens, before):
            return anchor
        if before.kind == "comment" and PRAGMA_PATTERN.match(before.text) is None:
            return anchor
        anchor = before


def _function_of(node: TsNode) -> TsNode | None:
    """
        The function a declaration documents: the declaration itself, or the arrow function or function expression of
        a `const` with one declarator.

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        TsNode | None
            The function, or None.
    """
    if node.kind in FUNCTION_LIKE_KINDS:
        return node
    if node.kind == "variable_statement":
        declarators: list[TsNode] = [child for child in node.children if child.kind == "variable_declarator"]
        initializer: Any = declarators[0].fields.get("initializer") if len(declarators) == 1 else None
        if isinstance(initializer, TsNode) and initializer.kind in FUNCTION_INITIALIZER_KINDS:
            return initializer
    return None


def template_parameters(function: TsNode) -> list[tuple[str, str]]:
    """
        `@param` entries of a function template: one per parameter (not `this`), in order; a destructured parameter
        is named `root<n>` and its shorthand or renamed object properties follow it as `root<n>.<property>`.

        Parameters
        ----------
        function : TsNode
            A function-like node.

        Returns
        ----------
        list[tuple[str, str]]
            (name, placeholder text) of each entry.
    """
    entries: list[tuple[str, str]] = []
    destructured: int = 0
    for child in function.children:
        if child.kind != "parameter" or child.fields.get("this_parameter"):
            continue
        name: Any = child.fields.get("name")
        if isinstance(name, str) and name:
            entries.append((name, TEMPLATE_PARAMETER.format(name=name)))
            continue
        root: str = DESTRUCTURED_NAME.format(index=destructured)
        destructured += 1
        entries.append((root, TEMPLATE_DESTRUCTURED))
        pattern: TsNode | None = next((item for item in child.children if item.kind == "binding_pattern"), None)
        if pattern is None or pattern.fields.get("shape") != "object":
            continue
        for element in pattern.children:
            if element.kind != "binding_element" or element.fields.get("rest") or element.fields.get("computed") or element.fields.get("quoted"):
                continue
            key: Any = element.fields.get("property")
            property_name: Any = element.name if element.fields.get("shorthand") else (key.name if isinstance(key, TsNode) and key.kind == "identifier" else None)
            if isinstance(property_name, str) and property_name:
                entries.append((f"{root}.{property_name}", TEMPLATE_PARAMETER.format(name=property_name)))
    return entries


def _no_value(declared: TsNode, asynchronous: bool) -> bool:
    """
        Whether a declared return type gives no value: `void`, `undefined`, `never`, an `asserts` predicate, or
        `Promise<void>` (and the like) of an async function.

        Parameters
        ----------
        declared : TsNode
            The return type.
        asynchronous : bool
            Whether the function is async.

        Returns
        ----------
        bool
            True when no value is returned.
    """
    if declared.kind == "keyword_type":
        return declared.fields.get("keyword") in NO_VALUE_TYPES
    if declared.kind == "type_predicate":
        return bool(declared.fields.get("asserts"))
    if asynchronous and declared.kind == "type_reference" and declared.fields.get("name") == "Promise":
        arguments: Any = declared.fields.get("type_arguments") or ()
        return len(arguments) == 1 and isinstance(arguments[0], TsNode) and _no_value(arguments[0], False)
    return False


def _returns_in(node: TsNode) -> bool:
    """
        Whether a function body has a `return` with a value (nested functions and classes left out).

        Parameters
        ----------
        node : TsNode
            The body or a node in it.

        Returns
        ----------
        bool
            True when one is found.
    """
    for child in node.children:
        if child.kind == "return" and isinstance(child.fields.get("argument"), TsNode):
            return True
        if child.kind not in OWN_SCOPE_KINDS and _returns_in(child):
            return True
    return False


def returns_value(function: TsNode) -> bool:
    """
        Whether a template documents a returned value (`@return`): a declared return type that gives a value, else a
        generator, a concise arrow body or a `return` with a value. Constructors and functions that return nothing get
        no `@return`: Google `#jsdoc-type-annotations` asks to leave out what adds no information.

        Parameters
        ----------
        function : TsNode
            A function-like node.

        Returns
        ----------
        bool
            True when the template has `@return`.
    """
    if function.kind == "constructor":
        return False
    declared: Any = function.fields.get("return_type")
    if isinstance(declared, TsNode):
        return not _no_value(declared, bool(function.fields.get("async")))
    if function.fields.get("generator"):
        return True
    body: Any = function.fields.get("body")
    if not isinstance(body, TsNode):
        return False
    if function.kind == "arrow_function" and body.kind != "block":
        return True
    return _returns_in(body)


def template_lines(node: TsNode, description: Sequence[str] | None = None) -> list[str]:
    """
        Content lines of the JSDoc template of a declaration: the description (the placeholder when none is given),
        then for a function-like declaration one `@param` per parameter and `@return` when it returns a value. Tags
        carry no type (`TSGOOGLE-J16`) and no keyword tag (`TSGOOGLE-J17`); a class gets a description only (its
        parameter properties are documented on its constructor, `TSGOOGLE-J15`).

        Parameters
        ----------
        node : TsNode
            The declaration.
        description : Sequence[str] | None
            Description lines to use, or None for the placeholder.

        Returns
        ----------
        list[str]
            The lines.
    """
    lines: list[str] = list(description) if description else [_placeholder(node)]
    function: TsNode | None = _function_of(node)
    if function is None:
        return lines
    lines += [f"@param {name} {text}" for name, text in template_parameters(function)]
    if returns_value(function):
        lines.append(f"@return {TEMPLATE_RETURN}")
    return lines


def _placeholder(node: TsNode) -> str:
    """
        Description placeholder of a declaration.

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        str
            The placeholder.
    """
    names: list[str] = [node.name] if node.name else []
    if node.kind == "variable_statement":
        names = [child.name for child in node.children if child.kind == "variable_declarator" and child.name]
    if not names:
        return TEMPLATE_DEFAULT_DESCRIPTION
    return TEMPLATE_DESCRIPTION.format(names=", ".join(f"`{name}`" for name in names))


def _declarators(node: TsNode) -> int:
    """
        Number of declarators of a variable statement (0 for another declaration). One JSDoc cannot document several
        declarators: `TSGOOGLE-V4` splits them first, then each one gets its template.

        Parameters
        ----------
        node : TsNode
            The declaration.

        Returns
        ----------
        int
            The count.
    """
    return sum(1 for child in node.children if child.kind == "variable_declarator") if node.kind == "variable_statement" else 0


class JsdocTemplate(Fixer):
    """
        Insert a JSDoc template above an exported declaration that has none (`typescript:preceding_comment` with
        `require = jsdoc`, `TSGOOGLE-J11`). Unsafe: it writes documentation a human completes.
        (Fixer)

        Attributes
        ----------
        kind : str
            `jsdoc_template`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "jsdoc_template"
    description = "Insert a JSDoc template above the export."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that document the declaration at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        node: TsNode | None = next((item for item in top_level_declarations(unit.tree) if name_node(item).line == line and name_node(item).column == column), None)
        if node is None or node.first is None or jsdoc_model(unit).docs_of(node) or _declarators(node) > 1:
            return ()
        outer: TsNode = node.parent if node.parent is not None and node.parent.kind == "export_declaration" else node
        if outer.first is None:
            return ()
        tokens: tuple[TsToken, ...] = unit.tokens
        text: str = context.source.text
        run: list[TsToken] = _comment_run_before(tokens, outer)
        description: list[str] | None = comment_lines(run) if run and not any(LICENSE_PATTERN.search(item.text) for item in run) else None
        if description is not None:
            indent: str | None = _indent_before(text, run[0].offset)
            if indent is None:
                return ()
            edit: Edit = Edit(run[0].offset, run[-1].end_offset, jsdoc_text(template_lines(node, description), indent, context.eol))
            return _proven(context, unit, (edit,))
        anchor: TsToken = _anchor(tokens, outer.first)
        indent = _indent_before(text, anchor.offset)
        if indent is None:
            return ()
        return _proven(context, unit, (_insert_above(text, anchor, jsdoc_text(template_lines(node), indent, context.eol), indent, context.eol),))


class CommentToJsdoc(Fixer):
    """
        Turn a `//` or `/* */` comment into a JSDoc: the comment before a declaration (`typescript:preceding_comment`
        with `forbid_style`, `TSCORE-C1`), or a license comment at the top of the file into a `@license` JSDoc
        (`typescript:jsdoc` with `check = license_form`, `TSGOOGLE-S3`), whose wrapped lines are indented by four
        spaces (`TSGOOGLE-J10`). Unsafe: tools read a JSDoc and not a comment.
        (Fixer)

        Attributes
        ----------
        kind : str
            `comment_to_jsdoc`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "comment_to_jsdoc"
    description = "Rewrite the comment as a JSDoc comment."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the comment at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        token: TsToken | None = _comment_at(unit, line, column)
        tokens: tuple[TsToken, ...] = unit.tokens
        if token is None or not own_line(tokens, token) or PRAGMA_PATTERN.match(token.text) is not None:
            return ()
        license_form: bool = str(context.parameters.get("check") or "") == LICENSE_CHECK
        run: list[TsToken] = _line_run(tokens, token)
        if not license_form and any(LICENSE_PATTERN.search(item.text) for item in run):
            return ()
        lines: list[str] | None = comment_lines(run, tags=license_form)
        if lines is None:
            return ()
        if license_form:
            if any(item.lstrip().startswith("@") for item in lines[1:]):
                return ()
            first: str = lines[0] if lines[0].startswith(LICENSE_TAGS) else f"{LICENSE_TAGS[0]} {lines[0]}"
            lines = [first, *(" " * DEFAULT_WRAP_INDENT + item if item.strip() else "" for item in lines[1:])]
        text: str = context.source.text
        indent: str | None = _indent_before(text, run[0].offset)
        if indent is None:
            return ()
        return _proven(context, unit, (Edit(run[0].offset, run[-1].end_offset, jsdoc_text(lines, indent, context.eol)),))


class LineComments(Fixer):
    """
        Rewrite a `/* */` comment as `//` comments at the same place (`TSGOOGLE-J3`, `TSGOOGLE-J1`): a block comment on
        its own lines becomes `//` lines at the same indentation, a one-line block comment that ends a line of code
        becomes one `//` comment (plan 28, T-77), and a JSDoc that documents nothing becomes `//` lines (plan 28,
        T-73). Left alone: tool pragmas, `/*!` comments, license comments (`TSGOOGLE-S3` wants them in a JSDoc),
        parameter-name comments (`TSGOOGLE-J19`), a JSDoc that shares a line with code, and a JSDoc that tools read
        (`@type` casts, `@typedef`, `@ts-...`, `@jsx...` pragmas, `@license`). Unsafe: comments change; proven by
        `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `line_comments`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "line_comments"
    description = "Rewrite the block comment (or the JSDoc that documents nothing) as // line comments."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the block comment at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        token: TsToken | None = _comment_at(unit, line, column, frozenset({"comment", "jsdoc"}))
        if token is None or not token.block or token.text.startswith("/*!") or PRAGMA_PATTERN.match(token.text) is not None or LICENSE_PATTERN.search(token.text) is not None:
            return ()
        if token.kind == "jsdoc":
            return self._jsdoc(context, unit, token)
        if not own_line(unit.tokens, token):
            if not trailing_block(unit.tokens, token):
                return ()
            body: str = token.text[2:-2].strip()
            return _proven(context, unit, (Edit(token.offset, token.end_offset, f"// {body}"),)) if body else ()
        lines: list[str] | None = comment_lines((token,), tags=True)
        indent: str | None = _indent_before(context.source.text, token.offset)
        if lines is None or indent is None:
            return ()
        replacement: str = (context.eol + indent).join(f"// {item}" if item.strip() else "//" for item in lines)
        return _proven(context, unit, (Edit(token.offset, token.end_offset, replacement),))

    @staticmethod
    def _jsdoc(context: FixContext, unit: TypeScriptUnit, token: TsToken) -> tuple[Edit, ...]:
        """
            Edit of a JSDoc that documents nothing (plan 28, T-73): its content lines as `//` lines.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                Its unit.
            token : TsToken
                The JSDoc token.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        block: JsdocBlock | None = jsdoc_model(unit).block_of(token)
        indent: str | None = _indent_before(context.source.text, token.offset)
        if block is None or not block.terminated or indent is None or not own_line(unit.tokens, token) or TOOL_TAG_PATTERN.search(token.text) is not None:
            return ()
        contents: list[str] = [item.content.rstrip() for item in block.lines]
        while contents and not contents[0].strip():
            contents.pop(0)
        while contents and not contents[-1].strip():
            contents.pop()
        if not contents:
            return ()
        replacement: str = (context.eol + indent).join(f"// {item}" if item.strip() else "//" for item in contents)
        return _proven(context, unit, (Edit(token.offset, token.end_offset, replacement),))


class RemoveJsdocTypes(Fixer):
    """
        Remove the `{type}` of a `@param` or `@return` tag (`typescript:jsdoc` with `check = no_types`,
        `TSGOOGLE-J16`); the name and the description stay. A type that spans several lines is left alone. Unsafe: the
        comment changes.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_jsdoc_types`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_jsdoc_types"
    description = "Remove the type from the JSDoc tag."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the tag at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        block: JsdocBlock | None = next((item for item in jsdoc_model(unit).blocks if item.token.line <= line <= item.token.end_line), None)
        if block is None or not any(tag.line == line and tag.column == column and tag.type is not None and tag.type_closed for tag in block.tags):
            return ()
        text: str = context.source.text
        at: int = _line_starts(text)[line - 1] + column - 1
        opening: int = text.find("{", at, block.token.end_offset)
        if opening < 0:
            return ()
        depth: int = 0
        closing: int = -1
        for position in range(opening, block.token.end_offset):
            character: str = text[position]
            if character in "\r\n":
                return ()
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    closing = position
                    break
        if closing < 0:
            return ()
        start: int = opening
        end: int = closing + 1
        while end < len(text) and text[end] in " \t":
            end += 1
        if end >= len(text) or text[end] in "\r\n" or text.startswith("*/", end):
            end = closing + 1
            while start > at and text[start - 1] in " \t":
                start -= 1
        return _proven(context, unit, (Edit(start, end, ""),))


def _with_lines(block: JsdocBlock, extra: Sequence[str], after: int | None, indent: str, eol: str) -> str:
    """
        A JSDoc rewritten in the multi-line form with lines added after one of its lines (or at its end).

        Parameters
        ----------
        block : JsdocBlock
            The block.
        extra : Sequence[str]
            Content lines to add.
        after : int | None
            `JsdocLine.number` of the line they follow (None: at the end).
        indent : str
            Indentation of the comment.
        eol : str
            Line break.

        Returns
        ----------
        str
            The new text of the token.
    """
    entries: list[tuple[int, str]] = [(line.number, line.content.rstrip()) for line in block.lines]
    while entries and not entries[0][1].strip():
        entries.pop(0)
    while entries and not entries[-1][1].strip():
        entries.pop()
    contents: list[str] = [content for _, content in entries]
    position: int = next((index + 1 for index, (number, _) in enumerate(entries) if number == after), len(contents))
    contents[position:position] = list(extra)
    lines: list[str] = ["/**", *(f"{indent} * {content}" if content.strip() else f"{indent} *" for content in contents), f"{indent} */"]
    return eol.join(lines)


class ParameterPropertyDoc(Fixer):
    """
        Move the comment of a parameter property into an `@param` tag (`typescript:jsdoc` with
        `check = parameter_properties`, `TSGOOGLE-J15`): into the JSDoc of the constructor, or of the class when it
        already documents parameters with `@param`, or into a new constructor JSDoc. Wrapped lines are indented by four
        spaces (`TSGOOGLE-J10`). Nothing is done when the parameter is already documented. Unsafe: comments move.
        (Fixer)

        Attributes
        ----------
        kind : str
            `parameter_property_doc`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "parameter_property_doc"
    description = "Move the parameter comment into an @param tag."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that move the comment at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        model: JsdocModel = jsdoc_model(unit)
        tokens: tuple[TsToken, ...] = unit.tokens
        found: tuple[TsNode, TsNode, TsToken] | None = None
        for constructor in unit.nodes("constructor"):
            for parameter in constructor.children:
                if parameter.kind != "parameter" or not parameter.fields.get("property_modifiers") or parameter.first is None:
                    continue
                docs: tuple[JsdocBlock, ...] = model.docs_of(parameter)
                comment: TsToken | None = docs[-1].token if docs else previous_significant(tokens, parameter.first.index, LAYOUT_KINDS)
                if comment is not None and comment.kind in ("comment", "jsdoc") and comment.line == line and comment.column == column:
                    found = (constructor, parameter, comment)
        if found is None:
            return ()
        constructor, parameter, comment = found
        name: Any = parameter.fields.get("name")
        if not isinstance(name, str) or PRAGMA_PATTERN.match(comment.text) is not None:
            return ()
        run: list[TsToken] = [comment] if comment.kind == "jsdoc" else [item for item in _line_run(tokens, comment) if item.offset <= comment.offset]
        lines: list[str] | None = list(jsdoc_content(comment.text)) if comment.kind == "jsdoc" else comment_lines(run)
        lines = [item for item in lines or () if item.strip()]
        if not lines or any(item.lstrip().startswith("@") or "*/" in item for item in lines):
            return ()
        tag: list[str] = [f"@param {name} {lines[0].strip()}", *(" " * DEFAULT_WRAP_INDENT + item.strip() for item in lines[1:])]
        owner: TsNode | None = constructor.parent
        own: tuple[JsdocBlock, ...] = model.docs_of(constructor)
        classes: tuple[JsdocBlock, ...] = model.docs_of(owner) if owner is not None else ()
        if any(item.parameter == name for block in (*own, *classes) for item in block.tags if item.name in PARAMETER_TAG_NAMES):
            return ()
        target: JsdocBlock | None = own[-1] if own else None
        if target is None and classes and any(item.name in PARAMETER_TAG_NAMES for item in classes[-1].tags):
            target = classes[-1]
        text: str = context.source.text
        edits: list[Edit] = [_removal(text, tokens, item) for item in run]
        if target is not None:
            indent: str | None = _indent_before(text, target.token.offset)
            if indent is None or not target.terminated:
                return ()
            parameters: list[Any] = [item for item in target.tags if item.name in PARAMETER_TAG_NAMES]
            after: int | None = None
            if parameters:
                last: Any = parameters[-1]
                after = last.continuations[-1].number if last.continuations else last.first.number
            edits.append(Edit(target.token.offset, target.token.end_offset, _with_lines(target, tag, after, indent, context.eol)))
        else:
            if constructor.first is None:
                return ()
            anchor: TsToken = _anchor(tokens, constructor.first)
            indent = _indent_before(text, anchor.offset)
            if indent is None:
                return ()
            edits.append(_insert_above(text, anchor, jsdoc_text(tag, indent, context.eol), indent, context.eol))
        if any(first.start < second.end and second.start < first.end for first in edits for second in edits if first is not second):
            return ()
        return _proven(context, unit, edits)


class JsdocBeforeDecorators(Fixer):
    """
        Move a JSDoc from between the decorators and the declaration to above the decorators, at their indentation
        (`typescript:jsdoc` with `check = before_decorators`, `TSGOOGLE-J20`). Unsafe: the comment moves.
        (Fixer)

        Attributes
        ----------
        kind : str
            `jsdoc_before_decorators`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "jsdoc_before_decorators"
    description = "Move the JSDoc above the decorators."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that move the JSDoc at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        block: JsdocBlock | None = next((item for item in jsdoc_model(unit).blocks if item.token.line == line and item.token.column == column), None)
        if block is None or block.position != AFTER_DECORATORS or block.target is None or not block.terminated:
            return ()
        declaration: TsNode = block.target
        outer: TsNode = declaration.parent if declaration.parent is not None and declaration.parent.kind == "export_declaration" else declaration
        if outer.first is None or outer.first.offset >= block.token.offset:
            return ()
        tokens: tuple[TsToken, ...] = unit.tokens
        text: str = context.source.text
        anchor: TsToken = _anchor(tokens, outer.first)
        indent: str | None = _indent_before(text, anchor.offset)
        if indent is None:
            return ()
        moved: str = block.token.text if block.single_line else multi_line_text(block, indent, context.eol)
        return _proven(context, unit, (_insert_above(text, anchor, moved, indent, context.eol), _removal(text, tokens, block.token)))


# Fixer instances of this family: safe ones first.
def _indent_of(text: str, offset: int) -> str:
    """
        Leading spaces and tabs of the line that holds an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            The offset.

        Returns
        ----------
        str
            The indentation.
    """
    start: int = _line_start(text, offset)
    end: int = start
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[start:end]


def comment_in_block(text: str, opening: TsToken, closing: TsToken, sentence: str, step: str, eol: str) -> Edit:
    """
        Code comment template base (plan 28, TS8): edit that rewrites an empty block as a block holding one own-line
        comment, indented one step deeper than the line of the closing brace (or of the opening brace when the block
        is on one line), the closing brace on its own line at that line's indentation.

        Parameters
        ----------
        text : str
            Text of the file.
        opening : TsToken
            The `{` of the block.
        closing : TsToken
            Its `}`.
        sentence : str
            The comment, with its `//`.
        step : str
            One indentation step.
        eol : str
            Line break.

        Returns
        ----------
        Edit
            The edit (from the `{` to the `}` included).
    """
    base: str = _indent_of(text, closing.offset if _indent_before(text, closing.offset) is not None else opening.offset)
    return Edit(opening.offset, closing.end_offset, "{" + eol + base + step + sentence + eol + base + "}")


def _block_step(text: str, block: Any) -> str:
    """
        Indentation step a block of the file shows: the indentation of its first statement on its own line minus the
        indentation of the line of its `{`; `COMMENT_STEP` when the block shows none.

        Parameters
        ----------
        text : str
            Text of the file.
        block : Any
            A `block` node (or None).

        Returns
        ----------
        str
            The step.
    """
    if not isinstance(block, TsNode) or block.first is None:
        return COMMENT_STEP
    statements: list[TsNode] = [child for child in block.children if child.kind not in ("comment", "jsdoc", "directive")]
    if not statements:
        return COMMENT_STEP
    inner: str | None = _indent_before(text, statements[0].start_offset)
    outer: str = _indent_of(text, block.first.offset)
    if inner is None or not inner.startswith(outer) or len(inner) == len(outer):
        return COMMENT_STEP
    return inner[len(outer):]


class ExplainEmptyCatch(Fixer):
    """
        Write `// Describe why the error is ignored.` in an empty `catch` block (`TSGOOGLE-K14`; plan 28, T-67), one
        step deeper than the block's closing line (the step the `try` block shows, else two spaces), never a `TODO`.
        Refused for a block that holds anything, comments included. Unsafe: it writes a comment a human must complete;
        proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explain_empty_catch`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "explain_empty_catch"
    description = "Write a comment in the empty catch block to explain why the error is ignored."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the empty catch block at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        text: str = context.source.text
        for node in unit.nodes("catch"):
            if (node.line, node.column) != (line, column):
                continue
            body: Any = node.fields.get("body")
            opening: Any = body.fields.get("open") if isinstance(body, TsNode) else None
            closing: Any = body.fields.get("close") if isinstance(body, TsNode) else None
            if not isinstance(opening, TsToken) or not isinstance(closing, TsToken) or closing.text != "}":
                return ()
            if any(token.kind not in LAYOUT_KINDS for token in unit.tokens[opening.index + 1:closing.index]):
                return ()
            statement: Any = node.parent
            step: str = _block_step(text, statement.fields.get("block") if isinstance(statement, TsNode) else None)
            return _proven(context, unit, (comment_in_block(text, opening, closing, EMPTY_CATCH_SENTENCE, step, context.eol),))
        return ()


class RemoveJsdocTags(Fixer):
    """
        Remove a JSDoc tag that repeats a TypeScript keyword (`TSGOOGLE-J17`; plan 28, T-68): its line in a multi-line
        JSDoc (with a blank line it leaves at the end), the tag on the first or last line of the block, and the whole
        JSDoc when nothing else is left (`/** @private */`). Refused for a tag with text after it (other than its
        `{type}`) or continuation lines, and a tag that shares its line with other text. Unsafe: the comment changes;
        proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_jsdoc_tags`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_jsdoc_tags"
    description = "Remove the JSDoc tag that repeats a TypeScript keyword."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the tag at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        block: JsdocBlock | None = next((item for item in jsdoc_model(unit).blocks if item.token.line <= line <= item.token.end_line), None)
        tag: Any = next((item for item in block.tags if item.line == line and item.column == column), None) if block is not None else None
        if block is None or tag is None or tag.continuations or tag.text.strip():
            return ()
        written: str = tag.first.text
        alone: str = written[len(tag.name) + 1:].strip() if written.startswith(f"@{tag.name}") else written
        if tag.type is not None:
            alone = alone.replace("{" + tag.type + "}", "", 1).strip()
        if alone:
            return ()
        number: int = tag.first.number
        token: TsToken = block.token
        if not any(item.text for item in block.lines if item.number != number):
            return _proven(context, unit, (_removal(context.source.text, unit.tokens, token),))
        parts: list[str] = LINE_BREAKS.split(token.text)
        last: int = len(parts) // 2
        if number == 0:
            parts[0] = "/**"
        elif number == last:
            raw: str = parts[2 * number]
            parts[2 * number] = raw[:len(raw) - len(raw.lstrip(" \t"))] + "*/"
        else:
            del parts[2 * number:2 * number + 2]
            previous: JsdocLine = block.lines[number - 1]
            if number - 1 > 0 and not previous.text and not any(item.text for item in block.lines if item.number > number):
                del parts[2 * (number - 1):2 * number]
        return _proven(context, unit, (Edit(token.offset, token.end_offset, "".join(parts)),))


def _offset(context: FixContext, line: int, column: int) -> int:
    """
        Character offset of a 1-based line and column of the file of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        int
            The offset.
    """
    return context.source.line(line).start + column - 1


def _block_at(unit: TypeScriptUnit, line: int) -> JsdocBlock | None:
    """
        The JSDoc block whose lines hold a line of the file.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        line : int
            1-based line.

        Returns
        ----------
        JsdocBlock | None
            The block, or None.
    """
    return next((item for item in jsdoc_model(unit).blocks if item.token.line <= line <= item.token.end_line), None)


def split_tag_lines(block: JsdocBlock) -> list[str] | None:
    """
        Content lines of a JSDoc with every block tag at the start of its own line (`TSGOOGLE-J9`, plan 28 T-69): a tag
        after text on a line starts a new line, an indented tag loses its indentation. Inline tags (`{@link}`), `@`
        inside code spans and fenced code, and the lines of `@example` are left alone (the detection of
        `TsJsdoc._tag_lines`).

        Parameters
        ----------
        block : JsdocBlock
            The block.

        Returns
        ----------
        list[str] | None
            The content lines (empty first and last lines dropped), or None when no tag moves.
    """
    fenced: frozenset[int] = _fenced_lines(block.lines)
    example_lines: set[int] = set()
    indented: set[int] = set()
    for tag in block.tags:
        if tag.name in FREE_LAYOUT_TAGS:
            example_lines.update(line.number for line in tag.continuations)
        elif tag.first.indent > 0 and tag.first.number not in fenced and not block.single_line and tag.first.number > 0:
            indented.add(tag.first.number)
    contents: list[str] = []
    changed: bool = False
    for line in block.lines:
        content: str = line.content.rstrip()
        if line.number in fenced or line.number in example_lines:
            contents.append(content)
            continue
        if line.number in indented:
            content = content.lstrip(" \t")
            changed = True
        masked: str = CODE_SPAN_PATTERN.sub(lambda match: " " * len(match.group(0)), content)
        cuts: list[int] = []
        for match in INNER_TAG_PATTERN.finditer(masked):
            name: str = match.group(1)
            if name not in KNOWN_BLOCK_TAGS or masked[:match.start()].strip() == "" or "{" in masked[:match.start()].rsplit("}", 1)[-1]:
                continue
            cuts.append(match.start())
        start: int = 0
        for cut in cuts:
            contents.append(content[start:cut].rstrip())
            start = cut
            changed = True
        contents.append(content[start:])
    while contents and not contents[0].strip():
        contents.pop(0)
    while contents and not contents[-1].strip():
        contents.pop()
    return contents if changed and contents else None


class SplitJsdocTags(Fixer):
    """
        Put every block tag of a JSDoc at the start of its own line (`TSGOOGLE-J9`, plan 28 T-69); a single-line JSDoc
        becomes multi-line (`TSGOOGLE-J5` form). Inline tags and `@` inside code spans are not block tags. Unsafe: the
        comment changes; proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `split_jsdoc_tags`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "split_jsdoc_tags"
    description = "Put every JSDoc block tag at the start of its own line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the JSDoc of the tag at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, _ = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        block: JsdocBlock | None = _block_at(unit, line)
        if block is None or not block.terminated:
            return ()
        indent: str | None = _indent_before(context.source.text, block.token.offset)
        contents: list[str] | None = split_tag_lines(block)
        if indent is None or contents is None:
            return ()
        lines: list[str] = ["/**", *(f"{indent} * {item}" if item.strip() else f"{indent} *" for item in contents), f"{indent} */"]
        return _proven(context, unit, (Edit(block.token.offset, block.token.end_offset, context.eol.join(lines)),))


class ThirdPerson(Fixer):
    """
        Conjugate the first word of the description of a function JSDoc in the third person (`TSGOOGLE-J14`, plan 28
        T-70): `Return` becomes `Returns`, `Apply` `Applies`, `Push` `Pushes`, only for a base-form verb of the fixed
        list of the check (`IMPERATIVE_VERBS`). `@param` descriptions are never touched. A review item fix: the
        detection is a heuristic. Unsafe: the comment changes; proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `third_person`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "third_person"
    description = "Write the first verb of the description in the third person."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the verb at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        block: JsdocBlock | None = _block_at(unit, line)
        if block is None or not block.description_lines:
            return ()
        first: JsdocLine = block.description_lines[0]
        if first.line != line or first.column + first.indent != column:
            return ()
        word: str = re.split(r"[^A-Za-z]", first.text, maxsplit=1)[0]
        if word.lower() not in IMPERATIVE_VERBS:
            return ()
        start: int = _offset(context, line, column)
        if context.source.text[start:start + len(word)] != word:
            return ()
        return _proven(context, unit, (Edit(start, start + len(word), _third_person(word)),))


class ParameterNameComment(Fixer):
    """
        Write a parameter-name comment of a call argument in the Google form (`TSGOOGLE-J19`, plan 28 T-71):
        `/* name */ v` becomes `/* name= */ v`, and the legacy `v /* name */` (or `v /* name= */`) becomes
        `/* name= */ v`. The check reports the legacy form only when the file does not use it for all its comments.
        Only comments that hold one identifier are parameter-name comments. Unsafe: comments change; proven by
        `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `parameter_name_comment`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "parameter_name_comment"
    description = "Write the parameter-name comment before the value, as /* name= */."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the comment at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        token: TsToken | None = _comment_at(unit, line, column)
        match: re.Match[str] | None = CALL_COMMENT_PATTERN.match(token.text) if token is not None else None
        if token is None or match is None:
            return ()
        wanted: str = f"/* {match.group(1)}= */"
        before: TsToken | None = previous_significant(unit.tokens, token.index)
        if before is not None and before.text in ("(", ","):
            return _proven(context, unit, (Edit(token.offset, token.end_offset, wanted),))
        argument: TsNode | None = None
        for call in unit.nodes("call", "new_expression"):
            for item in call.fields.get("arguments") or ():
                if isinstance(item, TsNode) and item.end_offset <= token.offset and (argument is None or item.end_offset > argument.end_offset) \
                        and call.start_offset <= token.offset < call.end_offset:
                    argument = item
        after: TsToken | None = next_significant(unit.tokens, token.index)
        if argument is None or after is None or after.text not in (",", ")") or context.source.text[argument.end_offset:token.offset].strip():
            return ()
        edits: tuple[Edit, ...] = (Edit(argument.start_offset, argument.start_offset, wanted + " "), Edit(argument.end_offset, token.end_offset, ""))
        return _proven(context, unit, edits)


def _border_stripped(line: str) -> str | None:
    """
        A line of a boxed comment without its border: None for a row made of drawing characters only, else the text
        between the leading and trailing drawing characters.

        Parameters
        ----------
        line : str
            The line, without the comment delimiters.

        Returns
        ----------
        str
            The text.
    """
    stripped: str = line.strip()
    if not stripped or (len(stripped) >= BOX_MIN_LENGTH and set(stripped) <= BOX_CHARACTERS):
        return None
    start: int = 0
    end: int = len(stripped)
    while start < end and stripped[start] in BORDER_CHARACTERS:
        start += 1
    while end > start and stripped[end - 1] in BORDER_CHARACTERS:
        end -= 1
    return stripped[start:end].strip()


class UnboxComment(Fixer):
    """
        Remove the boxes and the separator rows drawn with characters around a comment (`TSGOOGLE-J4`, plan 28 T-72):
        a `//` row made of drawing characters is removed, and a boxed `/* */` comment becomes `//` lines that keep its
        text without the border characters (`/*****` opens a box, not a JSDoc). Skipped: license headers (`TSGOOGLE-S3`),
        other JSDoc (a Markdown rule there is content), and ASCII diagrams (a text line that still holds a run of drawing characters). A review item fix: the
        detection is a heuristic. Unsafe: comments change; proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `unbox_comment`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "unbox_comment"
    description = "Remove the box drawn with characters around the comment."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the comment at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        token: TsToken | None = _comment_at(unit, line, column, frozenset({"comment", "jsdoc"}))
        text: str = context.source.text
        if token is None or token.text.startswith("/*!") or LICENSE_PATTERN.search(token.text) is not None or (token.kind == "jsdoc" and not token.text.startswith(BOX_OPENING)):
            return ()
        if not token.block:
            run: list[TsToken] = _line_run(unit.tokens, token)
            if any(LICENSE_PATTERN.search(item.text) or (_border_stripped(item.text[2:]) is not None and DIAGRAM_PATTERN.search(item.text[2:].strip()))
                   for item in run):
                return ()
            return _proven(context, unit, (_removal(text, unit.tokens, token),))
        if not token.text.endswith("*/") or not own_line(unit.tokens, token):
            return ()
        indent: str | None = _indent_before(text, token.offset)
        kept: list[str] = []
        for part in token.text[2:-2].replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            cleaned: str | None = _border_stripped(part)
            if cleaned is None:
                continue
            if DIAGRAM_PATTERN.search(cleaned):
                return ()
            kept.append(cleaned)
        while kept and not kept[0]:
            kept.pop(0)
        while kept and not kept[-1]:
            kept.pop()
        if indent is None or not kept:
            return ()
        replacement: str = (context.eol + indent).join(f"// {item}" if item else "//" for item in kept)
        return _proven(context, unit, (Edit(token.offset, token.end_offset, replacement),))


# ---------------------------------------------------------------------------
# Plan 28, milestone M6
# ---------------------------------------------------------------------------

# A JSDoc line prefix: leading whitespace, the `*` and one space (the first line has `/**` instead).
JSDOC_PREFIX: re.Pattern[str] = re.compile(r"^([ \t]*\*[ \t]?)")

# A numbered list item, which `markdown_list` leaves alone (plan 28, T-75).
NUMBERED_ITEM: re.Pattern[str] = re.compile(r"^\d+[.)]\s")

# A Markdown bullet item.
BULLET_ITEM: re.Pattern[str] = re.compile(r"^[-*+]\s")

# Marker `markdown_list` writes before a plain list line.
LIST_MARKER: str = "- "

# Sentence `explain_escape` writes after a string holding one non-printable escape (plan 28, T-76): it names the
# character and what to describe, and is never a `TODO`.
ESCAPE_SENTENCE: str = "// {characters}: describe why this character is needed."

# Sentence for several non-printable escapes on one line (they share one comment).
ESCAPES_SENTENCE: str = "// {characters}: describe why these characters are needed."

# Spaces between the code and a trailing comment `explain_escape` writes.
TRAILING_GAP: str = "  "


def _tag_name_edit(token: TsToken, tag: Any, name: str) -> Edit | None:
    """
        Edit that rewrites the parameter name of a `@param` tag in its JSDoc token (`{type}` and `[name]` kept).

        Parameters
        ----------
        token : TsToken
            The JSDoc token.
        tag : Any
            The tag (`JsdocTag`).
        name : str
            The new name.

        Returns
        ----------
        Edit | None
            The edit of the whole token, or None when the name is not found on the line of the tag.
    """
    lines: list[str] = LINE_BREAKS.split(token.text)
    position: int = 2 * tag.first.number
    if position >= len(lines) or not lines[position].lstrip(" \t*/").startswith(f"@{tag.name}"):
        return None
    pattern: re.Pattern[str] = re.compile(r"(@" + re.escape(tag.name) + r"\s+(?:\{[^}]*\}\s*)?\[?)" + re.escape(str(tag.parameter)) + r"(?![\w$])")
    rewritten: str = pattern.sub(lambda match: match.group(1) + name, lines[position], count=1)
    if rewritten == lines[position]:
        return None
    lines[position] = rewritten
    return Edit(token.offset, token.end_offset, "".join(lines))


class FixParamNames(Fixer):
    """
        Rename a `@param` tag that names no parameter of the documented function (`TSGOOGLE-J6`; plan 28, T-74) when
        exactly one tag is wrong and exactly one parameter is undocumented: the tag then names that parameter (its
        `{type}`, `[optional]` form and description kept). Refused for several mismatches, a destructured parameter
        (the names cannot be listed), a dotted name, and the other malformed forms (a missing `}` or `*/`). Unsafe:
        the description may not fit the parameter; proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_param_names`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "fix_param_names"
    description = "Write the name of the undocumented parameter in the @param tag that names no parameter."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the tag at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        for block in jsdoc_model(unit).blocks:
            tag: Any = next((item for item in block.tags if (item.line, item.column) == (line, column) and item.name in PARAMETER_TAG_NAMES), None)
            if tag is None:
                continue
            names: frozenset[str] | None = _parameter_names(block.target)
            if names is None or not block.terminated or not tag.type_closed or not tag.parameter or "." in tag.parameter or tag.parameter in names:
                return ()
            documented: list[str] = [str(item.parameter) for item in block.tags if item.name in PARAMETER_TAG_NAMES and item.parameter]
            wrong: list[str] = [name for name in documented if name not in names and "." not in name]
            missing: list[str] = sorted(names - set(documented) - {"this"})
            if len(wrong) != 1 or len(missing) != 1 or any("." in name for name in documented):
                return ()
            edit: Edit | None = _tag_name_edit(block.token, tag, missing[0])
            return _proven(context, unit, (edit,)) if edit is not None else ()
        return ()


def _plain_list(block: JsdocBlock, start: int) -> tuple[list[Any], bool] | None:
    """
        Lines of the plain list of a JSDoc description that starts at a line (`TSGOOGLE-J7`): the bullet items and
        their indented continuations, or the indented lines after a text line ending with `:`, up to a blank line, a
        tag or a line back at the indentation of the text.

        Parameters
        ----------
        block : JsdocBlock
            The block.
        start : int
            Index of the first list line in the block.

        Returns
        ----------
        tuple[list[Any], bool] | None
            (the lines, whether they need `- ` markers), or None for a list `markdown_list` leaves alone (numbered,
            nested, mixed).
    """
    first_tag: int = min((tag.first.number for tag in block.tags), default=len(block.lines))
    if start <= 0 or start >= first_tag:
        return None
    intro: Any = block.lines[start - 1]
    head: Any = block.lines[start]
    if not intro.text or not head.text:
        return None
    bullets: bool = BULLET_ITEM.match(head.text) is not None
    lines: list[Any] = []
    for line in block.lines[start:first_tag]:
        if not line.text or (line.indent <= intro.indent and not (bullets and BULLET_ITEM.match(line.text))):
            break
        if NUMBERED_ITEM.match(line.text):
            return None
        lines.append(line)
    if not lines:
        return None
    if bullets:
        return lines, False
    if any(line.indent != head.indent or BULLET_ITEM.match(line.text) for line in lines):
        return None
    return lines, True


class MarkdownList(Fixer):
    """
        Write a plain-text list of a JSDoc description as a Markdown list (`TSGOOGLE-J7`; plan 28, T-75): a blank
        JSDoc line goes before the list and each indented line after a `...:` line gets a `- ` marker (written at the
        start of the line); a list of bullets right after a text line only gets the blank line. Refused for numbered
        lists, nested or mixed lists, lists inside tag descriptions (not reported) and single-line JSDoc. Unsafe: the
        rendered text changes; proven by `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `markdown_list`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "markdown_list"
    description = "Write the plain-text list as a Markdown list after a blank line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the JSDoc whose list starts at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        for block in jsdoc_model(unit).blocks:
            head: Any = next((item for item in block.lines if item.line == line and item.column + item.indent == column), None)
            if head is None:
                continue
            found: tuple[list[Any], bool] | None = _plain_list(block, head.number)
            if found is None or block.single_line:
                return ()
            items, marked = found
            raws: list[str] = LINE_BREAKS.split(block.token.text)
            if len(raws) != 2 * len(block.lines) - 1:
                return ()
            eol: str = raws[1]
            prefix: re.Match[str] | None = JSDOC_PREFIX.match(raws[2 * head.number])
            if prefix is None:
                return ()
            if marked:
                for item in items:
                    match: re.Match[str] | None = JSDOC_PREFIX.match(raws[2 * item.number])
                    if match is None:
                        return ()
                    raws[2 * item.number] = match.group(1) + LIST_MARKER + item.text
            raws[2 * head.number] = prefix.group(1).rstrip() + eol + raws[2 * head.number]
            return _proven(context, unit, (Edit(block.token.offset, block.token.end_offset, "".join(raws)),))
        return ()


class ExplainEscape(Fixer):
    """
        Write a comment after a string that holds an escape of a non-printable character (`TSGOOGLE-B6`; plan 28,
        T-76): `// U+FEFF: describe why this character is needed.` at the end of the line of the string, two spaces
        after the code; the non-printable escapes of one line share one comment (`U+200B, U+FEFF: ... these
        characters ...`). Never a `TODO`. Refused for a string or template on several lines and for a line that ends
        inside a token. Unsafe: it writes a comment a human must complete; proven by
        `TypeScriptVerifier.comments_proof`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explain_escape`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "explain_escape"
    description = "Write a comment after the string to explain the non-printable character."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the line of the escape at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        line, column = _position(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        text: str = context.source.text
        offset: int = next((token.offset for token in unit.tokens if token.line == line and token.column <= column and token.end_line == line
                            and column < token.column + len(token.text)), -1)
        if offset < 0:
            return ()
        issues: list[Any] = [issue for issue in string_escape_issues(unit, {**dict(context.parameters or {}), "check": "non_printable_comment"})
                             if issue.line == line]
        characters: list[str] = list(dict.fromkeys(str(issue.data.get("character")) for issue in issues))
        if not characters:
            return ()
        end: int = _next_line(text, offset)
        while end > offset and text[end - 1] in "\r\n":
            end -= 1
        code_end: int = end
        while code_end > offset and text[code_end - 1] in " \t":
            code_end -= 1
        if any(token.offset < end < token.end_offset for token in unit.tokens):
            return ()
        sentence: str = (ESCAPE_SENTENCE if len(characters) == 1 else ESCAPES_SENTENCE).format(characters=", ".join(characters))
        return _proven(context, unit, (Edit(code_end, end, TRAILING_GAP + sentence),))


FIXERS: tuple[Fixer, ...] = (JsdocLayout(), JsdocTemplate(), CommentToJsdoc(), LineComments(), RemoveJsdocTypes(), ParameterPropertyDoc(), JsdocBeforeDecorators(),
                             ExplainEmptyCatch(), RemoveJsdocTags(), SplitJsdocTags(), ThirdPerson(), ParameterNameComment(), UnboxComment(), FixParamNames(),
                             MarkdownList(), ExplainEscape())
