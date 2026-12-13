"""
    Include and macro fixers of the C++ addon (plan 28, section 8.2, M4). All are unsafe and change directive lines
    only: the form of an include (`cpp:include_form`: quotes or angle brackets, a path without `.` or `..`), the own
    header of a source file (`cpp:include_own_header`), and the `#undef` of a macro of a source file (`cpp:add_undef`).
    The include targets are resolved as the checks resolve them (`common.resolved_include`, plan 28 C5): a fix whose
    new form or path may name another file is not proposed.
"""
import posixpath
import re
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, innermost, is_header, project_paths, resolved_include
from jccs_cpp.fixers.tokens import include_edits, token_permutation
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.expressions import base_includes
from jccs_cpp.primitives.layout import eol_of
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import token_changes


__all__ = ["AddUndef", "IncludeForm", "IncludeOwnHeader", "MoveInclude", "conditional_depth", "directives_only"]


# Header path in the detail of a `cpp:own_header` diagnostic.
OWN_HEADER: re.Pattern[str] = re.compile(r"does not include its interface (?P<path>\S+)")

# Directive names that open a conditional block.
CONDITIONALS: frozenset[str] = frozenset({"if", "ifdef", "ifndef"})

# Directive names that close a conditional block.
CONDITIONAL_END: str = "endif"

# Token kinds of the operand of an include (`<a.h>` is a header name, `"a.h"` a string).
INCLUDE_OPERANDS: frozenset[str] = frozenset({"header_name", "string"})


def directives_only(before: CppUnit, after: CppUnit) -> str | None:
    """
        Proof of a fix that changes directive lines only: the tokens outside directive lines are unchanged and no parse
        error is added.

        Parameters
        ----------
        before : CppUnit
            Unit before the fix.
        after : CppUnit
            Unit after the fix.

        Returns
        ----------
        str | None
            None when the proof holds, else the reason.
    """
    old: list[tuple[str, str]] = [(token.kind, token.text) for token in before.tokens if not token.in_directive and token.kind not in ("whitespace", "newline", "comment")]
    new: list[tuple[str, str]] = [(token.kind, token.text) for token in after.tokens if not token.in_directive and token.kind not in ("whitespace", "newline", "comment")]
    if old != new:
        return "the fix changes code outside directive lines"
    if token_changes(before, after) is None:
        return "the fix adds a parse error"
    return None


def _operand(unit: CppUnit, node: CppNode) -> CppToken | None:
    """
        Header name or string operand of an include.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The `include` node.

        Returns
        ----------
        CppToken | None
            The token, or None for an include built by a macro.
    """
    if node.first is None or node.last is None:
        return None
    operands: list[CppToken] = [token for token in unit.tokens[node.first.index + 1:node.last.index + 1] if not token.is_trivia]
    return operands[0] if len(operands) == 1 and operands[0].kind in INCLUDE_OPERANDS else None


def _checks(value: object) -> frozenset[str]:
    """
        Checks of a `cpp:include_graph` diagnostic (its `check` parameter: one name or a list).

        Parameters
        ----------
        value : object
            The parameter.

        Returns
        ----------
        frozenset[str]
            The check names.
    """
    if isinstance(value, str):
        return frozenset(item.strip() for item in value.split(","))
    return frozenset(str(item) for item in value) if isinstance(value, (list, tuple, set, frozenset)) else frozenset()


def _include_at(unit: CppUnit, context: FixContext) -> CppNode | None:
    """
        Include directive on the line of the diagnostic.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.

        Returns
        ----------
        CppNode | None
            The `include` node.
    """
    line, _ = diagnostic_position(context)
    return next((node for node in unit.nodes("include") if node.line == line), None)


def _targets(unit: CppUnit, context: FixContext, paths: frozenset[str]) -> list[tuple[int, str | None]]:
    """
        Line and resolved project file of every include of a unit.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.
        paths : frozenset[str]
            The project paths.

        Returns
        ----------
        list[tuple[int, str | None]]
            (line, resolved path), in source order.
    """
    return [(node.line, resolved_include(context, str(node.fields.get("target", "")), paths=paths)) for node in unit.nodes("include")]


