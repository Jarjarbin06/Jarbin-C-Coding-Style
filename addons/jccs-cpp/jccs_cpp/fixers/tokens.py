"""
    Unsafe fixers of the C++ addon (plan 24, section 8): they change tokens, so rules declare them `fix = unsafe` and
    `jccs check --fix` only lists them (FIX-08). Each one re-analyses the file and finds the construct at the position
    of the diagnostic; when it finds nothing it can change safely for the reader, it proposes no edit.
"""
import re
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_cpp.fixers.common import LANGUAGES, analysed, diagnostic_position, innermost, line_tokens
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.layout import (
    LOOP_AND_IF_KINDS, NamespaceComment, control_bodies, eol_of, issues_at, leading, merged, namespace_comment_issues, syntax_after,
    syntax_before,
)
from jccs_cpp.unit import CppUnit


__all__ = [
    "AddBraces", "AddIncludeGuard", "MoveConst", "NamespaceCommentFixer", "RemoveVoidParameter", "SortIncludes", "UsePreincrement", "UseNullptr",
    "guard_name",
]


# Keywords that may be part of the type a `const` is moved in front of.
TYPE_KEYWORDS: frozenset[str] = frozenset({
    "auto", "bool", "char", "char8_t", "char16_t", "char32_t", "double", "float", "int", "long", "short", "signed", "unsigned", "void",
    "wchar_t", "typename",
})

# Default guard pattern of `cpp:include_guard` (plan 24, section 7.5).
DEFAULT_GUARD_PATTERN: str = "{PROJECT}_{PATH}_{FILE}_H_"

# Data keys of a diagnostic that may hold the expected guard name, tried in order.
GUARD_DATA_KEYS: tuple[str, ...] = ("expected", "guard", "expected_guard")

# Data key of a diagnostic that may hold the `{PROJECT}` value.
PROJECT_DATA_KEY: str = "project"

# A C++ identifier (the expected guard name must be one).
IDENTIFIER: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Runs of characters that cannot be part of a guard name.
NON_IDENTIFIER: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_]+")

# Default include groups of `cpp:include_order` (plan 24, section 7.5).
DEFAULT_GROUPS: tuple[str, ...] = ("related", "c_system", "cpp_std", "other", "project")

# Directories of C and POSIX system headers (`<sys/types.h>` is a C system header).
SYSTEM_DIRECTORIES: frozenset[str] = frozenset({"sys", "arpa", "net", "netinet", "linux", "asm", "bits"})

# An `#include` line: the directive, the delimiters and the target.
INCLUDE_LINE: re.Pattern[str] = re.compile(r"^\s*#\s*include\s*([<\"])([^>\"]*)[>\"]")


