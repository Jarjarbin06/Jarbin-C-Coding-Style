"""
    Module structure fixers of the Python addon (plan 28, M6): they move or add whole statements at module level, each
    one unsafe and proven by the expected tree of the module (`transformed_tree`).

    - `add_total_ordering` (PYPEP8-P1007, P-33) decorates a class with `functools.total_ordering` and imports
      `functools` at its sorted place;
    - `wrap_main_guard` (PYGOOGLE-M1, P-37) wraps the trailing top-level calls of a module in
      `if __name__ == "__main__":`;
    - `insert_dunder_all` (PYPEP8-P1101, P-38) writes `__all__` with the public names of the module;
    - `move_module_dunders` (PYPEP8-P203, P-39) moves a module dunder above the imports;
    - `hoist_import` (PYPEP8-E402, PYGOOGLE-I7, P-43) moves a late import into the import block;
    - `import_module` (PYGOOGLE-I1, P-42) imports the module of a name and qualifies each use (`from a.b import f`
      becomes `from a import b`, and `f` becomes `b.f`).

    Statements move with the comment lines right above them; a deleted statement takes one run of blank lines with it,
    so that the blank-line counts around it stay as they were.
"""
import ast
import copy
import re
from collections.abc import Callable, Sequence
from pathlib import PurePosixPath
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_python.constants import LANGUAGE
from jccs_python.fixers.code import FixPlan, PlannedFixer, _alone_on_rows, _binds, _node_at, _replace_child, _start_at, _walk_index, char_offset, node_span
from jccs_python.fixers.imports import FUTURE_MODULE, ImportBlock, ImportEntry, group_classifier, import_block
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.project import fix_hints
from jccs_python.fixers.proofs import parse
from jccs_python.fixers.symbols import _symbol_index
from jccs_python.primitives.code import DUNDER_PATTERN, has_main_guard, import_key
from jccs_python.primitives.layout import FileLayout, literals


__all__ = ["MODULE_FIXERS", "AddTotalOrdering", "HoistImport", "ImportModule", "InsertDunderAll", "MoveModuleDunders", "WrapMainGuard"]


# Longest line a module fixer writes on one line (PEP 8 E501, the smallest limit of the rulesets).
MODULE_MAX_LINE: int = 79

# Name of the list of the public names of a module.
DUNDER_ALL: str = "__all__"

# Module and decorator of `add_total_ordering`.
FUNCTOOLS_MODULE: str = "functools"
TOTAL_ORDERING: str = "total_ordering"

# Methods of a class that define an ordering; `add_total_ordering` needs exactly one of them, with `__eq__`.
ORDERING_METHODS: frozenset[str] = frozenset({"__lt__", "__le__", "__gt__", "__ge__"})

# Equality method `functools.total_ordering` relies on.
EQUALITY_METHOD: str = "__eq__"

# Names of the main guard `wrap_main_guard` writes.
MAIN_NAME: str = "__name__"
MAIN_VALUE: str = "__main__"

# Files the main guard check skips (packages, entry points, build and test configuration).
NO_GUARD_FILES: frozenset[str] = frozenset({"__init__.py", "__main__.py", "setup.py", "conftest.py"})

# File of a package: its imported names are its interface (re-exports), never rewritten by `import_module`.
PACKAGE_FILE: str = "__init__.py"

# Definitions after which the trailing statements of a module start (`wrap_main_guard`).
DEFINITION_CLASSES: tuple[type[ast.stmt], ...] = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

# Top-level statements that run the program, as PYGOOGLE-M1 reads them (with an expression statement that is a call or
# an `await`).
RUNNING_STATEMENTS: tuple[type[ast.stmt], ...] = (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)

# Compound statements that may bind module names conditionally.
COMPOUND_STATEMENTS: tuple[type[ast.stmt], ...] = (ast.If, ast.Try, ast.TryStar, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While, ast.Match)

# Default quote of the strings a fixer writes, when the file has no string to follow.
DEFAULT_QUOTE: str = '"'


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def file_quote(layout: FileLayout) -> str:
    """
        Quote character of the one-quote strings of a file: the one most strings use, the first one on a tie, `"`
        without any.

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        str
            `'` or `"`.
    """
    quotes: list[str] = [item.quote for item in literals(layout) if len(item.quote) == 1]
    singles: int = quotes.count("'")
    doubles: int = len(quotes) - singles
    if singles != doubles:
        return "'" if singles > doubles else '"'
    return quotes[0] if quotes else DEFAULT_QUOTE


def _blank(layout: FileLayout, row: int) -> bool:
    """
        Whether a row exists and holds only whitespace, outside a string.

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based row.

        Returns
        ----------
        bool
            True when it does.
    """
    return 1 <= row <= layout.row_count and not layout.line_text(row).strip() and not layout.in_string(row)


def _past_end(layout: FileLayout, row: int) -> bool:
    """
        Whether a row is after the last line of text of a file.

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based row.

        Returns
        ----------
        bool
            True when no text follows.
    """
    return row > layout.row_count or layout.row_start(row) >= len(layout.text)


