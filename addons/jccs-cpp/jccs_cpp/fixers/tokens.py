"""
    Unsafe fixers of the C++ addon (plan 24, section 8): they change tokens, so rules declare them `fix = unsafe` and
    `jccs check --fix` only lists them (FIX-08). Each one re-analyses the file and finds the construct at the position
    of the diagnostic; when it finds nothing it can change safely for the reader, it proposes no edit. Most of them
    prove their fix (`ProvenFixer`, plan 28 C-45 to C-51), and `include_edits` is the include insertion helper of the
    other fixers (CPP5).
"""
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_cpp.constants import INCLUDE_GROUPS, LANGUAGES, LOOP_AND_IF_KINDS, NON_IDENTIFIER
from jccs_cpp.facts import guard_of
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, innermost, line_tokens, project_paths, resolved_include
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.layout import (
    NamespaceComment, control_bodies, eol_of, issues_at, leading, merged, namespace_comment_issues, syntax_after,
    syntax_before,
)
from jccs_cpp.primitives.expressions import NullPointer, base_includes, include_group, value_unused
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import same_code, token_changes


__all__ = [
    "AddBraces", "AddIncludeGuard", "MoveConst", "NamespaceCommentFixer", "RemoveVoidParameter", "SortIncludes", "UsePreincrement", "UseNullptr",
    "guard_name", "include_edits", "sortable_blocks", "token_permutation",
]


# Keywords that may be part of the type a `const` is moved in front of.
TYPE_KEYWORDS: frozenset[str] = frozenset({
    "auto", "bool", "char", "char8_t", "char16_t", "char32_t", "double", "float", "int", "long", "short", "signed", "unsigned", "void",
    "wchar_t", "typename",
})

# cv-qualifiers `cpp:move_const` moves in front of their type.
CV_QUALIFIERS: frozenset[str] = frozenset({"const", "volatile"})

# Default guard pattern of `cpp:include_guard` (plan 24, section 7.5).
DEFAULT_GUARD_PATTERN: str = "{PROJECT}_{PATH}_{FILE}_H_"

# `expected` value of a diagnostic of `cpp:include_guard` that asks for `#pragma once`, and the line the fix writes.
PRAGMA_ONCE: str = "#pragma once"

# Data keys of a diagnostic that may hold the expected guard name, tried in order.
GUARD_DATA_KEYS: tuple[str, ...] = ("expected", "guard", "expected_guard")

# Data key of a diagnostic that may hold the `{PROJECT}` value.
PROJECT_DATA_KEY: str = "project"

# A C++ identifier (the expected guard name must be one).
IDENTIFIER: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# A line holding a `//` comment only.
COMMENT_LINE: re.Pattern[str] = re.compile(r"^[ \t]*//")


# A preprocessor line a sortable conditional block may hold: a conditional directive or an include.
BLOCK_DIRECTIVE: re.Pattern[str] = re.compile(r"^[ \t]*#[ \t]*(?P<name>if|ifdef|ifndef|elif|else|endif|include)\b(?P<rest>.*)$")

# Directives that open a conditional block.
OPENING_DIRECTIVES: frozenset[str] = frozenset({"if", "ifdef", "ifndef"})

# Directives whose condition is read.
CONDITION_DIRECTIVES: frozenset[str] = frozenset({"if", "ifdef", "ifndef", "elif"})

# Macros the compiler predefines (no header defines them), the only ones a crossed conditional block may test.
PREDEFINED_MACROS: frozenset[str] = frozenset({
    "_WIN32", "_WIN64", "__linux__", "__linux", "__unix__", "__unix", "__APPLE__", "__MACH__", "__FreeBSD__", "__NetBSD__", "__OpenBSD__",
    "__DragonFly__", "__ANDROID__", "__EMSCRIPTEN__", "__CYGWIN__", "__MINGW32__", "__MINGW64__", "__cplusplus", "_MSC_VER", "__GNUC__",
    "__GNUC_MINOR__", "__clang__", "__clang_major__", "__INTEL_COMPILER", "__x86_64__", "__i386__", "__aarch64__", "__arm__", "_M_X64",
    "_M_IX86", "_M_ARM64", "__STDC_HOSTED__",
})

# Operators and functions of a condition that read no macro.
CONDITION_KEYWORDS: frozenset[str] = frozenset({"defined", "__has_include", "__has_include_next"})

