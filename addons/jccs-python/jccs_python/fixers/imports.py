"""
    Import block of the Python fixers (plan 28, PY6, P-40). `import_block` reads the top-of-file imports: the module
    statements from the first import to the last import before any other statement, each with the comment lines right
    above it (between two imports) and its own trailing comment. `render_block` writes them grouped (`__future__`,
    then the `groups` of the check) and sorted inside each group by full package path ignoring case (`import_key`), one
    blank line between groups. `ensure_import` inserts `from <module> import <name>` at its sorted place in the
    standard-library group.

    `sort_imports` (PYPEP8-P201, PYGOOGLE-I5, I6) rewrites the block. Import order can matter (a module patching
    another on import), so the fix is unsafe; it is proven by the import multiset: the same imports and comments, the
    other statements unchanged and in order.

    `absolute_import` (PYGOOGLE-I3, plan 28 P-41) writes a relative import with the full package path, found from the
    path of the file and the `__init__.py` chain under the project root; it is proven by its expected tree.
"""
import ast
import io
import sys
import tokenize
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.constants import LANGUAGE
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.project import FixHints, fix_hints
from jccs_python.fixers.proofs import EXPECTED_TREE_PROOF, expected_tree, parse
from jccs_python.primitives.code import import_key
from jccs_python.primitives.layout import FileLayout


__all__ = [
    "IMPORT_MULTISET_PROOF",
    "IMPORT_FIXERS",
    "AbsoluteImport",
    "ImportBlock",
    "ImportEntry",
    "SortImports",
    "ensure_import",
    "group_classifier",
    "import_block",
    "render_block",
    "package_path",
    "same_imports",
]


# Name of the proof of `sort_imports` (`Fixer.proofs`).
IMPORT_MULTISET_PROOF: str = "import_multiset"

# Module of the `__future__` imports: always the first group (Python requires them before any other statement).
FUTURE_MODULE: str = "__future__"

# Groups of a check that sets none (the `groups` default of `python:imports`).
DEFAULT_GROUPS: tuple[str, ...] = ("stdlib", "third_party", "first_party")


@dataclass(frozen=True, slots=True)
class ImportEntry:
    """
        One import of the block, with the comment lines attached above it.
        (dataclass)

        Attributes
        ----------
        node : ast.Import | ast.ImportFrom
            The statement.
        start : int
            Offset of its first line (its first attached comment line).
        end : int
            Offset after its last line, end of line included.
        lines : tuple[str, ...]
            Its lines (attached comments, then the statement with its trailing comment), without ends of line.
        key : str
            Full package path, ignoring case (`import_key`).
        group : str
            `future`, `stdlib`, `third_party` or `first_party`.
    """

    node: ast.Import | ast.ImportFrom
    start: int
    end: int
    lines: tuple[str, ...]
    key: str
    group: str


@dataclass(frozen=True, slots=True)
class ImportBlock:
    """
        The top-of-file import block.
        (dataclass)

        Attributes
        ----------
        start : int
            Offset of the first line of the first import.
        end : int
            Offset after the last line of the last import.
        entries : tuple[ImportEntry, ...]
            The imports, in source order.
        first : int
            Index of the first import in the module body.
        eol : str
            End of line written between lines.
    """

    start: int
    end: int
    entries: tuple[ImportEntry, ...]
    first: int
    eol: str


def group_classifier(hints: FixHints, groups: Sequence[str]) -> Callable[[ast.Import | ast.ImportFrom], str]:
    """
        Function giving the group of an import, as the `python:imports` check classifies it, except that `__future__`
        imports are always their own group.

        Parameters
        ----------
        hints : FixHints
            First-party and third-party names of the project.
        groups : Sequence[str]
            Groups of the check.

        Returns
        ----------
        Callable[[ast.Import | ast.ImportFrom], str]
            The classifier.
    """

    def group_of(node: ast.Import | ast.ImportFrom) -> str:
        if isinstance(node, ast.ImportFrom) and node.level:
            return "first_party"
        top: str = import_key(node).split(".")[0]
        if top == FUTURE_MODULE:
            return "future"
        if top in hints.third_party:
            return "third_party"
        if top in hints.first_party:
            return "first_party"
        if top in sys.stdlib_module_names:
            return "stdlib"
        return "third_party"

    return group_of


def _line_bounds(layout: FileLayout, line: int) -> tuple[int, int]:
    """
        Offsets of a physical line: its start and the offset after its end of line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        line : int
            1-based line.

        Returns
        ----------
        tuple[int, int]
            (start, end).
    """
    start: int = layout.row_start(line)
    return start, start + len(layout.line_full(line))