def first_row(node: ast.stmt) -> int:
    """
        First row of a statement, its decorators included.

        Parameters
        ----------
        node : ast.stmt
            The statement.

        Returns
        ----------
        int
            The 1-based row.
    """
    decorators: list[ast.expr] = getattr(node, "decorator_list", [])
    return min([node.lineno, *(decorator.lineno for decorator in decorators)])


def attached_top(layout: FileLayout, row: int, floor: int) -> int:
    """
        First row of the comment lines right above a row (no blank line between them), not above a floor; a comment
        block that starts the file (a header, a `#!` line) is not attached.

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based row of the statement.
        floor : int
            Last row of the statement before (0 at the start of the file).

        Returns
        ----------
        int
            The row the statement and its comments start at.
    """
    top: int = row
    while top - 1 > floor and layout.line_text(top - 1).lstrip().startswith("#") and not layout.in_string(top - 1):
        top -= 1
    return row if top == 1 else top


def _rows_span(layout: FileLayout, first: int, last: int) -> tuple[int, int]:
    """
        Offsets of whole rows, the line break of the last one included.

        Parameters
        ----------
        layout : FileLayout
            The file.
        first : int
            First 1-based row.
        last : int
            Last 1-based row.

        Returns
        ----------
        tuple[int, int]
            (start, end).
    """
    start: int = layout.row_start(first)
    return start, layout.row_start(last) + len(layout.line_full(last))


def deletion(layout: FileLayout, first: int, last: int) -> Edit:
    """
        Edit that deletes whole rows, with the blank rows above them when blank rows also follow them (or nothing
        follows), so that the blank-line counts around the deleted rows stay those of the rows after them.

        Parameters
        ----------
        layout : FileLayout
            The file.
        first : int
            First 1-based row.
        last : int
            Last 1-based row.

        Returns
        ----------
        Edit
            The deletion.
    """
    start, end = _rows_span(layout, first, last)
    if _blank(layout, first - 1) and (_blank(layout, last + 1) or _past_end(layout, last + 1)):
        top: int = first
        while _blank(layout, top - 1):
            top -= 1
        start = layout.row_start(top)
        if _past_end(layout, last + 1) and top > 1:
            previous: str = layout.line_full(top - 1)
            if not previous.endswith(("\n", "\r")):
                start = layout.row_start(top - 1) + len(previous)
    return Edit(start, end, "")


def _with_eol(layout: FileLayout, text: str) -> str:
    """
        A text ending with a line break (the one of the file).

        Parameters
        ----------
        layout : FileLayout
            The file.
        text : str
            The text.

        Returns
        ----------
        str
            The text, with a final line break.
    """
    return text if text.endswith(("\n", "\r")) else text + layout.eol


def header_index(tree: ast.Module) -> int:
    """
        Index of the first statement of a module after its docstring and its `from __future__` imports.

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        int
            The index (the length of the body when nothing follows them).
    """
    index: int = 0
    body: list[ast.stmt] = tree.body
    if body and _is_docstring(body[0]):
        index = 1
    while index < len(body) and isinstance(body[index], ast.ImportFrom) and body[index].module == FUTURE_MODULE:
        index += 1
    return index


def _is_docstring(statement: ast.stmt) -> bool:
    """
        Whether a statement is a string expression (a docstring when it comes first).

        Parameters
        ----------
        statement : ast.stmt
            The statement.

        Returns
        ----------
        bool
            True when it is.
    """
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)


def is_dunder_assignment(statement: ast.stmt) -> bool:
    """
        Whether a statement assigns a module dunder (`__all__ = ...`, `__version__: str = ...`), as PYPEP8-P203 reads it.

        Parameters
        ----------
        statement : ast.stmt
            The statement.

        Returns
        ----------
        bool
            True when it does.
    """
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        target: ast.AST = statement.targets[0]
    elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
        target = statement.target
    else:
        return False
    return isinstance(target, ast.Name) and DUNDER_PATTERN.fullmatch(target.id) is not None


