"""
    Layout fixers of the Python addon (plan 23, section 6; plan 28, P-03 to P-07, P-09, P-11, P-48): whitespace, blank
    lines, indentation, continuation lines (operators, backslashes), comments, quotes, trailing commas and one-element
    tuples. Each one analyses the file again (`FixContext.unit` is None for an addon language), runs the detection of
    `jccs_python.primitives.layout` with the parameters of the check, and returns the edits of the issue found at the
    place of the diagnostic. Most change layout only, so the rules declare them `safe`, and the verifier of the
    frontend proves every application (PYTHON-19); the comment fixes that change a comment's text (a run of `#`, a
    coding cookie) are `unsafe` and prove each edit with `comments_only`.
"""
import ast
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.primitives import ArgumentSpec
from jccs_python.constants import CLOSING_BRACKETS, LANGUAGE, OPENING_BRACKETS, STRING_PREFIX_PATTERN
from jccs_python.fixers.project import fix_hints, fix_unit
from jccs_python.parsing import quiet_parse
from jccs_python.fixers.proofs import COMMENTS_ONLY_PROOF, comments_only, parse, same_tree
from jccs_python.primitives.code import has_main_guard
from jccs_python.primitives.layout import (NAME_KINDS, NESTED_QUOTES_KEY, BlankLines, Comments, Continuation, FileLayout, Indentation, Issue, Quotes, Spacing,
                                           TrailingCommas, blank_lines_issues, collapse_hashes_edit, comments_issues, continuation_issues, quotes_issues, reindent_edits, spacing_issues,
                                           trailing_commas_issues, with_defaults)
from jccs_python.settings import running_version
from jccs_python.tokens import PythonToken


__all__ = [
    "AddTrailingComma",
    "BackslashToParens",
    "BreakBeforeOperator",
    "CapitalizeComment",
    "FixBlankLines",
    "FixComment",
    "FixContinuation",
    "FixDocstringBlankLines",
    "FixQuotes",
    "FixShebang",
    "FixSpacing",
    "LAYOUT_FIXERS",
    "ParenthesizeTuple",
    "RawDocstring",
    "Reindent",
    "RemoveCodingCookie",
    "RemoveTrailingComma",
    "TripleDoubleQuotes",
    "file_layout",
]


# Triple double quotes.
TRIPLE_DOUBLE: str = '"""'

# First Python version whose f-strings accept strings of their own quote in replacement fields (PEP 701).
NESTED_QUOTES_VERSION: tuple[int, int] = (3, 12)

# Any run of whitespace, removed from comments before `fix_comment` compares them.
WHITESPACE_PATTERN: re.Pattern[str] = re.compile(r"\s+")

# Lines of a file that may hold its coding cookie (PEP 263).
COOKIE_ROWS: int = 2

# A coding cookie as Python reads it (PEP 263): a comment line naming `coding:` or `coding=` and an encoding.
COOKIE_PATTERN: re.Pattern[str] = re.compile(r"[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")

# A comment that is a coding cookie and nothing else: Emacs (`-*- coding: utf-8 -*-`), plain (`coding=utf8`) or Vim
# (`vim: set fileencoding=utf-8 :`) form.
COOKIE_LINE_PATTERN: re.Pattern[str] = re.compile(r"#[ \t]*(?:-\*-[ \t]*)?(?:(?:vim?|ex):[ \t]*(?:set[ \t]+)?)?(?:file)?(?:en)?coding[:=][ \t]*"
                                                  r"(?P<encoding>[-\w.]+)[ \t]*(?:-\*-)?[ \t]*:?[ \t]*")

# Spellings of UTF-8 a removable cookie declares, lower case, `_` read as `-`.
UTF8_NAMES: frozenset[str] = frozenset({"utf-8", "utf8"})

# Statements whose condition `backslash_to_parens` wraps, before the block colon.
WRAPPED_CONDITIONS: frozenset[str] = frozenset({"if", "elif", "while"})

# First Python version whose `with` statement accepts its context managers in parentheses (PEG parser).
PARENTHESIZED_WITH_VERSION: tuple[int, int] = (3, 9)

# Assignment operators after which `backslash_to_parens` wraps the value.
ASSIGNMENTS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", ">>=", "<<=", "&=", "^=", "|=", "@="})

# A line holding only whitespace.
BLANK_PATTERN: re.Pattern[str] = re.compile(r"[ \t\f\v]*")

# Characters after a backslash that make a meaningful escape in a non-raw string (`\n`, `\x41`, `\N{...}`, `\'`, a
# line continuation...): a docstring holding one is never made raw (plan 28, P-08). `\\` is handled apart.
MEANINGFUL_ESCAPES: frozenset[str] = frozenset("\n\r'\"abfnrtvxNuU01234567")

# Shebang line `fix_shebang` writes (PYGOOGLE-M2 `form`, plan 28 P-12).
SHEBANG_LINE: str = "#!/usr/bin/env python3"

# Start of a shebang line.
SHEBANG_START: str = "#!"

# Top-level statements that run the program, as PYGOOGLE-M1 reads them (with an expression statement that is a call or
# an `await`): a module holding one is a script, whose `#!` line `fix_shebang` never removes.
RUNNING_STATEMENTS: tuple[type[ast.stmt], ...] = (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)