class IncludeForm(ProvenFixer):
    """
        The form of an include (`CPPCORE-SF12` `form`, `CPPGOOGLE-H5` `angled_project_header` and `relative_path`):
        `<dir/x.h>` becomes `"dir/x.h"` for a project header, `"lib/x.h"` becomes `<lib/x.h>` for a project header that is
        not relative to the including file, and `"../util/x.h"` becomes `"util/x.h"`, the path from the project root.
        The direction follows the `check` of the diagnostic (`form`, `quoted_project`, `relative_paths`). The compiler
        searches the two forms in different directories, so the fix is proposed only when the new form cannot name
        another project file (a file relative to the including one beside another that ends with the path, several files
        that end with the new path), and never for a target without an extension (it may be a standard header). An include built by a macro is left
        alone. The proof: only the operand of the include changed, and every include names the same project file.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `include_form`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_include_targets`.
    """

    kind = "include_form"
    description = "Write the include in the expected form."
    proofs = ("same_include_targets",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the operand of the include at the diagnostic.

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
        node: CppNode | None = _include_at(unit, context)
        operand: CppToken | None = _operand(unit, node) if node is not None else None
        if node is None or operand is None:
            return ()
        paths: frozenset[str] = project_paths(context)
        target: str = str(node.fields.get("target", ""))
        resolved: str | None = resolved_include(context, target, paths=paths)
        if resolved is None or not posixpath.splitext(target)[1]:
            return ()
        checks: frozenset[str] = _checks(context.parameters.get("check"))
        sibling: str = posixpath.normpath(posixpath.join(posixpath.dirname(context.source.path), target))
        others: list[str] = [path for path in paths if (path == target or path.endswith("/" + target)) and path != sibling]
        if "relative_paths" in checks and any(part in (".", "..") for part in target.split("/")):
            if resolved_include(context, resolved, paths=paths) != resolved:
                return ()
            return (Edit(operand.offset, operand.end_offset, f"{operand.text[0]}{resolved}{operand.text[-1]}"),)
        if operand.kind == "header_name" and ("quoted_project" in checks or ("form" in checks and sibling in paths)):
            if sibling in paths and others:
                return ()
            return (Edit(operand.offset, operand.end_offset, f'"{target}"'),)
        if operand.kind == "string" and "form" in checks and sibling not in paths:
            return (Edit(operand.offset, operand.end_offset, f"<{target}>"),)
        return ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            One include operand changed, every include names the same project file.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or len(changes[0]) != 1 or len(changes[1]) != 1:
            return "the fix changes more than one include operand"
        paths: frozenset[str] = project_paths(context)
        old: list[tuple[int, str | None]] = _targets(before, context, paths)
        if old != _targets(after, context, paths) or any(path is None for line, path in old if line == diagnostic_position(context)[0]):
            return "an include names another file"
        return None


class IncludeOwnHeader(ProvenFixer):
    """
        `#include "<own header>"` as the first include of a source file that does not include its interface
        (`CPPCORE-SF5`): the file name when the header is in the same directory, else its path from the project root,
        followed by a blank line. The header may declare names that conflict with the file (a compile error, never a
        silent change). A file whose first directive is not an include (`#define _GNU_SOURCE`, `#pragma`), whose first
        include is in a conditional block, or whose new include would name another file is left alone. The proof: only
        directive lines are added, and the new include names the header.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `include_own_header`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `directives_only`.
    """

    kind = "include_own_header"
    description = "Include the header of the file first."
    proofs = ("directives_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert the include of the header the diagnostic names before the first include.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        match: re.Match[str] | None = OWN_HEADER.search(str(context.diagnostic.data.get("detail") or ""))
        if match is None or is_header(context):
            return ()
        unit: CppUnit = analysed(context)
        header: str = match.group("path")
        paths: frozenset[str] = project_paths(context)
        target: str = posixpath.basename(header) if posixpath.dirname(header) == posixpath.dirname(context.source.path) else header
        if resolved_include(context, target, paths=paths) != header:
            return ()
        directives: list[CppToken] = [token for token in unit.tokens if token.kind == "directive"]
        includes: list[CppNode] = base_includes(unit)
        eol: str = eol_of(unit)
        line: str = f'#include "{target}"'
        if not directives:
            start: int = self._code_start(unit)
            return (Edit(start, start, f"{line}{eol}{eol}"),)
        if directives[0].text.lstrip("#%: \t") != "include" or not includes or includes[0].first is not directives[0]:
            return ()
        start = context.source.lines[directives[0].line - 1].start
        return (Edit(start, start, f"{line}{eol}{eol}"),)

    @staticmethod
    def _code_start(unit: CppUnit) -> int:
        """
            Start of the line of the first token that is not whitespace or a comment.

            Parameters
            ----------
            unit : CppUnit
                The unit.

            Returns
            ----------
            int
                The offset (the end of the text for a file of comments only).
        """
        for token in unit.tokens:
            if token.kind not in ("whitespace", "newline", "comment"):
                return unit.source.lines[token.line - 1].start
        return len(unit.source.text)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Only directive lines added: an include and its operand.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        reason: str | None = directives_only(before, after)
        if reason is not None:
            return reason
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or changes[0] or sorted(item.startswith("#") for item in changes[1]) != [False, True] or "#include" not in changes[1]:
            return "the fix adds more than one include"
        return None


class AddUndef(ProvenFixer):
    """
        `#undef NAME` after the last use of a macro of a source file (`CPPGOOGLE-X7` `undef`): on the line after the
        top-level declaration or directive that holds the last use, or at the end of the file when the last use is
        inside a function. A macro used in the body of another macro (it may be expanded after the `#undef`), a macro
        defined or used in a conditional block, a source file with an include after the definition (a later included file
        may use the macro), a macro that is already undefined, and a macro defined in a header are left alone. The proof:
        only the `#undef` line is added, and no use of the macro follows it.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `add_undef`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `no_use_after_undef`.
    """

    kind = "add_undef"
    description = "Undefine the macro after its last use."
    proofs = ("no_use_after_undef",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert the `#undef` of the macro the diagnostic points at.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        if is_header(context):
            return ()
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        definition: CppNode | None = next((node for node in unit.nodes("macro_definition") if node.line == line), None)
        name: str = str(definition.name or "") if definition is not None else ""
        if definition is None or definition.last is None or not name or conditional_depth(unit, definition.first) > 0:  # type: ignore[arg-type]
            return ()
        uses: list[CppToken] = []
        for token in unit.tokens[definition.last.index + 1:]:
            if token.kind == "directive" and token.text.lstrip("#%: \t") == "include":
                return ()
            if token.kind == "identifier" and token.text == name:
                if token.in_macro_body or token.in_directive:
                    return ()
                uses.append(token)
        if not uses or any(conditional_depth(unit, token) > 0 for token in uses):
            return ()
        last: CppToken = uses[-1]
        item: CppNode | None = next((child for child in unit.tree.children if child.first is not None and child.start_offset <= last.offset < child.end_offset), None)
        if item is None:
            return ()
        eol: str = eol_of(unit)
        text: str = context.source.text
        if item.kind == "function_definition" or any(node.kind == "function_definition" for node in item.walk()):
            end: int = len(text)
            prefix: str = "" if not text or text.endswith(("\n", "\r")) else eol
            return (Edit(end, end, f"{prefix}{eol}#undef {name}{eol}"),)
        holder: Any = context.source.lines[item.end_line - 1]
        offset: int = holder.start + len(holder.text) + len(holder.eol)
        return (Edit(offset, offset, f"#undef {name}{eol}"),) if holder.eol else (Edit(len(text), len(text), f"{eol}#undef {name}{eol}"),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Only `#undef NAME` added, and no use of `NAME` after it.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        reason: str | None = directives_only(before, after)
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if reason is not None or changes is None or changes[0] or len(changes[1]) != 2 or "#undef" not in changes[1]:
            return reason or "the fix adds more than an #undef"
        name: str = next(item for item in changes[1] if item != "#undef")
        undefs: list[CppToken] = [token for token in after.tokens if token.kind == "directive" and token.text.lstrip("#%: \t") == "undef"
                                  and token.index + 2 < len(after.tokens) and after.tokens[token.index + 2].text == name]
        if not undefs or any(token.kind == "identifier" and token.text == name for token in after.tokens[undefs[-1].index + 3:]):
            return "the macro is used after its #undef"
        return None


class MoveInclude(ProvenFixer):
    """
        A late `#include` (`CPPCORE-SF4`) moved into the first include block of the file, where `cpp:sort_includes`
        would put it (`tokens.include_edits`, CPP5); its line is removed, with one of the blank lines around it when it
        stood between two. The header is then read before the declarations that preceded it (one it needed makes a
        compile error). A file without an include before its first declaration, a late include inside a conditional
        block, a namespace or a linkage block, an include with a comment on its line or right above it, an include the
        first block already has, and a directive other than an include between the first block and the late include
        (`#define`, `#if`, `#pragma`) are left alone. The proof: the same tokens in another order
        (`token_permutation`), the comments unchanged.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `move_include`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `token_permutation`.
    """

    kind = "move_include"
    description = "Move the include to the first include block."
    proofs = ("token_permutation",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert the late include at the diagnostic into the first include block and remove its line.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, ("include",), line, column)
        code: CppToken | None = next((token for token in unit.tokens if token.is_significant), None)
        if node is None or code is None or node.parent is None or node.parent.kind != "file" or node.line != node.end_line or node.start_offset < code.offset:
            return ()
        includes: list[CppNode] = base_includes(unit)
        if not any(item is node for item in includes):
            return ()
        early: list[CppNode] = [item for item in includes if item.start_offset < code.offset]
        late: list[CppNode] = [item for item in unit.nodes("include") if item.start_offset > code.offset]
        if not early or early[-1].last is None or node.first is None:
            return ()
        for token in unit.tokens[early[-1].last.index + 1:node.first.index]:
            if token.kind == "directive" and token.text.lstrip("#%: \t") != "include":
                return ()
        lines: Any = context.source.lines
        if any(token.kind == "comment" and token.line == node.line for token in unit.tokens) or (node.line > 1 and lines[node.line - 2].text.lstrip().startswith("//")):
            return ()
        row: Any = lines[node.line - 1]
        insertion: tuple[Edit, ...] | None = include_edits(context, unit, str(node.fields.get("target", "")), bool(node.fields.get("angled")),
                                                           ignore=late, line=row.text.strip())
        if not insertion or any(edit.start > code.offset for edit in insertion):
            return ()
        start: int = row.start
        end: int = row.start + len(row.text) + len(row.eol)
        blank_before: bool = node.line > 1 and not lines[node.line - 2].text.strip()
        blank_after: bool = node.line == len(lines) or not lines[node.line].text.strip()
        if blank_before and blank_after:
            start = lines[node.line - 2].start
        return (*insertion, Edit(start, end, ""))

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same tokens in another order, the comments unchanged.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        if [token.text for token in before.tokens if token.kind == "comment"] != [token.text for token in after.tokens if token.kind == "comment"]:
            return "the fix changes a comment"
        return token_permutation(before, after)


def conditional_depth(unit: CppUnit, token: CppToken) -> int:
    """
        Number of conditional blocks (`#if`, `#ifdef`, `#ifndef` ... `#endif`) open at a token, the include guard aside
        (a source file has none).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        int
            The depth.
    """
    depth: int = 0
    for item in unit.tokens[:token.index]:
        if item.kind != "directive":
            continue
        name: str = item.text.lstrip("#%: \t")
        if name in CONDITIONALS:
            depth += 1
        elif name == CONDITIONAL_END:
            depth -= 1
    return depth