class UseNullptr(Fixer):
    """
        Replace `NULL` by `nullptr` (never a `0`: telling a null pointer constant from the number needs types).
        (Fixer)

        Attributes
        ----------
        kind : str
            `use_nullptr`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "use_nullptr"
    description = "Replace NULL by nullptr."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `NULL` at the diagnostic (or the first one after it on its line).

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
        for token in line_tokens(unit, line, column):
            if token.kind == "identifier" and token.text == "NULL" and not token.in_directive:
                return (Edit(token.offset, token.end_offset, "nullptr"),)
        return ()


class RemoveVoidParameter(Fixer):
    """
        Turn `f(void)` into `f()`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_void_parameter`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "remove_void_parameter"
    description = "Remove the void of an empty parameter list."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Empty the parameter list of the function at the diagnostic when it holds `void` only.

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
        node: CppNode | None = innermost(unit, ("function_definition", "function_declaration"), line, column)
        name: Any = node.fields.get("name_token") if node is not None else None
        if node is None or not node.fields.get("void_parameter") or not isinstance(name, CppToken):
            return ()
        opening: CppToken | None = syntax_after(unit, name)
        void: CppToken | None = syntax_after(unit, opening) if opening is not None else None
        closing: CppToken | None = syntax_after(unit, void) if void is not None else None
        if opening is None or void is None or closing is None or (opening.value, void.text, closing.value) != ("(", "void", ")"):
            return ()
        for index in range(opening.index + 1, closing.index):
            if unit.tokens[index].kind not in ("whitespace", "keyword"):
                return ()
        return (Edit(opening.end_offset, closing.offset, ""),)


class MoveConst(Fixer):
    """
        Move an east `const` in front of its type: `int const x` becomes `const int x`, `std::string const& s` becomes
        `const std::string& s`. A `const` after `*` (a const pointer) is never moved.
        (Fixer)

        Attributes
        ----------
        kind : str
            `move_const`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "move_const"
    description = "Write const before the type."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the first east `const` at or after the diagnostic on its line.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits (insertion before the type, removal after it), or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        for token in [*line_tokens(unit, line, column), *line_tokens(unit, line, 1)]:
            if token.kind != "keyword" or token.text != "const" or token.in_directive:
                continue
            start: CppToken | None = _type_start(unit, token)
            if start is None:
                continue
            previous: CppToken | None = syntax_before(unit, token)
            if previous is None:
                continue
            return (Edit(start.offset, start.offset, "const "), Edit(previous.end_offset, token.end_offset, ""))
        return ()


def _type_start(unit: CppUnit, const: CppToken) -> CppToken | None:
    """
        First token of the simple type an east `const` follows (identifiers, type keywords, `::`, template
        arguments), or None when the `const` is not east of a type.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        const : CppToken
            The `const` token.

        Returns
        ----------
        CppToken | None
            The first token of the type.
    """
    token: CppToken | None = syntax_before(unit, const)
    start: CppToken | None = None
    while token is not None:
        if token.value in (">", ">>"):
            depth: int = 0
            cursor: CppToken | None = token
            while cursor is not None:
                depth += {">": 1, ">>": 2, "<": -1}.get(cursor.value, 0)
                if depth <= 0:
                    break
                cursor = syntax_before(unit, cursor)
            if cursor is None:
                return None
            token = syntax_before(unit, cursor)
            continue
        if token.kind == "identifier" or (token.kind == "keyword" and token.text in TYPE_KEYWORDS) or token.value == "::":
            start = token
            token = syntax_before(unit, token)
            continue
        break
    if start is None or (start.value == "::" and start is syntax_before(unit, const)):
        return None
    return start


class AddIncludeGuard(Fixer):
    """
        Give a header its include guard: rename the guard it has, replace `#pragma once`, or wrap the header in
        `#ifndef NAME` / `#define NAME` ... `#endif  // NAME`. The name is the `expected` value of the diagnostic when
        the check gives one, else the `pattern` of the check with the path of the header.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_include_guard`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "add_include_guard"
    description = "Add or rename the include guard."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that give the header the expected guard.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        data: Mapping[str, Any] = context.diagnostic.data
        name: str = ""
        for key in GUARD_DATA_KEYS:
            value: Any = data.get(key)
            if isinstance(value, str) and IDENTIFIER.fullmatch(value):
                name = value
                break
        if not name:
            name = guard_name(context.source.path, context.parameters, str(data.get(PROJECT_DATA_KEY, "")))
        text: str = context.source.text
        eol: str = eol_of(unit)
        directives: list[CppToken] = [token for token in unit.tokens if token.kind == "directive"]
        names: list[str] = [token.text.lstrip("#%: \t") for token in directives]
        if len(directives) >= 3 and names[0] == "ifndef" and names[1] == "define" and names[-1] == "endif":
            current: CppToken | None = _operand(unit, directives[0])
            defined: CppToken | None = _operand(unit, directives[1])
            if current is None or defined is None or current.text != defined.text or current.text == name:
                return ()
            edits: list[Edit] = [Edit(current.offset, current.end_offset, name), Edit(defined.offset, defined.end_offset, name)]
            for token in unit.tokens[directives[-1].index:]:
                if token.kind == "comment" and token.line == directives[-1].line and current.text in token.text:
                    edits.append(Edit(token.offset, token.end_offset, token.text.replace(current.text, name)))
            return tuple(edits)
        opening: str = f"#ifndef {name}{eol}#define {name}{eol}"
        closing: str = ("" if text.endswith(("\n", "\r")) or not text else eol) + f"{eol}#endif  // {name}{eol}"
        pragma: CppToken | None = next((token for token in directives if token.text.lstrip("#%: \t") == "pragma"
                                        and (_operand(unit, token) is not None and _operand(unit, token).text == "once")), None)  # type: ignore[union-attr]
        if pragma is not None:
            end: int = pragma.offset
            while end < len(text) and text[end] not in "\r\n":
                end += 1
            return (Edit(pragma.offset, end, opening.rstrip("\r\n")), Edit(len(text), len(text), closing))
        start: int = 0
        for token in unit.tokens:
            if token.kind in ("whitespace", "newline", "comment"):
                continue
            start = unit.source.lines[token.line - 1].start if token.line - 1 < len(unit.source.lines) else token.offset
            break
        else:
            start = len(text)
        return (Edit(start, start, opening + eol), Edit(len(text), len(text), closing))


def _operand(unit: CppUnit, directive: CppToken) -> CppToken | None:
    """
        First identifier of a directive line after its name.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        directive : CppToken
            The `directive` token.

        Returns
        ----------
        CppToken | None
            The identifier.
    """
    for token in unit.tokens[directive.index + 1:]:
        if not token.in_directive:
            return None
        if token.kind == "identifier":
            return token
    return None


def guard_name(path: str, parameters: Mapping[str, Any], project: str = "") -> str:
    """
        Guard name of a header from a pattern: `{PROJECT}` (the project name, when known), `{PATH}` (the directory of
        the header without the `strip_dirs` directories), `{FILE}` (its stem), upper case, non-identifier characters as
        `_`.

        Parameters
        ----------
        path : str
            Relative POSIX path of the header.
        parameters : Mapping[str, Any]
            Parameters of the check (`pattern`, `strip_dirs`).
        project : str
            Value of `{PROJECT}` ("" when unknown).

        Returns
        ----------
        str
            The name (`FOO_BAR_BAZ_H_`).
    """
    pattern: str = str(parameters.get("pattern") or DEFAULT_GUARD_PATTERN)
    if pattern == "any" or "{" not in pattern:
        pattern = DEFAULT_GUARD_PATTERN
    strip: Any = parameters.get("strip_dirs") or ()
    stripped: frozenset[str] = frozenset(str(item) for item in (strip if isinstance(strip, (list, tuple, frozenset, set)) else str(strip).split(",")))
    posix: PurePosixPath = PurePosixPath(path)
    directories: str = "_".join(part for part in posix.parent.parts if part not in stripped and part != ".")
    name: str = pattern.replace("{PROJECT}", project).replace("{PATH}", directories).replace("{FILE}", posix.stem)
    name = NON_IDENTIFIER.sub("_", name).upper()
    name = re.sub(r"_+", "_", name).lstrip("_")
    if name and name[0].isdigit():
        name = "_" + name
    return name


class NamespaceCommentFixer(Fixer):
    """
        Add `// namespace <name>` after the closing brace of a namespace, or correct the comment there
        (`cpp:namespace_comment`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `namespace_comment`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "namespace_comment"
    description = "Add the namespace closing comment."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            The edit of the namespace issue at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        issue = issues_at(namespace_comment_issues(unit, merged(NamespaceComment.parameters, context.parameters)), line, column)
        if issue is None:
            return ()
        return tuple(Edit(start, end, replacement) for start, end, replacement in issue.edits)


class UsePreincrement(Fixer):
    """
        Turn `i++` into `++i` (and `i--` into `--i`) when the value is not used: an expression statement or the
        increment of a `for` header.
        (Fixer)

        Attributes
        ----------
        kind : str
            `use_preincrement`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "use_preincrement"
    description = "Use the prefix form of the increment."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the operator of the postfix increment at the diagnostic in front of its operand.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        for node in unit.tree.walk():
            if node.kind != "unary" or not node.fields.get("postfix") or node.fields.get("operator") not in ("++", "--"):
                continue
            if not ((node.line, node.column) <= (line, column) <= (node.end_line, node.end_column)):
                continue
            parent: CppNode | None = node.parent
            unused: bool = parent is not None and (parent.kind == "expression_statement" or (parent.kind == "for_statement" and parent.fields.get("increment") is node))
            operand: Any = node.fields.get("operand")
            if not unused or not isinstance(operand, CppNode) or operand.first is None or node.last is None:
                continue
            operator: CppToken = node.last
            return (Edit(operand.first.offset, operand.first.offset, operator.text), Edit(operator.offset, operator.end_offset, ""))
        return ()


class AddBraces(Fixer):
    """
        Put the body of an `if`, `else`, loop or `do` in braces: `{ body }` on one line when the statement is on one
        line, else `{` after the header and `}` on a line of its own at the indentation of the statement.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_braces`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "add_braces"
    description = "Put the body in braces."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Braces around the unbraced body that starts at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two insertions, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        for node in unit.tree.walk():
            if node.kind not in LOOP_AND_IF_KINDS and node.kind != "else":
                continue
            for body in control_bodies(node):
                if body.kind == "block" or body.first is None or body.last is None or (body.line, body.column) != (line, column):
                    continue
                header: CppToken | None = syntax_before(unit, body.first)
                if header is None:
                    return ()
                end: int = body.last.end_offset
                index: int = body.last.index + 1
                while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
                    index += 1
                if index < len(unit.tokens) and unit.tokens[index].kind == "comment" and unit.tokens[index].line == body.end_line:
                    end = unit.tokens[index].end_offset
                closing: str = " }" if header.line == body.end_line else eol_of(unit) + leading(unit, node.line) + "}"
                return (Edit(header.end_offset, header.end_offset, " {"), Edit(end, end, closing))
        return ()


def _include_group(target: str, angled: bool, stem: str) -> str:
    """
        Group of an include (plan 24, section 10.3, `CPPGOOGLE-H4`): the related header, C system headers, C++ standard
        headers, other libraries, headers of the project.

        Parameters
        ----------
        target : str
            Text between the delimiters.
        angled : bool
            Whether the include uses `<...>`.
        stem : str
            Stem of the including file.

        Returns
        ----------
        str
            `related`, `c_system`, `cpp_std`, `other` or `project`.
    """
    posix: PurePosixPath = PurePosixPath(target)
    if posix.stem == stem and posix.suffix in (".h", ".hpp", ".hh", ".hxx"):
        return "related"
    if angled and posix.suffix == ".h" and (len(posix.parts) == 1 or posix.parts[0] in SYSTEM_DIRECTORIES):
        return "c_system"
    if angled and not posix.suffix:
        return "cpp_std"
    return "other" if angled else "project"


class SortIncludes(Fixer):
    """
        Reorder the contiguous block of `#include` lines at the diagnostic into the groups of the check (`groups`,
        default: related, C system, C++ standard, other libraries, project), one blank line between groups
        (`blank_line_between`), alphabetical inside a group (`alphabetical`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `sort_includes`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `cpp`.
    """

    kind = "sort_includes"
    description = "Sort the includes into groups."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            One edit that rewrites the block of includes.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        lines: Sequence[Any] = context.source.lines
        line, _ = diagnostic_position(context)
        if not 1 <= line <= len(lines) or INCLUDE_LINE.match(lines[line - 1].text) is None:
            line = next((number for number, item in enumerate(lines, start=1) if INCLUDE_LINE.match(item.text)), 0)
            if not line:
                return ()
        first: int = line
        while first > 1 and (INCLUDE_LINE.match(lines[first - 2].text) or not lines[first - 2].text.strip()):
            first -= 1
        last: int = line
        while last < len(lines) and (INCLUDE_LINE.match(lines[last].text) or not lines[last].text.strip()):
            last += 1
        while not lines[first - 1].text.strip():
            first += 1
        while not lines[last - 1].text.strip():
            last -= 1
        groups: Any = context.parameters.get("groups") or DEFAULT_GROUPS
        order: list[str] = [str(item).strip() for item in (groups if isinstance(groups, (list, tuple)) else str(groups).split(","))]
        stem: str = PurePosixPath(context.source.path).stem
        buckets: dict[str, list[str]] = {}
        for number in range(first, last + 1):
            text: str = lines[number - 1].text.rstrip()
            match: re.Match[str] | None = INCLUDE_LINE.match(text)
            if match is None:
                continue
            group: str = _include_group(match.group(2), match.group(1) == "<", stem)
            buckets.setdefault(group if group in order else order[-1], []).append(text)
        if context.parameters.get("alphabetical", True):
            for items in buckets.values():
                items.sort(key=lambda item: INCLUDE_LINE.match(item).group(2).lower())  # type: ignore[union-attr]
        eol: str = lines[first - 1].eol or "\n"
        separator: str = eol + eol if context.parameters.get("blank_line_between", True) else eol
        rewritten: str = separator.join(eol.join(buckets[group]) for group in order if buckets.get(group))
        start: int = lines[first - 1].start
        end: int = lines[last - 1].start + len(lines[last - 1].text)
        if context.source.text[start:end] == rewritten:
            return ()
        return (Edit(start, end, rewritten),)
