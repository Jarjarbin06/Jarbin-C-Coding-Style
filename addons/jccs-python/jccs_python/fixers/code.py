"""
    Code fixers of the Python addon (plan 23, section 6): split an import of several names, compare with a singleton
    by identity, remove a semicolon, split a compound statement, remove redundant parentheses. The first two change
    statements or operators, so the rules declare them `unsafe`: `--fix` never applies them (PYTHON-19);
    `compare_singleton` proves each edit by its expected tree. Removing a semicolon, splitting a compound statement and
    removing redundant parentheses keep the syntax tree, so the rules declare them `safe` and the verifier proves them
    (plan 28, D-11, P-01, P-02); the last two also check the tree themselves before they propose an edit. Each one
    analyses the file again and works on the statement at the line of the diagnostic; it proposes nothing when a
    comment or another statement is in the way.

    Two more unsafe fixers prove each edit by its expected tree in `Fixer.proof` (plan 28, PY1): `explicit_except`
    (`except:` becomes `except BaseException:`, P-21) and `drop_iteration_call` (`for k in d.keys():` becomes
    `for k in d:`, P-26).

    The unsafe fixers of plan 28 M4 derive from `PlannedFixer`: `plan` decides the edits and how the tree changes
    (`FixPlan`), `proof` checks that the new text parses to that expected tree. They are `type_identity` (P-23),
    `len_truth` (P-24), `startswith` (P-25), `map_to_comprehension` (P-27), `lambda_to_def` (P-28), `none_default`
    (P-29), `annotate_none_return` (P-31), `explicit_return_none` (P-32), `plus_to_fstring` (P-35) and `logging_args`
    (P-36); `compare_singleton` also drops an identity test on True or False (P-22). `exception_base` (P-34, plan 28
    M6) derives an exception from `Exception` instead of `BaseException`.
"""
import ast
import copy
import re
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_python.constants import COMPOUND_KEYWORDS, EXPECTED_TREE_PROOF, LANGUAGE
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.imports import ImportBlock, ensure_import, group_classifier, import_block
from jccs_python.fixers.project import fix_hints
from jccs_python.fixers.proofs import expected_tree, parse, same_tree, transformed_tree
from jccs_python.parsing import quiet_parse
from jccs_python.frontend import PythonFrontend
from jccs_python.primitives.code import Constructs, _terminates, dotted, last_name
from jccs_python.primitives.layout import FileLayout, LogicalLine, blank_lines_issues, bracket_info
from jccs_python.tokens import PythonToken


__all__ = [
    "CODE_FIXERS",
    "AnnotateNoneReturn",
    "CompareSingleton",
    "DropIterationCall",
    "ExceptionBase",
    "ExplicitExcept",
    "ExplicitOptional",
    "ExplicitReturnNone",
    "FixPlan",
    "LambdaToDef",
    "LenTruth",
    "LoggingArgs",
    "MapToComprehension",
    "NoneDefault",
    "PlannedFixer",
    "PlusToFstring",
    "RemoveRedundantParens",
    "RemoveSemicolon",
    "SplitCompound",
    "SplitImports",
    "Startswith",
    "TypeIdentity",
    "char_offset",
    "enclosing_parens",
    "first_passing",
    "node_span",
    "parent_map",
    "parenthesize_if_needed",
    "precedence",
    "replacement_plan",
    "split_statements",
    "string_literal",
]


# Constants compared by identity (PEP 8: comparisons to singletons like None).
NONE_NAME: str = "None"

# Precedence levels of expressions, lowest first (the grammar of Python, as `ast.unparse` orders it).
PRECEDENCE_NAMED_EXPR: int = 0
PRECEDENCE_TUPLE: int = 1
PRECEDENCE_YIELD: int = 2
PRECEDENCE_TEST: int = 3
PRECEDENCE_OR: int = 4
PRECEDENCE_AND: int = 5
PRECEDENCE_NOT: int = 6
PRECEDENCE_COMPARE: int = 7
PRECEDENCE_STARRED: int = 8
PRECEDENCE_BIT_OR: int = 9
PRECEDENCE_BIT_XOR: int = 10
PRECEDENCE_BIT_AND: int = 11
PRECEDENCE_SHIFT: int = 12
PRECEDENCE_ARITH: int = 13
PRECEDENCE_TERM: int = 14
PRECEDENCE_FACTOR: int = 15
PRECEDENCE_POWER: int = 16
PRECEDENCE_AWAIT: int = 17
PRECEDENCE_ATOM: int = 18

# Precedence of the expression classes whose level does not depend on their operator.
NODE_PRECEDENCE: dict[type[ast.AST], int] = {
    ast.NamedExpr: PRECEDENCE_NAMED_EXPR,
    ast.Tuple: PRECEDENCE_TUPLE,
    ast.Yield: PRECEDENCE_YIELD,
    ast.YieldFrom: PRECEDENCE_YIELD,
    ast.IfExp: PRECEDENCE_TEST,
    ast.Lambda: PRECEDENCE_TEST,
    ast.Compare: PRECEDENCE_COMPARE,
    ast.Starred: PRECEDENCE_STARRED,
    ast.Await: PRECEDENCE_AWAIT,
}

# Precedence of a binary operation, by operator class.
BINARY_PRECEDENCE: dict[type[ast.AST], int] = {
    ast.BitOr: PRECEDENCE_BIT_OR,
    ast.BitXor: PRECEDENCE_BIT_XOR,
    ast.BitAnd: PRECEDENCE_BIT_AND,
    ast.LShift: PRECEDENCE_SHIFT,
    ast.RShift: PRECEDENCE_SHIFT,
    ast.Add: PRECEDENCE_ARITH,
    ast.Sub: PRECEDENCE_ARITH,
    ast.Mult: PRECEDENCE_TERM,
    ast.MatMult: PRECEDENCE_TERM,
    ast.Div: PRECEDENCE_TERM,
    ast.FloorDiv: PRECEDENCE_TERM,
    ast.Mod: PRECEDENCE_TERM,
    ast.Pow: PRECEDENCE_POWER,
}

# Lowest precedence an expression may have without parentheses at each place `remove_redundant_parens` handles (the
# detail words of the `redundant_parens` aspect). An assignment expression is accepted bare only in a condition.
PLACE_MINIMUM: dict[str, int] = {
    "condition": PRECEDENCE_TEST,
    "return value": PRECEDENCE_TEST,
    "loop iterable": PRECEDENCE_TEST,
    "loop target": PRECEDENCE_TUPLE,
    "operand of not": PRECEDENCE_NOT,
}

# Width of one indentation level when the check sets no `indent_size` (PEP 8 and Google: 4 spaces).
DEFAULT_INDENT_SIZE: int = 4

# Longest code line a split may write: the smallest default limit of the rulesets (PEP 8 E501: 79 columns), so that a
# split never adds a line-length finding (plan 28, P-01).
SPLIT_MAX_LINE: int = 79

# Longest docstring line a split may write (PEP 8 W505 and the pep8 ruleset: 72 columns).
SPLIT_MAX_DOC_LINE: int = 72

# Blank-line aspects (with the `count` their rules use) that a split must not make worse: E301, E302, E303, E305 and
# Google 3.5 (no blank line after a `def` line).
BLANK_ASPECTS: tuple[tuple[str, int], ...] = (("method", 1), ("top_level", 2), ("after_top_level", 2), ("consecutive", 2), ("after_def_line", 2))

# Characters besides letters and digits that glue to a keyword or a name: a removed parenthesis next to one becomes a
# space (`not(x)` to `not x`).
GLUE_CHARACTERS: str = "_'\""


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


def text_layout(context: FixContext, text: str) -> FileLayout:
    """
        Layout of a new text of the file of a fix (analysed like `file_layout`).

        Parameters
        ----------
        context : FixContext
            The fix context (path and kind of the file).
        text : str
            The new text.

        Returns
        ----------
        FileLayout
            The layout.
    """
    raw: bytes = text.encode("utf-8", "surrogateescape")
    unit: Any = PythonFrontend().analyse(build_source_file(context.source.path, raw, kind=context.source.kind, language=LANGUAGE), {})
    return FileLayout(text, unit.tokens)


# ---------------------------------------------------------------------------
# Precedence-aware rewriting (plan 28, PY2)
# ---------------------------------------------------------------------------

def precedence(node: ast.AST) -> int:
    """
        Precedence level of an expression (`PRECEDENCE_*`): the lower it is, the looser it binds.

        Parameters
        ----------
        node : ast.AST
            The expression.

        Returns
        ----------
        int
            Its level; an atom (name, literal, call, subscript, display...) is `PRECEDENCE_ATOM`.
    """
    if isinstance(node, ast.BoolOp):
        return PRECEDENCE_OR if isinstance(node.op, ast.Or) else PRECEDENCE_AND
    if isinstance(node, ast.UnaryOp):
        return PRECEDENCE_NOT if isinstance(node.op, ast.Not) else PRECEDENCE_FACTOR
    if isinstance(node, ast.BinOp):
        return BINARY_PRECEDENCE.get(type(node.op), PRECEDENCE_ATOM)
    return NODE_PRECEDENCE.get(type(node), PRECEDENCE_ATOM)


def parenthesize_if_needed(text: str, node: ast.AST, minimum: int) -> str:
    """
        Source text of an expression, wrapped in parentheses when it binds looser than the place it is written at.

        Parameters
        ----------
        text : str
            Source text of the expression.
        node : ast.AST
            The expression.
        minimum : int
            Lowest precedence the place accepts bare.

        Returns
        ----------
        str
            The text, between parentheses when needed.
    """
    return f"({text})" if precedence(node) < minimum else text


def enclosing_parens(layout: FileLayout, start: int, end: int) -> tuple[PythonToken, PythonToken] | None:
    """
        Parenthesis pair right around a span: only whitespace between the `(` and the span, and between the span and
        the matching `)`.

        Parameters
        ----------
        layout : FileLayout
            The file.
        start : int
            First offset of the span.
        end : int
            Offset just after the span.

        Returns
        ----------
        tuple[PythonToken, PythonToken] | None
            The `(` and `)` tokens, or None.
    """
    info: Any = bracket_info(layout)
    by_index: dict[int, PythonToken] = {token.index: token for token in layout.stream}
    for token in layout.stream:
        if token.text != "(" or token.end_offset > start or layout.text[token.end_offset:start].strip():
            continue
        closer: PythonToken | None = by_index.get(info.pairs.get(token.index, -1))
        if closer is not None and closer.offset >= end and not layout.text[end:closer.offset].strip():
            return token, closer
    return None


# ---------------------------------------------------------------------------
# Statement splitter (plan 28, PY7)
# ---------------------------------------------------------------------------

def split_statements(layout: FileLayout, statements: Sequence[ast.stmt], indentation: str) -> str | None:
    """
        Text of simple statements written each on its own line at an indentation: every statement is preceded by a
        line break and the indentation, so the text replaces the span from the end of what precedes the first one to
        the end of the last one (a trailing comment after that span stays on the last line).

        Parameters
        ----------
        layout : FileLayout
            The file.
        statements : Sequence[ast.stmt]
            The statements, in order.
        indentation : str
            Indentation of the new lines.

        Returns
        ----------
        str | None
            The text, or None when a statement spans several lines (a string or a bracket continued across lines).
    """
    parts: list[str] = []
    for statement in statements:
        if statement.lineno != statement.end_lineno:
            return None
        start, end = node_span(layout, statement)
        parts.append(layout.eol + indentation + layout.text[start:end])
    return "".join(parts)