# Execute bits of a file mode (user, group, other).
EXECUTE_BITS: int = 0o111

# Project root of a project held in memory: its files are not on disk (`FixContext.root`).
MEMORY_ROOT: str = "."

# Units and abbreviations written in lower case at the start of a comment (`ms`, `px`): `capitalize_comment` leaves
# them alone (plan 28, P-10).
LOWER_CASE_UNITS: frozenset[str] = frozenset({
    "b", "kb", "mb", "gb", "tb", "kib", "mib", "gib", "tib", "ns", "us", "ms", "s", "sec", "min", "h", "hz", "khz", "mhz", "ghz", "px", "pt", "em",
    "rem", "vh", "vw", "dpi", "ppi", "fps", "rpm", "mm", "cm", "m", "km", "nm", "mg", "g", "kg", "ml", "l", "db", "dbm", "kbps", "mbps", "gbps",
    "eg", "ie", "etc", "vs",
})

# Characters that glue the first word of a comment to more text (a path, an attribute, a call, an address): such a
# word is code, left alone by `capitalize_comment`.
WORD_GLUE: str = "_/-@([{<>=*+%$&|~\\"

# First word of a comment as `capitalize_comment` reads it: the text after the `#` run and the whitespace, the word,
# and what follows it.
COMMENT_WORD_PATTERN: re.Pattern[str] = re.compile(r"(?P<lead>#+[ \t]*)(?P<word>[a-z][a-z']*)(?P<rest>.*)", re.DOTALL)


def file_layout(context: FixContext) -> FileLayout:
    """
        Layout of the file of a fix, analysed again as the check analysed it: with the project hints when the fix
        context has a project view, else with the running interpreter as target (docstring flags included; never
        raises; plan 28, PY5).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        FileLayout
            The layout.
    """
    unit: Any = fix_unit(context)
    return FileLayout(context.source.text, unit.tokens)


def api_edits(edits: Sequence[Any]) -> tuple[Edit, ...]:
    """
        Edits of the API from the edits of a detection.

        Parameters
        ----------
        edits : Sequence[Any]
            (start, end, replacement) edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    return tuple(Edit(edit[0], edit[1], edit[2]) for edit in edits)


def apply_edits(text: str, edits: Sequence[Edit]) -> str:
    """
        Text with edits applied (they do not overlap).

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
    for edit in sorted(edits, key=lambda item: (item.start, item.end), reverse=True):
        text = text[:edit.start] + edit.replacement + text[edit.end:]
    return text


def edits_at(context: FixContext, detect: Callable[[FileLayout, Mapping[str, Any]], list[Issue]], specs: Sequence[ArgumentSpec]) -> tuple[Edit, ...]:
    """
        Edits of the issue a detection finds at the place of the diagnostic.

        Parameters
        ----------
        context : FixContext
            The fix context.
        detect : Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
            The detection of the primitive.
        specs : Sequence[ArgumentSpec]
            Parameters of the primitive (for the defaults).

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or nothing when no fixable issue is there.
    """
    location: Any = context.diagnostic.location
    layout: FileLayout = file_layout(context)
    for issue in detect(layout, with_defaults(context.parameters, specs)):
        if issue.line == location.line and issue.column == location.column and issue.edits:
            return api_edits(issue.edits)
    return ()


