"""
    Proof helpers of the Python fixers (plan 28, PY1). An unsafe fixer proves its own edit before it is proposed
    (`Fixer.proof`, plan 28 C2) with one of these proofs: `same_tree` (the new text parses to the same tree, positions
    ignored), `expected_tree` (the tree of the file with one node replaced is the tree of the new text) and
    `same_code` (the trees without docstrings are equal: only docstrings changed, `code_dump`); `transformed_tree` is the
    expected tree of an edit that changes several places (a copy of the tree, transformed); `comments_only` (the same
    tree, and the same comments once each is normalised: only comments changed, plan 28 P-09, P-11). Every parse is quiet
    (`jccs_python.parsing.quiet_parse`): a text that does not parse fails the proof.
"""
import ast
import copy
from collections.abc import Callable

from jccs_python.parsing import quiet_parse
from jccs_python.tokens import tokenize_text


__all__ = ["CODE_DUMP_PROOF", "COMMENTS_ONLY_PROOF", "EXPECTED_TREE_PROOF", "code_dump", "comments_only", "expected_tree", "parse", "same_code", "same_tree", "transformed_tree"]


# Name of the proof of the fixers that change docstrings only (`Fixer.proofs`).
CODE_DUMP_PROOF: str = "code_dump"

# Name of the proof of the fixers that change comments only (`Fixer.proofs`).
COMMENTS_ONLY_PROOF: str = "comments_only"

# Name of the proof of the fixers that replace one node by an expected one (`Fixer.proofs`).
EXPECTED_TREE_PROOF: str = "expected_tree"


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
        return quiet_parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _dump(tree: ast.AST) -> str | None:
    """
        `ast.dump` of a tree without positions.

        Parameters
        ----------
        tree : ast.AST
            The tree.

        Returns
        ----------
        str | None
            The dump, or None when the tree is too deep to dump.
    """
    try:
        return ast.dump(tree, annotate_fields=True, include_attributes=False)
    except (RecursionError, MemoryError, ValueError):
        return None


def same_tree(tree: ast.Module, text: str) -> bool:
    """
        Tree proof of a layout edit: the new text parses to the same tree, positions ignored.

        Parameters
        ----------
        tree : ast.Module
            Tree of the file before the edit.
        text : str
            The whole text after the edit.

        Returns
        ----------
        bool
            True when the trees are equal.
    """
    after: ast.Module | None = parse(text)
    if after is None:
        return False
    dump: str | None = _dump(after)
    return dump is not None and _dump(tree) == dump


def expected_tree(tree: ast.Module, node: ast.AST, replacement: ast.AST, text: str) -> bool:
    """
        Expected-tree proof of an edit: the tree of a file with one node replaced by another (positions ignored) is the
        tree of the new text. The tree is restored before returning.

        Parameters
        ----------
        tree : ast.Module
            Tree of the file before the edit.
        node : ast.AST
            The node the edit rewrites.
        replacement : ast.AST
            The node the new text must give at its place.
        text : str
            The whole text after the edit.

        Returns
        ----------
        bool
            True when the new text parses to the expected tree.
    """
    after: ast.Module | None = parse(text)
    if after is None:
        return False
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            if value is node:
                setattr(parent, field, replacement)
                try:
                    return _dump(tree) == _dump(after) is not None
                finally:
                    setattr(parent, field, node)
            if isinstance(value, list) and any(item is node for item in value):
                index: int = next(position for position, item in enumerate(value) if item is node)
                value[index] = replacement
                try:
                    return _dump(tree) == _dump(after) is not None
                finally:
                    value[index] = node
    return False


def transformed_tree(tree: ast.Module, transform: Callable[[ast.Module], bool], text: str) -> bool:
    """
        Expected-tree proof of an edit that changes several places: a copy of the tree, transformed, is the tree of the
        new text (positions ignored). The tree itself is not changed.

        Parameters
        ----------
        tree : ast.Module
            Tree of the file before the edit.
        transform : Callable[[ast.Module], bool]
            Changes a copy of the tree in place into the expected tree; returns False when it cannot.
        text : str
            The whole text after the edit.

        Returns
        ----------
        bool
            True when the new text parses to the expected tree.
    """
    after: ast.Module | None = parse(text)
    if after is None:
        return False
    try:
        expected: ast.Module = copy.deepcopy(tree)
    except RecursionError:
        return False
    if not transform(expected):
        return False
    dump: str | None = _dump(expected)
    return dump is not None and _dump(after) == dump


def code_dump(text: str) -> str | None:
    """
        What a text does once its docstrings are removed: `ast.dump` without positions, after dropping the docstring
        of the module and of every class and function.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        str | None
            The dump, or None when the text does not parse.
    """
    tree: ast.Module | None = parse(text)
    if tree is None:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        first: ast.stmt = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            node.body = node.body[1:]
    return _dump(tree)


def same_code(before: str, after: str) -> bool:
    """
        `code_dump` proof of a docstring edit: both texts parse, and their trees without docstrings are equal.

        Parameters
        ----------
        before : str
            Text before the edit.
        after : str
            Text after the edit.

        Returns
        ----------
        bool
            True when only docstrings changed.
    """
    dump: str | None = code_dump(before)
    return dump is not None and code_dump(after) == dump


def _comments(text: str, normalise: Callable[[str], str | None]) -> tuple[str, ...]:
    """
        Comments of a text, in order, each one normalised; a comment the normalisation maps to None is dropped.

        Parameters
        ----------
        text : str
            Python text.
        normalise : Callable[[str], str | None]
            The normalisation of one comment.

        Returns
        ----------
        tuple[str, ...]
            The normalised comments.
    """
    texts: list[str | None] = [normalise(token.text) for token in tokenize_text(text) if token.kind == "comment"]
    return tuple(text for text in texts if text is not None)


def comments_only(before: str, after: str, normalise: Callable[[str], str | None]) -> bool:
    """
        `comments_only` proof of a comment edit (plan 28, PY1): both texts parse to the same tree (positions ignored),
        and their comments are equal once each one is normalised (collapsed `#` runs, a removed coding cookie).

        Parameters
        ----------
        before : str
            Text before the edit.
        after : str
            Text after the edit.
        normalise : Callable[[str], str | None]
            The normalisation of one comment; None drops the comment.

        Returns
        ----------
        bool
            True when only comments changed, and only as the normalisation allows.
    """
    tree: ast.Module | None = parse(before)
    return tree is not None and same_tree(tree, after) and _comments(before, normalise) == _comments(after, normalise)