def _blank_counts(layout: FileLayout) -> Counter[str]:
    """
        Number of blank-line problems of each aspect a split must not make worse (`BLANK_ASPECTS`).

        Parameters
        ----------
        layout : FileLayout
            The file.

        Returns
        ----------
        Counter[str]
            Problems by aspect.
    """
    counts: Counter[str] = Counter()
    for aspect, count in BLANK_ASPECTS:
        counts[aspect] = len(blank_lines_issues(layout, {"aspect": aspect, "count": count, "max": 2, "nested_max": 1}))
    return counts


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
        Compare with None by identity (`x == None` to `x is None`, the singleton on the right), drop a comparison with
        True or False (`x == True` to `x`, `x == False` to `not x`), drop an identity test on True or False (`x is True`
        to `x`, `x is False` and `x is not True` to `not x`, plan 28 P-22), and write `not x is y` as `x is not y`. An
        operand keeps parentheses when the new text needs them (`(a or b) == None` to `(a or b) is None`). Every edit is
        proven by its expected tree: the tree of the file with the comparison node replaced by the new node must be the
        tree of the new text, or nothing is proposed (`propose` and `proof`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `compare_singleton`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    kind = "compare_singleton"
    description = "Compare with the singleton by identity, or test the value itself."
    languages = (LANGUAGE,)
    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that rewrites the comparison at the diagnostic, with the fewest parentheses its expected tree accepts.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (a comment inside, two singletons compared, no candidate text gives the expected
                tree).
        """
        plan: FixPlan | None = self._plan(context)
        return plan.edits if plan is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: the tree with the comparison replaced by its new node is the tree of the new text.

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
        plan: FixPlan | None = self._plan(context)
        return plan is not None and transformed_tree(plan.tree, plan.transform, after)

    def _plan(self, context: FixContext) -> "FixPlan | None":
        """
            Edit and expected tree of the comparison at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (see `propose`).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        location: Any = context.diagnostic.location
        node: ast.AST | None = _at_line((item for item in ast.walk(tree) if self._candidate(item)), location.line, location.column)
        if node is None:
            return None
        start, end = node_span(layout, node)
        if _has_comment(layout, start, end):
            return None
        rewrite: tuple[ast.AST, list[str]] | None = self._rewrite(layout, node)
        if rewrite is None:
            return None
        expected, candidates = rewrite
        chosen: str | None = first_passing(layout, tree, node, expected, candidates)
        if chosen is None:
            return None
        return replacement_plan(tree, node, expected, (Edit(start, end, chosen),))

    @staticmethod
    def _boolean(node: ast.AST) -> bool:
        """
            Whether a node is the constant True or False.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            bool
                True when it is.
        """
        return isinstance(node, ast.Constant) and (node.value is True or node.value is False)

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
                True for `a == singleton`, `a != singleton`, `a is True`, `a is not False` (either side), and
                `not a is b`.
        """
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            return self._singleton(node.left) or self._singleton(node.comparators[0])
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Is, ast.IsNot)):
            return self._boolean(node.left) or self._boolean(node.comparators[0])
        return (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and isinstance(node.operand, ast.Compare)
                and len(node.operand.ops) == 1 and isinstance(node.operand.ops[0], ast.Is))

    def _rewrite(self, layout: FileLayout, node: ast.AST) -> tuple[ast.AST, list[str]] | None:
        """
            Node that replaces a comparison, and the candidate texts of it, the fewest parentheses first.

            Parameters
            ----------
            layout : FileLayout
                The file.
            node : ast.AST
                The comparison.

            Returns
            ----------
            tuple[ast.AST, list[str]] | None
                (expected node, candidate texts), or None (two singletons compared with True or False, or None compared
                by identity).
        """
        def forms(item: ast.AST) -> list[str]:
            """
                Source text of an operand, bare then between parentheses.

                Parameters
                ----------
                item : ast.AST
                    The operand.

                Returns
                ----------
                list[str]
                    The two forms.
            """
            first, last = node_span(layout, item)
            text: str = layout.text[first:last]
            return [text, f"({text})"]

        if isinstance(node, ast.UnaryOp):
            compare: Any = node.operand
            expected: ast.AST = ast.Compare(left=compare.left, ops=[ast.IsNot()], comparators=compare.comparators)
            return expected, [f"{left} is not {right}" for left in forms(compare.left) for right in forms(compare.comparators[0])]
        left: ast.AST = node.left
        right: ast.AST = node.comparators[0]
        equal: bool = isinstance(node.ops[0], (ast.Eq, ast.Is))
        identity: bool = isinstance(node.ops[0], (ast.Is, ast.IsNot))
        singleton, other = (right, left) if (self._boolean(right) if identity else self._singleton(right)) else (left, right)
        value: Any = singleton.value
        if value is None:
            operator: ast.cmpop = ast.Is() if equal else ast.IsNot()
            expected = ast.Compare(left=other, ops=[operator], comparators=[singleton])
            word: str = "is" if equal else "is not"
            return expected, [f"{operand} {word} {NONE_NAME}" for operand in forms(other)]
        if self._singleton(other):
            return None
        if equal == bool(value):
            return other, forms(other)
        return ast.UnaryOp(op=ast.Not(), operand=other), [f"not {operand}" for operand in forms(other)]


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


class SplitCompound(Fixer):
    """
        Move the body of a compound statement written on the line of its header to the next lines, one level deeper
        (plan 28, P-01): `if a: x = 3; y = 4  # c` becomes a block of two statements, the comment on the last one. A
        trailing semicolon is dropped. It refuses a body that spans several lines, an indentation with tabs, a new line
        longer than 79 columns (72 for a docstring), a new blank-line problem (E301, E302, E303, E305, Google 3.5),
        and any text whose tree differs.
        (Fixer)

        Attributes
        ----------
        kind : str
            `split_compound`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "split_compound"
    description = "Put the body of the statement on its own indented lines."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that moves the body after the colon of the diagnostic onto its own lines.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters (`indent_size`, 4 when not set).

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return ()
        location: Any = context.diagnostic.location
        colon: PythonToken | None = next((token for token in layout.stream if token.text == ":" and token.line == location.line
                                          and token.column == location.column), None)
        if colon is None:
            return ()
        body: list[ast.stmt] | None = self._body_after(layout, tree, colon)
        line: LogicalLine | None = next((item for item in layout.logical
                                         if item.tokens and item.tokens[0].index <= colon.index <= item.tokens[-1].index), None)
        if body is None or line is None:
            return ()
        indentation: str = layout.indentation(line.first.line)
        size: Any = context.parameters.get("indent_size", DEFAULT_INDENT_SIZE)
        if "\t" in indentation or not isinstance(size, int) or size < 1:
            return ()
        replacement: str | None = split_statements(layout, body, indentation + " " * size)
        if replacement is None:
            return ()
        end: int = node_span(layout, body[-1])[1]
        row_end: int = layout.row_start(colon.line + 1) if colon.line < layout.row_count else len(layout.text)
        rest: str = layout.text[end:row_end].rstrip("\r\n")
        if rest.lstrip(" \t").startswith(";"):
            end += len(rest) - len(rest.lstrip(" \t")) + 1
            rest = layout.text[end:row_end].rstrip("\r\n")
        if rest.strip() and not rest.lstrip(" \t").startswith("#"):
            return ()
        docstring: bool = (len(body) == 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                           and isinstance(body[0].value.value, str))
        limit: int = SPLIT_MAX_DOC_LINE if docstring else SPLIT_MAX_LINE
        written: list[str] = replacement[len(layout.eol):].split(layout.eol)
        written[-1] += rest if rest.strip() else ""
        if any(len(item) > limit for item in written):
            return ()
        text: str = layout.text[:colon.end_offset] + replacement + layout.text[end:]
        if not same_tree(tree, text):
            return ()
        after: Counter[str] = _blank_counts(text_layout(context, text))
        before: Counter[str] = _blank_counts(layout)
        if any(after[aspect] > before[aspect] for aspect, _ in BLANK_ASPECTS):
            return ()
        return (Edit(colon.end_offset, end, replacement),)

    @staticmethod
    def _body_after(layout: FileLayout, tree: ast.Module, colon: PythonToken) -> list[ast.stmt] | None:
        """
            Statement list whose first statement follows a colon on its line.

            Parameters
            ----------
            layout : FileLayout
                The file.
            tree : ast.Module
                Its tree.
            colon : PythonToken
                The colon of a header.

            Returns
            ----------
            list[ast.stmt] | None
                The body, or None.
        """
        for node in ast.walk(tree):
            if not isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                continue
            for name in ("body", "orelse", "finalbody"):
                body: Any = getattr(node, name, None)
                if not isinstance(body, list) or not body or not isinstance(body[0], ast.stmt) or body[0].lineno != colon.line:
                    continue
                start: int = char_offset(layout, body[0].lineno, body[0].col_offset)
                if start >= colon.end_offset and not layout.text[colon.end_offset:start].strip():
                    return body
        return None


class RemoveRedundantParens(Fixer):
    """
        Remove the parentheses `redundant_parens` reports (plan 28, P-02): around a condition, a `return` value, a loop
        target or iterable, or the operand of `not`. The expression must bind at least as tightly as its place wants
        bare (`PLACE_MINIMUM`, an assignment expression only in a condition), so `return (x := 1)`, a yield expression
        and `not (a or b)` keep them; parentheses that hold a comment or span lines are kept too. A space replaces a
        parenthesis that a keyword or a name touches (`not(x)` to `not x`), and the new text must give the same tree.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_redundant_parens`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "remove_redundant_parens"
    description = "Remove the parentheses."
    languages = (LANGUAGE,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that remove the parenthesis pair opened at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The two edits, or nothing (see the class).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return ()
        location: Any = context.diagnostic.location
        opener: PythonToken | None = next((token for token in layout.stream if token.text == "(" and token.line == location.line
                                           and token.column == location.column), None)
        if opener is None:
            return ()
        by_index: dict[int, PythonToken] = {token.index: token for token in layout.stream}
        closer: PythonToken | None = by_index.get(bracket_info(layout).pairs.get(opener.index, -1))
        if closer is None or closer.line != opener.line or _has_comment(layout, opener.offset, closer.end_offset):
            return ()
        place: tuple[ast.AST, str] | None = self._place(layout, tree, opener, closer)
        if place is None:
            return ()
        node, what = place
        named_condition: bool = what == "condition" and isinstance(node, ast.NamedExpr)
        if isinstance(node, ast.Yield | ast.YieldFrom) or (precedence(node) < PLACE_MINIMUM[what] and not named_condition):
            return ()
        inner_start: int = opener.end_offset
        while layout.text[inner_start] in " \t":
            inner_start += 1
        inner_end: int = closer.offset
        while layout.text[inner_end - 1] in " \t":
            inner_end -= 1
        before: str = layout.text[opener.offset - 1] if opener.offset else ""
        after: str = layout.text[closer.end_offset:closer.end_offset + 1]
        edits: tuple[Edit, Edit] = (Edit(opener.offset, inner_start, " " if self._glues(before) else ""),
                                    Edit(inner_end, closer.end_offset, " " if self._glues(after) else ""))
        text: str = (layout.text[:edits[0].start] + edits[0].replacement + layout.text[edits[0].end:edits[1].start] + edits[1].replacement
                     + layout.text[edits[1].end:])
        if not same_tree(tree, text):
            return ()
        return edits

    @staticmethod
    def _glues(character: str) -> bool:
        """
            Whether a character next to a removed parenthesis would glue to the expression.

            Parameters
            ----------
            character : str
                The character (empty at the edges of the file).

            Returns
            ----------
            bool
                True for a letter, a digit, `_` or a quote.
        """
        return bool(character) and (character.isalnum() or character in GLUE_CHARACTERS)

    @staticmethod
    def _place(layout: FileLayout, tree: ast.Module, opener: PythonToken, closer: PythonToken) -> tuple[ast.AST, str] | None:
        """
            Expression a parenthesis pair wraps, at a place `redundant_parens` reports, and the name of that place.

            Parameters
            ----------
            layout : FileLayout
                The file.
            tree : ast.Module
                Its tree.
            opener : PythonToken
                The `(`.
            closer : PythonToken
                The matching `)`.

            Returns
            ----------
            tuple[ast.AST, str] | None
                (expression, place), or None when the pair wraps none of them.
        """
        candidates: list[tuple[ast.AST, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.If | ast.While):
                candidates.append((node.test, "condition"))
                candidates.extend((item.operand, "operand of not") for item in ast.walk(node.test)
                                  if isinstance(item, ast.UnaryOp) and isinstance(item.op, ast.Not))
            elif isinstance(node, ast.Return) and node.value is not None:
                candidates.append((node.value, "return value"))
            elif isinstance(node, ast.For | ast.AsyncFor):
                candidates.extend(((node.iter, "loop iterable"), (node.target, "loop target")))
        for expression, what in candidates:
            start, end = node_span(layout, expression)
            if what == "loop target" and isinstance(expression, ast.Tuple) and (start, end) == (opener.offset, closer.end_offset):
                return expression, what
            if isinstance(expression, ast.Tuple):
                continue
            pair: tuple[PythonToken, PythonToken] | None = enclosing_parens(layout, start, end)
            if pair is not None and pair[0].index == opener.index and pair[1].index == closer.index:
                return expression, what
        return None


# ---------------------------------------------------------------------------
# Unsafe fixes proven by their expected tree (plan 28, P-21, P-26)
# ---------------------------------------------------------------------------

# Exception class written in place of a bare `except:` (PEP 8: same meaning, it catches everything).
BASE_EXCEPTION: str = "BaseException"

# Base class of the exceptions of a program (`exception_base`, plan 28 P-34).
EXCEPTION_NAME: str = "Exception"

# Module of the builtins, written before a builtin name (`builtins.BaseException`).
BUILTINS_MODULE: str = "builtins"

# Keyword of an exception handler.
EXCEPT_KEYWORD: str = "except"

# Method dropped from an iteration by each aspect of `python:constructs` (Google 2.8: default iterators).
ITERATION_METHODS: dict[str, str] = {"dict_keys_iteration": "keys", "readlines_iteration": "readlines"}

# Token kinds allowed between the receiver of a call and the dot of its method.
DOT_GAP_KINDS: frozenset[str] = frozenset({"whitespace", "nl", "continuation"})


def _start_at(layout: FileLayout, node: ast.AST, line: int, column: int) -> bool:
    """
        Whether a node starts at a 1-based line and character column.

        Parameters
        ----------
        layout : FileLayout
            The file.
        node : ast.AST
            A node with positions.
        line : int
            1-based line.
        column : int
            1-based column, in characters.

        Returns
        ----------
        bool
            True when it does.
    """
    return node.lineno == line and char_offset(layout, node.lineno, node.col_offset) == layout.row_start(line) + column - 1


def _binds(tree: ast.Module, name: str) -> bool:
    """
        Whether a module may bind a name itself: an assignment, a definition, an import, a parameter, a `global`, an
        exception or pattern capture, or a `from ... import *`.

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when the name may not be the builtin.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return True
        if isinstance(node, ast.alias) and (node.name == "*" or (node.asname or node.name.split(".")[0]) == name):
            return True
        if isinstance(node, ast.arg) and node.arg == name:
            return True
        if isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names:
            return True
        if isinstance(node, ast.ExceptHandler) and node.name == name:
            return True
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name == name:
            return True
        if isinstance(node, ast.MatchMapping) and node.rest == name:
            return True
    return False


class ExplicitExcept(Fixer):
    """
        Name the class of a bare handler: `except:` becomes `except BaseException:`, which catches the same exceptions
        (PYPEP8-E722). The edit is proven by its expected tree; it is refused when the module may rebind
        `BaseException`. Authors usually mean `Exception`: the fix is unsafe, to review.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explicit_except`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    kind = "explicit_except"
    description = "Write the bare except as except BaseException."
    languages = (LANGUAGE,)
    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that writes ` BaseException` between `except` and its colon.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (a syntax error, no bare handler at the diagnostic, `BaseException` bound by the
                module, or a colon that does not follow `except`).
        """
        target: tuple[FileLayout, ast.Module, ast.ExceptHandler] | None = self._target(context)
        if target is None:
            return ()
        layout, _, handler = target
        start: int = char_offset(layout, handler.lineno, handler.col_offset)
        keyword_end: int = start + len(EXCEPT_KEYWORD)
        if layout.text[start:keyword_end] != EXCEPT_KEYWORD:
            return ()
        colon: int = keyword_end
        while colon < len(layout.text) and layout.text[colon] in " \t":
            colon += 1
        if colon >= len(layout.text) or layout.text[colon] != ":":
            return ()
        return (Edit(keyword_end, colon, f" {BASE_EXCEPTION}"),)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: the tree of the file with the handler given the class `BaseException` is the tree of
            the new text.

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
        target: tuple[FileLayout, ast.Module, ast.ExceptHandler] | None = self._target(context)
        if target is None:
            return False
        _, tree, handler = target
        expected: ast.ExceptHandler = ast.ExceptHandler(type=ast.Name(id=BASE_EXCEPTION, ctx=ast.Load()), name=None, body=handler.body)
        return expected_tree(tree, handler, expected, after)

    @staticmethod
    def _target(context: FixContext) -> tuple[FileLayout, ast.Module, ast.ExceptHandler] | None:
        """
            Bare handler of the diagnostic.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[FileLayout, ast.Module, ast.ExceptHandler] | None
                (layout, tree, handler), or None (a syntax error, no bare handler there, `BaseException` bound).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None or _binds(tree, BASE_EXCEPTION):
            return None
        location: Any = context.diagnostic.location
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None and _start_at(layout, node, location.line, location.column):
                return layout, tree, node
        return None


class DropIterationCall(Fixer):
    """
        Iterate over the object itself (PYGOOGLE-X1): `for k in d.keys():` becomes `for k in d:`, `k in d.keys()`
        becomes `k in d`, and `for line in f.readlines():` becomes `for line in f:`, in loops and comprehensions. The
        call is removed from the receiver, whose parentheses stay; the edit is proven by its expected tree (the call
        replaced by its receiver). It changes behaviour when the loop mutates the dictionary, for a `.keys()` that is
        not a dictionary's, and for a file read lazily: unsafe, to review.
        (Fixer)

        Attributes
        ----------
        kind : str
            `drop_iteration_call`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    kind = "drop_iteration_call"
    description = "Iterate over the dictionary or the file itself."
    languages = (LANGUAGE,)
    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit that deletes `.keys()` or `.readlines()` after the receiver.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters (`aspect`).

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or nothing (a syntax error, no such call at the diagnostic, an `async` loop, or a comment in
                the call).
        """
        target: tuple[FileLayout, ast.Module, ast.Call] | None = self._target(context)
        if target is None:
            return ()
        layout, _, call = target
        receiver: ast.AST = call.func.value
        _, cut = node_span(layout, receiver)
        _, end = node_span(layout, call)
        if _has_comment(layout, cut, end):
            return ()
        for token in layout.tokens:
            if token.offset < cut or token.kind in DOT_GAP_KINDS:
                continue
            if token.text == ")":
                cut = token.end_offset
                continue
            if token.text != ".":
                return ()
            break
        return (Edit(cut, end, ""),)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: the tree of the file with the call replaced by its receiver is the tree of the new
            text.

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
        target: tuple[FileLayout, ast.Module, ast.Call] | None = self._target(context)
        if target is None:
            return False
        _, tree, call = target
        return expected_tree(tree, call, call.func.value, after)

    @staticmethod
    def _target(context: FixContext) -> tuple[FileLayout, ast.Module, ast.Call] | None:
        """
            Call of the diagnostic: `x.keys()` or `x.readlines()` without arguments, iterated by a `for` loop or a
            comprehension, or tested with `in` (`keys` only), as the check reports it.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[FileLayout, ast.Module, ast.Call] | None
                (layout, tree, call), or None (another aspect, a syntax error, an `async` loop, no such call there).
        """
        method: str | None = ITERATION_METHODS.get(str(context.parameters.get("aspect", "")))
        if method is None:
            return None
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        if tree is None:
            return None
        iterables: list[ast.AST] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.For) or (isinstance(node, ast.comprehension) and not node.is_async):
                iterables.append(node.iter)
            elif isinstance(node, ast.Compare) and method == "keys":
                iterables.extend(right for operator, right in zip(node.ops, node.comparators) if isinstance(operator, (ast.In, ast.NotIn)))
        location: Any = context.diagnostic.location
        for item in iterables:
            if (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == method and not item.args
                    and not item.keywords and _start_at(layout, item, location.line, location.column)):
                return layout, tree, item
        return None


# First Python version that reads `X | None` in an annotation at run time (PEP 604).
UNION_VERSION: tuple[int, int] = (3, 10)

# Module and name of the `Optional` form written for an older target.
TYPING_MODULE: str = "typing"
OPTIONAL_NAME: str = "Optional"

# Body of a string annotation the fixer may edit: no prefix, one quote character, no backslash.
PLAIN_STRING_SHAPES: tuple[str, ...] = ("'", '"')


def _future_annotations(tree: ast.Module) -> bool:
    """
        Whether a module has `from __future__ import annotations` (annotations are then never evaluated).

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        bool
            True when it has.
    """
    return any(isinstance(node, ast.ImportFrom) and node.module == "__future__" and any(item.name == "annotations" for item in node.names)
               for node in tree.body)


def _imports_name(tree: ast.Module, module: str, name: str) -> bool:
    """
        Whether the module body has `from <module> import <name>` (no alias).

        Parameters
        ----------
        tree : ast.Module
            The module.
        module : str
            The module imported from.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it has.
    """
    return any(isinstance(node, ast.ImportFrom) and node.module == module and not node.level and any(item.name == name and not item.asname for item in node.names)
               for node in tree.body)


def _imports_module(tree: ast.Module, module: str) -> bool:
    """
        Whether the module body has `import <module>` (no alias).

        Parameters
        ----------
        tree : ast.Module
            The module.
        module : str
            The module.

        Returns
        ----------
        bool
            True when it has.
    """
    return any(isinstance(node, ast.Import) and any(item.name == module and not item.asname for item in node.names) for node in tree.body)


class ExplicitOptional(Fixer):
    """
        State that a parameter defaulting to None accepts None (PYGOOGLE-T2): `x: int = None` becomes
        `x: int | None = None` when the project targets Python 3.10 or later or the module has
        `from __future__ import annotations`, else `x: Optional[int] = None` (`typing.Optional` after `import typing`,
        else with `from typing import Optional` inserted at its sorted place in the standard-library imports). A string
        annotation is edited inside the string. The target version is the project's (plan 28, PY5). Each edit is proven
        by its expected tree. It refuses an annotation that already accepts None, holding a comment, a tuple or a starred
        expression, a string
        annotation with a prefix, a backslash or triple quotes, and the `Optional` form when the module binds
        `Optional` otherwise or has no standard-library import group. Unsafe: a type checker may read the new type
        differently from the implicit one.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explicit_optional`.
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    kind = "explicit_optional"
    description = "Write the type of the parameter as X | None."
    languages = (LANGUAGE,)
    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that write the optional type (and the `Optional` import when needed).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and project hints (target version).

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or nothing (refused).
        """
        plan: tuple[ast.Module, tuple[Edit, ...], Any] | None = self._plan(context)
        return plan[1] if plan is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: the tree with the annotation replaced (and the import inserted) is the tree of the new
            text.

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
        plan: tuple[ast.Module, tuple[Edit, ...], Any] | None = self._plan(context)
        return plan is not None and transformed_tree(plan[0], plan[2], after)

    @staticmethod
    def _parameter(layout: FileLayout, tree: ast.Module, line: int, column: int) -> tuple[int, int] | None:
        """
            Parameter of the diagnostic: annotated, defaulting to None.

            Parameters
            ----------
            layout : FileLayout
                The file.
            tree : ast.Module
                Its tree.
            line : int
                1-based line of the diagnostic.
            column : int
                1-based column.

            Returns
            ----------
            tuple[int, int] | None
                (index of the function in `ast.walk` order, index of the parameter in its `ast.walk` order).
        """
        for function_index, node in enumerate(ast.walk(tree)):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            arguments: ast.arguments = node.args
            positional: list[ast.arg] = [*arguments.posonlyargs, *arguments.args]
            pairs: list[tuple[ast.arg, ast.AST | None]] = [*zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults),
                                                           *zip(arguments.kwonlyargs, arguments.kw_defaults)]
            for argument, default in pairs:
                if (argument.annotation is not None and isinstance(default, ast.Constant) and default.value is None
                        and _start_at(layout, argument, line, column)):
                    return function_index, [*positional, *arguments.kwonlyargs].index(argument)
        return None

    def _plan(self, context: FixContext) -> tuple[ast.Module, tuple[Edit, ...], Any] | None:
        """
            Tree, edits and expected-tree transform of the fix.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            tuple[ast.Module, tuple[Edit, ...], Any] | None
                (tree, edits, transform of a copy of the tree), or None (refused).
        """
        layout: FileLayout = file_layout(context)
        tree: ast.Module | None = parse(layout.text)
        location: Any = context.diagnostic.location
        if tree is None:
            return None
        found: tuple[int, int] | None = self._parameter(layout, tree, location.line, location.column)
        if found is None:
            return None
        function_index, argument_index = found
        function: Any = list(ast.walk(tree))[function_index]
        argument: ast.arg = [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs][argument_index]
        annotation: ast.AST = argument.annotation
        start, end = node_span(layout, annotation)
        equals: int = next((token.offset for token in layout.tokens if token.offset >= end and token.text == "="), len(layout.text))
        if (_has_comment(layout, char_offset(layout, argument.lineno, argument.col_offset), equals) or isinstance(annotation, ast.Tuple | ast.Starred)
                or Constructs._accepts_none(annotation)):
            return None
        union: bool = fix_hints(context).target_version >= UNION_VERSION or _future_annotations(tree)
        edits: list[Edit] = []
        qualifier: str = OPTIONAL_NAME
        insert: int | None = None
        if not union:
            if _imports_name(tree, TYPING_MODULE, OPTIONAL_NAME):
                qualifier = OPTIONAL_NAME
            elif _imports_module(tree, TYPING_MODULE) and not _binds_other(tree, TYPING_MODULE):
                qualifier = f"{TYPING_MODULE}.{OPTIONAL_NAME}"
            elif _binds(tree, OPTIONAL_NAME):
                return None
            else:
                block: ImportBlock | None = import_block(layout, tree, group_classifier(fix_hints(context), ("stdlib", "third_party", "first_party")))
                added: tuple[Edit, int] | None = ensure_import(layout, tree, block, TYPING_MODULE, OPTIONAL_NAME)
                if added is None:
                    return None
                edits.append(added[0])
                insert = added[1]
        if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
            literal: str = layout.text[start:end]
            if len(literal) < 2 or literal[0] not in PLAIN_STRING_SHAPES or literal[-1] != literal[0] or literal[1:-1] != annotation.value or "\\" in literal:
                return None
            try:
                inner: Any = quiet_parse(annotation.value.strip(), mode="eval")
            except (SyntaxError, ValueError):
                return None
            if isinstance(inner.body, ast.Tuple | ast.Starred) or "\n" in annotation.value or literal[0] in annotation.value:
                return None
            body: str = annotation.value.strip()
            value: str = (f"{parenthesize_if_needed(body, inner.body, PRECEDENCE_BIT_OR)} | None" if union else f"{qualifier}[{body}]")
            edits.append(Edit(start + 1, end - 1, value))
            replacement: ast.AST = ast.Constant(value=value)
        else:
            text: str = layout.text[start:end]
            if union:
                edits.append(Edit(start, end, f"{parenthesize_if_needed(text, annotation, PRECEDENCE_BIT_OR)} | None"))
                replacement = ast.BinOp(left=annotation, op=ast.BitOr(), right=ast.Constant(value=None))
            else:
                edits.append(Edit(start, end, f"{qualifier}[{text}]"))
                holder: ast.AST = (ast.Attribute(value=ast.Name(id=TYPING_MODULE, ctx=ast.Load()), attr=OPTIONAL_NAME, ctx=ast.Load()) if "." in qualifier
                                   else ast.Name(id=OPTIONAL_NAME, ctx=ast.Load()))
                replacement = ast.Subscript(value=holder, slice=annotation, ctx=ast.Load())

        def transform(copied: ast.Module) -> bool:
            node: Any = list(ast.walk(copied))[function_index]
            target: ast.arg = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs][argument_index]
            target.annotation = copy.deepcopy(replacement)
            if insert is not None:
                copied.body.insert(insert, ast.ImportFrom(module=TYPING_MODULE, names=[ast.alias(name=OPTIONAL_NAME, asname=None)], level=0))
            return True

        return tree, tuple(sorted(edits, key=lambda edit: edit.start)), transform


def _binds_other(tree: ast.Module, name: str) -> bool:
    """
        Whether a module binds a name other than by `import <name>` (an assignment, a definition, a parameter...).

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it may.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.alias) and node.name == name and not node.asname:
            continue
        if isinstance(node, ast.alias) and (node.name == "*" or (node.asname or node.name.split(".")[0]) == name):
            return True
        if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return True
        if isinstance(node, ast.arg) and node.arg == name:
            return True
    return False


# ---------------------------------------------------------------------------
# Unsafe fixes of plan 28 M4, proven by their expected tree
# ---------------------------------------------------------------------------

# Builtins the M4 fixers call or replace: a module that may rebind one of them gets no fix that relies on it.
TYPE_BUILTIN: str = "type"
LEN_BUILTIN: str = "len"
STR_BUILTIN: str = "str"
LIST_BUILTIN: str = "list"
MAP_BUILTIN: str = "map"
FILTER_BUILTIN: str = "filter"

# Comparisons of `len(x)` with 0 or 1 that test emptiness, as `python:comparisons` (aspect len_truth) reports them:
# (operator class, constant, side of `len`) -> True when the comparison holds for an empty sequence.
LENGTH_TESTS: dict[tuple[type[ast.cmpop], int, str], bool] = {
    (ast.Eq, 0, "left"): True, (ast.NotEq, 0, "left"): False, (ast.Gt, 0, "left"): False, (ast.GtE, 1, "left"): False,
    (ast.Lt, 1, "left"): True, (ast.Eq, 0, "right"): True, (ast.NotEq, 0, "right"): False, (ast.Lt, 0, "right"): False,
    (ast.LtE, 1, "right"): False, (ast.Gt, 1, "right"): True,
}

# Method written for each kind of slice test (`x[:3] == 'abc'`, `x[-3:] == 'abc'`).
SLICE_METHODS: dict[str, str] = {"prefix": "startswith", "suffix": "endswith"}

# Text of the comparison operators `type_identity` rewrites, and their identity form.
IDENTITY_OPERATORS: dict[type[ast.cmpop], tuple[str, str, type[ast.cmpop]]] = {
    ast.Eq: ("==", "is", ast.Is),
    ast.NotEq: ("!=", "is not", ast.IsNot),
}

# Expression classes a moved lambda body must not hold: they change meaning in a `def` or a comprehension.
SCOPE_SENSITIVE_CLASSES: tuple[type, ...] = (ast.Yield, ast.YieldFrom, ast.Await, ast.NamedExpr)

# Decorator names (last part) of an abstract method: no `-> None` is added to them.
ABSTRACT_DECORATORS: frozenset[str] = frozenset({"abstractmethod", "abstractproperty", "abstractclassmethod", "abstractstaticmethod"})

# Exception whose `raise` marks a body that is not written yet (no `-> None` is added to it).
NOT_IMPLEMENTED: str = "NotImplementedError"

# Conversions of an f-string field and the `%` directive logging uses for each (-1: no conversion).
PERCENT_DIRECTIVES: dict[int, str] = {-1: "%s", ord("s"): "%s", ord("r"): "%r", ord("a"): "%a"}

# Characters escaped by `string_literal` besides the quote and the backslash.
LITERAL_ESCAPES: dict[str, str] = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}

# Pattern of the head of a function definition up to its name.
DEF_HEAD_PATTERN: re.Pattern[str] = re.compile(r"(?:async\s+)?def\s+")


@dataclass(frozen=True, slots=True)
class FixPlan:
    """
        What an expected-tree fixer decided for one diagnostic: the tree of the file, the edits, and how to turn a copy
        of the tree into the tree the new text must have (`transformed_tree`).
        (dataclass)

        Attributes
        ----------
        tree : ast.Module
            Tree of the file before the edit.
        edits : tuple[Edit, ...]
            The edits, sorted by offset.
        transform : Callable[[ast.Module], bool]
            Changes a copy of the tree into the expected tree; False when it cannot.
    """

    tree: ast.Module
    edits: tuple[Edit, ...]
    transform: Callable[[ast.Module], bool]


class PlannedFixer(Fixer):
    """
        Unsafe fixer whose edits are proven by their expected tree (plan 28, C2 and PY1): `plan` decides the edits and
        the expected tree, `propose` returns the edits and `proof` checks that the new text parses to that tree.
        (Fixer)

        Attributes
        ----------
        proofs : tuple[str, ...]
            `expected_tree`.
    """

    proofs = (EXPECTED_TREE_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the plan of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or nothing (refused).
        """
        plan: FixPlan | None = self.plan(context)
        return plan.edits if plan is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Expected-tree proof: a copy of the tree, transformed as planned, is the tree of the new text.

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
        plan: FixPlan | None = self.plan(context)
        return plan is not None and transformed_tree(plan.tree, plan.transform, after)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits and expected tree of the fix of a diagnostic.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            FixPlan | None
                The plan, or None (refused).
        """
        return None


def _walk_index(tree: ast.AST, node: ast.AST) -> int | None:
    """
        Position of a node in `ast.walk` order (the same in a deep copy of the tree).

        Parameters
        ----------
        tree : ast.AST
            The tree.
        node : ast.AST
            One of its nodes.

        Returns
        ----------
        int | None
            The position, or None when the node is not in the tree.
    """
    return next((index for index, item in enumerate(ast.walk(tree)) if item is node), None)


def _node_at(tree: ast.AST, index: int) -> Any:
    """
        Node at a position of `ast.walk` order.

        Parameters
        ----------
        tree : ast.AST
            The tree.
        index : int
            The position.

        Returns
        ----------
        Any
            The node, or None.
    """
    return next((item for position, item in enumerate(ast.walk(tree)) if position == index), None)


def _replace_child(root: ast.AST, old: ast.AST, new: ast.AST | list[ast.AST]) -> bool:
    """
        Replace a node of a tree in its parent field (by a list of nodes when the field is a list).

        Parameters
        ----------
        root : ast.AST
            The tree.
        old : ast.AST
            The node.
        new : ast.AST | list[ast.AST]
            What takes its place.

        Returns
        ----------
        bool
            True when the node was found.
    """
    for parent in ast.walk(root):
        for field, value in ast.iter_fields(parent):
            if value is old and not isinstance(new, list):
                setattr(parent, field, new)
                return True
            if isinstance(value, list) and any(item is old for item in value):
                index: int = next(position for position, item in enumerate(value) if item is old)
                value[index:index + 1] = new if isinstance(new, list) else [new]
                return True
    return False


def replacement_plan(tree: ast.Module, node: ast.AST, replacement: ast.AST | list[ast.AST], edits: Sequence[Edit]) -> FixPlan | None:
    """
        Plan of an edit that replaces one node of the tree by another (or a list of statements by others).

        Parameters
        ----------
        tree : ast.Module
            Tree of the file.
        node : ast.AST
            The node the edit rewrites.
        replacement : ast.AST | list[ast.AST]
            What the new text must give at its place.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        FixPlan | None
            The plan, or None when the node is not in the tree.
    """
    index: int | None = _walk_index(tree, node)
    if index is None:
        return None

    def transform(copied: ast.Module) -> bool:
        """
            Replace the node in a copy of the tree.

            Parameters
            ----------
            copied : ast.Module
                The copy.

            Returns
            ----------
            bool
                True when the node was replaced.
        """
        return _replace_child(copied, _node_at(copied, index), copy.deepcopy(replacement))

    return FixPlan(tree, tuple(sorted(edits, key=lambda edit: edit.start)), transform)


def first_passing(layout: FileLayout, tree: ast.Module, node: ast.AST, replacement: ast.AST, candidates: Sequence[str]) -> str | None:
    """
        First candidate text of a node whose whole new text parses to the tree with the node replaced.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        node : ast.AST
            The node the candidates rewrite.
        replacement : ast.AST
            Node the new text must give.
        candidates : Sequence[str]
            Texts of the node, the preferred first.

        Returns
        ----------
        str | None
            The text, or None when none passes.
    """
    start, end = node_span(layout, node)
    for candidate in candidates:
        if expected_tree(tree, node, replacement, layout.text[:start] + candidate + layout.text[end:]):
            return candidate
    return None


def source_forms(layout: FileLayout, node: ast.AST) -> list[str]:
    """
        Source text of an expression, bare then between parentheses.

        Parameters
        ----------
        layout : FileLayout
            The file.
        node : ast.AST
            The expression.

        Returns
        ----------
        list[str]
            The two forms.
    """
    start, end = node_span(layout, node)
    text: str = layout.text[start:end]
    return [text, f"({text})"]


def parent_map(tree: ast.AST) -> dict[int, ast.AST]:
    """
        Parent of every node of a tree, by `id` of the child.

        Parameters
        ----------
        tree : ast.AST
            The tree.

        Returns
        ----------
        dict[int, ast.AST]
            The parents.
    """
    return {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def truth_tests(tree: ast.AST) -> set[int]:
    """
        Expressions whose value is used only as a truth value: the conditions of `if`, `while`, `assert`, conditional
        expressions and comprehension filters, and the operands of `not`, `and`, `or` inside them (as
        `python:comparisons` reads them).

        Parameters
        ----------
        tree : ast.AST
            The tree.

        Returns
        ----------
        set[int]
            `id` of each expression.
    """
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If | ast.While | ast.Assert | ast.IfExp):
            roots.append(node.test)
        elif isinstance(node, ast.comprehension):
            roots.extend(node.ifs)
    seen: set[int] = set()
    while roots:
        expression: ast.AST = roots.pop()
        seen.add(id(expression))
        if isinstance(expression, ast.BoolOp):
            roots.extend(expression.values)
        elif isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
            roots.append(expression.operand)
    return seen


def own_nodes(function: ast.AST) -> Iterator[ast.AST]:
    """
        Nodes of a function body that belong to that function (not to nested functions, classes or lambdas).

        Parameters
        ----------
        function : ast.AST
            The function.

        Returns
        ----------
        Iterator[ast.AST]
            The nodes.
    """
    stack: list[ast.AST] = list(getattr(function, "body", []))
    while stack:
        node: ast.AST = stack.pop()
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _alone_on_rows(layout: FileLayout, node: ast.AST) -> bool:
    """
        Whether a statement starts its row and only whitespace or a comment follows it on its last row.

        Parameters
        ----------
        layout : FileLayout
            The file.
        node : ast.AST
            The statement.

        Returns
        ----------
        bool
            True when it does.
    """
    start, end = node_span(layout, node)
    last: int = node.end_lineno or node.lineno
    rest: str = layout.text[end:layout.row_start(last) + len(layout.line_text(last))].strip()
    return not layout.text[layout.row_start(node.lineno):start].strip() and (not rest or rest.startswith("#"))


def line_insertion(layout: FileLayout, row: int, text: str) -> Edit:
    """
        Edit inserting lines before a row of the file (after its last line when the row is past the end), with the line
        break of the file.

        Parameters
        ----------
        layout : FileLayout
            The file.
        row : int
            1-based row the text goes before.
        text : str
            The lines, without a final line break.

        Returns
        ----------
        Edit
            The insertion.
    """
    if row <= layout.row_count and layout.row_start(row) < len(layout.text):
        return Edit(layout.row_start(row), layout.row_start(row), text + layout.eol)
    end: int = len(layout.text)
    if layout.text.endswith(("\n", "\r")):
        return Edit(end, end, text + layout.eol)
    return Edit(end, end, layout.eol + text)


def _template(text: str) -> Any:
    """
        First statement of a small text, parsed by the running interpreter (gives every field of the node its default).

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        Any
            The statement.
    """
    return ast.parse(text).body[0]


def _rows_fit(text: str, eol: str, limit: int = SPLIT_MAX_LINE) -> bool:
    """
        Whether every line of a text written by a fixer fits a length.

        Parameters
        ----------
        text : str
            The text.
        eol : str
            Line break of the file.
        limit : int
            Longest line.

        Returns
        ----------
        bool
            True when they fit.
    """
    return all(len(row) <= limit for row in text.split(eol))


def _function_named_at(layout: FileLayout, tree: ast.Module, line: int, column: int) -> Any:
    """
        Function whose name token is at a 1-based position.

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
        Any
            The function, or None.
    """
    target: int = layout.row_start(line) + column - 1
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        start: int = char_offset(layout, node.lineno, node.col_offset)
        match: re.Match[str] | None = DEF_HEAD_PATTERN.match(layout.text, start)
        if match is not None and match.end() == target and layout.text.startswith(node.name, target):
            return node
    return None


def string_literal(value: str, quote: str) -> str:
    """
        One-line string literal of a value, between a quote character, escaping the backslash, the quote, the line
        breaks, the tab and the other control characters.

        Parameters
        ----------
        value : str
            The value.
        quote : str
            `'` or `"`.

        Returns
        ----------
        str
            The literal.
    """
    parts: list[str] = []
    for character in value:
        if character in ("\\", quote):
            parts.append("\\" + character)
        elif character in LITERAL_ESCAPES:
            parts.append(LITERAL_ESCAPES[character])
        elif not character.isprintable():
            parts.append(repr(character)[1:-1])
        else:
            parts.append(character)
    return quote + "".join(parts) + quote


def _plain_literal(text: str) -> tuple[str, str] | None:
    """
        Quote and body of a one-line string literal without prefix (one token, no triple quotes).

        Parameters
        ----------
        text : str
            Source text of the literal.

        Returns
        ----------
        tuple[str, str] | None
            (quote, body), or None for any other literal.
    """
    if len(text) < 2 or text[0] not in PLAIN_STRING_SHAPES or text[-1] != text[0] or text[:3] == text[0] * 3 or "\n" in text:
        return None
    body: str = text[1:-1]
    escaped: bool = False
    for character in body:
        if character == text[0] and not escaped:
            return None
        escaped = character == "\\" and not escaped
    return text[0], body


class TypeIdentity(PlannedFixer):
    """
        Compare types by identity (PYPEP8-E721, plan 28 P-23): `type(a) == type(b)` becomes `type(a) is type(b)` and
        `!=` becomes `is not`; never `isinstance` (it accepts subclasses). Refused for a chained comparison and a
        module that may rebind `type`. Unsafe: a metaclass may define `==`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `type_identity`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "type_identity"
    description = "Compare the types with is."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes `is` (or `is not`) in place of the operator at the diagnostic.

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
        if tree is None or _binds(tree, TYPE_BUILTIN):
            return None
        location: Any = context.diagnostic.location
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare) or len(node.ops) != 1 or type(node.ops[0]) not in IDENTITY_OPERATORS:
                continue
            if not any(isinstance(side, ast.Call) and isinstance(side.func, ast.Name) and side.func.id == TYPE_BUILTIN and len(side.args) == 1
                       and not side.keywords for side in (node.left, node.comparators[0])):
                continue
            text, word, operator = IDENTITY_OPERATORS[type(node.ops[0])]
            first: int = node_span(layout, node.left)[1]
            last: int = node_span(layout, node.comparators[0])[0]
            tokens: list[PythonToken] = [token for token in layout.stream if first <= token.offset < last and token.text == text]
            if len(tokens) != 1 or (tokens[0].line, tokens[0].column) != (location.line, location.column):
                continue
            token: PythonToken = tokens[0]
            before: str = "" if layout.text[token.offset - 1] in " \t" else " "
            after: str = "" if layout.text[token.end_offset:token.end_offset + 1] in (" ", "\t") else " "
            expected: ast.Compare = ast.Compare(left=node.left, ops=[operator()], comparators=node.comparators)
            return replacement_plan(tree, node, expected, (Edit(token.offset, token.end_offset, before + word + after),))
        return None


