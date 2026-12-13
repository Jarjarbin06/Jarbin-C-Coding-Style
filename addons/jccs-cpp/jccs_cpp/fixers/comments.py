"""
    Comment fixers of the C++ addon (unsafe): a documentation template above an item `cpp:preceding_comment` reports
    (`CPPGOOGLE-D4`, `CPPGOOGLE-D5`, `CPPGOOGLE-D6`), the conversion of a comment to the style of its file
    (`CPPGOOGLE-D1`), and the wrapping of a `//` comment line that is too long (`CPPGOOGLE-L1`, plan 28 C-37). They change comments only: each one applies its edit to a copy of the text, analyses it again and
    proposes nothing unless the code tokens are the same (`common.proven` with `verifier.same_code`).
"""
import re
import textwrap
from collections.abc import Mapping, Sequence
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_cpp.constants import LANGUAGES
from jccs_cpp.fixers.common import analysed, diagnostic_position, proven
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.layout import (
    COMMENT_TARGETS, TARGET_LABELS, comment_anchor, comment_candidates, comment_style_of, declaration_start, has_preceding_comment,
    line_start_offset,
)
from jccs_cpp.unit import CppUnit


__all__ = ["CommentTemplate", "ConvertCommentStyle", "WrapComment", "template_lines", "wrapped_comment"]


# Longest line a template may write (`CPPGOOGLE-L1`): a template that cannot fit is not proposed.
MAX_COLUMNS: int = 80

# Parameter defaults of `cpp:preceding_comment`, used when the check gives none.
DEFAULT_SKIPS: Mapping[str, bool] = {"skip_overrides": True, "skip_accessors": True}

# Return types after which a function template asks for no return value.
NO_RESULT: frozenset[str] = frozenset({"", "void"})

# Roles of functions that return nothing a caller names (constructors, destructors).
NO_RESULT_ROLES: frozenset[str] = frozenset({"constructor", "destructor"})

# A line holding a `//` comment only: indentation, marker (`//`, `///`, `//!`), the space after it, the text.
COMMENT_LINE: re.Pattern[str] = re.compile(r"(?P<indent>[ \t]*)(?P<marker>//[/!]?)(?P<space> ?)(?P<text>.*)")

# Comment text `cpp:wrap_comment` leaves alone: a URL, a code span, code (a statement end, a brace, an aligned run of
# spaces) and a line that ends with a backslash (a line splice).
UNWRAPPABLE: re.Pattern[str] = re.compile(r"://|`|[;{}]\s*$|\S {2,}\S|\\$")

# Default of the `max` parameter of `cpp:line_length`.
DEFAULT_MAX_LINE: int = 80

# Decoration at the start of a continuation line of a block comment (` * text`).
STAR_PREFIX: re.Pattern[str] = re.compile(r"^\s*\*(?!/) ?")


def _code(name: str) -> str:
    """
        A name in backticks, the Google way of quoting code in a comment.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            `name` in backticks.
    """
    return f"`{name}`"


def _enumerate(names: Sequence[str]) -> str:
    """
        Names in backticks joined as an English list (`a`, `b` and `c`).

        Parameters
        ----------
        names : Sequence[str]
            The names (at least one).

        Returns
        ----------
        str
            The list.
    """
    quoted: list[str] = [_code(name) for name in names]
    return quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]


def template_lines(node: CppNode) -> list[str]:
    """
        Sentences of the documentation template of an item, before wrapping. The words are placeholders the author
        replaces; the parts the code decides are filled in: the name, the named parameters (Google: "inputs and
        outputs"), whether a value is returned, the declared variables.

        Parameters
        ----------
        node : CppNode
            A function declaration or definition, a class definition or a variable declaration.

        Returns
        ----------
        list[str]
            The sentences, each ending with a period.
    """
    name: str = node.name or ""
    if node.kind == "class_definition":
        return [f"Describe what {_code(name)} is for and how to use it."]
    if node.kind == "variable_declaration":
        names: list[str] = [str(item) for item in node.fields.get("names", ()) if item] or [name]
        if len(names) == 1:
            return [f"Describe what {_enumerate(names)} holds and why it is global."]
        return [f"Describe what {_enumerate(names)} hold and why they are global."]
    parameters: list[str] = [str(child.name) for child in node.children if child.kind == "parameter" and child.name]
    summary: str = f"Describe what {_code(name)} does"
    summary += f" with {_enumerate(parameters)}." if parameters else "."
    lines: list[str] = [summary]
    result: str = str(node.fields.get("trailing_return") or node.fields.get("return_type") or "").strip()
    if node.fields.get("role") not in NO_RESULT_ROLES and result not in NO_RESULT:
        lines.append("Describe the value it returns.")
    return lines