# Operand of `__has_include` (a header name, never a macro).
HAS_INCLUDE: re.Pattern[str] = re.compile(r"__has_include(?:_next)?\s*\(\s*(?:<[^>]*>|\"[^\"]*\")\s*\)")

# Words of a condition.
CONDITION_WORD: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _predefined_condition(name: str, rest: str) -> bool:
    """
        Whether the condition of a conditional directive tests only macros the compiler predefines.

        Parameters
        ----------
        name : str
            The directive (`if`, `ifdef`, `ifndef`, `elif`).
        rest : str
            Its text after the name.

        Returns
        ----------
        bool
            True when no header can change its value.
    """
    condition: str = re.sub(r"/\*.*?\*/|//.*$", " ", rest)
    if "/*" in condition or condition.rstrip().endswith("\\"):
        return False
    words: list[str] = CONDITION_WORD.findall(HAS_INCLUDE.sub(" 1 ", condition))
    if name in ("ifdef", "ifndef"):
        return len(words) == 1 and words[0] in PREDEFINED_MACROS
    return bool(words) and all(word in PREDEFINED_MACROS or word in CONDITION_KEYWORDS for word in words)


def _block_end(lines: Sequence[Any], start: int) -> int | None:
    """
        Last line of the conditional block that starts at a line, when the block can be crossed by `cpp:sort_includes`:
        every line is blank, a `//` comment, an include or a conditional directive on predefined macros.

        Parameters
        ----------
        lines : Sequence[Any]
            Lines of the file.
        start : int
            1-based line of its `#if`, `#ifdef` or `#ifndef`.

        Returns
        ----------
        int | None
            The line of its `#endif`, or None.
    """
    depth: int = 0
    for number in range(start, len(lines) + 1):
        text: str = lines[number - 1].text
        if not text.strip() or COMMENT_LINE.match(text):
            continue
        match: re.Match[str] | None = BLOCK_DIRECTIVE.match(text)
        if match is None or text.rstrip().endswith("\\"):
            return None
        name: str = match.group("name")
        if name in CONDITION_DIRECTIVES and not _predefined_condition(name, match.group("rest")):
            return None
        if name in OPENING_DIRECTIVES:
            depth += 1
        elif name == "endif":
            depth -= 1
            if depth == 0:
                return number
    return None


def sortable_blocks(lines: Sequence[Any]) -> dict[int, int]:
    """
        Conditional blocks `cpp:sort_includes` sorts the includes around (plan 28, C-49): those whose conditions test
        only predefined macros and that hold only includes, by first line.

        Parameters
        ----------
        lines : Sequence[Any]
            Lines of the file.

        Returns
        ----------
        dict[int, int]
            Last line of each block, by its first line.
    """
    blocks: dict[int, int] = {}
    number: int = 1
    while number <= len(lines):
        match: re.Match[str] | None = BLOCK_DIRECTIVE.match(lines[number - 1].text)
        end: int | None = _block_end(lines, number) if match is not None and match.group("name") in OPENING_DIRECTIVES else None
        if end is not None:
            blocks[number] = end
            number = end + 1
        else:
            number += 1
    return blocks