class LenTruth(PlannedFixer):
    """
        Test a sequence itself (PYPEP8-P1003, PYGOOGLE-X5, plan 28 P-24): `if len(x):` becomes `if x:`, `not len(x)`
        becomes `not x`, `len(x) == 0` becomes `not x` and `len(x) > 0` or `!= 0` becomes `x` (with the other forms of
        `python:comparisons`). A low-precedence argument is parenthesised. Refused for an argument that is a call or
        starred, a comment in the expression, a module that may rebind `len`, and a non-empty test (`x`) whose value is
        not used as a truth value (`ok = len(x) > 0`). Unsafe: wrong for objects whose truth is not their length
        (numpy arrays, pandas objects).
        (Fixer)

        Attributes
        ----------
        kind : str
            `len_truth`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "len_truth"
    description = "Test the sequence itself."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that rewrites the `len()` test at the diagnostic.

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
        if tree is None or _binds(tree, LEN_BUILTIN):
            return None
        location: Any = context.diagnostic.location
        call: Any = next((node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == LEN_BUILTIN
                          and len(node.args) == 1 and not node.keywords and _start_at(layout, node, location.line, location.column)), None)
        if call is None or isinstance(call.args[0], ast.Call | ast.Starred):
            return None
        argument: ast.AST = call.args[0]
        tests: set[int] = truth_tests(tree)
        parent: ast.AST | None = parent_map(tree).get(id(call))
        target: ast.AST = call
        empty: bool = False
        if id(call) not in tests:
            if not isinstance(parent, ast.Compare) or len(parent.ops) != 1:
                return None
            side: str = "left" if parent.left is call else "right"
            other: ast.AST = parent.comparators[0] if side == "left" else parent.left
            if not isinstance(other, ast.Constant) or type(other.value) is not int:
                return None
            outcome: bool | None = LENGTH_TESTS.get((type(parent.ops[0]), other.value, side))
            if outcome is None or (not outcome and id(parent) not in tests):
                return None
            target, empty = parent, outcome
        start, end = node_span(layout, target)
        if _has_comment(layout, start, end):
            return None
        expected: ast.AST = ast.UnaryOp(op=ast.Not(), operand=argument) if empty else argument
        forms: list[str] = source_forms(layout, argument)
        candidates: list[str] = [form for text in forms for form in (f"not {text}", f"(not {text})")] if empty else forms
        chosen: str | None = first_passing(layout, tree, target, expected, candidates)
        if chosen is None:
            return None
        return replacement_plan(tree, target, expected, (Edit(start, end, chosen),))


class Startswith(PlannedFixer):
    """
        Test a prefix or a suffix with its method (PYPEP8-P1002, plan 28 P-25): `x[:3] == 'abc'` becomes
        `x.startswith('abc')`, `x[-3:] == 'abc'` becomes `x.endswith('abc')`, and `!=` gives `not`. Only when the other
        operand is a str or bytes literal whose length is the bound of the slice; refused for a slice with a step, a
        chained comparison and a comment in the expression. Unsafe: it breaks lists and tuples, which have no such
        method.
        (Fixer)

        Attributes
        ----------
        kind : str
            `startswith`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "startswith"
    description = "Use str.startswith() or str.endswith()."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that rewrites the slice test at the diagnostic.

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
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], ast.Eq | ast.NotEq):
                continue
            for sliced, literal in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
                if not _start_at(layout, sliced, location.line, location.column):
                    continue
                method: str | None = self._method(sliced, literal)
                if method is None:
                    continue
                start, end = node_span(layout, node)
                if _has_comment(layout, start, end):
                    return None
                call: ast.Call = ast.Call(func=ast.Attribute(value=sliced.value, attr=method, ctx=ast.Load()), args=[literal], keywords=[])
                negated: bool = isinstance(node.ops[0], ast.NotEq)
                expected: ast.AST = ast.UnaryOp(op=ast.Not(), operand=call) if negated else call
                first, _ = node_span(layout, sliced)
                cut: int = node_span(layout, sliced.value)[1]
                for token in layout.stream:
                    if token.offset < cut:
                        continue
                    if token.text != ")":
                        break
                    cut = token.end_offset
                value_text: str = layout.text[first:cut]
                literal_text: str = layout.text[slice(*node_span(layout, literal))]
                text: str = f"{value_text}.{method}({literal_text})"
                candidates: list[str] = [f"not {text}", f"(not {text})"] if negated else [text]
                chosen: str | None = first_passing(layout, tree, node, expected, candidates)
                if chosen is None:
                    return None
                return replacement_plan(tree, node, expected, (Edit(start, end, chosen),))
        return None

    @staticmethod
    def _method(sliced: ast.AST, literal: ast.AST) -> str | None:
        """
            Method that tests the slice of an operand against a literal.

            Parameters
            ----------
            sliced : ast.AST
                The candidate subscript.
            literal : ast.AST
                The other operand.

            Returns
            ----------
            str | None
                `startswith`, `endswith`, or None (not a prefix or suffix of the literal's length).
        """
        if not isinstance(sliced, ast.Subscript) or not isinstance(sliced.slice, ast.Slice) or sliced.slice.step is not None:
            return None
        if not isinstance(literal, ast.Constant) or not isinstance(literal.value, str | bytes) or not literal.value:
            return None
        size: int = len(literal.value)
        lower, upper = sliced.slice.lower, sliced.slice.upper
        if lower is None and isinstance(upper, ast.Constant) and type(upper.value) is int and upper.value == size:
            return SLICE_METHODS["prefix"]
        if (upper is None and isinstance(lower, ast.UnaryOp) and isinstance(lower.op, ast.USub) and isinstance(lower.operand, ast.Constant)
                and type(lower.operand.value) is int and lower.operand.value == size):
            return SLICE_METHODS["suffix"]
        return None