class DetectionFixer(Fixer):
    """
        Fixer that applies the edits a layout detection attaches to its issues.
        (Fixer)

        Attributes
        ----------
        languages : tuple[str, ...]
            `python` only.
        detect : Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
            The detection.
        specs : Sequence[ArgumentSpec]
            Parameters of its primitive.
    """

    languages = (LANGUAGE,)
    detect: Callable[[FileLayout, Mapping[str, Any]], list[Issue]]
    specs: Sequence[ArgumentSpec] = ()

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the issue at the place of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing can be fixed).
        """
        return edits_at(context, type(self).detect, self.specs)


class FixSpacing(DetectionFixer):
    """
        Fix the whitespace of every `python:spacing` aspect.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_spacing`.
    """

    kind = "fix_spacing"
    description = "Set the whitespace around the token as the style guide states."
    detect = staticmethod(spacing_issues)
    specs = Spacing.parameters


class FixBlankLines(DetectionFixer):
    """
        Fix the blank lines of every `python:blank_lines` aspect.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_blank_lines`.
    """

    kind = "fix_blank_lines"
    description = "Insert or remove blank lines."
    detect = staticmethod(blank_lines_issues)
    specs = BlankLines.parameters


class FixContinuation(DetectionFixer):
    """
        Fix continuation lines: indent them as the visual or hanging indent wants, remove a backslash inside brackets.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_continuation`.
    """

    kind = "fix_continuation"
    description = "Indent the continuation line, or remove the redundant backslash."
    detect = staticmethod(continuation_issues)
    specs = Continuation.parameters


def _hashes_normalised(comment: str) -> str:
    """
        A comment without its leading `#` run and its whitespace, as `comments_only` compares the comments of a
        `fix_comment` edit.

        Parameters
        ----------
        comment : str
            The comment.

        Returns
        ----------
        str
            The normalised text.
    """
    return WHITESPACE_PATTERN.sub("", comment.lstrip("#"))


class FixComment(DetectionFixer):
    """
        Fix the start of comments: the gap before an inline comment, the space after `#` (safe), and a run of `#`
        written as one (plan 28, P-09; unsafe): a block comment `## text` (PYPEP8-E266) and, as the unsafe fallback of
        the safe inline check, an inline `## text`. Banners of `#` only, a shebang on line 1 and `#:` are not reported,
        so never rewritten. Every edit is proven with `comments_only` (same tree, same comments without their leading
        `#` and their whitespace).
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_comment`.
        proofs : tuple[str, ...]
            `comments_only`.
    """

    kind = "fix_comment"
    description = "Set the whitespace and the single # at the start of the comment."
    detect = staticmethod(comments_issues)
    specs = Comments.parameters
    proofs = (COMMENTS_ONLY_PROOF,)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `comments_only` proof (plan 28, C2 and PY1): same tree, and the same comments once their leading `#` run
            and their whitespace are removed.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when only the `#` run and whitespace of comments changed.
        """
        return comments_only(context.source.text, after, _hashes_normalised)

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback of the safe inline check (plan 28, C4): an inline comment that starts with several `#`
            is written with one.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (another aspect, or one `#`).
        """
        if with_defaults(context.parameters, self.specs)["aspect"] != "inline_start":
            return ()
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = next((token for token in layout.tokens if token.kind == "comment" and token.line == location.line
                                          and token.column == location.column), None)
        return api_edits(collapse_hashes_edit(token)) if token is not None else ()

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the fallback: the same `comments_only` proof.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fallback applied.

            Returns
            ----------
            bool
                True when only the `#` run and whitespace of the comment changed.
        """
        return self.proof(context, after)


class RemoveTrailingComma(DetectionFixer):
    """
        Remove a redundant trailing comma on the line of the closing bracket.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `remove_trailing_comma`.
    """

    kind = "remove_trailing_comma"
    description = "Remove the trailing comma."
    detect = staticmethod(trailing_commas_issues)
    specs = TrailingCommas.parameters


class AddTrailingComma(DetectionFixer):
    """
        Add a comma after the last item of a bracket whose closing bracket is on its own line, before a trailing
        comment (plan 28, P-03). The detection skips comprehensions, subscripts and parentheses without a comma, and a
        last `*`, `**` or `/`.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `add_trailing_comma`.
    """

    kind = "add_trailing_comma"
    description = "Add a comma after the last item."
    detect = staticmethod(trailing_commas_issues)
    specs = TrailingCommas.parameters


class ParenthesizeTuple(DetectionFixer):
    """
        Write a one-element tuple in parentheses (PYPEP8-P501; plan 28, P-04): `x = 1,` becomes `x = (1,)`, from the
        token after `=`, `return`, `yield`, `del`, `;` or a block colon (else the start of the statement) to the
        comma. A statement continued with a backslash and a tuple holding a comment are left alone; the edit is
        checked to keep the syntax tree before it is proposed (the verifier proves it again).
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `parenthesize_tuple`.
    """

    kind = "parenthesize_tuple"
    description = "Surround the one-element tuple with parentheses."
    detect = staticmethod(trailing_commas_issues)
    specs = TrailingCommas.parameters

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the tuple at the diagnostic, when the tree of the file stays the same.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing can be fixed).
        """
        edits: tuple[Edit, ...] = edits_at(context, trailing_commas_issues, self.specs)
        tree: ast.Module | None = parse(context.source.text) if edits else None
        if tree is None or not same_tree(tree, apply_edits(context.source.text, edits)):
            return ()
        return edits


class BreakBeforeOperator(DetectionFixer):
    """
        Move a binary operator that ends a line inside brackets to the start of the next line (PYPEP8-W504, a review
        item; plan 28, P-06): `(a +` then `b)` becomes `(a` then `+ b)`. Only whitespace and the operator move, so the
        verifier proves it; a backslash continuation and a comment after the operator are left alone. The
        indentation of the next line is kept: `fix_continuation` re-indents it on a next pass when needed.
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `break_before_operator`.
    """

    kind = "break_before_operator"
    description = "Move the operator to the start of the next line."
    detect = staticmethod(continuation_issues)
    specs = Continuation.parameters


