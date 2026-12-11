"""
    Code fixers of the Python addon (plan 23, section 6): split an import of several names, compare with a singleton
    by identity, remove a semicolon. They change statements or operators, so the rules declare them `unsafe`: `--fix`
    never applies them (PYTHON-19). Each one analyses the file again and works on the statement at the line of the
    diagnostic; it proposes nothing when a comment or another statement is in the way.
"""
import ast
from collections.abc import Iterator
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.fixers.layout import file_layout
from jccs_python.primitives.layout import COMPOUND_KEYWORDS, FileLayout, LogicalLine, bracket_info
from jccs_python.tokens import PythonToken


__all__ = ["CODE_FIXERS", "CompareSingleton", "RemoveSemicolon", "SplitImports", "char_offset", "parse"]


# Language of every fixer of this module.
LANGUAGE: str = "python"

# Constants compared by identity (PEP 8: comparisons to singletons like None).
NONE_NAME: str = "None"


def parse(text: str) -> ast.Module | None:
    """
        Syntax tree of a text, or None when it does not parse.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        ast.Module | None
            The tree.
    """
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def char_offset(layout: FileLayout, line: int, byte_column: int) -> int:
    """
        Character offset of an `ast` position (columns of `ast` are UTF-8 byte offsets).

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : int
            1-based line.
        byte_column : int
            Byte offset in the line.

        Returns
        ----------
        int
            The offset in the text.
    """
    encoded: bytes = layout.line_text(line).encode("utf-8", "surrogateescape")
    return layout.row_start(line) + len(encoded[:byte_column].decode("utf-8", "ignore"))


def node_span(layout: FileLayout, node: ast.AST) -> tuple[int, int]:
    """
        Character offsets of a node.

        Parameters
        ----------
        layout : FileLayout
            The file.
        node : ast.AST
            A node with positions.

        Returns
        ----------
        tuple[int, int]
            (start, end) offsets.
    """
    return (char_offset(layout, node.lineno, node.col_offset), char_offset(layout, node.end_lineno or node.lineno, node.end_col_offset or 0))


def _at_line(nodes: Iterator[ast.AST], line: int, column: int) -> ast.AST | None:
    """
        Node of a line that holds a column, else the first node of the line.

        Parameters
        ----------
        nodes : Iterator[ast.AST]
            Candidates.
        line : int
            1-based line.
        column : int
            1-based column (in characters; compared roughly with byte columns).

        Returns
        ----------
        ast.AST | None
            The node.
    """
    on_line: list[ast.AST] = [node for node in nodes if node.lineno <= line <= (node.end_lineno or node.lineno)]
    for node in on_line:
        if node.lineno == line and node.col_offset < column <= (node.end_col_offset or 0) + 1:
            return node
    return on_line[0] if on_line else None


def _has_comment(layout: FileLayout, start: int, end: int) -> bool:
    """
        Whether a comment lies inside a span.

        Parameters
        ----------
        layout : FileLayout
            The file.
        start : int
            First offset.
        end : int
            Offset just after the span.

        Returns
        ----------
        bool
            True when one does.
    """
    return any(token.kind == "comment" and start <= token.offset < end for token in layout.tokens)