def _literal(node: ast.AST | None) -> bool:
    """
        Whether an expression is a literal (`ast.literal_eval` reads it: no name, no call).

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    if node is None:
        return False
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False
    return True


def bound_names(statement: ast.stmt) -> set[str]:
    """
        Names a module-level statement binds in the module scope (not inside nested functions or classes).

        Parameters
        ----------
        statement : ast.stmt
            The statement.

        Returns
        ----------
        set[str]
            The names.
    """
    names: set[str] = set()
    stack: list[ast.AST] = [statement]
    while stack:
        node: ast.AST = stack.pop()
        if isinstance(node, DEFINITION_CLASSES):
            names.add(node.name)
            if node is not statement:
                continue
            stack.extend(getattr(node, "decorator_list", []))
            continue
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            names.add(node.id)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name.split(".")[0])
        elif isinstance(node, ast.Lambda):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return names


def _moved_body(tree: ast.Module, old: int, new: int) -> Callable[[ast.Module], bool]:
    """
        Transform of a module tree that moves one statement of the body to another index (the index before the move).

        Parameters
        ----------
        tree : ast.Module
            The module (unused, kept for the shape of the other transforms).
        old : int
            Index of the moved statement.
        new : int
            Index it goes to, counted before the move.

        Returns
        ----------
        Callable[[ast.Module], bool]
            The transform.
    """

    def transform(copied: ast.Module) -> bool:
        """
            Move the statement in a copy of the tree.

            Parameters
            ----------
            copied : ast.Module
                The copy.

            Returns
            ----------
            bool
                True.
        """
        statement: ast.stmt = copied.body.pop(old)
        copied.body.insert(new if new < old else new - 1, statement)
        return True

    return transform


def _statement_at(layout: FileLayout, tree: ast.Module, context: FixContext) -> tuple[int, ast.stmt] | None:
    """
        Module-level statement that starts at the place of the diagnostic.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        context : FixContext
            The fix context.

        Returns
        ----------
        tuple[int, ast.stmt] | None
            (index in the body, statement), or None.
    """
    location: Any = context.diagnostic.location
    for index, statement in enumerate(tree.body):
        if _start_at(layout, statement, location.line, location.column):
            return index, statement
    return None


def _floor(tree: ast.Module, index: int) -> int:
    """
        Last row of the statement before a statement of the body (0 for the first one).

        Parameters
        ----------
        tree : ast.Module
            The module.
        index : int
            Index of the statement.

        Returns
        ----------
        int
            The row.
    """
    if index == 0:
        return 0
    previous: ast.stmt = tree.body[index - 1]
    return previous.end_lineno or previous.lineno


def _moved_rows(layout: FileLayout, tree: ast.Module, index: int) -> tuple[int, int] | None:
    """
        Rows of a module statement with its attached comments, when it is alone on them.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        index : int
            Index of the statement.

        Returns
        ----------
        tuple[int, int] | None
            (first row, last row), or None when the statement shares a row with another one.
    """
    statement: ast.stmt = tree.body[index]
    if statement.col_offset != 0 or not _alone_on_rows(layout, statement):
        return None
    last: int = statement.end_lineno or statement.lineno
    following: ast.stmt | None = tree.body[index + 1] if index + 1 < len(tree.body) else None
    if following is not None and following.lineno == last:
        return None
    return attached_top(layout, first_row(statement), _floor(tree, index)), last


def _transform_all(steps: Sequence[Callable[[ast.Module], bool]]) -> Callable[[ast.Module], bool]:
    """
        Transform that runs several transforms in order.

        Parameters
        ----------
        steps : Sequence[Callable[[ast.Module], bool]]
            The transforms.

        Returns
        ----------
        Callable[[ast.Module], bool]
            The transform.
    """

    def transform(copied: ast.Module) -> bool:
        """
            Run every step on a copy of the tree.

            Parameters
            ----------
            copied : ast.Module
                The copy.

            Returns
            ----------
            bool
                True when every step succeeded.
        """
        return all(step(copied) for step in steps)

    return transform


def _inserted(index: int, text: str) -> Callable[[ast.Module], bool]:
    """
        Transform that inserts the statements of a text in the body of a module at an index.

        Parameters
        ----------
        index : int
            The index.
        text : str
            Python statements.

        Returns
        ----------
        Callable[[ast.Module], bool]
            The transform.
    """

    def transform(copied: ast.Module) -> bool:
        """
            Insert the statements in a copy of the tree.

            Parameters
            ----------
            copied : ast.Module
                The copy.

            Returns
            ----------
            bool
                True when the text parses.
        """
        added: ast.Module | None = parse(text)
        if added is None:
            return False
        copied.body[index:index] = added.body
        return True

    return transform


# ---------------------------------------------------------------------------
# add_total_ordering (P-33)
# ---------------------------------------------------------------------------

def _module_import(layout: FileLayout, tree: ast.Module, context: FixContext, module: str) -> tuple[Edit, int] | None:
    """
        Edit that inserts `import <module>` (a standard-library module): at its sorted place in the standard-library
        group of the import block, before the first other group when there is none, after the `__future__` imports
        when they are the whole block, or before the first statement after the docstring when the module has no
        import block.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        context : FixContext
            The fix context (the groups of the project).
        module : str
            The module.

        Returns
        ----------
        tuple[Edit, int] | None
            (the edit, index of the new statement in the module body), or None when the import block cannot be read.
    """
    eol: str = layout.eol
    line: str = f"import {module}"
    if not any(isinstance(statement, ast.Import | ast.ImportFrom) for statement in tree.body):
        index: int = header_index(tree)
        if index >= len(tree.body):
            return None
        statement: ast.stmt = tree.body[index]
        row: int = attached_top(layout, first_row(statement), _floor(tree, index))
        blanks: int = 2 if isinstance(statement, DEFINITION_CLASSES) else 1
        start: int = layout.row_start(row)
        return Edit(start, start, line + eol * (blanks + 1)), index
    block: ImportBlock | None = import_block(layout, tree, group_classifier(fix_hints(context), ("stdlib", "third_party", "first_party")))
    if block is None or not all(is_dunder_assignment(statement) for statement in tree.body[header_index(tree):block.first]):
        return None
    entries: tuple[ImportEntry, ...] = block.entries
    stdlib: list[tuple[int, ImportEntry]] = [(position, entry) for position, entry in enumerate(entries) if entry.group == "stdlib"]
    key: str = module.casefold()
    if stdlib:
        for position, entry in stdlib:
            if entry.key > key:
                return Edit(entry.start, entry.start, line + eol), block.first + position
        position, entry = stdlib[-1]
        return Edit(entry.end, entry.end, _lead(layout, entry.end) + line + eol), block.first + position + 1
    others: list[tuple[int, ImportEntry]] = [(position, entry) for position, entry in enumerate(entries) if entry.group != "future"]
    if others:
        position, entry = others[0]
        return Edit(entry.start, entry.start, line + eol + eol), block.first + position
    end: int = entries[-1].end
    return Edit(end, end, _lead(layout, end) + eol + line + eol), block.first + len(entries)


def _lead(layout: FileLayout, offset: int) -> str:
    """
        Line break needed before text inserted at an offset (the file may end without one).

        Parameters
        ----------
        layout : FileLayout
            The file.
        offset : int
            The offset.

        Returns
        ----------
        str
            The line break, or "".
    """
    return "" if offset == 0 or layout.text[offset - 1] in "\r\n" else layout.eol


def _module_imported(tree: ast.Module, module: str) -> bool:
    """
        Whether a module is imported by a plain top-level `import <module>` and bound by nothing else.

        Parameters
        ----------
        tree : ast.Module
            The module.
        module : str
            The module name.

        Returns
        ----------
        bool
            True when it is.
    """
    imported: bool = any(isinstance(statement, ast.Import) and any(alias.name == module and alias.asname is None for alias in statement.names)
                         for statement in tree.body)
    return imported and _binding_count(tree, module) == 1


def _name_imported(tree: ast.Module, module: str, name: str) -> bool:
    """
        Whether a name is imported by a plain top-level `from <module> import <name>` and bound by nothing else.

        Parameters
        ----------
        tree : ast.Module
            The module.
        module : str
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is.
    """
    imported: bool = any(isinstance(statement, ast.ImportFrom) and statement.module == module and not statement.level
                         and any(alias.name == name and alias.asname is None for alias in statement.names) for statement in tree.body)
    return imported and _binding_count(tree, name) == 1


def _binding_count(tree: ast.Module, name: str) -> int:
    """
        Number of places of a module that may bind a name: assignments and deletions, definitions, imports (a
        `from ... import *` counts), parameters, `global` and `nonlocal`, exception and pattern captures.

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        int
            The count.
    """
    count: int = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load):
            count += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            count += 1
        elif isinstance(node, ast.alias) and (node.name == "*" or (node.asname or node.name.split(".")[0]) == name):
            count += 1
        elif isinstance(node, ast.arg) and node.arg == name:
            count += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names:
            count += 1
        elif isinstance(node, ast.ExceptHandler) and node.name == name:
            count += 1
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == name:
            count += 1
        elif isinstance(node, ast.MatchMapping) and node.rest == name:
            count += 1
    return count


def _class_named_at(layout: FileLayout, tree: ast.Module, line: int, column: int) -> ast.ClassDef | None:
    """
        Class whose name token is at a 1-based position.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        ast.ClassDef | None
            The class, or None.
    """
    target: int = layout.row_start(line) + column - 1
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        match: re.Match[str] | None = CLASS_HEAD_PATTERN.match(layout.text, char_offset(layout, node.lineno, node.col_offset))
        if match is not None and match.end() == target and layout.text.startswith(node.name, target):
            return node
    return None


# Head of a class definition up to its name.
CLASS_HEAD_PATTERN: re.Pattern[str] = re.compile(r"class\s+")


class AddTotalOrdering(PlannedFixer):
    """
        Decorate a class with `functools.total_ordering` (PYPEP8-P1007; plan 28, P-33), only when it defines `__eq__`
        and exactly one of `__lt__`, `__le__`, `__gt__`, `__ge__`: the decorator goes right above the `class` line
        (applied first), and `import functools` is inserted at its sorted place unless the module already imports it
        (`from functools import total_ordering` gives `@total_ordering`). Refused when `functools` is bound by
        something else, or the import block cannot be read. Unsafe (and a review item fix: the check is heuristic):
        the derived comparisons replace the missing ones. Proven by its expected tree.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_total_ordering`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "add_total_ordering"
    description = "Decorate the class with functools.total_ordering."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits that add the decorator and, when needed, the import.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        location: Any = context.diagnostic.location
        node: ast.ClassDef | None = _class_named_at(layout, tree, location.line, location.column)
        if node is None:
            return None
        methods: list[str] = [item.name for item in node.body if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)]
        if methods.count(EQUALITY_METHOD) != 1 or len([name for name in methods if name in ORDERING_METHODS]) != 1:
            return None
        edits: list[Edit] = []
        steps: list[Callable[[ast.Module], bool]] = []
        if _module_imported(tree, FUNCTOOLS_MODULE):
            decorator: str = f"{FUNCTOOLS_MODULE}.{TOTAL_ORDERING}"
        elif _name_imported(tree, FUNCTOOLS_MODULE, TOTAL_ORDERING):
            decorator = TOTAL_ORDERING
        else:
            if _binding_count(tree, FUNCTOOLS_MODULE):
                return None
            found: tuple[Edit, int] | None = _module_import(layout, tree, context, FUNCTOOLS_MODULE)
            if found is None:
                return None
            edits.append(found[0])
            decorator = f"{FUNCTOOLS_MODULE}.{TOTAL_ORDERING}"
            steps.append(_inserted(found[1], f"import {FUNCTOOLS_MODULE}\n"))
        row: int = node.lineno
        start: int = layout.row_start(row)
        indentation: str = layout.line_text(row)[:len(layout.line_text(row)) - len(layout.line_text(row).lstrip())]
        decoration: str = f"{indentation}@{decorator}{layout.eol}"
        if edits and edits[0].start == start:
            edits[0] = Edit(start, start, edits[0].replacement + decoration)
        else:
            edits.append(Edit(start, start, decoration))
        index: int | None = _walk_index(tree, node)
        if index is None:
            return None
        expression: ast.expr = ast.parse(decorator, mode="eval").body

        def decorate(copied: ast.Module) -> bool:
            """
                Add the decorator to the class in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True when the class was found.
            """
            target: Any = _node_at(copied, index)
            if not isinstance(target, ast.ClassDef):
                return False
            target.decorator_list.append(copy.deepcopy(expression))
            return True

        return FixPlan(tree, tuple(sorted(edits, key=lambda edit: edit.start)), _transform_all([decorate, *steps]))


# ---------------------------------------------------------------------------
# wrap_main_guard (P-37)
# ---------------------------------------------------------------------------

def _running(statement: ast.stmt) -> bool:
    """
        Whether a top-level statement runs the program, as PYGOOGLE-M1 reads it.

        Parameters
        ----------
        statement : ast.stmt
            The statement.

        Returns
        ----------
        bool
            True when it does.
    """
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call | ast.Await)) or isinstance(statement, RUNNING_STATEMENTS)


class WrapMainGuard(PlannedFixer):
    """
        Wrap the trailing top-level code of a module in `if __name__ == "__main__":` (PYGOOGLE-M1; plan 28, P-37): the
        statements after the last function or class, with the comment lines right above them, are indented one level
        (`FixContext.indent`) under the guard, written with the quote of the file. Only when every trailing statement
        is an expression (a call); refused for a module with no definition, with code that runs between its
        definitions, with a trailing assignment (other modules may read the name), an assignment expression, a string
        spanning lines (indenting it would change it), or a guard already there. Unsafe (and a review item fix: the
        check is heuristic): the code no longer runs on import. Proven by its expected tree (the same tree but the new
        `If`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `wrap_main_guard`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "wrap_main_guard"
    description = "Run the trailing top-level code behind if __name__ == '__main__'."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes the guard and indents the trailing statements.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        if PurePosixPath(context.source.path).name in NO_GUARD_FILES:
            return None
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None or has_main_guard(tree) or _binding_count(tree, MAIN_NAME):
            return None
        body: list[ast.stmt] = tree.body
        last: int | None = max((index for index, statement in enumerate(body) if isinstance(statement, DEFINITION_CLASSES)), default=None)
        if last is None or last + 1 >= len(body):
            return None
        trailing: list[ast.stmt] = body[last + 1:]
        if any(_running(statement) for statement in body[:last + 1]) or not all(isinstance(statement, ast.Expr) for statement in trailing):
            return None
        if not _start_at(layout, trailing[0], context.diagnostic.location.line, context.diagnostic.location.column):
            if not any(_running(statement) and _start_at(layout, statement, context.diagnostic.location.line, context.diagnostic.location.column)
                       for statement in trailing):
                return None
        if any(isinstance(node, ast.NamedExpr) for statement in trailing for node in ast.walk(statement)):
            return None
        top: int = attached_top(layout, first_row(trailing[0]), _floor(tree, last + 1))
        bottom: int = trailing[-1].end_lineno or trailing[-1].lineno
        if any(layout.in_string(row) for row in range(top, bottom + 1)) or trailing[0].col_offset != 0:
            return None
        rest: str = layout.text[node_span(layout, trailing[-1])[1]:layout.row_start(bottom) + len(layout.line_text(bottom))].strip()
        if rest and not rest.startswith("#"):
            return None
        step: str = context.indent.step
        quote: str = file_quote(layout)
        rows: list[str] = []
        for row in range(top, bottom + 1):
            text: str = layout.line_text(row)
            rows.append(step + text if text.strip() else "")
        guard: str = f"if {MAIN_NAME} == {quote}{MAIN_VALUE}{quote}:"
        start, _ = _rows_span(layout, top, top)
        end: int = layout.row_start(bottom) + len(layout.line_text(bottom))
        edit: Edit = Edit(start, end, layout.eol.join([guard, *rows]))
        count: int = len(trailing)
        first_index: int = last + 1

        def wrap(copied: ast.Module) -> bool:
            """
                Replace the trailing statements by the guard holding them, in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True.
            """
            test: ast.expr = ast.Compare(left=ast.Name(id=MAIN_NAME, ctx=ast.Load()), ops=[ast.Eq()], comparators=[ast.Constant(value=MAIN_VALUE)])
            guarded: ast.If = ast.If(test=test, body=copied.body[first_index:first_index + count], orelse=[])
            copied.body[first_index:first_index + count] = [guarded]
            return True

        return FixPlan(tree, (edit,), wrap)


# ---------------------------------------------------------------------------
# insert_dunder_all (P-38)
# ---------------------------------------------------------------------------

def _public(name: str) -> bool:
    """
        Whether a module name is public: no leading underscore, not a dunder.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is.
    """
    return not name.startswith("_")


def public_names(tree: ast.Module) -> list[str] | None:
    """
        Public names a module defines at top level: its functions and classes, and the names its top-level
        assignments bind, sorted.

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        list[str] | None
            The names, or None when a compound statement (`if`, `try`...) binds a public name (the list would be a
            guess).
    """
    names: set[str] = set()
    for statement in tree.body:
        if isinstance(statement, DEFINITION_CLASSES):
            names.add(statement.name)
        elif isinstance(statement, ast.Assign | ast.AnnAssign):
            targets: list[ast.expr] = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if isinstance(statement, ast.AnnAssign) and statement.value is None:
                continue
            names.update(node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name))
        elif isinstance(statement, COMPOUND_STATEMENTS):
            if any(_public(name) for name in bound_names(statement)):
                return None
    return sorted(name for name in names if _public(name))


def dunder_all_text(names: Sequence[str], quote: str, step: str, eol: str) -> str:
    """
        Text of an `__all__` assignment: on one line when it fits, else one name per line with a trailing comma.

        Parameters
        ----------
        names : Sequence[str]
            The names.
        quote : str
            Quote of the strings.
        step : str
            Indentation of one level.
        eol : str
            Line break.

        Returns
        ----------
        str
            The assignment, without a final line break.
    """
    items: list[str] = [f"{quote}{name}{quote}" for name in names]
    line: str = f"{DUNDER_ALL} = [{', '.join(items)}]"
    if len(line) <= MODULE_MAX_LINE:
        return line
    return eol.join([f"{DUNDER_ALL} = [", *(f"{step}{item}," for item in items), "]"])


class InsertDunderAll(PlannedFixer):
    """
        Declare the public interface of a module (PYPEP8-P1101; plan 28, P-38): `__all__ = ["a", "b"]`, the sorted
        public names the module defines at top level (functions, classes, assigned names), is inserted after the
        module docstring and the `from __future__` imports, before the other statements and the comments above them,
        followed by one blank line (two before a definition); one name per line with a trailing comma when the line
        would be too long. Refused when a public name is bound inside an `if`, `try` or loop. Unsafe (and a review
        item fix: the check is heuristic): `from module import *` no longer gives the imported names. Proven by its
        expected tree (one new `Assign`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `insert_dunder_all`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "insert_dunder_all"
    description = "Declare __all__ with the public names of the module."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that inserts the `__all__` assignment.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None or _binding_count(tree, DUNDER_ALL) or any(isinstance(node, ast.Name) and node.id == DUNDER_ALL for node in ast.walk(tree)):
            return None
        names: list[str] | None = public_names(tree)
        index: int = header_index(tree)
        if not names or index >= len(tree.body):
            return None
        statement: ast.stmt = tree.body[index]
        text: str = dunder_all_text(names, file_quote(layout), context.indent.step, layout.eol)
        row: int = attached_top(layout, first_row(statement), _floor(tree, index))
        blanks: int = 2 if isinstance(statement, DEFINITION_CLASSES) else 1
        start: int = layout.row_start(row)
        edit: Edit = Edit(start, start, text + layout.eol * (blanks + 1))
        return FixPlan(tree, (edit,), _inserted(index, text.replace(layout.eol, "\n") + "\n"))


# ---------------------------------------------------------------------------
# move_module_dunders (P-39)
# ---------------------------------------------------------------------------

def _first_import(tree: ast.Module) -> int | None:
    """
        Index of the first import of a module that is not a `from __future__` import.

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        int | None
            The index, or None.
    """
    return next((index for index, statement in enumerate(tree.body)
                 if isinstance(statement, ast.Import) or (isinstance(statement, ast.ImportFrom) and statement.module != FUTURE_MODULE)), None)


class MoveModuleDunders(PlannedFixer):
    """
        Move a module dunder above the imports (PYPEP8-P203; plan 28, P-39): the assignment (`__all__`,
        `__version__`...) and the comment lines right above it move right after the dunders already above the first
        import, else before the first import (and its comments), followed by a blank line. Only for a literal value
        (no imported name can be used) whose annotation names nothing the module binds; refused when a statement
        between the two places binds the same name, or the assignment shares a line. Unsafe: the dunder is set before
        the imports run. Proven by its expected tree (the same statements, one moved).
        (Fixer)

        Attributes
        ----------
        kind : str
            `move_module_dunders`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "move_module_dunders"
    description = "Move the module dunder above the imports."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits that delete the dunder and insert it above the imports.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        found: tuple[int, ast.stmt] | None = _statement_at(layout, tree, context)
        target: int | None = _first_import(tree)
        if found is None or target is None:
            return None
        index, statement = found
        if index <= target or not is_dunder_assignment(statement) or not _literal(statement.value):
            return None
        if isinstance(statement, ast.AnnAssign) and any(isinstance(node, ast.Name) and _binds(tree, node.id) for node in ast.walk(statement.annotation)):
            return None
        name: str = next(iter(bound_names(statement)))
        if any(name in bound_names(other) for other in tree.body[target:index]):
            return None
        rows: tuple[int, int] | None = _moved_rows(layout, tree, index)
        if rows is None:
            return None
        start, end = _rows_span(layout, *rows)
        moved: str = _with_eol(layout, layout.text[start:end])
        before: ast.stmt | None = tree.body[target - 1] if target > 0 else None
        if before is not None and is_dunder_assignment(before):
            at: int = _rows_span(layout, before.end_lineno or before.lineno, before.end_lineno or before.lineno)[1]
            insertion: Edit = Edit(at, at, _lead(layout, at) + moved)
        else:
            first: ast.stmt = tree.body[target]
            at = layout.row_start(attached_top(layout, first_row(first), _floor(tree, target)))
            insertion = Edit(at, at, moved + layout.eol)
        return FixPlan(tree, (insertion, deletion(layout, *rows)), _moved_body(tree, index, target))


# ---------------------------------------------------------------------------
# hoist_import (P-43)
# ---------------------------------------------------------------------------

def _harmless(statement: ast.stmt, index: int) -> bool:
    """
        Whether a module statement may come before a hoisted import: the docstring, a dunder, an import, or a constant
        bound to a literal.

        Parameters
        ----------
        statement : ast.stmt
            The statement.
        index : int
            Its index in the body.

        Returns
        ----------
        bool
            True when it may.
    """
    if index == 0 and _is_docstring(statement):
        return True
    if isinstance(statement, ast.Import | ast.ImportFrom) or is_dunder_assignment(statement):
        return True
    if isinstance(statement, ast.Assign):
        return all(isinstance(target, ast.Name) for target in statement.targets) and _literal(statement.value)
    if isinstance(statement, ast.AnnAssign):
        return isinstance(statement.target, ast.Name) and _literal(statement.value)
    return False


class HoistImport(PlannedFixer):
    """
        Move a late module-level import into the import block (PYPEP8-E402, PYGOOGLE-I7; plan 28, P-43), with the
        comment lines right above it, at its sorted place in its group (before the first import of the group whose
        full package path sorts after it, else after the last one). Only when every statement before it is the
        docstring, a dunder, an import or a constant bound to a literal; refused after any other statement
        (`sys.path` changes, `if`, `try`, calls), without an import block or an import of the same group in it, when a
        statement in between binds a name of the import, or when the import shares a line. Unsafe: the import runs
        earlier. Proven by its expected tree (the same statements, one moved).
        (Fixer)

        Attributes
        ----------
        kind : str
            `hoist_import`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "hoist_import"
    description = "Move the import into the import block at the top of the file."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits that delete the late import and insert it in the block.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        found: tuple[int, ast.stmt] | None = _statement_at(layout, tree, context)
        if found is None or not isinstance(found[1], ast.Import | ast.ImportFrom):
            return None
        index, statement = found
        if not all(_harmless(other, position) for position, other in enumerate(tree.body[:index])):
            return None
        group_of: Callable[[ast.Import | ast.ImportFrom], str] = group_classifier(fix_hints(context), ("stdlib", "third_party", "first_party"))
        block: ImportBlock | None = import_block(layout, tree, group_of)
        if block is None or block.first + len(block.entries) >= index:
            return None
        group: str = group_of(statement)
        same: list[tuple[int, ImportEntry]] = [(position, entry) for position, entry in enumerate(block.entries) if entry.group == group]
        if not same:
            return None
        key: str = import_key(statement).casefold()
        position, entry = next(((position, entry) for position, entry in same if entry.key > key), (None, None))
        if entry is None:
            position, entry = same[-1]
            at: int = entry.end
            target: int = block.first + position + 1
        else:
            at = entry.start
            target = block.first + position
        names: set[str] = bound_names(statement)
        if any(names & bound_names(other) for other in tree.body[target:index]):
            return None
        rows: tuple[int, int] | None = _moved_rows(layout, tree, index)
        if rows is None:
            return None
        start, end = _rows_span(layout, *rows)
        insertion: Edit = Edit(at, at, _lead(layout, at) + _with_eol(layout, layout.text[start:end]))
        return FixPlan(tree, (insertion, deletion(layout, *rows)), _moved_body(tree, index, target))


# ---------------------------------------------------------------------------
# import_module (P-42)
# ---------------------------------------------------------------------------

class ImportModule(PlannedFixer):
    """
        Import the module of an imported name (PYGOOGLE-I1; plan 28, P-42): `from a.b import f` becomes
        `from a import b` (`from json import JSONDecoder` becomes `import json`, `from .b import f` becomes
        `from . import b`), and each use of `f` (or of its alias) becomes `b.f`. Refused for an import of several
        names, inside a function or a class, or of a package (`from . import f`); when `f` is bound anywhere else in
        the file (a shadowed name, a parameter, `global`, `del`), when `b` is already a name of the file, when a
        string of the file (not a docstring) mentions `f` (`__all__`, a string annotation), in a package
        `__init__.py` (a re-export), and when another file of the project imports `f` from this module, imports the
        module itself or star-imports it. Unsafe: the attribute is looked up at each use. Proven by its expected
        tree (alpha-style: the uses mapped back to `f`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `import_module`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "import_module"
    description = "Import the module and qualify the name with it."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits that rewrite the import and every use of the name.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see the class).
        """
        if PurePosixPath(context.source.path).name == PACKAGE_FILE:
            return None
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        location: Any = context.diagnostic.location
        found: tuple[ast.ImportFrom, ast.alias] | None = next(((statement, statement.names[0]) for statement in tree.body
                                                               if isinstance(statement, ast.ImportFrom) and len(statement.names) == 1
                                                               and _start_at(layout, statement.names[0], location.line, location.column)), None)
        if found is None:
            return None
        statement, alias = found
        if not statement.module or alias.name == "*":
            return None
        local: str = alias.asname or alias.name
        parts: list[str] = statement.module.split(".")
        qualifier: str = parts[-1]
        dots: str = "." * statement.level
        if len(parts) > 1:
            replacement: str = f"from {dots}{'.'.join(parts[:-1])} import {qualifier}"
        elif statement.level:
            replacement = f"from {dots} import {qualifier}"
        else:
            replacement = f"import {qualifier}"
        if _binding_count(tree, local) != 1 or _mentioned(tree, local):
            return None
        uses: list[ast.Name] = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == local]
        if qualifier != local and (_binding_count(tree, qualifier) or any(isinstance(node, ast.Name) and node.id == qualifier for node in ast.walk(tree))):
            return None
        if _reached(context, local):
            return None
        edits: list[Edit] = []
        start, end = node_span(layout, statement)
        edits.append(Edit(start, end, replacement))
        for use in uses:
            use_start, use_end = node_span(layout, use)
            if layout.text[use_start:use_end] != local:
                return None
            edits.append(Edit(use_start, use_end, f"{qualifier}.{alias.name}"))
        statement_index: int | None = _walk_index(tree, statement)
        use_indexes: list[int | None] = [_walk_index(tree, use) for use in uses]
        if statement_index is None or None in use_indexes:
            return None
        new_import: ast.stmt = ast.parse(replacement).body[0]

        def qualify(copied: ast.Module) -> bool:
            """
                Replace the import and qualify every use, in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True when every node was found.
            """
            targets: list[Any] = [_node_at(copied, index) for index in use_indexes]
            old: Any = _node_at(copied, statement_index)
            if old not in copied.body or not all(isinstance(target, ast.Name) for target in targets):
                return False
            for target in targets:
                attribute: ast.Attribute = ast.Attribute(value=ast.Name(id=qualifier, ctx=ast.Load()), attr=alias.name, ctx=target.ctx)
                if not _replace_child(copied, target, attribute):
                    return False
            copied.body[copied.body.index(old)] = copy.deepcopy(new_import)
            return True

        return FixPlan(tree, tuple(sorted(edits, key=lambda edit: edit.start)), qualify)


def _mentioned(tree: ast.Module, name: str) -> bool:
    """
        Whether a string of a module that is not a docstring mentions a name as a word (`__all__`, a string
        annotation, `getattr`).

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when one does.
    """
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body and _is_docstring(node.body[0]):
            docstrings.add(id(node.body[0].value))
    pattern: re.Pattern[str] = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w)")
    return any(isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings and pattern.search(node.value)
               for node in ast.walk(tree))


def _reached(context: FixContext, name: str) -> bool:
    """
        Whether another file of the project may read a name from the file of a fix: it imports the name from it,
        star-imports it, or imports it as a module (`import pkg.mod`, `from pkg import mod`).

        Parameters
        ----------
        context : FixContext
            The fix context.
        name : str
            The name.

        Returns
        ----------
        bool
            True when one may (False without a project index: the file alone is checked).
    """
    index: Any = _symbol_index(context)
    if index is None:
        return False
    facts: Any = index.files.get(context.source.path)
    if facts is None:
        return True
    modules: frozenset[str] = frozenset(facts.names)
    for path, other in index.files.items():
        if path == context.source.path:
            continue
        for package, imported, _, _ in other.imports:
            if (package in modules and imported in (name, "*")) or f"{package}.{imported}" in modules:
                return True
        if any(module == package or module.startswith(package + ".") for package in other.stars for module in modules):
            return True
        if any(module == dotted or module.startswith(dotted + ".") for dotted, _, _ in other.modules for module in modules):
            return True
    return False


# Module fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
MODULE_FIXERS: tuple[PlannedFixer, ...] = (AddTotalOrdering(), WrapMainGuard(), InsertDunderAll(), MoveModuleDunders(), HoistImport(), ImportModule())