class FixQuotes(DetectionFixer):
    """
        Write a one-quote string with another quote character (plan 28, P-05): the quote most strings of the file use
        (`consistent`), or the other quote with the backslash escapes of the old one removed (`avoid_escape`). A
        string inside a replacement field of an f-string delimited by the new quote is valid from Python 3.12 only
        (PEP 701): it is rewritten only when the target version of the project (plan 28, PY5) and the running
        interpreter are 3.12 or later (never without a project view: the target is then unknown). It skips an implicit concatenation with a comment between its strings, and,
        when removing escapes, an f-string whose replacement fields hold a backslash or another f-string (or a string,
        before 3.12).
        (DetectionFixer)

        Attributes
        ----------
        kind : str
            `fix_quotes`.
    """

    kind = "fix_quotes"
    description = "Write the string with the other quote character."
    detect = staticmethod(quotes_issues)
    specs = Quotes.parameters

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the quote issue at the place of the diagnostic, nested quotes allowed from a 3.12 target.

            Parameters
            ----------
            context : FixContext
                File, diagnostic, check parameters and project view (target version).

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing can be fixed).
        """
        known: bool = bool(getattr(getattr(context, "project", None), "available", False))
        nested: bool = known and min(fix_hints(context).target_version, running_version()) >= NESTED_QUOTES_VERSION
        if not nested:
            return edits_at(context, quotes_issues, self.specs)
        parameters: dict[str, Any] = {**context.parameters, NESTED_QUOTES_KEY: True}
        return edits_at(replace(context, parameters=MappingProxyType(parameters)), quotes_issues, self.specs)


class Reindent(Fixer):
    """
        Indent the whole file with spaces, `indent_size` per block level, as Python reads its blocks (tabs are stops
        of 8): fixes tabs, mixed indentation, sizes that are not a multiple, over-indented blocks and misplaced
        comments at once. Lines inside strings are left alone.
        (Fixer)

        Attributes
        ----------
        kind : str
            `reindent`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "reindent"
    description = "Indent the file with spaces, one level per block."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the reindentation (the same for every diagnostic, so the engine merges them).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when the file is already indented so).
        """
        size: int = with_defaults(context.parameters, Indentation.parameters)["indent_size"]
        layout: FileLayout = file_layout(context)
        return api_edits(reindent_edits(layout, size))


def _string_at(layout: FileLayout, line: int, column: int) -> PythonToken | None:
    """
        String token that starts at a position, else the first string token of its line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        PythonToken | None
            The token, or None.
    """
    candidates: list[PythonToken] = [token for token in layout.tokens if token.kind == "string" and token.line <= line <= token.end_line]
    for token in candidates:
        if token.line == line and token.column == column:
            return token
    return candidates[0] if candidates else None


class TripleDoubleQuotes(Fixer):
    """
        Write a string or a docstring with triple double quotes, when its value allows it: it holds no `\"\"\"`. A
        final `"` is escaped with a backslash, which keeps the value (plan 28, P-48), except in a raw string, where
        the backslash would stay in the value, and in a docstring, where a backslash is reported by PYPEP257-D301
        (and `r` would change the value); a one-quote string ending with `\\` is left alone. f-strings are left alone.
        (Fixer)

        Attributes
        ----------
        kind : str
            `triple_double_quotes`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "triple_double_quotes"
    description = "Write the string with triple double quotes."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the delimiters of the string at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing when the value does not allow it.
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = _string_at(layout, location.line, location.column)
        if token is None:
            return ()
        match: re.Match[str] | None = STRING_PREFIX_PATTERN.match(token.text)
        if match is None:
            return ()
        prefix, quote = match.group(1), match.group(2)
        if quote == TRIPLE_DOUBLE or not token.text.endswith(quote) or len(token.text) < match.end() + len(quote):
            return ()
        content: str = token.text[match.end():len(token.text) - len(quote)]
        if TRIPLE_DOUBLE in content or (len(quote) == 1 and content.endswith("\\")):
            return ()
        if content.endswith('"'):
            backslashes: int = len(content[:-1]) - len(content[:-1].rstrip("\\"))
            if backslashes % 2 == 0:
                if "r" in prefix.lower() or "docstring" in token.flags:
                    return ()
                content = content[:-1] + '\\"'
        return (Edit(token.offset, token.end_offset, f"{prefix}{TRIPLE_DOUBLE}{content}{TRIPLE_DOUBLE}"),)


def _remove_backslash(layout: FileLayout, token: PythonToken) -> Edit:
    """
        Edit that removes the backslash of a continuation and the spaces before it; the line break stays.

        Parameters
        ----------
        layout : FileLayout
            The file.
        token : PythonToken
            The continuation.

        Returns
        ----------
        Edit
            The edit.
    """
    start: int = token.offset
    while start > 0 and layout.text[start - 1] in " \t":
        start -= 1
    return Edit(start, token.offset + 1, "")


def _wrapped_span(code: Sequence[PythonToken]) -> tuple[int, int] | None:
    """
        Expression of a statement that `backslash_to_parens` wraps in parentheses: the value after the last top-level
        `=` (or augmented assignment), after `return`, the condition of `if`, `elif`, `while` (before the block colon)
        or of `assert` (before its message).

        Parameters
        ----------
        code : Sequence[PythonToken]
            Code tokens of the logical line.

        Returns
        ----------
        tuple[int, int] | None
            Indexes in `code` of the token before the expression (the boundary) and of its last token, or None for
            another statement.
    """
    first: str = code[0].text
    depth: int = 0
    top: list[int] = []
    for index, token in enumerate(code):
        if token.kind in ("operator", "punctuator") and token.text in OPENING_BRACKETS:
            depth += 1
        elif token.kind in ("operator", "punctuator") and token.text in CLOSING_BRACKETS:
            depth -= 1
        elif depth == 0:
            top.append(index)
    if code[0].kind == "keyword" and first in WRAPPED_CONDITIONS:
        if code[-1].text != ":" or len(code) < 3:
            return None
        return 0, len(code) - 2
    if code[0].kind == "keyword" and first == "return":
        return (0, len(code) - 1) if len(code) > 1 else None
    if code[0].kind == "keyword" and first == "assert":
        comma: int | None = next((index for index in top if code[index].text == ","), None)
        return (0, (comma if comma is not None else len(code)) - 1) if len(code) > 1 else None
    if code[0].kind == "keyword" or code[0].text == "@":
        return None
    assign: int | None = next((index for index in reversed(top) if code[index].kind in ("operator", "punctuator") and code[index].text in ASSIGNMENTS), None)
    if assign is None or assign == len(code) - 1:
        return None
    return assign, len(code) - 1