def _render(sentences: Sequence[str], indent: str, style: str) -> list[str] | None:
    """
        Comment lines of a template in a style, wrapped to `MAX_COLUMNS`.

        Parameters
        ----------
        sentences : Sequence[str]
            The sentences.
        indent : str
            Indentation of the documented item.
        style : str
            `line` (`//`) or `block` (`/* */`).

        Returns
        ----------
        list[str] | None
            The lines (indentation included), or None when one cannot fit.
    """
    width: int = MAX_COLUMNS - len(indent) - 3 - (3 if style == "block" else 0)
    if width < 20:
        return None
    words: list[str] = []
    for sentence in sentences:
        words.extend(textwrap.wrap(sentence, width, break_long_words=False, break_on_hyphens=False))
    if style == "line":
        rendered: list[str] = [f"{indent}// {line}" for line in words]
    else:
        rendered = [f"{indent}{'/* ' if index == 0 else '   '}{line}" for index, line in enumerate(words)]
        rendered[-1] += " */"
    if any(len(line) > MAX_COLUMNS for line in rendered):
        return None
    return rendered


class CommentTemplate(Fixer):
    """
        Insert a documentation template right above an item `cpp:preceding_comment` reports, above its `template<...>`
        lines and its `extern "C"`, at the indentation of the item, in the comment style of the file
        (`CPPGOOGLE-D4`, `CPPGOOGLE-D5`, `CPPGOOGLE-D6`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `comment_template`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "comment_template"
    description = "Insert a comment template above the declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert the template of the item at the diagnostic, when it still has no comment and starts its line.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = self._item(unit, context)
        if node is None:
            return ()
        start: CppToken | None = declaration_start(node).first
        if start is None or not self._starts_line(unit, start):
            return ()
        offset: int = line_start_offset(unit, start.line)
        indent: str = context.source.text[offset:start.offset]
        lines: list[str] | None = _render(template_lines(node), indent, comment_style_of(unit))
        if lines is None:
            return ()
        eol: str = context.eol
        return proven(context, unit, (Edit(offset, offset, eol.join(lines) + eol),))

    @staticmethod
    def _item(unit: CppUnit, context: FixContext) -> CppNode | None:
        """
            The uncommented item a diagnostic points at, found as `cpp:preceding_comment` finds it.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            CppNode | None
                The item, or None.
        """
        line, column = diagnostic_position(context)
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        targets: tuple[str, ...] = tuple(target for target in COMMENT_TARGETS if TARGET_LABELS[target] == data.get("item")) or COMMENT_TARGETS
        parameters: dict[str, Any] = {key: bool(context.parameters.get(key, default)) for key, default in DEFAULT_SKIPS.items()}
        for target in targets:
            for node in comment_candidates(unit, target, parameters):
                anchor: CppToken | None = comment_anchor(node)
                if anchor is not None and (anchor.line, anchor.column) == (line, column):
                    return None if has_preceding_comment(unit, node, target == "variable_declaration") else node
        return None

    @staticmethod
    def _starts_line(unit: CppUnit, token: CppToken) -> bool:
        """
            Whether only whitespace comes before a token on its line.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            token : CppToken
                The token.

            Returns
            ----------
            bool
                True when it starts its line.
        """
        index: int = token.index - 1
        while index >= 0 and unit.tokens[index].kind == "whitespace":
            index -= 1
        return index < 0 or unit.tokens[index].kind == "newline"


class ConvertCommentStyle(Fixer):
    """
        Rewrite a comment in the style of its file: `// text` as `/* text */`, or a `/* */` comment as `//` lines
        (its ` * ` decorations removed) (`CPPGOOGLE-D1`). A comment it cannot convert without changing the code is left
        alone: a `//` holding `*/`, a block comment followed by code or a line splice on its last line, a multi-line
        block comment in a directive, a line that would end with a backslash.
        (Fixer)

        Attributes
        ----------
        kind : str
            `convert_comment_style`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "convert_comment_style"
    description = "Rewrite the comment in the comment style of the file."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Convert the comment at the diagnostic to the expected style.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        token: CppToken | None = next((item for item in unit.tokens if item.kind == "comment" and (item.line, item.column) == (line, column)), None)
        if token is None:
            return ()
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        expected: Any = data.get("expected")
        wanted: str = "line" if expected == "//" else "block" if expected == "/* */" else comment_style_of(unit, str(context.parameters.get("style", "consistent")))
        replacement: str | None = None
        if wanted == "block" and token.text.startswith("//"):
            replacement = self._to_block(token.text)
        elif wanted == "line" and token.text.startswith("/*"):
            replacement = self._to_line(unit, token, context.source.text[line_start_offset(unit, token.line):token.offset], context.eol)
        if replacement is None:
            return ()
        return proven(context, unit, (Edit(token.offset, token.end_offset, replacement),))

    @staticmethod
    def _to_block(text: str) -> str | None:
        """
            A `//` comment as a `/* */` comment.

            Parameters
            ----------
            text : str
                The comment.

            Returns
            ----------
            str | None
                The block comment, or None when it cannot be written as one.
        """
        body: str = text.lstrip("/").rstrip()
        if "*/" in body or "\n" in text or "\r" in text or body.endswith("\\"):
            return None
        if not body.strip():
            return "/* */"
        return f"/*{body if body.startswith(' ') else ' ' + body} */"

    @staticmethod
    def _to_line(unit: CppUnit, token: CppToken, before: str, eol: str) -> str | None:
        """
            A `/* */` comment as `//` lines.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            token : CppToken
                The comment.
            before : str
                Text of its line before it.
            eol : str
                End of line of the file.

            Returns
            ----------
            str | None
                The `//` lines, or None when they would change the code.
        """
        if not token.text.endswith("*/") or len(token.text) < 4:
            return None
        index: int = token.index + 1
        while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
            index += 1
        if index < len(unit.tokens) and unit.tokens[index].kind != "newline":
            return None
        inner: list[str] = token.text[2:-2].splitlines()
        if len(inner) > 1 and token.in_directive:
            return None
        first: str = inner[0].strip() if inner else ""
        rest: list[str] = inner[1:]
        if rest and all(STAR_PREFIX.match(item) or not item.strip() for item in rest):
            rest = [STAR_PREFIX.sub("", item, count=1).rstrip() for item in rest]
        else:
            rest = [item.rstrip() for item in textwrap.dedent("\n".join(rest)).splitlines()]
        body: list[str] = [first, *rest]
        while len(body) > 1 and not body[-1].strip():
            body.pop()
        while len(body) > 1 and not body[0].strip():
            body.pop(0)
        if any(item.endswith("\\") for item in body):
            return None
        pad: str = re.sub(r"[^\t]", " ", before)
        lines: list[str] = [f"// {item}" if item else "//" for item in body]
        longest: int = max(len(line) for line in (before + token.text).splitlines())
        if any(len(pad) + len(line) > max(MAX_COLUMNS, longest) for line in lines):
            return None
        return (eol + pad).join(lines)