def import_block(layout: FileLayout, tree: ast.Module, group_of: Callable[[ast.Import | ast.ImportFrom], str]) -> ImportBlock | None:
    """
        The top-of-file import block, or None when it cannot be rewritten line by line: no import, a statement sharing
        a line with another, code between two imports, or a comment separated from the next import by a blank line.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        group_of : Callable[[ast.Import | ast.ImportFrom], str]
            The classifier.

        Returns
        ----------
        ImportBlock | None
            The block.
    """
    body: list[ast.stmt] = tree.body
    first: int | None = next((index for index, statement in enumerate(body) if isinstance(statement, ast.Import | ast.ImportFrom)), None)
    if first is None:
        return None
    nodes: list[ast.Import | ast.ImportFrom] = []
    for statement in body[first:]:
        if not isinstance(statement, ast.Import | ast.ImportFrom):
            break
        nodes.append(statement)
    lines: list[str] = [layout.line_text(row) for row in range(1, (nodes[-1].end_lineno or nodes[-1].lineno) + 1)]
    entries: list[ImportEntry] = []
    previous_end: int = 0
    for position, node in enumerate(nodes):
        last: int = node.end_lineno or node.lineno
        if node.col_offset != 0 or lines[last - 1].rstrip().endswith(";"):
            return None
        tail: str = layout.line_text(last).encode("utf-8", "surrogateescape")[node.end_col_offset or 0:].decode("utf-8", "replace").strip()
        if tail and not tail.startswith("#"):
            return None
        top: int = node.lineno
        if position:
            gap: list[int] = list(range(previous_end + 1, node.lineno))
            comments: list[int] = []
            for row in reversed(gap):
                text: str = lines[row - 1].strip()
                if text.startswith("#"):
                    comments.insert(0, row)
                    continue
                if text:
                    return None
                break
            if any(lines[row - 1].strip() and row not in comments for row in gap):
                return None
            if comments:
                top = comments[0]
        start: int = layout.row_start(top)
        end: int = _line_bounds(layout, last)[1]
        entries.append(ImportEntry(node, start, end, tuple(lines[top - 1:last]), import_key(node).casefold(), group_of(node)))
        previous_end = last
    eol: str = "\r\n" if "\r\n" in layout.text else "\n"
    return ImportBlock(layout.row_start(nodes[0].lineno), entries[-1].end, tuple(entries), first, eol)


def _ordered(block: ImportBlock, groups: Sequence[str]) -> list[list[ImportEntry]]:
    """
        Entries of a block by group, groups in order, each sorted by key (stable).

        Parameters
        ----------
        block : ImportBlock
            The block.
        groups : Sequence[str]
            Groups of the check.

        Returns
        ----------
        list[list[ImportEntry]]
            The non-empty groups.
    """
    order: dict[str, int] = {name: index for index, name in enumerate(groups) if name != "future"}

    def rank(entry: ImportEntry) -> int:
        if entry.group == "future":
            return -1
        return order.get(entry.group, len(groups))

    ranks: list[int] = sorted({rank(entry) for entry in block.entries})
    return [sorted((entry for entry in block.entries if rank(entry) == value), key=lambda entry: entry.key) for value in ranks]


def render_block(block: ImportBlock, groups: Sequence[str], blank_between: bool) -> str:
    """
        Text of a block rewritten in group order, sorted inside each group.

        Parameters
        ----------
        block : ImportBlock
            The block.
        groups : Sequence[str]
            Groups of the check.
        blank_between : bool
            Write a blank line between two groups.

        Returns
        ----------
        str
            The text, ending with an end of line.
    """
    parts: list[str] = []
    for position, entries in enumerate(_ordered(block, groups)):
        if position and blank_between:
            parts.append("")
        for entry in entries:
            parts.extend(entry.lines)
    return block.eol.join(parts) + block.eol


def ensure_import(layout: FileLayout, tree: ast.Module, block: ImportBlock | None, module: str, name: str) -> tuple[Edit, int] | None:
    """
        Edit that inserts `from <module> import <name>` in the standard-library group of the import block, before the
        first import of that group whose key sorts after the module (else after its last import).

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        block : ImportBlock | None
            The import block.
        module : str
            A standard-library module.
        name : str
            The name to import.

        Returns
        ----------
        tuple[Edit, int] | None
            (the edit, index of the new statement in the module body), or None (no block, no standard-library group).
    """
    if block is None:
        return None
    stdlib: list[tuple[int, ImportEntry]] = [(index, entry) for index, entry in enumerate(block.entries) if entry.group == "stdlib"]
    if not stdlib:
        return None
    text: str = f"from {module} import {name}{block.eol}"
    key: str = module.casefold()
    for index, entry in stdlib:
        if entry.key > key:
            return Edit(entry.start, entry.start, text), block.first + index
    index, entry = stdlib[-1]
    return Edit(entry.end, entry.end, text), block.first + index + 1