class SplitImports(Fixer):
    """
        Write each imported name of an `import` (or `from ... import`) statement on its own line.
        (Fixer)

        Attributes
        ----------
        kind : str
            `split_imports`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "split_imports"
    description = "Put each import on its own line."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that replaces the import statement of the diagnostic line by one statement per name.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (one name, a comment inside, another statement on the line, a syntax error).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return ()
        location: Any = context.diagnostic.location
        node: ast.AST | None = _at_line((item for item in ast.walk(tree) if isinstance(item, (ast.Import, ast.ImportFrom))), location.line, location.column)
        if node is None or len(node.names) < 2:
            return ()
        start, end = node_span(layout, node)
        row_start: int = layout.row_start(node.lineno)
        row_end: int = layout.row_start((node.end_lineno or node.lineno) + 1)
        rest: str = layout.text[end:row_end].strip()
        if layout.text[row_start:start].strip() or (rest and not rest.startswith("#")) or _has_comment(layout, start, end):
            return ()
        if isinstance(node, ast.ImportFrom):
            head: str = f"from {'.' * node.level}{node.module or ''} import "
        else:
            head = "import "
        parts: list[str] = [head + alias.name + (f" as {alias.asname}" if alias.asname else "") for alias in node.names]
        separator: str = layout.eol + layout.indentation(node.lineno)
        return (Edit(start, end, separator.join(parts)),)


class CompareSingleton(Fixer):
    """
        Compare with None by identity (`x == None` to `x is None`), drop a comparison with True or False
        (`x == True` to `x`, `x == False` to `not x`), and write `not x is y` as `x is not y`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `compare_singleton`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "compare_singleton"
    description = "Compare with the singleton by identity, or test the value itself."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the comparison at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return ()
        location: Any = context.diagnostic.location
        node: ast.AST | None = _at_line((item for item in ast.walk(tree) if self._candidate(item)), location.line, location.column)
        if node is None:
            return ()
        start, end = node_span(layout, node)
        if _has_comment(layout, start, end):
            return ()
        replacement: str | None = self._rewrite(layout, node)
        return (Edit(start, end, replacement),) if replacement is not None else ()

    @staticmethod
    def _singleton(node: ast.AST) -> bool:
        """
            Whether a node is the constant None, True or False.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            bool
                True when it is.
        """
        return isinstance(node, ast.Constant) and (node.value is None or node.value is True or node.value is False)

    def _candidate(self, node: ast.AST) -> bool:
        """
            Whether a node is a fixable comparison.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            bool
                True for `a == singleton`, `a != singleton` (either side), and `not a is b`.
        """
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            return self._singleton(node.left) or self._singleton(node.comparators[0])
        return (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and isinstance(node.operand, ast.Compare)
                and len(node.operand.ops) == 1 and isinstance(node.operand.ops[0], ast.Is))

    def _rewrite(self, layout: FileLayout, node: ast.AST) -> str | None:
        """
            New text of a comparison.

            Parameters
            ----------
            layout : FileLayout
                The file.
            node : ast.AST
                The comparison.

            Returns
            ----------
            str | None
                The text, or None.
        """
        def text_of(item: ast.AST) -> str:
            """
                Source text of a node.

                Parameters
                ----------
                item : ast.AST
                    The node.

                Returns
                ----------
                str
                    The text.
            """
            first, last = node_span(layout, item)
            return layout.text[first:last]

        if isinstance(node, ast.UnaryOp):
            compare: Any = node.operand
            return f"{text_of(compare.left)} is not {text_of(compare.comparators[0])}"
        left: ast.AST = node.left
        right: ast.AST = node.comparators[0]
        equal: bool = isinstance(node.ops[0], ast.Eq)
        singleton, other = (right, left) if self._singleton(right) else (left, right)
        value: Any = singleton.value
        if value is None:
            operator: str = "is" if equal else "is not"
            return f"{text_of(left)} {operator} {text_of(right)}"
        if self._singleton(other):
            return None
        keep: bool = equal == bool(value)
        operand: str = text_of(other)
        return operand if keep else f"not {operand}"


class RemoveSemicolon(Fixer):
    """
        Remove a semicolon: a trailing one is deleted, one between two statements becomes a line break with the
        indentation of the statement. Compound statements on one line (`if x: a; b`) are left alone.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_semicolon`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "remove_semicolon"
    description = "Remove the semicolon and put the next statement on its own line."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that removes the semicolon at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing.
        """
        layout: FileLayout = file_layout(context)
        if parse(layout.text) is None:
            return ()
        location: Any = context.diagnostic.location
        info: Any = bracket_info(layout)
        semicolons: list[PythonToken] = [token for token in layout.stream if token.kind == "punctuator" and token.text == ";"
                                         and token.line == location.line and info.depth.get(token.index, 0) == 0]
        if not semicolons:
            return ()
        semicolon: PythonToken = next((token for token in semicolons if token.column == location.column), semicolons[0])
        line: LogicalLine | None = next((item for item in layout.logical if item.tokens[0].index <= semicolon.index <= item.tokens[-1].index), None)
        if line is None:
            return ()
        code: tuple[PythonToken, ...] = line.code
        if code and (code[0].text in COMPOUND_KEYWORDS or any(info.colons.get(token.index) == "statement" for token in code
                                                               if token.offset < semicolon.offset)):
            return ()
        start: int = semicolon.offset
        while start > 0 and layout.text[start - 1] in " \t":
            start -= 1
        end: int = semicolon.end_offset
        while end < len(layout.text) and layout.text[end] in " \t":
            end += 1
        following: str = layout.text[end:end + 1]
        if following == "#":
            return (Edit(semicolon.offset, semicolon.end_offset, ""),)
        if following in ("", "\n", "\r"):
            return (Edit(start, end, ""),)
        return (Edit(start, end, layout.eol + layout.indentation(line.first.line)),)


# Code fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
CODE_FIXERS: tuple[Fixer, ...] = (SplitImports(), CompareSingleton(), RemoveSemicolon())