class UseNullptr(ProvenFixer):
    """
        Replace `NULL` by `nullptr` (`null` checks), and the literal `0` that `cpp:null_pointer` reports as a null
        pointer (`zero` checks, heuristic, plan 28 C-02): a pointer initialiser, an `=`, `==` or `!=` with a pointer the
        file declares, a `return 0` of a pointer function. The token is exactly `0` (never `0L`, `'\\0'` or `0x0`); a
        `0` in a directive or a macro body is left alone. The pointer names are matched by name: a non-pointer of the
        same name in another scope becomes a compile error, never a silent change. The proof: one `NULL` or `0` token
        replaced by `nullptr`, nothing else.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `use_nullptr`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `null_pointer_token`.
    """

    kind = "use_nullptr"
    description = "Replace NULL or a null pointer 0 by nullptr."
    proofs = ("null_pointer_token",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `NULL` at the diagnostic (or the first one after it on its line), or the `0` the diagnostic
            points at when `cpp:null_pointer` reports it.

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
            if token.kind == "number" and token.column == column and token.text == "0" and not token.in_directive and not token.in_macro_body:
                if any((finding.line, finding.column) == (line, column) for finding in NullPointer._zeros(context.source.path, unit)):
                    return (Edit(token.offset, token.end_offset, "nullptr"),)
                return ()
        return ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            One `NULL` or `0` replaced by `nullptr`, no parse error added.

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
        if changes is None or changes[1] != ["nullptr"] or changes[0] not in (["NULL"], ["0"]):
            return "the fix changes more than one null pointer token"
        return None


class RemoveVoidParameter(ProvenFixer):
    """
        Turn `f(void)` into `f()`. The parameter list may span lines (`f(` newline `void)`); when it holds a comment,
        only `void` and the spaces after it go (`g(void /* nothing */)` becomes `g(/* nothing */)`, plan 28 C-46). The
        proof: `void` is the only token removed, none is inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `remove_void_parameter`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `removed_void_only`.
    """

    kind = "remove_void_parameter"
    description = "Remove the void of an empty parameter list."
    proofs = ("removed_void_only",)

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
        inside: list[CppToken] = list(unit.tokens[opening.index + 1:closing.index])
        if any(token.kind not in ("whitespace", "newline", "comment", "keyword") or token.in_directive or token.in_macro_body for token in inside):
            return ()
        if any(token.kind == "comment" for token in inside):
            end: int = void.end_offset
            index: int = void.index + 1
            while index < closing.index and unit.tokens[index].kind == "whitespace":
                end = unit.tokens[index].end_offset
                index += 1
            return (Edit(void.offset, end, ""),)
        return (Edit(opening.end_offset, closing.offset, ""),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `void` removed, nothing inserted, no parse error added.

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
        if changes != (["void"], []):
            return "the fix changes more than the removed void"
        return None


class MoveConst(ProvenFixer):
    """
        Move east cv-qualifiers in front of their type: `int const x` becomes `const int x`, `std::string const& s`
        becomes `const std::string& s`, and `int const volatile x` (or `int volatile x`, plan 28 C-45) moves every
        qualifier of the run in one fix: `const volatile int x`. A qualifier after `*` (a const pointer) is never moved.
        The proof: the same tokens in another order, no parse error added.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `move_const`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `token_permutation`.
    """

    kind = "move_const"
    description = "Write const and volatile before the type."
    proofs = ("token_permutation",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the first run of east cv-qualifiers at or after the diagnostic on its line.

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
            if token.kind != "keyword" or token.text not in CV_QUALIFIERS or token.in_directive or token.in_macro_body:
                continue
            start: CppToken | None = _type_start(unit, token)
            previous: CppToken | None = syntax_before(unit, token)
            if start is None or previous is None:
                continue
            run: list[CppToken] = [token]
            following: CppToken | None = syntax_after(unit, token)
            while following is not None and following.kind == "keyword" and following.text in CV_QUALIFIERS and following.text not in (item.text for item in run):
                run.append(following)
                following = syntax_after(unit, following)
            if any(item.kind == "comment" for item in unit.tokens[previous.index:run[-1].index + 1]):
                return ()
            moved: str = "".join(f"{item.text} " for item in run)
            return (Edit(start.offset, start.offset, moved), Edit(previous.end_offset, run[-1].end_offset, ""))
        return ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same tokens in another order, no parse error added.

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
        return token_permutation(before, after)


def token_permutation(before: CppUnit, after: CppUnit) -> str | None:
    """
        Proof `token_permutation`: the code tokens an edit removed are the ones it inserted, in another order, and no
        parse error is added.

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
    changes: tuple[list[str], list[str]] | None = token_changes(before, after)
    if changes is None:
        return "the fix adds a parse error"
    if Counter(changes[0]) != Counter(changes[1]) or not changes[0]:
        return f"the fix removes {changes[0]} and inserts {changes[1]}"
    return None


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


class AddIncludeGuard(ProvenFixer):
    """
        Give a header its protection. Guard style: rename the guard it has (the operand of `#ifndef X` or of
        `#if !defined(X)`, the `#define` and the comment of the `#endif`), replace `#pragma once`, or wrap the header in
        `#ifndef NAME` / `#define NAME` ... `#endif  // NAME`. The name is the `expected` value of the diagnostic when
        the check gives one, else the `pattern` of the check with the path of the header. `#pragma once` style (the
        `expected` value `#pragma once`): replace the guard by `#pragma once`, or add it. The guard is the one
        `cpp:include_guard` sees (`facts.guard_of`): a header that starts with a configuration default (`#ifndef SIZE` /
        `#define SIZE 64` / `#endif`, then code) has none (plan 28, C-48). The proof: the tokens outside directive lines
        are unchanged.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `add_include_guard`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `directives_only`.
    """

    kind = "add_include_guard"
    description = "Add or rename the include guard."
    proofs = ("directives_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that give the header the expected guard or `#pragma once`.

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
        found: dict[str, str] = guard_of(unit.tokens)
        directives: list[CppToken] = [token for token in unit.tokens if token.kind == "directive"]
        if data.get("expected") == PRAGMA_ONCE or (context.parameters.get("style") == "pragma_once" and not data.get("expected")):
            return self._pragma_once(context, unit, found, directives)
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
        if found["style"] == "guard":
            current: CppToken | None = _guard_operand(unit, directives[0], found["macro"])
            defined: CppToken | None = _operand(unit, directives[1])
            if current is None or defined is None or defined.text != found["macro"] or current.text == name:
                return ()
            edits: list[Edit] = [Edit(current.offset, current.end_offset, name), Edit(defined.offset, defined.end_offset, name)]
            for token in unit.tokens[directives[-1].index:]:
                if token.kind == "comment" and token.line == directives[-1].line and current.text in token.text:
                    edits.append(Edit(token.offset, token.end_offset, token.text.replace(current.text, name)))
            return tuple(edits)
        opening: str = f"#ifndef {name}{eol}#define {name}{eol}"
        closing: str = ("" if text.endswith(("\n", "\r")) or not text else eol) + f"{eol}#endif  // {name}{eol}"
        if found["style"] == "pragma_once":
            pragma: CppToken | None = _pragma_once(unit, directives)
            if pragma is None:
                return ()
            end: int = pragma.offset
            while end < len(text) and text[end] not in "\r\n":
                end += 1
            return (Edit(pragma.offset, end, opening.rstrip("\r\n")), Edit(len(text), len(text), closing))
        start: int = _protection_start(unit)
        return (Edit(start, start, opening + eol), Edit(len(text), len(text), closing))

    @staticmethod
    def _pragma_once(context: FixContext, unit: CppUnit, found: dict[str, str], directives: list[CppToken]) -> tuple[Edit, ...]:
        """
            Edits of the `#pragma once` style: the guard replaced (its `#ifndef` line written `#pragma once`, its
            `#define` and `#endif` lines and the blank lines before the `#endif` removed), or the pragma added.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : CppUnit
                The unit.
            found : dict[str, str]
                The protection of the header (`facts.guard_of`).
            directives : list[CppToken]
                The directive tokens of the header.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        lines: Sequence[Any] = context.source.lines
        eol: str = eol_of(unit)
        if found["style"] == "pragma_once":
            return ()
        if found["style"] == "none":
            start: int = _protection_start(unit)
            return (Edit(start, start, f"{PRAGMA_ONCE}{eol}{eol}"),)
        opening: Any = lines[directives[0].line - 1]
        define: Any = lines[directives[1].line - 1]
        if directives[1].line != directives[0].line + 1 or any(token.kind == "line_splice" for token in unit.tokens[directives[0].index:directives[1].index]):
            return ()
        last: int = directives[-1].line
        first_removed: int = last
        while first_removed > 1 and not lines[first_removed - 2].text.strip() and first_removed - 1 > directives[1].line:
            first_removed -= 1
        if any(token.kind == "line_splice" or (token.line > last and token.kind not in ("whitespace", "newline")) for token in unit.tokens[directives[-1].index:]):
            return ()
        return (Edit(opening.start, define.start + len(define.text) + len(define.eol), f"{PRAGMA_ONCE}{eol}"),
                Edit(lines[first_removed - 1].start, len(context.source.text), ""))

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The tokens outside directive lines are unchanged, no parse error added.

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
        outside: tuple[list[tuple[str, str]], list[tuple[str, str]]] = tuple(  # type: ignore[assignment]
            [(item.kind, item.text) for item in unit.tokens if not item.in_directive and item.kind not in ("whitespace", "newline", "comment")]
            for unit in (before, after))
        if outside[0] != outside[1]:
            return "the fix changes code outside directive lines"
        if token_changes(before, after) is None:
            return "the fix adds a parse error"
        return None


def _protection_start(unit: CppUnit) -> int:
    """
        Offset where a protection goes: the start of the line of the first token that is not whitespace or a comment
        (after the file comment), or the end of the text.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        int
            The offset.
    """
    for token in unit.tokens:
        if token.kind in ("whitespace", "newline", "comment"):
            continue
        return unit.source.lines[token.line - 1].start if token.line - 1 < len(unit.source.lines) else token.offset
    return len(unit.source.text)


def _pragma_once(unit: CppUnit, directives: list[CppToken]) -> CppToken | None:
    """
        The `#pragma once` directive of a header.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        directives : list[CppToken]
            Its directive tokens.

        Returns
        ----------
        CppToken | None
            The directive token, or None.
    """
    for token in directives:
        operand: CppToken | None = _operand(unit, token)
        if token.text.lstrip("#%: \t") == "pragma" and operand is not None and operand.text == "once":
            return token
    return None


def _guard_operand(unit: CppUnit, directive: CppToken, macro: str) -> CppToken | None:
    """
        Guard macro token of the opening directive of a guard: the operand of `#ifndef X`, or `X` in
        `#if !defined(X)` / `#if !defined X`.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        directive : CppToken
            The `#ifndef` or `#if` token.
        macro : str
            The guard macro (`facts.guard_of`).

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    for token in unit.tokens[directive.index + 1:]:
        if not token.in_directive:
            return None
        if token.kind == "identifier" and token.text == macro:
            return token
    return None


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


class NamespaceCommentFixer(ProvenFixer):
    """
        Add `// namespace <name>` after the closing brace of a namespace, or correct the comment there
        (`cpp:namespace_comment`). The proof (plan 28, C-51): only comments and whitespace change (`same_code`).
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `namespace_comment`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_code`.
    """

    kind = "namespace_comment"
    description = "Add the namespace closing comment."
    proofs = ("same_code",)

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

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Only comments, whitespace and newlines changed.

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
        return same_code(before, after)


class UsePreincrement(ProvenFixer):
    """
        Turn `i++` into `++i` (and `i--` into `--i`) when the value is not used: an expression statement, the increment
        of a `for`, or an operand of a comma operator whose value is not used (`i++, j++`, plan 28 C-47), as
        `cpp:increment_form` decides (`primitives.expressions.value_unused`). The proof: the same tokens in another
        order, no parse error added.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `use_preincrement`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `token_permutation`.
    """

    kind = "use_preincrement"
    description = "Use the prefix form of the increment."
    proofs = ("token_permutation",)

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
            operand: Any = node.fields.get("operand")
            if not value_unused(node) or not isinstance(operand, CppNode) or operand.first is None or node.last is None or node.last.in_macro_body:
                continue
            operator: CppToken = node.last
            return (Edit(operand.first.offset, operand.first.offset, operator.text), Edit(operator.offset, operator.end_offset, ""))
        return ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same tokens in another order, no parse error added.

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
        return token_permutation(before, after)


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


class SortIncludes(ProvenFixer):
    """
        Reorder the block of `#include` lines at the diagnostic into the groups of the check (`groups`, default: related,
        C system, C++ standard, other libraries, project), one blank line between groups (`blank_line_between`),
        alphabetical inside a group (`alphabetical`). The groups are those of `cpp:include_order`
        (`primitives.expressions.include_group`, with the project resolution of quoted headers and the test suffixes of
        the related header, plan 28 C-49), and a `//` comment line right above an include moves with it. The includes
        on both sides of a conditional block are sorted as one sequence, as the check reads them: the block stays in
        place and keeps its own includes, each run of includes around it keeps its number of lines. Only a block whose
        conditions test macros the compiler predefines (`_WIN32`, `__linux__`, `__has_include(...)`) and that holds only
        includes is crossed: a condition on a macro a header may define would change its branch. A block with another
        comment, another directive or another conditional block is left alone. The proof: the same directives and
        comments in another order.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `sort_includes`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `token_permutation`.
    """

    kind = "sort_includes"
    description = "Sort the includes into groups."
    proofs = ("token_permutation",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            One edit per run of includes of the block (one run when no conditional block splits it).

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
        lines: Sequence[Any] = context.source.lines
        includes: dict[int, CppNode] = {node.line: node for node in base_includes(unit) if node.line == node.end_line}
        blocks: dict[int, int] = sortable_blocks(lines)
        ends: dict[int, int] = {end: begin for begin, end in blocks.items()}
        line, _ = diagnostic_position(context)
        if line not in includes:
            return ()
        first: int = line
        while first > 1 and (first - 1 in includes or first - 1 in ends or not lines[first - 2].text.strip() or COMMENT_LINE.match(lines[first - 2].text)):
            if first - 1 in ends:
                first = ends[first - 1]
                continue
            top: int = first - 1
            while top > 1 and COMMENT_LINE.match(lines[top - 1].text) and COMMENT_LINE.match(lines[top - 2].text):
                top -= 1
            if COMMENT_LINE.match(lines[top - 1].text) and (top == 1 or (top - 1 not in includes and top - 1 not in ends and lines[top - 2].text.strip())):
                break
            first = top
        last: int = line
        while last < len(lines) and (last + 1 in includes or last + 1 in blocks or not lines[last].text.strip() or COMMENT_LINE.match(lines[last].text)):
            last = blocks.get(last + 1, last + 1)
        while first < line and first not in blocks and (not lines[first - 1].text.strip()
                                                       or (COMMENT_LINE.match(lines[first - 1].text) and not _attached(includes, lines, first))):
            first += 1
        while last > line and last not in includes:
            last = ends.get(last, last) - 1 if last in ends else last - 1
        runs: list[list[tuple[CppNode, list[str]]]] = [[]]
        spans: list[list[int]] = [[]]
        pending: list[str] = []
        number: int = first
        while number <= last:
            text: str = lines[number - 1].text
            if number in blocks:
                if pending:
                    return ()
                runs.append([])
                spans.append([])
                number = blocks[number] + 1
                continue
            if number in includes:
                spans[-1].extend([number - len(pending), number])
                runs[-1].append((includes[number], [*pending, text]))
                pending = []
            elif COMMENT_LINE.match(text):
                if not _attached(includes, lines, number):
                    return ()
                pending.append(text)
            elif text.strip() or pending:
                return ()
            number += 1
        groups: Any = context.parameters.get("groups") or INCLUDE_GROUPS
        order: list[str] = [str(item).strip() for item in (groups if isinstance(groups, (list, tuple)) else str(groups).split(","))]
        paths: frozenset[str] = project_paths(context)
        ranked: list[tuple[int, str, list[str]]] = []
        for run in runs:
            for node, texts in run:
                ranked.append((_group_rank(context, node, order, paths), str(node.fields.get("target", "")), texts))
        if context.parameters.get("alphabetical", True):
            ranked.sort(key=lambda entry: (entry[0], entry[1].lower()))
        else:
            ranked.sort(key=lambda entry: entry[0])
        eol: str = lines[first - 1].eol or "\n"
        separator: str = eol + eol if context.parameters.get("blank_line_between", True) else eol
        edits: list[Edit] = []
        taken: int = 0
        for run, span in zip(runs, spans):
            if not run:
                continue
            entries: list[tuple[int, str, list[str]]] = ranked[taken:taken + len(run)]
            taken += len(run)
            pieces: list[str] = []
            for position, (rank, _, texts) in enumerate(entries):
                if position:
                    pieces.append(separator if rank != entries[position - 1][0] else eol)
                pieces.append(eol.join(texts))
            start: int = lines[min(span) - 1].start
            end: int = lines[max(span) - 1].start + len(lines[max(span) - 1].text)
            if context.source.text[start:end] != "".join(pieces):
                edits.append(Edit(start, end, "".join(pieces)))
        return tuple(edits)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same directives and comments in another order, no parse error added.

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
        if Counter(token.text for token in before.tokens if token.kind == "comment") != Counter(token.text for token in after.tokens if token.kind == "comment"):
            return "the fix changes a comment"
        return token_permutation(before, after)


def _attached(includes: Mapping[int, CppNode], lines: Sequence[Any], number: int) -> bool:
    """
        Whether a `//` comment line belongs to the include below it: only comment lines lie between them.

        Parameters
        ----------
        includes : Mapping[int, CppNode]
            Include nodes by line.
        lines : Sequence[Any]
            Lines of the file.
        number : int
            1-based line of the comment.

        Returns
        ----------
        bool
            True when an include follows the comment lines.
    """
    while number <= len(lines) and number not in includes:
        if not COMMENT_LINE.match(lines[number - 1].text):
            return False
        number += 1
    return number in includes


def _group_rank(context: FixContext, node: CppNode, order: Sequence[str], paths: frozenset[str]) -> int:
    """
        Rank of an include in the group order of `cpp:include_order` (`include_group`; unknown groups last).

        Parameters
        ----------
        context : FixContext
            The context.
        node : CppNode
            The `include` node (or one built for a new include).
        order : Sequence[str]
            The group order.
        paths : frozenset[str]
            The project paths.

        Returns
        ----------
        int
            The rank.
    """
    target: str = str(node.fields.get("target", ""))
    group: str = include_group(context.source, node, not node.fields.get("angled") and resolved_include(context, target, paths=paths) is not None)
    return order.index(group) if group in order else len(order)


def include_edits(context: FixContext, unit: CppUnit, target: str, angled: bool, ignore: Sequence[CppNode] = (),
                  line: str | None = None) -> tuple[Edit, ...] | None:
    """
        Include insertion helper (plan 28, CPP5): the edit that adds `#include <target>` (or `"target"`) where
        `cpp:sort_includes` would put it: in its group (`include_group`, the default group order), in alphabetical
        order inside it, a blank line between groups; after the guard when the file has no include. The include is
        never added twice.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            Unit of the file.
        target : str
            Text between the delimiters.
        angled : bool
            Whether the include uses `<...>`.
        ignore : Sequence[CppNode]
            Include nodes treated as absent (`cpp:move_include` moves one of them).
        line : str | None
            Text of the inserted line (None: `#include` and the target).

        Returns
        ----------
        tuple[Edit, ...] | None
            One insertion; empty when the file already includes the target; None when the includes are in a conditional
            block only or the place cannot be found.
    """
    ignored: set[int] = {id(node) for node in ignore}
    includes: list[CppNode] = [node for node in base_includes(unit) if id(node) not in ignored]
    if any(str(node.fields.get("target", "")) == target and bool(node.fields.get("angled")) == angled for node in unit.nodes("include") if id(node) not in ignored):
        return ()
    lines: Sequence[Any] = context.source.lines
    eol: str = context.eol
    line = line or f"#include {'<' if angled else chr(34)}{target}{'>' if angled else chr(34)}"
    paths: frozenset[str] = project_paths(context)
    rank: int = _group_rank(context, CppNode("include", None, None, target=target, angled=angled), INCLUDE_GROUPS, paths)
    if not includes:
        if any(id(node) not in ignored for node in unit.nodes("include")):
            return None
        found: dict[str, str] = guard_of(unit.tokens)
        directives: list[CppToken] = [token for token in unit.tokens if token.kind == "directive"]
        if found["style"] == "guard" and len(directives) >= 2:
            anchor: Any = lines[directives[1].line - 1]
            offset: int = anchor.start + len(anchor.text) + len(anchor.eol)
            return (Edit(offset, offset, f"{eol}{line}{eol}"),)
        start: int = _protection_start(unit)
        return (Edit(start, start, f"{line}{eol}{eol}"),)
    ranks: list[int] = [_group_rank(context, node, INCLUDE_GROUPS, paths) for node in includes]
    before: list[int] = [position for position, (node, other) in enumerate(zip(includes, ranks))
                         if other < rank or (other == rank and str(node.fields.get("target", "")).lower() < target.lower())]
    if not before:
        first: CppNode = includes[0]
        start = lines[first.line - 1].start
        return (Edit(start, start, line + eol + (eol if ranks[0] != rank else "")),)
    previous: int = before[-1]
    if previous + 1 < len(includes) and ranks[previous + 1] == rank and ranks[previous] != rank:
        start = lines[includes[previous + 1].line - 1].start
        return (Edit(start, start, line + eol),)
    anchor = lines[includes[previous].end_line - 1]
    offset = anchor.start + len(anchor.text)
    gap: str = eol if ranks[previous] != rank else ""
    following: str = ""
    if previous + 1 < len(includes) and ranks[previous + 1] != rank and includes[previous + 1].line == includes[previous].end_line + 1:
        following = eol
    return (Edit(offset, offset, f"{eol}{gap}{line}{following}"),)