def _comments(text: str) -> list[str] | None:
    """
        Comments of a text, sorted.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        list[str] | None
            The comments, or None when the text does not tokenize.
    """
    try:
        return sorted(token.string.rstrip() for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type == tokenize.COMMENT)
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None


def _dump(node: ast.AST) -> str:
    """
        `ast.dump` without positions.

        Parameters
        ----------
        node : ast.AST
            The node.

        Returns
        ----------
        str
            The dump.
    """
    return ast.dump(node, include_attributes=False)


def same_imports(before: str, after: str, first: int, count: int) -> bool:
    """
        Import multiset proof: both texts parse, the statements of the block (`count` statements from index `first`)
        are the same imports in another order, the other statements are unchanged and in order, and the comments are the
        same.

        Parameters
        ----------
        before : str
            Text before the edit.
        after : str
            Text after it.
        first : int
            Index of the first import of the block in the module body.
        count : int
            Number of imports in the block.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: ast.Module | None = parse(before)
    new: ast.Module | None = parse(after)
    if old is None or new is None or len(old.body) != len(new.body):
        return False
    try:
        old_block: list[str] = sorted(_dump(node) for node in old.body[first:first + count])
        new_block: list[str] = sorted(_dump(node) for node in new.body[first:first + count])
        if old_block != new_block or not all(isinstance(node, ast.Import | ast.ImportFrom) for node in new.body[first:first + count]):
            return False
        rest_old: list[str] = [_dump(node) for index, node in enumerate(old.body) if not first <= index < first + count]
        rest_new: list[str] = [_dump(node) for index, node in enumerate(new.body) if not first <= index < first + count]
    except (RecursionError, ValueError):
        return False
    comments: list[str] | None = _comments(before)
    return rest_old == rest_new and comments is not None and comments == _comments(after)


class SortImports(Fixer):
    """
        Reorder the top-of-file import block (plan 28, P-40; PYPEP8-P201, PYGOOGLE-I5, I6): `__future__` first, then the
        `groups` of the check, sorted inside each group by full package path ignoring case, one blank line between two
        groups (`blank_between_groups`). Comment lines between two imports move with the import below them. It stops the
        block at the first statement that is not an import (imports under `try` or `if` are never moved) and refuses a
        block with code or a detached comment between its imports, or a statement sharing a line. The groups use the
        first-party and third-party names of the project (plan 28, PY5). Unsafe: an import may have side effects that
        depend on the order.
        (Fixer)

        Attributes
        ----------
        kind : str
            `sort_imports`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `import_multiset`.
    """

    kind = "sort_imports"
    description = "Reorder the imports by group, sorted inside each group."
    languages = (LANGUAGE,)
    proofs = (IMPORT_MULTISET_PROOF,)

    @staticmethod
    def _block(context: FixContext) -> tuple[FileLayout, ImportBlock, tuple[str, ...], bool] | None:
        """
            Block of the diagnostic and how to render it.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[FileLayout, ImportBlock, tuple[str, ...], bool] | None
                (layout, block, groups, blank line between groups), or None when the diagnostic is not on an import of
                the block or the block cannot be rewritten.
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        parameters: Mapping[str, Any] = context.parameters
        groups: tuple[str, ...] = tuple(str(item) for item in parameters.get("groups") or DEFAULT_GROUPS)
        blank: bool = bool(parameters.get("blank_between_groups", True))
        block: ImportBlock | None = import_block(layout, tree, group_classifier(fix_hints(context), groups))
        if block is None:
            return None
        location: Any = context.diagnostic.location
        offset: int = layout.row_start(location.line) + location.column - 1
        if not any(layout.row_start(entry.node.lineno) == offset for entry in block.entries):
            return None
        return layout, block, groups, blank

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the import block.

            Parameters
            ----------
            context : FixContext
                File, diagnostic, check parameters (`groups`, `blank_between_groups`) and project hints.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (refused, or the block is already in order).
        """
        found: tuple[FileLayout, ImportBlock, tuple[str, ...], bool] | None = self._block(context)
        if found is None:
            return ()
        layout, block, groups, blank = found
        text: str = render_block(block, groups, blank)
        if not layout.text[block.start:block.end].endswith(("\n", "\r")):
            text = text[:len(text) - len(block.eol)]
        if layout.text[block.start:block.end] == text:
            return ()
        return (Edit(block.start, block.end, text),)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Import multiset proof of the rewrite.

            Parameters
            ----------
            context : FixContext
                File before the fix, and the diagnostic.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        found: tuple[FileLayout, ImportBlock, tuple[str, ...], bool] | None = self._block(context)
        if found is None:
            return False
        _, block, _, _ = found
        return same_imports(context.source.text, after, block.first, len(block.entries))


# File that makes a directory a regular package.
PACKAGE_MARKER: str = "__init__.py"

# Project root of a project held in memory: it has no files to read the packages from.
MEMORY_ROOT: str = "."

# Longest line `absolute_import` may write (PEP 8 E501, the smallest limit of the rulesets).
IMPORT_MAX_LINE: int = 79


def package_path(root: str, path: str) -> list[str] | None:
    """
        Dotted package of a file, read from the `__init__.py` chain of its directories under the project root.

        Parameters
        ----------
        root : str
            Project root (absolute; "." for a project in memory).
        path : str
            Path of the file, relative to the root or absolute.

        Returns
        ----------
        list[str] | None
            The package names, outermost first, or None (a project in memory, a file outside a regular package, a
            package that goes on above the root).
    """
    if not root or root == MEMORY_ROOT:
        return None
    base: Path = Path(root).resolve()
    directory: Path = (Path(path) if Path(path).is_absolute() else base / path).resolve().parent
    names: list[str] = []
    while (directory / PACKAGE_MARKER).is_file():
        if directory == base or base not in directory.parents:
            return None
        names.append(directory.name)
        directory = directory.parent
    if not names or not all(name.isidentifier() for name in names):
        return None
    return names[::-1]


class AbsoluteImport(Fixer):
    """
        Write a relative import with the full package path (PYGOOGLE-I3, plan 28 P-41): `from . import x` and
        `from ..a import b` become `from pkg.sub import x` and `from pkg.a import b`, the package coming from the path
        of the file and the `__init__.py` chain under the project root. Refused for a project held in memory, a file
        outside a regular package, a package that goes on above the root, dots that climb above the top package, a top
        package that is not a first-party name of the project (a namespace package above it), a comment in the
        statement, and a first line longer than 79 columns. The edit is proven by its expected tree. Unsafe: the import
        now depends on the package being importable under that name.
        (Fixer)

        Attributes
        ----------
        kind : str
            `absolute_import`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    kind = "absolute_import"
    description = "Import with the full package path."
    languages = (LANGUAGE,)
    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that writes the full package path between `from` and `import`.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and project root.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (refused).
        """
        plan: tuple[ast.Module, ast.ImportFrom, ast.ImportFrom, Edit] | None = self._plan(context)
        return (plan[3],) if plan is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: the tree with the import made absolute is the tree of the new text.

            Parameters
            ----------
            context : FixContext
                File before the fix, and the diagnostic.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        plan: tuple[ast.Module, ast.ImportFrom, ast.ImportFrom, Edit] | None = self._plan(context)
        return plan is not None and expected_tree(plan[0], plan[1], plan[2], after)

    @staticmethod
    def _plan(context: FixContext) -> tuple[ast.Module, ast.ImportFrom, ast.ImportFrom, Edit] | None:
        """
            Tree, import, expected import and edit of the fix.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[ast.Module, ast.ImportFrom, ast.ImportFrom, Edit] | None
                The plan, or None (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        location: Any = context.diagnostic.location
        offset: int = layout.row_start(location.line) + location.column - 1
        tokens: list[Any] = [token for token in layout.tokens if token.offset >= offset]
        if not tokens or tokens[0].text != "from":
            return None
        node: ast.ImportFrom | None = None
        for item in ast.walk(tree):
            if not isinstance(item, ast.ImportFrom) or not item.level or item.lineno != location.line:
                continue
            prefix: bytes = layout.line_text(item.lineno).encode("utf-8", "surrogateescape")[:item.col_offset]
            if layout.row_start(item.lineno) + len(prefix.decode("utf-8", "ignore")) == offset:
                node = item
                break
        if node is None:
            return None
        names: list[str] | None = package_path(context.root, context.source.path)
        if names is None or node.level > len(names):
            return None
        first_party: frozenset[str] = fix_hints(context).first_party
        if first_party and names[0] not in first_party:
            return None
        module: str = ".".join([*names[:len(names) - node.level + 1], *([node.module] if node.module else [])])
        keyword: Any = next((token for token in tokens if token.kind == "keyword" and token.text == "import"), None)
        if keyword is None or any(token.kind == "comment" for token in tokens if token.offset < keyword.offset):
            return None
        edit: Edit = Edit(tokens[0].end_offset, keyword.offset, f" {module} ")
        row: str = layout.text[layout.row_start(node.lineno):edit.start] + edit.replacement + layout.text[edit.end:layout.row_start(node.lineno + 1)]
        if len(row.rstrip("\r\n").split("\n")[0]) > IMPORT_MAX_LINE:
            return None
        expected: ast.ImportFrom = ast.ImportFrom(module=module, names=node.names, level=0)
        return tree, node, expected, edit


# Import fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
IMPORT_FIXERS: tuple[Fixer, ...] = (SortImports(), AbsoluteImport())
