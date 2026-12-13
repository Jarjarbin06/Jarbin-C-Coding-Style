"""
    Syntax tree of a Python file over the standard `ast` module (plan 23, sections 4.3 and 4.4).

    `ast` nodes become `PythonNode`s (the generic node shape of `jccs_api.analysis.Node`): a kind, the first and last
    tokens, children in source order, and plain fields (never `ast` objects). `ast` columns are UTF-8 byte offsets:
    they are converted to characters before the tokens are looked up. `ast.parse` stops at the first error, so on a
    `SyntaxError` the file is cut into top-level chunks, each parsed alone; a chunk that fails becomes an `error` node.
"""
import ast
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from jccs_python.constants import CLOSING_BRACKETS, ERROR_KIND, FUNCTION_CLASSES, LAYOUT_KINDS, OPENING_BRACKETS
from jccs_python.parsing import quiet_parse
from jccs_python.tokens import RawToken


__all__ = [
    "NODE_KINDS",
    "FileNode",
    "ParseIssue",
    "PythonNode",
    "TreeResult",
    "build_tree",
    "chunk_starts",
    "node_kind_of_class",
    "resolve_tokens",
]


# Node kinds of the `ast` classes that do not follow the snake_case rule (plan 23, section 4.4).
CLASS_KINDS: dict[str, str] = {
    "Module": "file",
    "FunctionDef": "function_definition",
    "AsyncFunctionDef": "function_definition",
    "Lambda": "lambda",
    "ClassDef": "class_definition",
    "arg": "parameter",
    "If": "if",
    "For": "for",
    "AsyncFor": "for",
    "While": "while",
    "Return": "return",
    "Call": "call",
    "Name": "identifier",
    "Import": "import",
    "ImportFrom": "import_from",
}

# `ast` classes whose instances are fields of their parent, not nodes (contexts, operators, type ignores).
FIELD_CLASSES: tuple[type, ...] = (ast.expr_context, ast.boolop, ast.operator, ast.unaryop, ast.cmpop, ast.type_ignore)

# `ast` classes that are asynchronous variants (field `async = True`).
ASYNC_CLASSES: tuple[type, ...] = (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith)

# Words that continue the statement above them at column 0: no chunk starts on them.
CONTINUATION_WORDS: frozenset[str] = frozenset({"else", "elif", "except", "finally", "case"})

# Keywords that start a statement at column 0 even inside an unclosed bracket (the bracket is then broken).
STATEMENT_KEYWORDS: frozenset[str] = frozenset({"def", "class", "import", "from", "if", "for", "while", "with", "try", "async", "return",
                                               "global", "nonlocal", "del", "pass", "raise", "assert", "@"})

# Kind of the expression statement holding a docstring.
DOCSTRING_KIND: str = "docstring"

# Upper-case letter preceded by a character: where snake_case inserts `_`.
CAMEL_PATTERN: re.Pattern[str] = re.compile(r"(?<!^)(?=[A-Z])")

# Types of the `ast` field values copied into node fields.
SCALAR_SET: frozenset[type] = frozenset({str, int, float, bool})

# Special handling of a class by the builder: a constant (kind from its value).
SPECIAL_CONSTANT: int = 1

# Special handling: a name (field `name`).
SPECIAL_NAME: int = 2

# Special handling: a parameter (field `name`).
SPECIAL_ARG: int = 3

# Special handling: an asynchronous statement other than a function (field `async`).
SPECIAL_ASYNC: int = 4

# Special handling: a function definition (name, decorators, scope, publicity, method).
SPECIAL_FUNCTION: int = 5

# Special handling: a class definition (name, decorators, bases, scope, publicity).
SPECIAL_CLASS: int = 6

# Builder information per `ast` class, filled on first use (kind, field names, special handling).
CLASS_INFO: dict[type, tuple[str, tuple[str, ...], int]] = {}


def node_kind_of_class(name: str) -> str:
    """
        Node kind of an `ast` class name (`AnnAssign` -> `ann_assign`, `FunctionDef` -> `function_definition`).

        Parameters
        ----------
        name : str
            Class name.

        Returns
        ----------
        str
            The kind (`Constant` gives `constant`; its instances are `string`, `number` or `constant`).
    """
    return CLASS_KINDS.get(name) or CAMEL_PATTERN.sub("_", name).lower()