class BackslashToParens(Fixer):
    """
        Replace the backslash continuations of a statement by parentheses (PYGOOGLE-L2; plan 28, P-07): the value
        after `=` (or an augmented assignment), after `return`, the condition of `if`, `elif`, `while` and `assert`
        is wrapped in `(` `)` and its backslashes are removed; a backslash inside brackets (a call argument) is only
        removed. In a `with` statement, the context expression of a single manager is wrapped (every version), else
        all its managers are, when the project targets Python 3.9 or later (plan 28, PY5; never without a project
        view). The line breaks and the indentation stay. Other statements (`import`, `del`, `global`, decorators...),
        a backslash outside the wrapped expression (an `assert` message, a target), several managers below 3.9, a
        block body on the header line and a statement with a comment are left alone. The edit is checked to keep the syntax tree
        before it is proposed (the verifier proves it again). The same edits answer every backslash of the
        statement, so the engine merges them.
        (Fixer)

        Attributes
        ----------
        kind : str
            `backslash_to_parens`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "backslash_to_parens"
    description = "Replace the backslash continuations with parentheses."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the statement that holds the backslash at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or nothing.
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        line: Any = next((line for line in layout.logical if line.tokens and line.tokens[0].line <= location.line <= line.last_row), None)
        if line is None or not line.code:
            return ()
        tokens: Sequence[PythonToken] = layout.tokens[line.tokens[0].index:line.tokens[-1].index + 1]
        if any(token.kind == "comment" for token in tokens):
            return ()
        code: tuple[PythonToken, ...] = line.code
        backslashes: list[PythonToken] = [token for token in tokens if token.kind == "continuation"]
        span: tuple[int, int] | None = _wrapped_span(code)
        if backslashes and all(_inside_brackets(code, token) for token in backslashes):
            return self._proven(context.source.text, [_remove_backslash(layout, token) for token in backslashes])
        if span is None:
            spans: tuple[tuple[int, int], ...] = _with_spans(code, _parenthesized_with(context))
            return next((edits for edits in (self._proven(context.source.text, _wrap(layout, tokens, code, item)) for item in spans) if edits), ())
        return self._proven(context.source.text, _wrap(layout, tokens, code, span))

    @staticmethod
    def _proven(text: str, edits: Sequence[Edit]) -> tuple[Edit, ...]:
        """
            Edits, when they keep the syntax tree of the file.

            Parameters
            ----------
            text : str
                The file.
            edits : Sequence[Edit]
                The edits.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or nothing.
        """
        if not edits:
            return ()
        tree: ast.Module | None = parse(text)
        if tree is None or not same_tree(tree, apply_edits(text, edits)):
            return ()
        return tuple(edits)


def _wrap(layout: FileLayout, tokens: Sequence[PythonToken], code: Sequence[PythonToken], span: tuple[int, int]) -> list[Edit]:
    """
        Edits that wrap an expression of a statement in parentheses and remove its backslashes: a backslash right after
        the boundary becomes the `(`, the others are removed.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tokens : Sequence[PythonToken]
            Every token of the logical line.
        code : Sequence[PythonToken]
            Its code tokens.
        span : tuple[int, int]
            Indexes in `code` of the boundary before the expression and of its last token.

        Returns
        ----------
        list[Edit]
            The edits, or nothing when a backslash is outside the expression (and not inside brackets after it).
    """
    boundary, last = code[span[0]], code[span[1]]
    first: PythonToken = code[span[0] + 1]
    if first.index > last.index:
        return []
    edits: list[Edit] = []
    opened: bool = False
    for token in tokens:
        if token.kind != "continuation":
            continue
        if boundary.index < token.index < first.index and not opened:
            edits.append(Edit(token.offset, token.offset + 1, "("))
            opened = True
        elif first.index < token.index < last.index or (token.index > last.index and _inside_brackets(code, token)):
            edits.append(_remove_backslash(layout, token))
        else:
            return []
    if not edits:
        return []
    if not opened:
        edits.append(Edit(first.offset, first.offset, "("))
    edits.append(Edit(last.end_offset, last.end_offset, ")"))
    return edits


def _parenthesized_with(context: FixContext) -> bool:
    """
        Whether a `with` statement may put its context managers in parentheses: the target version of the project
        (plan 28, PY5) and the running interpreter are 3.9 or later; never without a project view (the target is then
        unknown).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        bool
            True when it may.
    """
    known: bool = bool(getattr(getattr(context, "project", None), "available", False))
    return known and min(fix_hints(context).target_version, running_version()) >= PARENTHESIZED_WITH_VERSION


def _with_spans(code: Sequence[PythonToken], parenthesized: bool) -> tuple[tuple[int, int], ...]:
    """
        Expressions of a `with` statement that `backslash_to_parens` may wrap, in the order it tries them: the context
        expression of a single manager (before `as`, valid in every version), then every manager at once when
        parenthesized managers are allowed (Python 3.9 or later).

        Parameters
        ----------
        code : Sequence[PythonToken]
            Code tokens of the logical line.
        parenthesized : bool
            Whether the managers may be put in parentheses.

        Returns
        ----------
        tuple[tuple[int, int], ...]
            (boundary, last) index pairs in `code`; empty for another statement or a body on the header line.
    """
    start: int = 1 if code[0].text == "with" else 2 if len(code) > 1 and code[0].text == "async" and code[1].text == "with" else 0
    if not start or code[start - 1].kind != "keyword" or code[-1].text != ":" or len(code) < start + 2:
        return ()
    depth: int = 0
    commas: int = 0
    alias: int | None = None
    for index, token in enumerate(code[start:-1], start):
        if token.kind in ("operator", "punctuator") and token.text in OPENING_BRACKETS:
            depth += 1
        elif token.kind in ("operator", "punctuator") and token.text in CLOSING_BRACKETS:
            depth -= 1
        elif depth == 0 and token.text == ",":
            commas += 1
        elif depth == 0 and token.kind == "keyword" and token.text == "as" and alias is None:
            alias = index
    spans: list[tuple[int, int]] = []
    if not commas:
        spans.append((start - 1, (alias if alias is not None else len(code) - 1) - 1))
    if parenthesized:
        spans.append((start - 1, len(code) - 2))
    return tuple(spans)


def _inside_brackets(code: Sequence[PythonToken], token: PythonToken) -> bool:
    """
        Whether a continuation is inside brackets of its statement (a redundant backslash).

        Parameters
        ----------
        code : Sequence[PythonToken]
            Code tokens of the logical line.
        token : PythonToken
            The continuation.

        Returns
        ----------
        bool
            True when it is.
    """
    depth: int = 0
    for item in code:
        if item.index > token.index:
            break
        if item.kind in ("operator", "punctuator") and item.text in OPENING_BRACKETS:
            depth += 1
        elif item.kind in ("operator", "punctuator") and item.text in CLOSING_BRACKETS:
            depth -= 1
    return depth > 0


def _blank_row(layout: FileLayout, row: int) -> bool:
    """
        Whether a physical line is blank (outside strings).

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based line.

        Returns
        ----------
        bool
            True when it is.
    """
    return 1 <= row <= layout.row_count and not layout.in_string(row) and BLANK_PATTERN.fullmatch(layout.line_text(row)) is not None


class FixDocstringBlankLines(Fixer):
    """
        Set the blank lines around a docstring: none before a function docstring (PEP 257, pydocstyle D201), and the
        number the diagnostic expects after it (none after a function docstring, D202; one after a class docstring,
        D204). Reads the `aspect` of the `python:docstrings` check and the `expected` value of the diagnostic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_docstring_blank_lines`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "fix_docstring_blank_lines"
    description = "Set the blank lines before or after the docstring."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that remove or add blank lines next to the docstring at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (empty when nothing changes).
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = _string_at(layout, location.line, location.column)
        if token is None or "docstring" not in token.flags:
            return ()
        aspect: Any = context.parameters.get("aspect")
        expected: Any = context.diagnostic.data.get("expected", "0")
        wanted: int = int(expected) if isinstance(expected, int) or (isinstance(expected, str) and expected.isdigit()) else 0
        if aspect == "blank_before":
            row: int = token.line - 1
            while _blank_row(layout, row):
                row -= 1
            if row == token.line - 1:
                return ()
            return (Edit(layout.row_start(row + 1), layout.row_start(token.line), ""),)
        if aspect != "blank_after":
            return ()
        first: int = token.end_line + 1
        row = first
        while _blank_row(layout, row):
            row += 1
        found: int = row - first
        if found > wanted:
            return (Edit(layout.row_start(first), layout.row_start(first + found - wanted), ""),)
        if found < wanted:
            start: int = layout.row_start(first)
            return (Edit(start, start, layout.eol * (wanted - found)),)
        return ()


def _not_utf8_cookie(comment: str) -> str | None:
    """
        A comment as `remove_coding_cookie` compares it: None for a UTF-8 coding cookie alone on its line (the comment
        the fix removes), the comment itself otherwise.

        Parameters
        ----------
        comment : str
            The comment.

        Returns
        ----------
        str | None
            The comment, or None.
    """
    match: re.Match[str] | None = COOKIE_LINE_PATTERN.fullmatch(comment)
    return None if match is not None and match.group("encoding").lower().replace("_", "-") in UTF8_NAMES else comment


class RemoveCodingCookie(Fixer):
    """
        Remove the coding declaration of a UTF-8 file (PYPEP8-P101; plan 28, P-11): the line of the first coding cookie
        of the first two lines (PEP 263), when it declares `utf-8` or `utf8` (any case, `-` or `_`) and holds nothing
        else (`# -*- coding: utf-8 -*-`, `# coding=utf8`, `# vim: set fileencoding=utf-8 :`). Another encoding
        (`latin-1`: the decoding would change) and a modeline that carries other settings are left alone. The fix
        removes a comment, so it is unsafe and proven by `comments_only`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_coding_cookie`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `comments_only`.
    """

    kind = "remove_coding_cookie"
    description = "Remove the UTF-8 coding declaration."
    languages = (LANGUAGE,)
    proofs = (COMMENTS_ONLY_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that deletes the line of the UTF-8 coding cookie (the diagnostic is at 1:1 whichever line holds it).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (no cookie, another encoding, or other text on its line).
        """
        layout: FileLayout = file_layout(context)
        for row in range(1, min(COOKIE_ROWS, layout.row_count) + 1):
            line: str = layout.line_text(row)
            if COOKIE_PATTERN.match(line) is None:
                continue
            if _not_utf8_cookie(line.strip(" \t\f")) is not None or layout.in_string(row):
                return ()
            return (Edit(layout.row_start(row), layout.row_start(row + 1), ""),)
        return ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `comments_only` proof (plan 28, C2 and PY1): same tree, and the same comments once the UTF-8 cookie is
            dropped.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when only the cookie was removed.
        """
        return comments_only(context.source.text, after, _not_utf8_cookie)


def _raw_content(content: str) -> str | None:
    """
        Content of a docstring once written raw with the same value (plan 28, P-08): every `\\\\` becomes `\\`, every
        other backslash escape must be invalid (`\\d`, `\\s`), so the backslash stays in the value either way.

        Parameters
        ----------
        content : str
            Source text between the quotes of a docstring without prefix.

        Returns
        ----------
        str | None
            The raw content, or None when an escape is meaningful (`\\n`, `\\x41`, `\\N{...}`, `\\'`, a line continuation).
    """
    parts: list[str] = []
    index: int = 0
    while index < len(content):
        character: str = content[index]
        if character != "\\":
            parts.append(character)
            index += 1
            continue
        following: str = content[index + 1:index + 2]
        if following == "\\":
            parts.append("\\")
            index += 2
            continue
        if not following or following in MEANINGFUL_ESCAPES:
            return None
        parts.append("\\")
        index += 1
    return "".join(parts)


class RawDocstring(Fixer):
    """
        Write a docstring holding backslashes as a raw string (PYPEP257-D301; plan 28, P-08): the `r` prefix is added
        when every backslash escape of the docstring is invalid (`\\d`, `\\s`: the backslash is kept in the value), and
        each `\\\\` becomes `\\` at the same time, so the value is unchanged; it also removes the `SyntaxWarning` of the
        invalid escapes. A docstring with a meaningful escape (`\\n`, `\\t`, `\\x..`, `\\N{}`, `\\u`, `\\'`, a line
        continuation), with a `u` or `b` prefix, or whose raw form would end with a backslash before the closing quotes
        is left alone. Safe: the verifier proves the tree (the docstring value) unchanged.
        (Fixer)

        Attributes
        ----------
        kind : str
            `raw_docstring`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "raw_docstring"
    description = "Write the docstring as a raw string."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the docstring at the diagnostic with the `r` prefix.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (see the class).
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = _string_at(layout, location.line, location.column)
        if token is None or (token.line, token.column) != (location.line, location.column):
            return ()
        match: re.Match[str] | None = STRING_PREFIX_PATTERN.match(token.text)
        if match is None or match.group(1) or not token.text.endswith(match.group(2)) or len(token.text) < match.end() + len(match.group(2)):
            return ()
        quote: str = match.group(2)
        content: str = token.text[match.end():len(token.text) - len(quote)]
        raw: str | None = _raw_content(content)
        if raw is None or raw.endswith("\\") or "\\" not in content:
            return ()
        new: str = f"r{quote}{raw}{quote}"
        try:
            same: bool = ast.literal_eval(quiet_parse(new, mode="eval")) == ast.literal_eval(quiet_parse(token.text, mode="eval"))
        except (SyntaxError, ValueError):
            return ()
        return (Edit(token.offset, token.end_offset, new),) if same else ()