class MapToComprehension(PlannedFixer):
    """
        Write `map` and `filter` with a lambda as a comprehension (PYGOOGLE-X2, plan 28 P-27): `list(map(lambda x: e,
        xs))` becomes `[e for x in xs]`, a bare `map(lambda x: e, xs)` becomes `(e for x in xs)` (no parentheses as the
        only argument of a call), and `filter(lambda x: c, xs)` becomes `(x for x in xs if c)`. Refused for a lambda
        with several, default, starred or keyword parameters, several iterables, a body holding `yield`, `await` or
        `:=`, a comment in the call, and a module that may rebind `map`, `filter` or `list`. Unsafe: the result is a
        generator, not a map object, and an exception raised by the body surfaces differently.
        (Fixer)

        Attributes
        ----------
        kind : str
            `map_to_comprehension`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "map_to_comprehension"
    description = "Write the map or filter call as a comprehension."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that replaces the call at the diagnostic by a comprehension.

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
        if tree is None or any(_binds(tree, name) for name in (MAP_BUILTIN, FILTER_BUILTIN, LIST_BUILTIN)):
            return None
        location: Any = context.diagnostic.location
        call: Any = next((node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                          and node.func.id in (MAP_BUILTIN, FILTER_BUILTIN) and _start_at(layout, node, location.line, location.column)), None)
        if call is None or len(call.args) != 2 or call.keywords or not isinstance(call.args[0], ast.Lambda) or isinstance(call.args[1], ast.Starred):
            return None
        function: ast.Lambda = call.args[0]
        arguments: ast.arguments = function.args
        if (len(arguments.args) != 1 or arguments.posonlyargs or arguments.kwonlyargs or arguments.vararg or arguments.kwarg or arguments.defaults
                or any(isinstance(node, SCOPE_SENSITIVE_CLASSES) for node in ast.walk(function.body))):
            return None
        name: str = arguments.args[0].arg
        parent: ast.AST | None = parent_map(tree).get(id(call))
        target: ast.AST = call
        builder: type[ast.AST] = ast.GeneratorExp
        if (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id == LIST_BUILTIN and parent.args == [call]
                and not parent.keywords):
            target, builder = parent, ast.ListComp
        start, end = node_span(layout, target)
        if _has_comment(layout, start, end):
            return None
        iterable: ast.AST = call.args[1]
        iterable_text: str = parenthesize_if_needed(layout.text[slice(*node_span(layout, iterable))], iterable, PRECEDENCE_OR)
        loop: ast.comprehension = ast.comprehension(target=ast.Name(id=name, ctx=ast.Store()), iter=iterable, ifs=[], is_async=0)
        body_text: str = layout.text[slice(*node_span(layout, function.body))]
        if call.func.id == MAP_BUILTIN:
            element: ast.AST = function.body
            element_text: str = parenthesize_if_needed(body_text, element, PRECEDENCE_TEST)
            clause: str = f"{element_text} for {name} in {iterable_text}"
        else:
            element = ast.Name(id=name, ctx=ast.Load())
            loop.ifs = [function.body]
            clause = f"{name} for {name} in {iterable_text} if {parenthesize_if_needed(body_text, function.body, PRECEDENCE_OR)}"
        expected: ast.AST = builder(elt=element, generators=[loop])
        if builder is ast.ListComp:
            candidates: list[str] = [f"[{clause}]"]
        elif isinstance(parent, ast.Call) and parent.args == [call] and not parent.keywords:
            candidates = [clause, f"({clause})"]
        else:
            candidates = [f"({clause})"]
        chosen: str | None = first_passing(layout, tree, target, expected, candidates)
        if chosen is None or "\n" in chosen or "\r" in chosen:
            return None
        return replacement_plan(tree, target, expected, (Edit(start, end, chosen),))


class LambdaToDef(PlannedFixer):
    """
        Write a lambda bound to a name as a function (PYPEP8-E731, plan 28 P-28): `f = lambda x: e` becomes
        `def f(x):` with `return e` one level deeper, at the indentation of the statement; a trailing comment stays on
        the `return` line. Only for a nested function (the binding is in a function body) or a private module-level
        name (`_f`), whose `def` needs no docstring (P801); a module-level one gets the two blank lines E302 and E305
        want. Refused for an annotated, multiple, attribute or subscript target, a class body, a statement on several
        lines or sharing its line, a lambda with a lambda default, a body holding `yield` or `await`, and a new line
        longer than 79 columns. Unsafe: the function's `__name__` changes from `<lambda>`.
        (Fixer)

        Attributes
        ----------
        kind : str
            `lambda_to_def`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "lambda_to_def"
    description = "Define the function with def."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes the assignment at the diagnostic as a `def`.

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
        statement: Any = next((node for node in ast.walk(tree) if isinstance(node, ast.Assign) and _start_at(layout, node, location.line, location.column)), None)
        if (statement is None or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name) or not isinstance(statement.value, ast.Lambda)
                or statement.lineno != statement.end_lineno or not _alone_on_rows(layout, statement)):
            return None
        name: str = statement.targets[0].id
        function: ast.Lambda = statement.value
        if (any(isinstance(node, ast.Lambda) for default in [*function.args.defaults, *function.args.kw_defaults] if default is not None for node in ast.walk(default))
                or any(isinstance(node, ast.Yield | ast.YieldFrom | ast.Await) for node in ast.walk(function.body))):
            return None
        scope: str | None = self._scope(tree, statement)
        if scope is None or (scope == "module" and not name.startswith("_")):
            return None
        start, end = node_span(layout, statement)
        if _has_comment(layout, start, end):
            return None
        header: tuple[str, int] | None = self._parameters(layout, function)
        if header is None:
            return None
        parameters, _ = header
        indentation: str = layout.indentation(statement.lineno)
        step: str | None = self._step(layout, tree, statement)
        if step is None or "\t" in indentation:
            return None
        body_text: str = layout.text[slice(*node_span(layout, function.body))]
        text: str = f"def {name}({parameters}):{layout.eol}{indentation}{step}return {body_text}"
        row_end: int = layout.row_start(statement.lineno) + len(layout.line_text(statement.lineno))
        rest: str = layout.text[end:row_end]
        if not _rows_fit(indentation + text + rest, layout.eol):
            return None
        expected: Any = _template(f"def {name}():\n    return 0")
        expected.args = function.args
        expected.body[0].value = function.body
        edits: list[Edit] = [Edit(start, end, text)]
        if scope == "module":
            padded: list[Edit] | None = self._padding(context, layout, statement, edits[0])
            if padded is None:
                return None
            edits = padded
        return replacement_plan(tree, statement, expected, edits)

    @staticmethod
    def _scope(tree: ast.Module, statement: ast.stmt) -> str | None:
        """
            Where a statement binds its name: `module` (directly in the module body) or `function`.

            Parameters
            ----------
            tree : ast.Module
                The tree.
            statement : ast.stmt
                The statement.

            Returns
            ----------
            str | None
                The scope, or None (a class body, or a block of the module body).
        """
        if any(item is statement for item in tree.body):
            return "module"
        parents: dict[int, ast.AST] = parent_map(tree)
        node: ast.AST | None = parents.get(id(statement))
        while node is not None and not isinstance(node, ast.Module):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                return "function"
            if isinstance(node, ast.ClassDef):
                return None
            node = parents.get(id(node))
        return None

    @staticmethod
    def _step(layout: FileLayout, tree: ast.Module, statement: ast.stmt) -> str | None:
        """
            One indentation level of the file: the indentation of the enclosing function body past the `def`, else 4
            spaces.

            Parameters
            ----------
            layout : FileLayout
                The file.
            tree : ast.Module
                The tree.
            statement : ast.stmt
                The statement.

            Returns
            ----------
            str | None
                The level, or None (tabs or a body on its header line).
        """
        parents: dict[int, ast.AST] = parent_map(tree)
        node: ast.AST | None = parents.get(id(statement))
        while node is not None and not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            node = parents.get(id(node))
        if node is None:
            return " " * DEFAULT_INDENT_SIZE
        outer: str = layout.indentation(node.lineno)
        inner: str = layout.indentation(node.body[0].lineno)
        if node.body[0].lineno == node.lineno or not inner.startswith(outer) or len(inner) == len(outer) or "\t" in inner:
            return None
        return inner[len(outer):]

    @staticmethod
    def _parameters(layout: FileLayout, function: ast.Lambda) -> tuple[str, int] | None:
        """
            Source text of the parameters of a lambda (between `lambda` and its colon).

            Parameters
            ----------
            layout : FileLayout
                The file.
            function : ast.Lambda
                The lambda.

            Returns
            ----------
            tuple[str, int] | None
                (parameters, offset of the colon), or None.
        """
        start: int = char_offset(layout, function.lineno, function.col_offset)
        info: Any = bracket_info(layout)
        keyword: PythonToken | None = next((token for token in layout.stream if token.offset == start and token.text == "lambda"), None)
        if keyword is None:
            return None
        depth: int = info.depth.get(keyword.index, 0)
        body: int = node_span(layout, function.body)[0]
        colon: PythonToken | None = next((token for token in layout.stream if keyword.offset < token.offset < body and token.text == ":"
                                          and info.depth.get(token.index, 0) == depth), None)
        if colon is None:
            return None
        return layout.text[keyword.end_offset:colon.offset].strip(), colon.offset

    @staticmethod
    def _padding(context: FixContext, layout: FileLayout, statement: ast.stmt, edit: Edit) -> list[Edit] | None:
        """
            Edits of a module-level `def`: the rewrite alone when it adds no blank-line problem, else with the blank
            lines that make two before and after it.

            Parameters
            ----------
            context : FixContext
                The fix context.
            layout : FileLayout
                The file.
            statement : ast.stmt
                The statement.
            edit : Edit
                The rewrite.

            Returns
            ----------
            list[Edit] | None
                The edits, or None when no variant keeps the blank-line problems.
        """
        before: Counter[str] = _blank_counts(layout)
        row: int = statement.lineno
        above: int = 0
        while row - above - 1 >= 1 and not layout.line_text(row - above - 1).strip():
            above += 1
        below: int = 0
        while row + below + 1 <= layout.row_count and not layout.line_text(row + below + 1).strip():
            below += 1
        last_row: bool = row + below + 1 > layout.row_count
        variants: list[list[Edit]] = [[edit]]
        padded: list[Edit] = [edit]
        if row - above > 1 and above < 2:
            padded = [Edit(layout.row_start(row), edit.end, layout.eol * (2 - above) + layout.text[layout.row_start(row):edit.start] + edit.replacement)]
        if not last_row and below < 2:
            line_end: int = layout.row_start(row + 1)
            padded.append(Edit(line_end, line_end, layout.eol * (2 - below)))
        variants.append(padded)
        for variant in variants:
            text: str = layout.text
            for item in sorted(variant, key=lambda value: -value.start):
                text = text[:item.start] + item.replacement + text[item.end:]
            after: Counter[str] = _blank_counts(text_layout(context, text))
            if all(after[aspect] <= before[aspect] for aspect, _ in BLANK_ASPECTS):
                return variant
        return None