def _node_kinds() -> frozenset[str]:
    """
        Every node kind the tree can hold on the running interpreter.

        Returns
        ----------
        frozenset[str]
            The kinds.
    """
    kinds: set[str] = {"file", "string", "number", "constant", DOCSTRING_KIND, ERROR_KIND}
    for value in vars(ast).values():
        if isinstance(value, type) and issubclass(value, ast.AST) and value is not ast.AST and not issubclass(value, FIELD_CLASSES):
            kinds.add(node_kind_of_class(value.__name__))
    return frozenset(kinds)


# Every node kind of the tree (vocabulary of the frontend).
NODE_KINDS: frozenset[str] = _node_kinds()


class PythonNode:
    """
        One node of the syntax tree (the generic node shape of `jccs_api.analysis.Node`).

        Attributes
        ----------
        kind : str
            Kind (`function_definition`, `if`, `identifier`, `error`, ...).
        first : Any
            First token, or None for the root of a file without tokens.
        last : Any
            Last token, or None for the root of a file without tokens.
        children : list[PythonNode]
            Child nodes, in source order.
        parent : PythonNode | None
            Enclosing node (None for the root).
        fields : dict[str, Any]
            Plain values: `name`, `async`, `decorators`, `is_method`, `is_public`, `scope`, the scalar `ast` fields,
            operator names, and `message`, `line`, `column` for an error node.
    """

    __slots__ = ("kind", "first", "last", "children", "parent", "fields")

    def __init__(self, kind: str, first: Any, last: Any, fields: dict[str, Any] | None = None, parent: "PythonNode | None" = None) -> None:
        """
            Create a node without children.

            Parameters
            ----------
            kind : str
                Kind.
            first : Any
                First token (an index while the tree is built).
            last : Any
                Last token (an index while the tree is built).
            fields : dict[str, Any] | None
                Fields.
            parent : PythonNode | None
                Enclosing node.

            Returns
            ----------
            None
                Nothing.
        """
        self.kind: str = kind
        self.first: Any = first
        self.last: Any = last
        self.children: list[PythonNode] = []
        self.parent: PythonNode | None = parent
        self.fields: dict[str, Any] = fields if fields is not None else {}

    def __repr__(self) -> str:
        """
            Short description for debugging.

            Returns
            ----------
            str
                `PythonNode(kind, line:column)`.
        """
        return f"PythonNode({self.kind}, {self.line}:{self.column})"

    @property
    def line(self) -> int:
        """
            1-based line of the first token.

            Returns
            ----------
            int
                The line (1 without tokens).
        """
        return self.first.line if self.first is not None else 1

    @property
    def column(self) -> int:
        """
            1-based column of the first token.

            Returns
            ----------
            int
                The column (1 without tokens).
        """
        return self.first.column if self.first is not None else 1

    @property
    def end_line(self) -> int:
        """
            1-based line of the last token.

            Returns
            ----------
            int
                The line (1 without tokens).
        """
        return self.last.end_line if self.last is not None else 1

    @property
    def end_column(self) -> int:
        """
            1-based column just after the last token.

            Returns
            ----------
            int
                The column (1 without tokens).
        """
        return self.last.end_column if self.last is not None else 1

    def walk(self) -> Iterator["PythonNode"]:
        """
            The node and every node below it, depth first, in source order.

            Returns
            ----------
            Iterator[PythonNode]
                The nodes.
        """
        stack: list[PythonNode] = [self]
        while stack:
            node: PythonNode = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def descendants(self, *kinds: str) -> Iterator["PythonNode"]:
        """
            Nodes below this one, optionally of some kinds, depth first.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every kind).

            Returns
            ----------
            Iterator[PythonNode]
                The nodes.
        """
        walker: Iterator[PythonNode] = self.walk()
        next(walker)
        for node in walker:
            if not kinds or node.kind in kinds:
                yield node

    def ancestors(self) -> Iterator["PythonNode"]:
        """
            Enclosing nodes, nearest first.

            Returns
            ----------
            Iterator[PythonNode]
                The nodes.
        """
        node: PythonNode | None = self.parent
        while node is not None:
            yield node
            node = node.parent

    def nearest(self, *kinds: str) -> "PythonNode | None":
        """
            Closest enclosing node of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds looked for.

            Returns
            ----------
            PythonNode | None
                The node, or None.
        """
        for node in self.ancestors():
            if node.kind in kinds:
                return node
        return None