def _first_letter_lowered(comment: str) -> str:
    """
        A comment as `capitalize_comment` compares it: the first letter after its `#` run and whitespace in lower case.

        Parameters
        ----------
        comment : str
            The comment.

        Returns
        ----------
        str
            The normalised comment.
    """
    body: str = comment.lstrip("#").lstrip(" \t")
    start: int = len(comment) - len(body)
    return comment[:start] + body[:1].lower() + body[1:]


def _project_names(context: FixContext) -> frozenset[str]:
    """
        Names written in the other Python files of the project and the dotted parts of its modules (plan 28, C5): a
        comment that starts with one of them starts with a code name.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        frozenset[str]
            The names (empty without a project).
    """
    project: Any = getattr(context, "project", None)
    if project is None or not getattr(project, "available", False):
        return frozenset()
    names: set[str] = set()
    try:
        for item in project.files(LANGUAGE):
            names.update(part for part in PurePosixPath(item.path).with_suffix("").parts)
            if item.path == context.source.path:
                continue
            unit: Any = project.unit(item.path)
            names.update(token.text for token in getattr(unit, "tokens", ()) if token.kind in NAME_KINDS)
    except Exception:  # noqa: BLE001 - an unreadable project gives no names; the fix stays to review
        return frozenset(names)
    return frozenset(names)