def wrapped_comment(line: str, limit: int) -> list[str] | None:
    """
        A `//` comment line cut into lines of at most `limit` characters, at spaces between words, each new line with
        the indentation and the marker of the first.

        Parameters
        ----------
        line : str
            The line, without its end of line.
        limit : int
            Longest line.

        Returns
        ----------
        list[str] | None
            The lines, or None when the line is not a lone `//` comment, holds a URL, a code span or code, uses tabs, or
            has a word too long to fit.
    """
    match: re.Match[str] | None = COMMENT_LINE.fullmatch(line)
    if match is None or "\t" in line or UNWRAPPABLE.search(match.group("text").rstrip()):
        return None
    prefix: str = match.group("indent") + match.group("marker") + " "
    words: list[str] = match.group("text").split()
    if not words:
        return None
    lines: list[str] = []
    current: str = prefix + words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) <= limit:
            current += " " + word
        else:
            lines.append(current)
            current = prefix + word
    lines.append(current)
    if len(lines) < 2 or any(len(item) > limit for item in lines):
        return None
    return lines


class WrapComment(Fixer):
    """
        A `//` comment line longer than the limit becomes several `//` lines at the same indentation, cut at spaces
        between words (`CPPGOOGLE-L1`, comment lines only: where to break a code line is a choice left to the reader).
        A comment after code on its line, a comment holding a URL, a code span or code, a line with tabs and a word too
        long to fit are left alone. The proof: only comments and layout change (`same_code`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `wrap_comment`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "wrap_comment"
    description = "Wrap the comment line."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the comment line of the diagnostic by its wrapped lines.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        line, _ = diagnostic_position(context)
        if not 1 <= line <= len(context.source.lines) or context.parameters.get("measure", "characters") != "characters":
            return ()
        try:
            limit: int = int(context.parameters.get("max", DEFAULT_MAX_LINE))
        except (TypeError, ValueError):
            return ()
        source_line: Any = context.source.lines[line - 1]
        unit: CppUnit = analysed(context)
        token: CppToken | None = next((item for item in unit.tokens if item.line == line and item.kind not in ("whitespace", "newline")), None)
        if token is None or token.kind != "comment" or not token.text.startswith("//") or token.in_directive:
            return ()
        lines: list[str] | None = wrapped_comment(source_line.text, limit)
        if lines is None:
            return ()
        edits: tuple[Edit, ...] = (Edit(source_line.start, source_line.start + len(source_line.text), context.eol.join(lines)),)
        return proven(context, unit, edits)