class FileNode(PythonNode):
    """
        The `file` node built by `build_tree`: a `PythonNode` that also keeps the `ast` module of the whole file, so
        the code primitives reuse it instead of parsing the file again (plan 26, SPEED-01).
        (PythonNode)

        Attributes
        ----------
        module : ast.Module | None
            The module when the whole file parses, else None (the tree is then built chunk by chunk).
    """

    __slots__ = ("module",)

    def __init__(self, first: Any, last: Any, module: ast.Module | None = None) -> None:
        """
            Create the `file` node without children.

            Parameters
            ----------
            first : Any
                First token (an index while the tree is built).
            last : Any
                Last token (an index while the tree is built).
            module : ast.Module | None
                The module of the whole file, or None.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__("file", first, last)
        self.module: ast.Module | None = module


@dataclass(frozen=True, slots=True)
class ParseIssue:
    """
        A region the frontend could not analyse fully (`unit.errors`): a tokenizer error or a syntax error.
        (dataclass)

        Attributes
        ----------
        kind : str
            `token` (the fallback lexer took over) or `syntax` (a chunk became an error node).
        message : str
            Message of the `TokenError` or `SyntaxError`.
        line : int
            1-based line.
        column : int
            1-based column.
        end_line : int
            1-based line of the end.
        end_column : int
            1-based column of the end.
    """

    kind: str
    message: str
    line: int
    column: int
    end_line: int
    end_column: int


class TreeResult(NamedTuple):
    """
        What `build_tree` gives: the root, every node, the issues and the docstring tokens.
        (NamedTuple)

        Attributes
        ----------
        root : PythonNode
            The `file` node; `first` and `last` are raw token indexes until `resolve_tokens`.
        nodes : list[PythonNode]
            Every node, root included.
        issues : list[ParseIssue]
            Syntax errors, one per failed chunk (positions in the file).
        docstring_tokens : list[int]
            Raw token indexes of the string tokens of docstrings.
    """

    root: PythonNode
    nodes: list[PythonNode]
    issues: list[ParseIssue]
    docstring_tokens: list[int]


class _Locator:
    """
        Converts `ast` positions (line, UTF-8 byte column) into character offsets and raw token indexes.

        Attributes
        ----------
        text : str
            Decoded text.
        rows : Sequence[int]
            Offsets where rows start (every line, plus the empty row after a final line break).
        ascii : bool
            Whether the whole text is ASCII (byte columns are character columns).
    """

    def __init__(self, text: str, rows: Sequence[int], raw: Sequence[RawToken]) -> None:
        """
            Index the significant tokens by start and end offset.

            Parameters
            ----------
            text : str
                Decoded text.
            rows : Sequence[int]
                Row starts.
            raw : Sequence[RawToken]
                Raw tokens.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = text
        self.rows: Sequence[int] = rows
        self.ascii: bool = text.isascii()
        self._row_bytes: dict[int, bytes] = {}
        self.indexes: list[int] = [index for index, token in enumerate(raw) if token.kind not in LAYOUT_KINDS and token.end > token.start]
        self.starts: list[int] = [raw[index].start for index in self.indexes]
        self.ends: list[int] = [raw[index].end for index in self.indexes]
        self.by_start: dict[int, int] = {start: index for start, index in zip(self.starts, self.indexes)}
        self.by_end: dict[int, int] = {end: index for end, index in zip(self.ends, self.indexes)}

    def offset(self, line: int, column: int) -> int:
        """
            Character offset of an `ast` position.

            Parameters
            ----------
            line : int
                1-based line, in the file.
            column : int
                0-based UTF-8 byte column.

            Returns
            ----------
            int
                The offset, clamped to the text.
        """
        rows: Sequence[int] = self.rows
        if line < 1:
            return 0
        if line > len(rows):
            return len(self.text)
        base: int = rows[line - 1]
        if self.ascii:
            return min(base + column, len(self.text))
        data: bytes | None = self._row_bytes.get(line)
        if data is None:
            end: int = rows[line] if line < len(rows) else len(self.text)
            data = self.text[base:end].encode("utf-8", "surrogatepass")
            self._row_bytes[line] = data
        return min(base + len(data[:column].decode("utf-8", "replace")), len(self.text))

    def first_token(self, offset: int) -> int | None:
        """
            Raw index of the significant token that starts at an offset, else the one holding it, else the next one.

            Parameters
            ----------
            offset : int
                Character offset.

            Returns
            ----------
            int | None
                The index, or None without significant tokens.
        """
        found: int | None = self.by_start.get(offset)
        if found is not None or not self.indexes:
            return found
        position: int = bisect_right(self.starts, offset) - 1
        if position >= 0 and self.ends[position] > offset:
            return self.indexes[position]
        return self.indexes[min(position + 1, len(self.indexes) - 1)]

    def last_token(self, offset: int) -> int | None:
        """
            Raw index of the significant token that ends at an offset, else the last one starting before it.

            Parameters
            ----------
            offset : int
                Character offset just after the node.

            Returns
            ----------
            int | None
                The index, or None without significant tokens.
        """
        found: int | None = self.by_end.get(offset)
        if found is not None or not self.indexes:
            return found
        position: int = bisect_left(self.starts, offset) - 1
        return self.indexes[max(position, 0)]

    def slice(self, node: ast.AST, shift: int) -> str:
        """
            Source text of an `ast` node.

            Parameters
            ----------
            node : ast.AST
                The node (with positions).
            shift : int
                Lines to add to its line numbers (chunked parse).

            Returns
            ----------
            str
                The text ("" without positions).
        """
        line: Any = getattr(node, "lineno", None)
        end_line: Any = getattr(node, "end_lineno", None)
        if line is None or end_line is None:
            return ""
        return self.text[self.offset(line + shift, node.col_offset):self.offset(end_line + shift, node.end_col_offset)]