class NoneDefault(PlannedFixer):
    """
        Replace a mutable default by None (PYGOOGLE-F5, plan 28 P-29): `def f(a=[])` becomes `def f(a=None)` with
        `if a is None:` then `a = []` as the first statements of the body (after the docstring), and an annotation `T`
        becomes `T | None` (only when the project targets Python 3.10 or the module has
        `from __future__ import annotations`). Refused for a lambda, a default on several lines or holding a comment,
        a body on its header line, tabs, a string annotation or one that needs `Optional`, and a new line longer than 79
        columns. Unsafe: a caller passing None now gets a new object, and code relying on the shared default changes.
        (Fixer)

        Attributes
        ----------
        kind : str
            `none_default`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "none_default"
    description = "Default to None and build the value in the body."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edits that set the default to None and build it at the start of the body.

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
        found: tuple[Any, ast.arg, ast.AST] | None = self._default(layout, tree, location.line, location.column)
        if found is None:
            return None
        function, argument, default = found
        start, end = node_span(layout, default)
        if default.lineno != default.end_lineno or _has_comment(layout, start, end):
            return None
        body: list[ast.stmt] = function.body
        first: ast.stmt = body[0]
        if first.lineno == function.lineno or not _alone_on_rows(layout, first):
            return None
        outer: str = layout.indentation(function.lineno)
        inner: str = layout.indentation(first.lineno)
        if "\t" in inner or not inner.startswith(outer) or len(inner) == len(outer):
            return None
        docstring: bool = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
        name: str = argument.arg
        default_text: str = layout.text[start:end]
        eol: str = layout.eol
        lines: str = f"{inner}if {name} is None:{eol}{inner}{inner[len(outer):]}{name} = {default_text}{eol}"
        if not _rows_fit(lines.rstrip("\r\n"), eol):
            return None
        row: int = (first.end_lineno or first.lineno) + 1 if docstring else first.lineno
        insertion: Edit = line_insertion(layout, row, lines.rstrip("\r\n"))
        edits: list[Edit] = [Edit(start, end, "None"), insertion]
        annotation: ast.AST | None = argument.annotation
        new_annotation: ast.AST | None = None
        if annotation is not None and not Constructs._accepts_none(annotation):
            if isinstance(annotation, ast.Constant) or not (fix_hints(context).target_version >= UNION_VERSION or _future_annotations(tree)):
                return None
            first_offset, last_offset = node_span(layout, annotation)
            if _has_comment(layout, first_offset, last_offset):
                return None
            edits.append(Edit(first_offset, last_offset, f"{parenthesize_if_needed(layout.text[first_offset:last_offset], annotation, PRECEDENCE_BIT_OR)} | None"))
            new_annotation = ast.BinOp(left=annotation, op=ast.BitOr(), right=ast.Constant(value=None))
        guard: Any = _template(f"if {name} is None:\n    {name} = 0")
        guard.body[0].value = default
        function_index: int | None = _walk_index(tree, function)
        argument_index: int = [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs].index(argument)
        if function_index is None:
            return None
        defaults: list[Any] = [*function.args.defaults, *function.args.kw_defaults]
        default_index: int = next(index for index, item in enumerate(defaults) if item is default)
        position: int = 1 if docstring else 0

        def transform(copied: ast.Module) -> bool:
            """
                Set the default to None, the annotation to `T | None`, and insert the guard in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True when done.
            """
            node: Any = _node_at(copied, function_index)
            arguments: ast.arguments = node.args
            if default_index < len(arguments.defaults):
                arguments.defaults[default_index] = ast.Constant(value=None)
            else:
                arguments.kw_defaults[default_index - len(arguments.defaults)] = ast.Constant(value=None)
            if new_annotation is not None:
                [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs][argument_index].annotation = copy.deepcopy(new_annotation)
            node.body.insert(position, copy.deepcopy(guard))
            return True

        return FixPlan(tree, tuple(sorted(edits, key=lambda edit: edit.start)), transform)

    @staticmethod
    def _default(layout: FileLayout, tree: ast.Module, line: int, column: int) -> tuple[Any, ast.arg, ast.AST] | None:
        """
            Function, parameter and default value at the diagnostic (functions only, not lambdas).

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
            tuple[Any, ast.arg, ast.AST] | None
                (function, parameter, default), or None.
        """
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            arguments: ast.arguments = node.args
            positional: list[ast.arg] = [*arguments.posonlyargs, *arguments.args]
            pairs: list[tuple[ast.arg, Any]] = [*zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults),
                                                *zip(arguments.kwonlyargs, arguments.kw_defaults)]
            for argument, default in pairs:
                if default is not None and _start_at(layout, default, line, column):
                    return node, argument, default
        return None


class AnnotateNoneReturn(PlannedFixer):
    """
        Annotate the return of a function that returns nothing (PYGOOGLE-T1, plan 28 P-31): `-> None` is written after
        the parameters when the return is the only missing annotation. Refused for a generator, a function with a
        `return <value>`, an abstract method, a body that is only `...` or `raise NotImplementedError`, a header whose
        parameters are not followed by its colon, and a header line longer than 79 columns once annotated. Unsafe: a
        type checker then reads the function as returning None.
        (Fixer)

        Attributes
        ----------
        kind : str
            `annotate_none_return`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "annotate_none_return"
    description = "Annotate the return as None."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes ` -> None` after the parameters of the function at the diagnostic.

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
        function: Any = _function_named_at(layout, tree, location.line, location.column)
        if function is None or function.returns is not None or function.name == "__init__" or not self._returns_nothing(tree, function):
            return None
        name_offset: int = layout.row_start(location.line) + location.column - 1
        info: Any = bracket_info(layout)
        opener: PythonToken | None = next((token for token in layout.stream if token.offset >= name_offset and token.text == "("
                                           and info.depth.get(token.index, 0) == 0), None)
        by_index: dict[int, PythonToken] = {token.index: token for token in layout.stream}
        closer: PythonToken | None = by_index.get(info.pairs.get(opener.index, -1)) if opener is not None else None
        if closer is None:
            return None
        following: PythonToken | None = next((token for token in layout.stream if token.offset >= closer.end_offset), None)
        if following is None or following.text != ":":
            return None
        if len(layout.line_text(closer.line)) + len(" -> None") > SPLIT_MAX_LINE:
            return None
        index: int | None = _walk_index(tree, function)
        if index is None:
            return None

        def transform(copied: ast.Module) -> bool:
            """
                Set the return annotation in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True when done.
            """
            _node_at(copied, index).returns = ast.Constant(value=None)
            return True

        return FixPlan(tree, (Edit(closer.end_offset, closer.end_offset, " -> None"),), transform)

    @staticmethod
    def _returns_nothing(tree: ast.Module, function: Any) -> bool:
        """
            Whether a function returns nothing and every annotation but the return is written (as the check counts
            them: `self` or `cls` of a method need none).

            Parameters
            ----------
            tree : ast.Module
                The tree.
            function : Any
                The function.

            Returns
            ----------
            bool
                True when `-> None` is the only missing annotation and the function is neither a generator, abstract,
                nor a stub.
        """
        if any(last_name(decorator) in ABSTRACT_DECORATORS for decorator in function.decorator_list):
            return False
        for node in own_nodes(function):
            if isinstance(node, ast.Yield | ast.YieldFrom) or (isinstance(node, ast.Return) and node.value is not None):
                return False
        body: list[ast.stmt] = function.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        if len(body) == 1:
            only: ast.stmt = body[0]
            if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
                return False
            if isinstance(only, ast.Raise) and only.exc is not None and last_name(only.exc.func if isinstance(only.exc, ast.Call) else only.exc) == NOT_IMPLEMENTED:
                return False
        arguments: ast.arguments = function.args
        items: list[ast.arg] = [*arguments.posonlyargs, *arguments.args]
        if isinstance(parent_map(tree).get(id(function)), ast.ClassDef) and items and not any(dotted(item) == "staticmethod" for item in function.decorator_list):
            items = items[1:]
        items += [*arguments.kwonlyargs, *([arguments.vararg] if arguments.vararg else []), *([arguments.kwarg] if arguments.kwarg else [])]
        return all(item.annotation is not None for item in items)