class CapitalizeComment(Fixer):
    """
        Capitalise the first word of a comment (PYPEP8-P701; plan 28, P-10): the first letter of the plain lower-case
        word the check reports becomes upper case. A word that is a code name (of the file, the check already skips
        them, or of another module of the project), a unit or an abbreviation (`ms`, `px`, `etc`), and a word glued to
        more text (a digit, `_`, `/`, `.`, `(`...: a path, a URL, an attribute, a call) is left alone. The fix changes a
        comment, so it is unsafe (and a review item fix: the check is heuristic) and proven by `comments_only`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `capitalize_comment`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `comments_only`.
    """

    kind = "capitalize_comment"
    description = "Capitalise the first word of the comment."
    languages = (LANGUAGE,)
    proofs = (COMMENTS_ONLY_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that writes the first letter of the comment at the diagnostic in upper case.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (see the class).
        """
        location: Any = context.diagnostic.location
        layout: FileLayout = file_layout(context)
        token: PythonToken | None = next((token for token in layout.tokens if token.kind == "comment" and token.line == location.line
                                          and token.column == location.column), None)
        if token is None:
            return ()
        match: re.Match[str] | None = COMMENT_WORD_PATTERN.fullmatch(token.text)
        if match is None:
            return ()
        word: str = match.group("word")
        rest: str = match.group("rest")
        if rest[:1] and (rest[0].isalnum() or rest[0] in WORD_GLUE):
            return ()
        if rest[:1] in (".", ":") and rest[1:2].strip():
            return ()
        if word.rstrip("'") in LOWER_CASE_UNITS or word in {item.text for item in layout.tokens if item.kind in NAME_KINDS} or word in _project_names(context):
            return ()
        start: int = token.offset + len(match.group("lead"))
        return (Edit(start, start + 1, word[0].upper()),)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `comments_only` proof (plan 28, C2 and PY1): same tree, and the same comments once the first letter of each
            is lowered.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when only the case of a first letter changed.
        """
        return comments_only(context.source.text, after, _first_letter_lowered)


def _shebang_dropped(comment: str) -> str | None:
    """
        A comment as `fix_shebang` compares it: None for a `#!` line (the comment the fix rewrites or removes), the
        comment itself otherwise.

        Parameters
        ----------
        comment : str
            The comment.

        Returns
        ----------
        str | None
            The comment, or None.
    """
    return None if comment.startswith(SHEBANG_START) else comment


def _executable(context: FixContext) -> bool | None:
    """
        Whether the file of a fix has an execute bit set on disk.

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        bool | None
            The answer, or None when the file cannot be read (a project held in memory).
    """
    if context.root == MEMORY_ROOT:
        return None
    try:
        return bool(os.stat(os.path.join(context.root, context.source.path)).st_mode & EXECUTE_BITS)
    except OSError:
        return None


def _runs_code(tree: ast.Module) -> bool:
    """
        Whether a module runs code at import: a top-level call, `await`, loop or `with` (as PYGOOGLE-M1 reads it), or a
        `__main__` guard.

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        bool
            True when it does.
    """
    for statement in tree.body:
        if isinstance(statement, RUNNING_STATEMENTS):
            return True
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call | ast.Await):
            return True
    return has_main_guard(tree)