def _is_docstring(statement: ast.AST) -> bool:
    """
        Whether a statement is a string expression (the docstring when it is the first of a body).

        Parameters
        ----------
        statement : ast.AST
            The statement.

        Returns
        ----------
        bool
            True for `Expr(Constant(str))`.
    """
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)


def _constant_kind(value: Any) -> str:
    """
        Node kind of a constant: `string`, `number` or `constant` (None, booleans, bytes, Ellipsis).

        Parameters
        ----------
        value : Any
            Value of the `ast.Constant`.

        Returns
        ----------
        str
            The kind.
    """
    if isinstance(value, str):
        return "string"
    if isinstance(value, int | float | complex) and not isinstance(value, bool):
        return "number"
    return "constant"


def _class_info(cls: type) -> tuple[str, tuple[str, ...], int]:
    """
        What the builder needs to know about an `ast` class, computed once per class.

        Parameters
        ----------
        cls : type
            The class.

        Returns
        ----------
        tuple[str, tuple[str, ...], int]
            Node kind, field names, and the special handling (`SPECIAL_*`, 0 for none).
    """
    special: int = 0
    if cls is ast.Constant:
        special = SPECIAL_CONSTANT
    elif cls is ast.Name:
        special = SPECIAL_NAME
    elif cls is ast.arg:
        special = SPECIAL_ARG
    elif cls is ast.ClassDef:
        special = SPECIAL_CLASS
    elif cls in FUNCTION_CLASSES:
        special = SPECIAL_FUNCTION
    elif cls in ASYNC_CLASSES:
        special = SPECIAL_ASYNC
    return node_kind_of_class(cls.__name__), tuple(cls._fields), special