class ExplicitReturnNone(PlannedFixer):
    """
        Make every return of a function that returns a value explicit (PYPEP8-P1005, plan 28 P-32): a bare `return`
        becomes `return None`, and `return None` is added as the last statement when the end of the body is reachable.
        Refused for a generator, a function with a `try` whose `finally` returns, a body on its header line, and an
        end after a nested function or class. Unsafe: it states what the function did implicitly, a reader may have
        meant another value.
        (Fixer)

        Attributes
        ----------
        kind : str
            `explicit_return_none`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "explicit_return_none"
    description = "Return None explicitly."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes ` None` after the bare return at the diagnostic, or the final `return None` of the function
            named there.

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
        bare: Any = next((node for node in ast.walk(tree) if isinstance(node, ast.Return) and node.value is None
                          and _start_at(layout, node, location.line, location.column)), None)
        if bare is not None:
            function: Any = self._function_of(tree, bare)
            if function is None or not self._fixable(function):
                return None
            start: int = char_offset(layout, bare.lineno, bare.col_offset) + len("return")
            return replacement_plan(tree, bare, ast.Return(value=ast.Constant(value=None)), (Edit(start, start, " None"),))
        function = _function_named_at(layout, tree, location.line, location.column)
        if function is None or not self._fixable(function) or _terminates(function.body):
            return None
        first: ast.stmt = function.body[0]
        last: ast.stmt = function.body[-1]
        if first.lineno == function.lineno or not _alone_on_rows(layout, first) or isinstance(last, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            return None
        indentation: str = layout.indentation(first.lineno)
        edit: Edit = line_insertion(layout, (last.end_lineno or last.lineno) + 1, f"{indentation}return None")
        index: int | None = _walk_index(tree, function)
        if index is None:
            return None

        def transform(copied: ast.Module) -> bool:
            """
                Append `return None` to the function in a copy of the tree.

                Parameters
                ----------
                copied : ast.Module
                    The copy.

                Returns
                ----------
                bool
                    True when done.
            """
            _node_at(copied, index).body.append(ast.Return(value=ast.Constant(value=None)))
            return True

        return FixPlan(tree, (edit,), transform)

    @staticmethod
    def _function_of(tree: ast.Module, node: ast.AST) -> Any:
        """
            Function a statement belongs to.

            Parameters
            ----------
            tree : ast.Module
                The tree.
            node : ast.AST
                The statement.

            Returns
            ----------
            Any
                The function, or None.
        """
        for function in ast.walk(tree):
            if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef) and any(item is node for item in own_nodes(function)):
                return function
        return None

    @staticmethod
    def _fixable(function: Any) -> bool:
        """
            Whether a function returns a value somewhere, is not a generator, and has no `finally` that returns.

            Parameters
            ----------
            function : Any
                The function.

            Returns
            ----------
            bool
                True when it may be fixed.
        """
        own: list[ast.AST] = list(own_nodes(function))
        if any(isinstance(node, ast.Yield | ast.YieldFrom) for node in own):
            return False
        if not any(isinstance(node, ast.Return) and node.value is not None for node in own):
            return False
        for node in own:
            if isinstance(node, ast.Try | ast.TryStar) and any(isinstance(item, ast.Return) for statement in node.finalbody for item in ast.walk(statement)):
                return False
        return True


class PlusToFstring(PlannedFixer):
    """
        Write a string built with `+` as an f-string (PYGOOGLE-Q1, plan 28 P-35): `'a' + x + 'b'` becomes `f'a{x}b'`
        and `'a' + str(x)` becomes `f'a{x}'`. The first operand must be a string literal or a `str()` call (so every
        `+` joins strings), every literal one-line, without prefix, in the same quotes, without `\\N{...}` or `%`; `{`
        and `}` are doubled. A field is refused when its text holds the quote, a backslash, a `#`, starts with `{` or
        ends with `}`. Refused too for a chain without a field, bytes, a comment, and a module that may rebind `str`.
        Unsafe: a non-str operand used to raise `TypeError` and now formats.
        (Fixer)

        Attributes
        ----------
        kind : str
            `plus_to_fstring`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "plus_to_fstring"
    description = "Write the string as an f-string."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that replaces the `+` chain at the diagnostic by an f-string.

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
        if tree is None or _binds(tree, STR_BUILTIN):
            return None
        location: Any = context.diagnostic.location
        parents: dict[int, ast.AST] = parent_map(tree)
        chain: Any = next((node for node in ast.walk(tree) if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
                           and not self._inner(node, parents) and _start_at(layout, node, location.line, location.column)), None)
        if chain is None:
            return None
        start, end = node_span(layout, chain)
        if _has_comment(layout, start, end):
            return None
        operands: list[ast.AST] = []
        item: ast.AST = chain
        while isinstance(item, ast.BinOp) and isinstance(item.op, ast.Add):
            operands.append(item.right)
            item = item.left
        operands.append(item)
        operands.reverse()
        if not (self._literal(operands[0]) or self._str_call(operands[0])):
            return None
        quote: str | None = None
        parts: list[str] = []
        values: list[ast.AST] = []
        literal: str = ""
        for operand in operands:
            text: str = layout.text[slice(*node_span(layout, operand))]
            if self._literal(operand):
                plain: tuple[str, str] | None = _plain_literal(text)
                if plain is None or (quote is not None and plain[0] != quote) or "\\N" in plain[1] or "%" in plain[1]:
                    return None
                quote = plain[0]
                parts.append(plain[1].replace("{", "{{").replace("}", "}}"))
                literal += operand.value
                continue
            if isinstance(operand, ast.Constant) and isinstance(operand.value, bytes):
                return None
            field: ast.AST = operand.args[0] if self._str_call(operand) else operand
            field_text: str = layout.text[slice(*node_span(layout, field))]
            if any(character in field_text for character in ("'", '"', "\\", "#", "\n", "\r")) or field_text.startswith("{") or field_text.endswith("}"):
                return None
            if literal:
                values.append(ast.Constant(value=literal))
                literal = ""
            values.append(ast.FormattedValue(value=field, conversion=-1, format_spec=None))
            parts.append("{" + field_text + "}")
        if literal:
            values.append(ast.Constant(value=literal))
        if quote is None or not any(isinstance(value, ast.FormattedValue) for value in values):
            return None
        replacement: str = "f" + quote + "".join(parts) + quote
        expected: ast.JoinedStr = ast.JoinedStr(values=values)
        if first_passing(layout, tree, chain, expected, [replacement]) is None:
            return None
        return replacement_plan(tree, chain, expected, (Edit(start, end, replacement),))

    @staticmethod
    def _inner(node: ast.BinOp, parents: dict[int, ast.AST]) -> bool:
        """
            Whether a `+` is the left part of a longer `+` chain.

            Parameters
            ----------
            node : ast.BinOp
                The operation.
            parents : dict[int, ast.AST]
                Parents of the tree.

            Returns
            ----------
            bool
                True when it is.
        """
        parent: ast.AST | None = parents.get(id(node))
        return isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Add) and parent.left is node

    @staticmethod
    def _literal(node: ast.AST) -> bool:
        """
            Whether a node is a str literal.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            bool
                True when it is.
        """
        return isinstance(node, ast.Constant) and isinstance(node.value, str)

    @staticmethod
    def _str_call(node: ast.AST) -> bool:
        """
            Whether a node is `str(x)` with one positional argument.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            bool
                True when it is.
        """
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == STR_BUILTIN and len(node.args) == 1
                and not node.keywords and not isinstance(node.args[0], ast.Starred))