class FixShebang(Fixer):
    """
        Fix the `#!` line of a file (PYGOOGLE-M2; plan 28, P-12). Check `form`: the line becomes
        `#!/usr/bin/env python3`. Check `module`: the line is removed from a module that has no `__main__` guard and no
        entry code (a top-level call, loop or `with`); a file with an execute bit set, or whose mode cannot be read
        (a project held in memory), keeps it. Both change the interpreter or the executable status of the file, so the
        fix is unsafe and a review item fix (the check is heuristic), proven by `comments_only`: the same tree, the
        same comments once the `#!` line is dropped, and every other line unchanged.
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_shebang`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `comments_only`.
    """

    kind = "fix_shebang"
    description = "Write the #! line as #!/usr/bin/env python3, or remove it from a module."
    languages = (LANGUAGE,)
    proofs = (COMMENTS_ONLY_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites or removes the `#!` line.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (see the class).
        """
        layout: FileLayout = file_layout(context)
        if layout.row_count < 1 or not layout.line_text(1).startswith(SHEBANG_START):
            return ()
        line: str = layout.line_text(1)
        if context.parameters.get("aspect") == "shebang_without_main":
            tree: ast.Module | None = parse(layout.text)
            if tree is None or _runs_code(tree) or _executable(context) is not False:
                return ()
            return (Edit(0, layout.row_start(2) if layout.row_count > 1 else len(layout.text), ""),)
        if line.rstrip(" \t") == SHEBANG_LINE:
            return ()
        return (Edit(0, len(line), SHEBANG_LINE),)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            `comments_only` proof (plan 28, C2 and PY1): same tree, the same comments once the `#!` line is dropped,
            and the lines after the first one unchanged.

            Parameters
            ----------
            context : FixContext
                File before the fix.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when only the `#!` line changed.
        """
        before: str = context.source.text
        rest: str = before.split("\n", 1)[1] if "\n" in before else ""
        if after.startswith(SHEBANG_START):
            kept: bool = after.split("\n", 1)[0].rstrip("\r") == SHEBANG_LINE and (after.split("\n", 1)[1] if "\n" in after else "") == rest
        else:
            kept = after == rest
        return kept and comments_only(before, after, _shebang_dropped)


# Layout fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
LAYOUT_FIXERS: tuple[Fixer, ...] = (FixSpacing(), FixBlankLines(), Reindent(), FixContinuation(), FixComment(), TripleDoubleQuotes(),
                                    RemoveTrailingComma(), FixDocstringBlankLines(), AddTrailingComma(), FixQuotes(), RemoveCodingCookie(), ParenthesizeTuple(),
                                    BreakBeforeOperator(), BackslashToParens(), RawDocstring(), CapitalizeComment(), FixShebang())