class _Builder:
    """
        Maps `ast` trees onto nodes, iteratively (deep trees do not exhaust the recursion limit).

        Attributes
        ----------
        locator : _Locator
            Positions to tokens.
        raw : Sequence[RawToken]
            Raw tokens.
        nodes : list[PythonNode]
            Every node built, in pre-order.
        docstrings : list[tuple[int, int]]
            First and last raw indexes of each docstring node.
    """

    def __init__(self, locator: _Locator, raw: Sequence[RawToken]) -> None:
        """
            Create the builder.

            Parameters
            ----------
            locator : _Locator
                Positions to tokens.
            raw : Sequence[RawToken]
                Raw tokens.

            Returns
            ----------
            None
                Nothing.
        """
        self.locator: _Locator = locator
        self.raw: Sequence[RawToken] = raw
        self.nodes: list[PythonNode] = []
        self.docstrings: list[tuple[int, int]] = []

    def add_module(self, module: ast.Module, root: PythonNode, shift: int, with_docstring: bool) -> None:
        """
            Add the statements of a parsed module (or chunk) under the root.

            Parameters
            ----------
            module : ast.Module
                The parsed module.
            root : PythonNode
                The `file` node.
            shift : int
                Lines to add to the `ast` line numbers (chunk start).
            with_docstring : bool
                Whether the first statement may be the module docstring.

            Returns
            ----------
            None
                Nothing.
        """
        docstring: ast.AST | None = module.body[0] if with_docstring and module.body and _is_docstring(module.body[0]) else None
        stack: list[tuple[ast.AST, PythonNode, str, bool]] = [(statement, root, "module", True) for statement in reversed(module.body)]
        self._walk(stack, shift, {id(docstring)} if docstring is not None else set())

    def _walk(self, stack: list[tuple[ast.AST, PythonNode, str, bool]], shift: int, docstring_ids: set[int]) -> None:
        """
            Build the nodes of a stack of (`ast` node, parent, scope, enclosing public) entries.

            Parameters
            ----------
            stack : list[tuple[ast.AST, PythonNode, str, bool]]
                Work stack (consumed).
            shift : int
                Lines to add to the `ast` line numbers.
            docstring_ids : set[int]
                `id` of the statements that are docstrings (grows while walking).

            Returns
            ----------
            None
                Nothing.
        """
        locator: _Locator = self.locator
        rows: Sequence[int] = locator.rows
        row_count: int = len(rows)
        fast: bool = locator.ascii
        size: int = len(locator.text)
        by_start: dict[int, int] = locator.by_start
        by_end: dict[int, int] = locator.by_end
        nodes: list[PythonNode] = self.nodes
        infos: dict[type, tuple[str, tuple[str, ...], int]] = CLASS_INFO
        while stack:
            item, parent, scope, public = stack.pop()
            cls: type = type(item)
            info: tuple[str, tuple[str, ...], int] | None = infos.get(cls)
            if info is None:
                info = _class_info(cls)
                infos[cls] = info
            kind, names, special = info
            first: int | None = None
            last: int | None = None
            line: Any = getattr(item, "lineno", None)
            if line is not None:
                end_line: Any = item.end_lineno
                if end_line is not None:
                    line += shift
                    end_line += shift
                    if fast and 1 <= line <= row_count and 1 <= end_line <= row_count:
                        start_offset: int = min(rows[line - 1] + item.col_offset, size)
                        end_offset: int = min(rows[end_line - 1] + item.end_col_offset, size)
                    else:
                        start_offset = locator.offset(line, item.col_offset)
                        end_offset = locator.offset(end_line, item.end_col_offset)
                    first = by_start.get(start_offset)
                    if first is None:
                        first = locator.first_token(start_offset)
                    last = by_end.get(end_offset)
                    if last is None:
                        last = locator.last_token(end_offset)
                    if first is not None and last is not None and last < first:
                        last = first
            fields: dict[str, Any] = {}
            children: list[Any] = []
            for name in names:
                value: Any = getattr(item, name, None)
                value_type: type = type(value)
                if value_type is list:
                    if value:
                        head: Any = value[0]
                        if isinstance(head, ast.AST):
                            if isinstance(head, FIELD_CLASSES):
                                fields[name] = tuple(type(entry).__name__ for entry in value)
                            else:
                                children.extend(value)
                        elif type(head) is str:
                            fields[name] = tuple(value)
                        elif head is None:
                            children.extend(value)
                elif value is None or value_type in SCALAR_SET:
                    fields[name] = value
                elif isinstance(value, ast.AST):
                    if isinstance(value, FIELD_CLASSES):
                        fields[name] = value_type.__name__
                    else:
                        children.append(value)
            child_scope: str = scope
            child_public: bool = public
            if special:
                if special == SPECIAL_CONSTANT:
                    kind = _constant_kind(item.value)
                elif special == SPECIAL_NAME:
                    fields["name"] = item.id
                elif special == SPECIAL_ARG:
                    fields["name"] = item.arg
                elif special == SPECIAL_ASYNC:
                    fields["async"] = True
                else:
                    name_text: str = item.name
                    is_public: bool = public and scope != "function" and (not name_text.startswith("_") or (name_text.startswith("__") and name_text.endswith("__")))
                    fields["async"] = cls is ast.AsyncFunctionDef
                    fields["decorators"] = tuple(locator.slice(decorator, shift) for decorator in item.decorator_list)
                    fields["is_public"] = is_public
                    fields["scope"] = scope
                    if special == SPECIAL_CLASS:
                        fields["bases"] = tuple(locator.slice(base, shift) for base in item.bases)
                        child_scope = "class"
                    else:
                        fields["is_method"] = scope == "class"
                        child_scope = "function"
                    child_public = is_public
                    if item.body and _is_docstring(item.body[0]):
                        docstring_ids.add(id(item.body[0]))
            if docstring_ids and id(item) in docstring_ids:
                kind = DOCSTRING_KIND
                if first is not None and last is not None:
                    self.docstrings.append((first, last))
            node: PythonNode = PythonNode(kind, first, last, fields, parent)
            parent.children.append(node)
            nodes.append(node)
            if children:
                stack.extend([(child, node, child_scope, child_public) for child in reversed(children) if child is not None])

    def error_node(self, root: PythonNode, start: int, stop: int, fields: dict[str, Any]) -> None:
        """
            Add an `error` node over the raw tokens of a chunk that did not parse.

            Parameters
            ----------
            root : PythonNode
                The `file` node.
            start : int
                First raw index of the chunk.
            stop : int
                Raw index just after the chunk.
            fields : dict[str, Any]
                `message`, `line`, `column`.

            Returns
            ----------
            None
                Nothing.
        """
        significant: list[int] = [index for index in range(start, stop) if self.raw[index].kind not in LAYOUT_KINDS and self.raw[index].end > self.raw[index].start]
        first: int = significant[0] if significant else start
        last: int = significant[-1] if significant else stop - 1
        node: PythonNode = PythonNode(ERROR_KIND, first, last, fields)
        node.parent = root
        root.children.append(node)
        self.nodes.append(node)

    def finish(self, root: PythonNode) -> None:
        """
            Give the nodes without `ast` positions (`arguments`, `withitem`, `match_case`, `comprehension`) the span of
            their children, drop those without children, and sort every child list in source order.

            Parameters
            ----------
            root : PythonNode
                The `file` node.

            Returns
            ----------
            None
                Nothing.
        """
        dropped: set[int] = set()
        for node in reversed(self.nodes):
            if node.first is None:
                spans: list[PythonNode] = [child for child in node.children if child.first is not None]
                if not spans:
                    dropped.add(id(node))
                    continue
                node.first = min(child.first for child in spans)
                node.last = max(child.last for child in spans)
        if dropped:
            self.nodes = [node for node in self.nodes if id(node) not in dropped]
            for node in (root, *self.nodes):
                node.children = [child for child in node.children if id(child) not in dropped]
        for node in (root, *self.nodes):
            children: list[PythonNode] = node.children
            if len(children) > 1 and any(children[index].first > children[index + 1].first for index in range(len(children) - 1)):
                children.sort(key=lambda child: (child.first, -child.last))