class LoggingArgs(PlannedFixer):
    """
        Pass the pattern and its arguments to a logging call (PYGOOGLE-Q5, plan 28 P-36): `log.info('x %s' % y)` and
        `log.info('x %s' % (y, z))` become `log.info('x %s', y)` and `log.info('x %s', y, z)`, and
        `log.info(f'x {y!r}')` becomes `log.info('x %r', y)` (a literal `%` of the f-string becomes `%%`). The `%`
        form needs a tuple display or a literal that is not a tuple as its right operand; refused for a mapping
        (`%(name)s` or a dict), an empty tuple, a starred item, an operand built elsewhere (a name, a call), a format
        spec, `{{` or `}}` in the f-string, a message that is not the last positional argument, and a comment in it.
        Unsafe: the message is now formatted only when the record is emitted.
        (Fixer)

        Attributes
        ----------
        kind : str
            `logging_args`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "logging_args"
    description = "Pass the pattern and its arguments to the logging call."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that rewrites the message argument at the diagnostic.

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
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or any(isinstance(argument, ast.Starred) for argument in call.args):
                continue
            for position, message in enumerate(call.args):
                if not _start_at(layout, message, location.line, location.column) or position != len(call.args) - 1:
                    continue
                start, end = node_span(layout, message)
                if _has_comment(layout, start, end):
                    return None
                built: tuple[str, list[ast.AST]] | None = (self._from_percent(layout, message) if isinstance(message, ast.BinOp)
                                                           else self._from_fstring(layout, message) if isinstance(message, ast.JoinedStr) else None)
                if built is None:
                    return None
                text, expected = built
                index: int | None = _walk_index(tree, call)
                if index is None:
                    return None

                def transform(copied: ast.Module, index: int = index, position: int = position, expected: list[ast.AST] = expected) -> bool:
                    """
                        Replace the message by the pattern and its arguments in a copy of the tree.

                        Parameters
                        ----------
                        copied : ast.Module
                            The copy.
                        index : int
                            Position of the call in `ast.walk` order.
                        position : int
                            Position of the message in the arguments.
                        expected : list[ast.AST]
                            Pattern and arguments.

                        Returns
                        ----------
                        bool
                            True when done.
                    """
                    _node_at(copied, index).args[position:position + 1] = copy.deepcopy(expected)
                    return True

                return FixPlan(tree, (Edit(start, end, text),), transform)
        return None

    @staticmethod
    def _from_percent(layout: FileLayout, message: ast.BinOp) -> tuple[str, list[ast.AST]] | None:
        """
            Pattern and arguments of a message formatted with `%`.

            Parameters
            ----------
            layout : FileLayout
                The file.
            message : ast.BinOp
                The message.

            Returns
            ----------
            tuple[str, list[ast.AST]] | None
                (new text, [pattern, arguments...]), or None (see the class).
        """
        if not isinstance(message.op, ast.Mod) or not isinstance(message.left, ast.Constant) or not isinstance(message.left.value, str):
            return None
        if "%(" in message.left.value:
            return None
        right: ast.AST = message.right
        if isinstance(right, ast.Tuple):
            items: list[ast.AST] = list(right.elts)
            if not items or any(isinstance(item, ast.Starred | ast.Dict | ast.DictComp) for item in items):
                return None
        elif isinstance(right, ast.Constant) and not isinstance(right.value, tuple):
            items = [right]
        else:
            return None
        pattern: str = layout.text[slice(*node_span(layout, message.left))]
        first: int = node_span(layout, items[0])[0]
        last: int = node_span(layout, items[-1])[1]
        return f"{pattern}, {layout.text[first:last]}", [message.left, *items]

    @staticmethod
    def _from_fstring(layout: FileLayout, message: ast.JoinedStr) -> tuple[str, list[ast.AST]] | None:
        """
            Pattern and arguments of an f-string message.

            Parameters
            ----------
            layout : FileLayout
                The file.
            message : ast.JoinedStr
                The message.

            Returns
            ----------
            tuple[str, list[ast.AST]] | None
                (new text, [pattern, arguments...]), or None (see the class).
        """
        start, end = node_span(layout, message)
        source: str = layout.text[start:end]
        if message.lineno != message.end_lineno or "{{" in source or "}}" in source:
            return None
        quote: str = next((character for character in source if character in PLAIN_STRING_SHAPES), "'")
        fields: list[ast.AST] = [value for value in message.values if isinstance(value, ast.FormattedValue)]
        pattern: str = ""
        texts: list[str] = []
        for value in message.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                pattern += value.value.replace("%", "%%") if fields else value.value
                continue
            if not isinstance(value, ast.FormattedValue) or value.format_spec is not None or value.conversion not in PERCENT_DIRECTIVES:
                return None
            field_start, field_end = node_span(layout, value.value)
            if _has_comment(layout, field_start, field_end):
                return None
            pattern += PERCENT_DIRECTIVES[value.conversion]
            texts.append(layout.text[field_start:field_end])
        text: str = ", ".join([string_literal(pattern, quote), *texts])
        return text, [ast.Constant(value=pattern), *(field.value for field in fields)]


class ExceptionBase(PlannedFixer):
    """
        Derive an exception from `Exception` (PYPEP8-P1004; plan 28, P-34): the base `BaseException` (or
        `builtins.BaseException`) of a class becomes `Exception`. Refused when the module may rebind `Exception` or
        `BaseException`. Unsafe: a handler of `Exception` now catches the class. Proven by its expected tree.
        (Fixer)

        Attributes
        ----------
        kind : str
            `exception_base`.
        languages : tuple[str, ...]
            `python` only.
    """

    kind = "exception_base"
    description = "Derive the exception from Exception."
    languages = (LANGUAGE,)

    def plan(self, context: FixContext) -> FixPlan | None:
        """
            Edit that writes `Exception` in place of the name `BaseException` of the base at the diagnostic.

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
        if tree is None or _binds(tree, BASE_EXCEPTION) or _binds(tree, EXCEPTION_NAME):
            return None
        location: Any = context.diagnostic.location
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for base in node.bases:
                if not _start_at(layout, base, location.line, location.column):
                    continue
                if isinstance(base, ast.Name) and base.id == BASE_EXCEPTION:
                    replacement: ast.expr = ast.Name(id=EXCEPTION_NAME, ctx=ast.Load())
                elif (isinstance(base, ast.Attribute) and base.attr == BASE_EXCEPTION and isinstance(base.value, ast.Name)
                      and base.value.id == BUILTINS_MODULE):
                    replacement = ast.Attribute(value=base.value, attr=EXCEPTION_NAME, ctx=ast.Load())
                else:
                    return None
                start, end = node_span(layout, base)
                if not layout.text[start:end].endswith(BASE_EXCEPTION):
                    return None
                return replacement_plan(tree, base, replacement, (Edit(end - len(BASE_EXCEPTION), end, EXCEPTION_NAME),))
        return None


# Code fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
CODE_FIXERS: tuple[Fixer, ...] = (SplitImports(), CompareSingleton(), RemoveSemicolon(), SplitCompound(), RemoveRedundantParens(), ExplicitExcept(),
                                  DropIterationCall(), ExplicitOptional(), TypeIdentity(), LenTruth(), Startswith(), MapToComprehension(),
                                  LambdaToDef(), NoneDefault(), AnnotateNoneReturn(), ExplicitReturnNone(), PlusToFstring(), LoggingArgs(), ExceptionBase())