def chunk_starts(text: str, raw: Sequence[RawToken], rows: Sequence[int]) -> list[tuple[int, bool]]:
    """
        Raw indexes where top-level chunks start (plan 23, section 4.3): a significant token at column 0 after a line
        break that is not a closing bracket nor `else`, `elif`, `except`, `finally`, `case`; decorators stay with the
        definition below them. A start outside brackets, or on a statement keyword (which closes a broken bracket), is
        strong; a start inside brackets is weak: it is used only when the strong chunk around it does not parse.

        Parameters
        ----------
        text : str
            Decoded text.
        raw : Sequence[RawToken]
            Raw tokens.
        rows : Sequence[int]
            Row starts.

        Returns
        ----------
        list[tuple[int, bool]]
            (raw index, strong) of each start; the first one is (0, True).
    """
    starts: list[tuple[int, bool]] = [(0, True)]
    row_set: frozenset[int] = frozenset(rows)
    previous: str | None = None
    depth: int = 0
    seen: bool = False
    after_decorator: bool = False
    for index, token in enumerate(raw):
        kind: str = token.kind
        if kind == "dedent":
            continue
        if kind not in LAYOUT_KINDS and token.end > token.start:
            value: str = text[token.start:token.end]
            head: bool = token.start in row_set and previous in (None, "newline", "nl")
            if head and value not in CLOSING_BRACKETS and value not in CONTINUATION_WORDS:
                strong: bool = depth == 0 or value in STATEMENT_KEYWORDS
                if seen and not after_decorator:
                    starts.append((index, strong))
                if strong:
                    depth = 0
                    after_decorator = value == "@"
            seen = True
            if kind == "punctuator":
                if value in OPENING_BRACKETS:
                    depth += 1
                elif value in CLOSING_BRACKETS and depth:
                    depth -= 1
        previous = kind
    return starts


def _syntax_position(error: BaseException, shift: int, locator: _Locator, fallback: int) -> tuple[int, int, int, int]:
    """
        Position of a syntax error in the file.

        Parameters
        ----------
        error : BaseException
            The error (positions only on `SyntaxError`).
        shift : int
            Line shift of the chunk.
        locator : _Locator
            Row starts of the file.
        fallback : int
            Offset used without a position (the chunk start).

        Returns
        ----------
        tuple[int, int, int, int]
            1-based line, column, end line and end column.
    """
    rows: Sequence[int] = locator.rows
    if isinstance(error, SyntaxError) and error.lineno:
        line: int = min(error.lineno + shift, len(rows))
        width: int = (rows[line] if line < len(rows) else len(locator.text)) - rows[line - 1]
        column: int = min(max(error.offset or 1, 1), width + 1)
        end_line: int = min((error.end_lineno or error.lineno) + shift, len(rows))
        end_column: int = max(error.end_offset or column, 1) if end_line != line else max(error.end_offset or column, column)
        return line, column, max(end_line, line), end_column
    line = max(bisect_right(rows, fallback), 1)
    return line, fallback - rows[line - 1] + 1, line, fallback - rows[line - 1] + 1


def _message(error: BaseException) -> str:
    """
        Message of a parse failure.

        Parameters
        ----------
        error : BaseException
            The error.

        Returns
        ----------
        str
            `SyntaxError.msg`, or the type and text of another error.
    """
    if isinstance(error, SyntaxError):
        return str(error.msg)
    return f"{type(error).__name__}: {error}"


def _parse(text: str, target: tuple[int, int]) -> ast.Module | BaseException:
    """
        Parse a text, returning the error instead of raising it.

        Parameters
        ----------
        text : str
            Python text.
        target : tuple[int, int]
            `feature_version` of the parser.

        Returns
        ----------
        ast.Module | BaseException
            The module, or the error (`SyntaxError`, `RecursionError`, `MemoryError`, `ValueError`, ...).
    """
    try:
        return quiet_parse(text, feature_version=target)
    except (SyntaxError, RecursionError, MemoryError, ValueError, UnicodeError, OverflowError) as error:
        return error


def _shift(raw: Sequence[RawToken], rows: Sequence[int], start: int) -> int:
    """
        Lines before a chunk: what its `ast` line numbers are shifted by.

        Parameters
        ----------
        raw : Sequence[RawToken]
            Raw tokens.
        rows : Sequence[int]
            Row starts.
        start : int
            Raw index of the chunk start (0: the start of the file).

        Returns
        ----------
        int
            The shift.
    """
    return max(bisect_right(rows, raw[start].start) - 1, 0) if start else 0


def _parse_chunk(text: str, raw: Sequence[RawToken], rows: Sequence[int], start: int, stop: int, target: tuple[int, int]) -> ast.Module | BaseException:
    """
        Parse the text of a chunk: from the line of its first token to the start of the next chunk.

        Parameters
        ----------
        text : str
            Decoded text.
        raw : Sequence[RawToken]
            Raw tokens.
        rows : Sequence[int]
            Row starts.
        start : int
            Raw index of the chunk start (0: the start of the file).
        stop : int
            Raw index of the next chunk start (`len(raw)` for the last chunk).
        target : tuple[int, int]
            `feature_version` of the parser.

        Returns
        ----------
        ast.Module | BaseException
            The module, or the error.
    """
    begin: int = raw[start].start if start else 0
    end: int = raw[stop].start if stop < len(raw) else len(text)
    return _parse(text[begin:end], target)


def _file_span(raw: Sequence[RawToken]) -> tuple[int | None, int | None]:
    """
        First and last raw indexes of the `file` node: the first and last tokens with text.

        Parameters
        ----------
        raw : Sequence[RawToken]
            Raw tokens.

        Returns
        ----------
        tuple[int | None, int | None]
            The indexes (None, None without tokens).
    """
    if not raw:
        return None, None
    first: int = next((index for index, token in enumerate(raw) if token.end > token.start), 0)
    last: int = next((index for index in range(len(raw) - 1, -1, -1) if raw[index].end > raw[index].start), len(raw) - 1)
    return first, last


def build_tree(text: str, raw: Sequence[RawToken], rows: Sequence[int], target: tuple[int, int]) -> TreeResult:
    """
        Syntax tree of a file: the whole file when it parses, else one subtree per top-level chunk that parses and one
        `error` node per chunk that does not.

        Parameters
        ----------
        text : str
            Decoded text.
        raw : Sequence[RawToken]
            Raw tokens of the text.
        rows : Sequence[int]
            Row starts (every line, plus the empty row after a final line break).
        target : tuple[int, int]
            `feature_version` of the parser.

        Returns
        ----------
        TreeResult
            The tree, with raw token indexes as `first` and `last`.
    """
    locator: _Locator = _Locator(text, rows, raw)
    builder: _Builder = _Builder(locator, raw)
    first, last = _file_span(raw)
    root: FileNode = FileNode(first, last)
    issues: list[ParseIssue] = []
    whole: ast.Module | BaseException = _parse(text, target)
    if isinstance(whole, ast.Module):
        builder.add_module(whole, root, 0, True)
        root.module = whole
    else:
        starts: list[tuple[int, bool]] = chunk_starts(text, raw, rows)
        strong: list[int] = [index for index, is_strong in starts if is_strong]
        weak: list[int] = [index for index, is_strong in starts if not is_strong]
        whole_chunk: bool = len(starts) == 1
        for number, start in enumerate(strong):
            stop: int = strong[number + 1] if number + 1 < len(strong) else len(raw)
            parsed: ast.Module | BaseException = whole if whole_chunk else _parse_chunk(text, raw, rows, start, stop, target)
            if isinstance(parsed, ast.Module):
                builder.add_module(parsed, root, _shift(raw, rows, start), start == 0)
                continue
            inner: list[int] = [index for index in weak if start < index < stop]
            pieces: list[int] = [start, *inner, stop]
            for piece, piece_start in enumerate(pieces[:-1]):
                piece_stop: int = pieces[piece + 1]
                result: ast.Module | BaseException = parsed if not inner else _parse_chunk(text, raw, rows, piece_start, piece_stop, target)
                if isinstance(result, ast.Module):
                    builder.add_module(result, root, _shift(raw, rows, piece_start), piece_start == 0)
                    continue
                begin: int = raw[piece_start].start if piece_start else 0
                line, column, end_line, end_column = _syntax_position(result, _shift(raw, rows, piece_start), locator, begin)
                issues.append(ParseIssue("syntax", _message(result), line, column, end_line, end_column))
                builder.error_node(root, piece_start, piece_stop, {"message": _message(result), "line": line, "column": column})
        if not issues:
            line, column, end_line, end_column = _syntax_position(whole, 0, locator, 0)
            issues.append(ParseIssue("syntax", _message(whole), line, column, end_line, end_column))
    builder.finish(root)
    docstring_tokens: list[int] = [index for first, last in builder.docstrings for index in range(first, last + 1) if raw[index].kind == "string"]
    return TreeResult(root, [root, *builder.nodes], issues, docstring_tokens)


def resolve_tokens(nodes: Sequence[PythonNode], tokens: Sequence[Any]) -> None:
    """
        Replace the raw token indexes of `first` and `last` by the final tokens.

        Parameters
        ----------
        nodes : Sequence[PythonNode]
            Every node of the tree.
        tokens : Sequence[Any]
            Final tokens, same order as the raw tokens.

        Returns
        ----------
        None
            Nothing.
    """
    for node in nodes:
        if node.first is not None:
            node.first = tokens[node.first]
            node.last = tokens[node.last]
