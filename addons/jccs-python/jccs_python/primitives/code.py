"""
    Primitives of the Python addon: code family (plan 23, section 5.2). Statements, imports, comparisons, constructs,
    naming and metrics, at the SYNTAX layer, except `python:imports` `modules_only` (PYGOOGLE-I1), which reads the module
    index of the project and declares the PROJECT layer (a check of project scope). Each primitive takes an `aspect` (or a `target` for naming) that maps
    one rule file to one statement of a guide; the guides differ by arguments, never by code (PYTHON-10).

    The checks read the standard `ast` tree of the file (the frontend tree keeps no `ast` field roles) and the tokens of
    the unit for exact positions. On a file with syntax errors, the lines of the `error` nodes of the frontend tree are
    blanked before parsing, so the checks run on the healthy top-level chunks only (plan 23, section 4.3). The parsed
    view of a text is memoised (a pure function of the text and the target version): every check of a run shares it.
"""
import ast
import re
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_python.constants import (ADDON_NAME, CLOSING_BRACKETS, DEFINITION_CLASSES, DUNDER_PATTERN, EOL_PATTERN, FIRST_PARTY_HINT, FUNCTION_CLASSES,
                                   FUTURE_MODULE, INLINE_TRIVIA_KINDS, LANGUAGE, LAYOUT_KINDS, LINE_BREAK_KINDS, ORDERING_METHODS, TYPE_VAR_PATTERN)
from jccs_python.frontend import ModuleIndex, PythonUnit, first_party_names, indexed_paths, project_index, relative_package, unit_memo
from jccs_python.parsing import quiet_parse
from jccs_python.settings import PythonSettings, read_settings


__all__ = [
    "PRIMITIVES",
    "Comparisons",
    "Constructs",
    "Imports",
    "Metrics",
    "Naming",
    "Statements",
]


# Language of every primitive of this module.
LANGUAGES: tuple[str, ...] = ("python",)

# Key of the parsed view in the memo of a unit (`unit_memo`).
CODE_MEMO_KEY: str = "code"

# Key of the bindings in the memo of a parsed view (`Code.memo`).
BINDINGS_MEMO_KEY: str = "bindings"

# Opening brackets and the closing bracket of each.
BRACKETS: Mapping[str, str] = {"(": ")", "[": "]", "{": "}"}

# `ast` fields of a statement that hold a body (a list of statements).
BODY_FIELDS: tuple[str, ...] = ("body", "orelse", "finalbody")

# Nodes that open a scope of their own below a statement (their names never bind in the enclosing scope).
NESTED_SCOPE_CLASSES: tuple[type, ...] = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.ListComp, ast.SetComp,
                                          ast.DictComp, ast.GeneratorExp)

# Nodes with a signature (`args`): functions and lambdas.
CALLABLE_CLASSES: tuple[type, ...] = (*FUNCTION_CLASSES, ast.Lambda)

# Node classes that `_statement_bindings` reads (every other node binds nothing).
BINDING_NODE_TYPES: frozenset[type] = frozenset({ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor, ast.withitem, ast.NamedExpr,
                                                 ast.ExceptHandler, ast.alias, ast.Global, ast.Nonlocal})

# Text of the comparison operators of `ast.Compare`, by class name (the first token of the operator).
COMPARE_TEXTS: Mapping[str, str] = {"Eq": "==", "NotEq": "!=", "Lt": "<", "LtE": "<=", "Gt": ">", "GtE": ">=", "Is": "is", "IsNot": "is",
                                    "In": "in", "NotIn": "not"}

# Calls that end the program: a function whose last statement calls one of them never falls off its end.
EXIT_CALLS: frozenset[str] = frozenset({"sys.exit", "exit", "quit", "os._exit", "os.abort"})

# Builtin calls that build a new mutable object.
MUTABLE_CALLS: frozenset[str] = frozenset({"list", "dict", "set", "bytearray", "collections.defaultdict", "defaultdict", "collections.OrderedDict",
                                           "OrderedDict", "collections.deque", "deque", "collections.Counter", "Counter"})

# Calls whose result is immutable and harmless as a default value.
IMMUTABLE_CALLS: frozenset[str] = frozenset({"frozenset", "tuple", "int", "float", "str", "bytes", "bool", "complex", "object", "range"})

# Names that make a class an exception when one of its bases ends with them.
EXCEPTION_SUFFIXES: tuple[str, ...] = ("Exception", "Error")

# Root exception classes.
EXCEPTION_ROOTS: frozenset[str] = frozenset({"BaseException", "Exception"})

# Suffix of warning classes (exceptions that are not errors).
WARNING_SUFFIX: str = "Warning"

# Rich comparison methods (PEP 8 Programming Recommendations).
RICH_COMPARISONS: tuple[str, ...] = ("__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__")

# Methods of the logging API whose first argument is a pattern string.
LOGGING_METHODS: frozenset[str] = frozenset({"debug", "info", "warning", "warn", "error", "critical", "exception", "fatal"})

# Receivers that look like a logger (`logging`, `logger`, `log`, `self.logger`, `_LOG`...).
LOGGER_PATTERN: re.Pattern[str] = re.compile(r"(?i)(?:^|[._])(?:logging|logger|log)$")

# Calls that build a type, which may be bound to a CapWords name at any scope.
TYPE_FACTORIES: frozenset[str] = frozenset({"namedtuple", "NamedTuple", "TypedDict", "TypeVar", "ParamSpec", "TypeVarTuple", "NewType",
                                            "Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "make_dataclass", "type"})

# Calls that declare a type variable (PEP 8 Type Variable Names).
TYPE_VAR_FACTORIES: frozenset[str] = frozenset({"TypeVar"})

# Default first-party top-level names to skip when the module index is empty (none).
NO_NAMES: frozenset[str] = frozenset()

# Bases of metaclasses: their methods take `cls` first.
METACLASS_BASES: frozenset[str] = frozenset({"type", "ABCMeta", "EnumMeta", "EnumType"})

# Methods that are implicitly class methods (their first argument is the class).
IMPLICIT_CLASSMETHODS: frozenset[str] = frozenset({"__new__", "__init_subclass__", "__class_getitem__"})

# Module-level dunder functions documented by Python (PEP 562).
MODULE_DUNDER_FUNCTIONS: frozenset[str] = frozenset({"__getattr__", "__dir__"})

# Dunder names documented by Python: data model methods and attributes, module attributes (Google 3.16.1).
KNOWN_DUNDERS: frozenset[str] = frozenset({
    "__new__", "__init__", "__del__", "__repr__", "__str__", "__bytes__", "__format__", "__lt__", "__le__", "__eq__", "__ne__", "__gt__",
    "__ge__", "__hash__", "__bool__", "__getattr__", "__getattribute__", "__setattr__", "__delattr__", "__dir__", "__get__", "__set__",
    "__delete__", "__set_name__", "__slots__", "__init_subclass__", "__mro_entries__", "__class_getitem__", "__call__", "__len__",
    "__length_hint__", "__getitem__", "__setitem__", "__delitem__", "__missing__", "__iter__", "__reversed__", "__contains__", "__add__",
    "__sub__", "__mul__", "__matmul__", "__truediv__", "__floordiv__", "__mod__", "__divmod__", "__pow__", "__lshift__", "__rshift__",
    "__and__", "__xor__", "__or__", "__radd__", "__rsub__", "__rmul__", "__rmatmul__", "__rtruediv__", "__rfloordiv__", "__rmod__",
    "__rdivmod__", "__rpow__", "__rlshift__", "__rrshift__", "__rand__", "__rxor__", "__ror__", "__iadd__", "__isub__", "__imul__",
    "__imatmul__", "__itruediv__", "__ifloordiv__", "__imod__", "__ipow__", "__ilshift__", "__irshift__", "__iand__", "__ixor__", "__ior__",
    "__neg__", "__pos__", "__abs__", "__invert__", "__complex__", "__int__", "__float__", "__index__", "__round__", "__trunc__", "__floor__",
    "__ceil__", "__enter__", "__exit__", "__aenter__", "__aexit__", "__await__", "__aiter__", "__anext__", "__buffer__", "__release_buffer__",
    "__match_args__", "__instancecheck__", "__subclasscheck__", "__prepare__", "__copy__", "__deepcopy__", "__reduce__", "__reduce_ex__",
    "__getstate__", "__setstate__", "__getnewargs__", "__getnewargs_ex__", "__fspath__", "__sizeof__", "__post_init__", "__subclasshook__",
    "__all__", "__author__", "__version__", "__doc__", "__name__", "__file__", "__path__", "__package__", "__spec__", "__loader__",
    "__builtins__", "__annotations__", "__dict__", "__module__", "__qualname__", "__class__", "__weakref__", "__future__", "__main__",
    "__debug__", "__import__", "__abstractmethods__", "__orig_bases__", "__type_params__", "__dataclass_fields__",
})

# Operands of `not` whose parentheses are kept by `redundant_parens`: removing them reads as a different grouping
# (`not (a or b)`), or needs them to parse (`not (x := f())`).
NOT_GROUPED_OPERANDS: tuple[type[ast.AST], ...] = (ast.BoolOp, ast.Compare, ast.IfExp, ast.Lambda, ast.NamedExpr)

# Names written in all capital letters with underscores (constants), with an optional leading underscore.
UPPER_SNAKE_PATTERN: re.Pattern[str] = re.compile(r"_*[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_*")

# Names written in lower case with underscores.
SNAKE_CASE_PATTERN: re.Pattern[str] = re.compile(r"_*[a-z][a-z0-9]*(?:_[a-z0-9]+)*_*|_+")

# Stand-in for an unknown position in the source (no finding is located there).
NO_POSITION: tuple[int, int] = (1, 1)

# Import groups, in their usual order (`__future__`, standard library, third party, first party).
IMPORT_GROUPS: tuple[str, ...] = ("future", "stdlib", "third_party", "first_party")

# Submodules of standard library packages that `from package import name` may name (Google 2.2; no import is run).
STDLIB_SUBMODULES: frozenset[str] = frozenset({
    "os.path", "xml.etree", "xml.dom", "xml.sax", "xml.parsers", "email.mime", "email.message", "email.utils", "email.policy", "email.parser",
    "email.headerregistry", "concurrent.futures", "urllib.parse", "urllib.request", "urllib.error", "urllib.response", "urllib.robotparser",
    "http.client", "http.server", "http.cookies", "http.cookiejar", "importlib.util", "importlib.machinery", "importlib.resources",
    "importlib.metadata", "importlib.abc", "collections.abc", "json.decoder", "json.encoder", "logging.handlers", "logging.config",
    "unittest.mock", "multiprocessing.pool", "multiprocessing.managers", "multiprocessing.shared_memory", "dbm.dumb", "dbm.gnu",
    "dbm.ndbm", "sqlite3.dbapi2", "xmlrpc.client", "xmlrpc.server", "wsgiref.simple_server", "wsgiref.util", "ctypes.util", "ctypes.wintypes",
    "curses.ascii", "curses.panel", "curses.textpad", "distutils.core", "encodings.idna", "html.parser", "html.entities", "test.support",
    "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox", "asyncio.subprocess", "asyncio.events",
})


# ---------------------------------------------------------------------------
# Parsed view of a file
# ---------------------------------------------------------------------------


class Code:
    """
        Parsed view of one Python file: its `ast` module, lines and significant tokens, with position helpers. Built
        once per text (memoised) and never changed afterwards.

        Attributes
        ----------
        text : str
            Decoded text.
        lines : list[str]
            Physical lines without their line breaks.
        starts : list[int]
            Character offset of the start of each line.
        module : ast.Module | None
            The parsed module (None when nothing could be parsed).
        tokens : tuple[Any, ...]
            Every token of the unit.
        significant : list[Any]
            Tokens that are not layout (whitespace, comments, line breaks, indentation).
        offsets : list[int]
            Start offsets of the significant tokens.
        memo : dict[str, Any]
            Models derived from the view, built once and shared by every check (`bindings`, plan 26 SPEED-01).
    """

    def __init__(self, unit: PythonUnit, module: ast.Module | None) -> None:
        """
            Index a unit and its module.

            Parameters
            ----------
            unit : PythonUnit
                The unit.
            module : ast.Module | None
                Its parsed module.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = unit.source.text
        self.lines: list[str] = EOL_PATTERN.split(self.text)
        self.starts: list[int] = [0]
        for match in EOL_PATTERN.finditer(self.text):
            self.starts.append(match.end())
        self.module: ast.Module | None = module
        self.tokens: tuple[Any, ...] = tuple(unit.tokens)
        self.significant: list[Any] = [token for token in self.tokens if token.kind not in LAYOUT_KINDS and token.text]
        self.offsets: list[int] = [token.offset for token in self.significant]
        self._parents: dict[int, ast.AST] | None = None
        self._matches: dict[int, int] | None = None
        self._nodes: list[ast.AST] | None = None
        self._by_type: dict[type, list[int]] = {}
        self._by_classes: dict[tuple[type, ...], list[ast.AST]] = {}
        self._scopes: dict[int, list[ast.AST]] = {}
        self.memo: dict[str, Any] = {}

    def column(self, line: int, byte_column: int) -> int:
        """
            1-based character column of an `ast` position (UTF-8 byte column).

            Parameters
            ----------
            line : int
                1-based line.
            byte_column : int
                0-based byte column.

            Returns
            ----------
            int
                The column.
        """
        if not 1 <= line <= len(self.lines):
            return 1
        text: str = self.lines[line - 1]
        if text.isascii():
            return byte_column + 1
        return len(text.encode("utf-8", "surrogatepass")[:byte_column].decode("utf-8", "replace")) + 1

    def start(self, node: ast.AST) -> tuple[int, int]:
        """
            1-based line and column where a node starts.

            Parameters
            ----------
            node : ast.AST
                A node with positions.

            Returns
            ----------
            tuple[int, int]
                The position.
        """
        line: int | None = getattr(node, "lineno", None)
        if line is None:
            return NO_POSITION
        return line, self.column(line, node.col_offset)

    def stop(self, node: ast.AST) -> tuple[int, int]:
        """
            1-based line and column just after a node.

            Parameters
            ----------
            node : ast.AST
                A node with positions.

            Returns
            ----------
            tuple[int, int]
                The position.
        """
        line: int | None = getattr(node, "end_lineno", None)
        if line is None:
            return self.start(node)
        return line, self.column(line, node.end_col_offset or 0)

    def offset(self, position: tuple[int, int]) -> int:
        """
            Character offset of a 1-based position.

            Parameters
            ----------
            position : tuple[int, int]
                Line and column.

            Returns
            ----------
            int
                The offset.
        """
        line, column = position
        if not 1 <= line <= len(self.starts):
            return len(self.text)
        return self.starts[line - 1] + column - 1

    def segment(self, node: ast.AST) -> str:
        """
            Source text of a node.

            Parameters
            ----------
            node : ast.AST
                A node with positions.

            Returns
            ----------
            str
                The text.
        """
        return self.text[self.offset(self.start(node)):self.offset(self.stop(node))]

    def index_from(self, offset: int) -> int:
        """
            Index of the first significant token that starts at or after an offset.

            Parameters
            ----------
            offset : int
                Character offset.

            Returns
            ----------
            int
                The index (the number of tokens when there is none).
        """
        low: int = 0
        high: int = len(self.offsets)
        while low < high:
            middle: int = (low + high) // 2
            if self.offsets[middle] < offset:
                low = middle + 1
            else:
                high = middle
        return low

    def token_after(self, offset: int, texts: Iterable[str] | None = None) -> Any:
        """
            First significant token at or after an offset, optionally the first one with one of some texts.

            Parameters
            ----------
            offset : int
                Character offset.
            texts : Iterable[str] | None
                Accepted texts (None: any).

            Returns
            ----------
            Any
                The token, or None.
        """
        wanted: frozenset[str] | None = frozenset(texts) if texts is not None else None
        for index in range(self.index_from(offset), len(self.significant)):
            token: Any = self.significant[index]
            if wanted is None or token.text in wanted:
                return token
        return None

    def token_before(self, offset: int) -> Any:
        """
            Last significant token that ends at or before an offset.

            Parameters
            ----------
            offset : int
                Character offset.

            Returns
            ----------
            Any
                The token, or None.
        """
        index: int = self.index_from(offset) - 1
        while index >= 0:
            token: Any = self.significant[index]
            if token.offset + len(token.text) <= offset:
                return token
            index -= 1
        return None

    def matching(self, token: Any) -> Any:
        """
            Closing bracket of an opening bracket token.

            Parameters
            ----------
            token : Any
                An opening bracket.

            Returns
            ----------
            Any
                The closing token, or None when it is not closed.
        """
        if self._matches is None:
            matches: dict[int, int] = {}
            stack: list[int] = []
            for index, item in enumerate(self.significant):
                if item.kind != "punctuator":
                    continue
                if item.text in BRACKETS:
                    stack.append(index)
                elif item.text in CLOSING_BRACKETS and stack:
                    opening: int = stack.pop()
                    if BRACKETS[self.significant[opening].text] == item.text:
                        matches[self.significant[opening].offset] = index
            self._matches = matches
        found: int | None = self._matches.get(token.offset)
        return self.significant[found] if found is not None else None

    def name_token(self, node: ast.AST, name: str) -> tuple[int, int]:
        """
            Position of the first token holding a name, from the start of a node (the name of a `def`, `class`,
            `except ... as`, `global`...).

            Parameters
            ----------
            node : ast.AST
                The node.
            name : str
                The name.

            Returns
            ----------
            tuple[int, int]
                Line and column of the name, else the start of the node.
        """
        token: Any = self.token_after(self.offset(self.start(node)), (name,))
        if token is None or token.offset > self.offset(self.stop(node)):
            return self.start(node)
        return token.line, token.column

    def parent(self, node: ast.AST) -> ast.AST | None:
        """
            Parent of a node of the module.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            ast.AST | None
                The parent (None for the module).
        """
        if self._parents is None:
            self._index()
        assert self._parents is not None
        return self._parents.get(id(node))

    def _index(self) -> None:
        """
            Walk the module once (breadth first, as `ast.walk`) to build the parent of each node, the nodes in source
            order (stable sort of the walk order) and the positions of each node class in that order.

            Returns
            ----------
            None
                Nothing.
        """
        parents: dict[int, ast.AST] = {}
        walked: list[ast.AST] = [self.module] if self.module is not None else []
        index: int = 0
        while index < len(walked):
            item: ast.AST = walked[index]
            index += 1
            children: list[ast.AST] = child_nodes(item)
            for child in children:
                parents[id(child)] = item
            walked.extend(children)
        keys: list[tuple[int, int, int]] = [(getattr(node, "lineno", 0), getattr(node, "col_offset", 0), order) for order, node in enumerate(walked)]
        keys.sort()
        every: list[ast.AST] = [walked[key[2]] for key in keys]
        by_type: dict[type, list[int]] = {}
        for order, node in enumerate(every):
            positions: list[int] | None = by_type.get(type(node))
            if positions is None:
                by_type[type(node)] = [order]
            else:
                positions.append(order)
        self._parents = parents
        self._nodes = every
        self._by_type = by_type

    def scope(self, body: list[ast.stmt]) -> list[ast.AST]:
        """
            Nodes of a scope of the module (`walk_scope` of its statements), memoised per body list. The list is shared:
            never change it.

            Parameters
            ----------
            body : list[ast.stmt]
                Statements of the scope (a body list of the module).

            Returns
            ----------
            list[ast.AST]
                The nodes, depth first.
        """
        found: list[ast.AST] | None = self._scopes.get(id(body))
        if found is None:
            found = list(walk_scope(body))
            self._scopes[id(body)] = found
        return found

    def nodes(self, *classes: type) -> Iterator[Any]:
        """
            Every node of the module of some classes, in source order.

            Parameters
            ----------
            *classes : type
                Classes kept (none: every node).

            Returns
            ----------
            Iterator[Any]
                The nodes.
        """
        if self.module is None:
            return iter(())
        if self._nodes is None:
            self._index()
        assert self._nodes is not None
        if not classes:
            return iter(self._nodes)
        found: list[ast.AST] | None = self._by_classes.get(classes)
        if found is None:
            indexes: list[int] = []
            for kind, positions in self._by_type.items():
                if issubclass(kind, classes):
                    indexes.extend(positions)
            indexes.sort()
            every: list[ast.AST] = self._nodes
            found = [every[index] for index in indexes]
            self._by_classes[classes] = found
        return iter(found)


def _blanked(text: str, blanks: Sequence[tuple[int, int]]) -> str:
    """
        Text with the lines of some ranges emptied (line numbers are kept).

        Parameters
        ----------
        text : str
            Decoded text.
        blanks : Sequence[tuple[int, int]]
            1-based inclusive line ranges.

        Returns
        ----------
        str
            The text.
    """
    parts: list[str] = EOL_PATTERN.split(text)
    breaks: list[str] = EOL_PATTERN.findall(text)
    for first, last in blanks:
        for line in range(max(first, 1), min(last, len(parts)) + 1):
            parts[line - 1] = ""
    return "".join(part + (breaks[index] if index < len(breaks) else "") for index, part in enumerate(parts))


def _parsed(unit: PythonUnit, blanks: tuple[tuple[int, int], ...]) -> Code:
    """
        Parsed view of a unit (built once per unit: `code_of` keeps it in the memo of the unit, which dies with it).

        Parameters
        ----------
        unit : PythonUnit
            The unit.
        blanks : tuple[tuple[int, int], ...]
            Line ranges (1-based, inclusive) of its error nodes, emptied before parsing.

        Returns
        ----------
        Code
            The view.
    """
    target: tuple[int, int] = tuple(unit.target)
    whole: ast.Module | None = getattr(unit.tree, "module", None)
    if not blanks and whole is not None and target[0] == 3:
        return Code(unit, whole)
    text: str = unit.source.text
    source: str = _blanked(text, blanks) if blanks else text
    module: ast.Module | None
    try:
        module = quiet_parse(source, feature_version=target if target[0] == 3 else None)
    except (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError):
        module = None
    return Code(unit, module)


def code_of(unit: Any) -> Code | None:
    """
        Parsed view of a unit of the Python frontend: the `ast` module of the healthy top-level chunks.

        Parameters
        ----------
        unit : Any
            The unit (anything else gives None).

        Returns
        ----------
        Code | None
            The view, or None for a unit of another frontend.
    """
    if not isinstance(unit, PythonUnit):
        return None
    return unit_memo(unit, CODE_MEMO_KEY, lambda: _parsed(unit, _blanks(unit)))


def _blanks(unit: PythonUnit) -> tuple[tuple[int, int], ...]:
    """
        Line ranges of the `error` nodes of a unit: what is blanked before parsing.

        Parameters
        ----------
        unit : PythonUnit
            The unit.

        Returns
        ----------
        tuple[tuple[int, int], ...]
            1-based inclusive line ranges (empty for a file without errors).
    """
    if not unit.errors:
        return ()
    return tuple((child.line, child.end_line) for child in unit.tree.children if child.kind == "error")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def dotted(node: ast.AST | None) -> str:
    """
        Dotted name of a `Name` or of an `Attribute` chain on a name (`os.path.join`); "" for anything else.

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        str
            The name.
    """
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def last_name(node: ast.AST | None) -> str:
    """
        Last part of a dotted name, or of the callee of a call or subscript (`typing.Optional[int]` -> `Optional`).

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        str
            The name ("" when there is none).
    """
    if isinstance(node, ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def is_constant(node: ast.AST | None, *values: Any) -> bool:
    """
        Whether a node is a constant with one of some values (compared by identity for None and booleans).

        Parameters
        ----------
        node : ast.AST | None
            The expression.
        *values : Any
            Accepted values.

        Returns
        ----------
        bool
            True when it is.
    """
    return isinstance(node, ast.Constant) and any(node.value is value if value is None or isinstance(value, bool) else
                                                  (type(node.value) is type(value) and node.value == value) for value in values)


def is_call_to(node: ast.AST | None, names: Iterable[str]) -> bool:
    """
        Whether a node calls one of some dotted names.

        Parameters
        ----------
        node : ast.AST | None
            The expression.
        names : Iterable[str]
            Dotted names (`sys.exit`, `open`).

        Returns
        ----------
        bool
            True when it does.
    """
    return isinstance(node, ast.Call) and dotted(node.func) in set(names)


def is_len_call(node: ast.AST | None) -> bool:
    """
        Whether a node is `len(x)`.

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and not node.keywords


def is_string(node: ast.AST | None) -> bool:
    """
        Whether a node is a string literal or an f-string.

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str))


def walk_scope(nodes: Iterable[ast.AST]) -> Iterator[ast.AST]:
    """
        Nodes of a scope, without descending into nested functions, classes, lambdas and comprehensions (the nested
        nodes themselves are yielded).

        Parameters
        ----------
        nodes : Iterable[ast.AST]
            Statements of the scope.

        Returns
        ----------
        Iterator[ast.AST]
            The nodes, depth first.
    """
    stack: list[ast.AST] = list(nodes)
    stack.reverse()
    while stack:
        node: ast.AST = stack.pop()
        yield node
        if isinstance(node, NESTED_SCOPE_CLASSES):
            if isinstance(node, DEFINITION_CLASSES):
                stack.extend(reversed(node.decorator_list))
            if isinstance(node, CALLABLE_CLASSES):
                stack.extend(reversed([*node.args.defaults, *[item for item in node.args.kw_defaults if item is not None]]))
            continue
        children: list[ast.AST] = child_nodes(node)
        children.reverse()
        stack.extend(children)


def child_nodes(node: ast.AST) -> list[ast.AST]:
    """
        Direct children of a node, in the order of `ast.iter_child_nodes` (a new list, without its generators).

        Parameters
        ----------
        node : ast.AST
            The node.

        Returns
        ----------
        list[ast.AST]
            The children.
    """
    children: list[ast.AST] = []
    for name in node._fields:
        value: Any = getattr(node, name, None)
        if isinstance(value, ast.AST):
            children.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, ast.AST):
                    children.append(item)
    return children


def target_names(target: ast.AST) -> Iterator[ast.Name]:
    """
        Names bound by an assignment target (names, tuple and list unpacking, starred items).

        Parameters
        ----------
        target : ast.AST
            The target.

        Returns
        ----------
        Iterator[ast.Name]
            The `Name` nodes.
    """
    if isinstance(target, ast.Name):
        yield target
    elif isinstance(target, ast.Tuple | ast.List):
        for item in target.elts:
            yield from target_names(item)
    elif isinstance(target, ast.Starred):
        yield from target_names(target.value)


def is_exception_class(node: ast.ClassDef) -> bool:
    """
        Whether a class looks like an exception: a base is `Exception`, `BaseException` or ends with `Exception` or
        `Error` (warnings excluded).

        Parameters
        ----------
        node : ast.ClassDef
            The class.

        Returns
        ----------
        bool
            True when it does.
    """
    for base in node.bases:
        name: str = last_name(base)
        if name in EXCEPTION_ROOTS or name.endswith(EXCEPTION_SUFFIXES):
            return True
    return False


def has_main_guard(module: ast.Module) -> bool:
    """
        Whether a module has a top-level `if __name__ == '__main__':`.

        Parameters
        ----------
        module : ast.Module
            The module.

        Returns
        ----------
        bool
            True when it has.
    """
    for statement in module.body:
        if isinstance(statement, ast.If) and isinstance(statement.test, ast.Compare) and len(statement.test.ops) == 1:
            sides: list[ast.AST] = [statement.test.left, *statement.test.comparators]
            if any(isinstance(side, ast.Name) and side.id == "__name__" for side in sides) and any(is_constant(side, "__main__") for side in sides):
                return True
    return False


def is_test_file(path: str, patterns: Iterable[str]) -> bool:
    """
        Whether a path is a test module (`[addon:python] test_files`): a glob matches the path, one of its trailing
        parts, or its name.

        Parameters
        ----------
        path : str
            Relative POSIX path.
        patterns : Iterable[str]
            Globs.

        Returns
        ----------
        bool
            True when it is.
    """
    parts: tuple[str, ...] = PurePosixPath(path).parts
    candidates: list[str] = ["/".join(parts[index:]) for index in range(len(parts))]
    return any(fnmatchcase(candidate, pattern) for pattern in patterns for candidate in candidates)


def settings_of(run: CheckRun) -> PythonSettings:
    """
        `[addon:python]` values of the project of a run.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        PythonSettings
            The settings.
    """
    return read_settings(project_view(run).settings(ADDON_NAME))


def context_settings(context: Mapping[str, Any]) -> PythonSettings:
    """
        `[addon:python]` values of the project of a check run, read once per run (kept in its context).

        Parameters
        ----------
        context : Mapping[str, Any]
            Run and view (a dict keeps the settings).

        Returns
        ----------
        PythonSettings
            The settings.
    """
    cached: PythonSettings | None = context.get("settings")
    if cached is None:
        cached = settings_of(context["run"])
        if isinstance(context, dict):
            context["settings"] = cached
    return cached


def _project_hints(context: Mapping[str, Any]) -> Mapping[str, Any]:
    """
        Hints of the Python frontend for the project of a run (`PythonFrontend.hints`), when the view gives access to
        them.

        Parameters
        ----------
        context : Mapping[str, Any]
            Run and view.

        Returns
        ----------
        Mapping[str, Any]
            The hints (empty when the view has no project context or the pre-pass failed).
    """
    project: Any = getattr(context.get("view"), "context", None)
    language_hints: Any = getattr(project, "language_hints", None)
    hints: Any = language_hints(LANGUAGE) if callable(language_hints) else None
    return hints if isinstance(hints, Mapping) else {}


def _parties(context: Mapping[str, Any]) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """
        First-party names, third-party names and dotted module names of the project of a run, kept in the context
        (`parties`). The first-party names are those of the hints the files were analysed with; the module names come
        from the same module index (`project_index` of `indexed_paths`), so both see the same files.

        Parameters
        ----------
        context : Mapping[str, Any]
            Run and view.

        Returns
        ----------
        tuple[frozenset[str], frozenset[str], frozenset[str]]
            First-party top-level names (module index and `known_first_party`), third-party names (`known_third_party`),
            module names.
    """
    cached: Any = context.get("parties")
    if cached is None:
        settings: PythonSettings = context_settings(context)
        index: ModuleIndex = project_index(indexed_paths(context["view"].files(LANGUAGE)))
        first: Any = _project_hints(context).get(FIRST_PARTY_HINT)
        if not isinstance(first, tuple):
            first = first_party_names(index, settings.known_first_party)
        cached = (frozenset(first), frozenset(settings.known_third_party), index.modules)
        if isinstance(context, dict):
            context["parties"] = cached
    return cached


def finding(path: str, position: tuple[int, int], **values: Any) -> Finding:
    """
        A finding at a position.

        Parameters
        ----------
        path : str
            Relative path.
        position : tuple[int, int]
            1-based line and column.
        **values : Any
            Other fields of the finding (`name`, `value`, `limit`, `data`).

        Returns
        ----------
        Finding
            The finding.
    """
    return Finding(path, position[0], position[1], **values)


def token_position(token: Any) -> tuple[int, int]:
    """
        1-based position of a token.

        Parameters
        ----------
        token : Any
            The token.

        Returns
        ----------
        tuple[int, int]
            Line and column.
    """
    return token.line, token.column


class _CodePrimitive(Primitive):
    """
        Base of the primitives of this module: runs one aspect method on the parsed view of every file.
        (Primitive)

        Attributes
        ----------
        layer : Layer
            SYNTAX.
        languages : tuple[str, ...]
            `python`.
        aspects : tuple[str, ...]
            Accepted aspects (one `_<aspect>` method each).
    """

    layer = Layer.SYNTAX
    languages = LANGUAGES
    aspects: tuple[str, ...] = ()

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the aspect of the check on every file.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, in file order.
        """
        view: Any = project_view(run)
        parameters: Mapping[str, Any] = run.parameters
        selector: str = self.selector(run)
        method: Any = getattr(self, f"_{selector}")
        context: dict[str, Any] = {"run": run, "view": view}
        for source in run.files:
            code: Code | None = code_of(view.unit(source.path))
            if code is None or code.module is None:
                continue
            found: list[Finding] = list(method(code, source.path, parameters, context))
            found.sort(key=lambda item: (item.line, item.column))
            yield from found

    def selector(self, run: CheckRun) -> str:
        """
            Aspect method run by a check.

            Parameters
            ----------
            run : CheckRun
                The run.

            Returns
            ----------
            str
                The aspect.
        """
        return str(run.parameters["aspect"])


# ---------------------------------------------------------------------------
# python:statements
# ---------------------------------------------------------------------------


def _bodies(node: ast.AST) -> Iterator[list[ast.stmt]]:
    """
        Statement lists of a statement, handler or match case: body, else and finally (handlers and cases are nodes of
        their own).

        Parameters
        ----------
        node : ast.AST
            The statement.

        Returns
        ----------
        Iterator[list[ast.stmt]]
            The bodies (non-empty).
    """
    for name in BODY_FIELDS:
        value: Any = getattr(node, name, None)
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            yield value


class Statements(_CodePrimitive):
    """
        Statements and their layout: compound statements on one line, semicolons, redundant parentheses.
        (Primitive)

        Attributes
        ----------
        kind : str
            `statements`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `include_def`, `allow_simple_if`.
        data_keys : frozenset[str]
            `detail`.
        default_message : str
            Message when the check sets none.
    """

    kind = "statements"
    aspects = ("colon_compound", "multi_clause_one_line", "semicolon_compound", "semicolon", "redundant_parens")
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=aspects, description="What is checked."),
        ArgumentSpec("include_def", ArgumentType.BOOL, default=False, description="Aspect colon_compound also reports `def f(): body` on one line."),
        ArgumentSpec("allow_simple_if", ArgumentType.BOOL, default=False,
                     description="Aspect colon_compound accepts an `if` without `elif` or `else` whose body is on its line."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def _one_line_colons(self, code: Code, multi_clause_only: bool, include_def: bool = False, allow_simple_if: bool = False) -> Iterator[Any]:
        """
            Colons of clauses whose body starts on the line of the colon.

            Parameters
            ----------
            code : Code
                The file.
            multi_clause_only : bool
                Only the clauses of statements with several clauses (`if`/`else`, `try`/`except`...).
            include_def : bool
                Also function definitions.
            allow_simple_if : bool
                Skip an `if` with a single clause.

            Returns
            ----------
            Iterator[Any]
                The colon tokens.
        """
        for node in code.nodes(ast.stmt, ast.ExceptHandler, ast.match_case):
            if isinstance(node, FUNCTION_CLASSES) and not include_def:
                continue
            if multi_clause_only and not self._multi_clause(code, node):
                continue
            if allow_simple_if and isinstance(node, ast.If) and not self._multi_clause(code, node):
                continue
            for body in _bodies(node):
                if isinstance(node, ast.If) and body is node.orelse and self._is_elif(code, node):
                    continue
                colon: Any = code.token_before(code.offset(code.start(body[0])))
                if colon is not None and colon.text == ":" and colon.line == body[0].lineno:
                    yield colon

    @staticmethod
    def _is_elif(code: Code, node: ast.If) -> bool:
        """
            Whether the `else` branch of an `if` is an `elif`.

            Parameters
            ----------
            code : Code
                The file.
            node : ast.If
                The statement.

            Returns
            ----------
            bool
                True when it is.
        """
        if len(node.orelse) != 1 or not isinstance(node.orelse[0], ast.If):
            return False
        token: Any = code.token_after(code.offset(code.start(node.orelse[0])))
        return token is not None and token.text == "elif"

    def _multi_clause(self, code: Code, node: ast.AST) -> bool:
        """
            Whether a clause belongs to a statement with several clauses.

            Parameters
            ----------
            code : Code
                The file.
            node : ast.AST
                The statement or handler.

            Returns
            ----------
            bool
                True when it does.
        """
        if isinstance(node, ast.ExceptHandler):
            return True
        if isinstance(node, ast.Try | ast.TryStar):
            return True
        if isinstance(node, ast.If):
            if node.orelse:
                return True
            parent: ast.AST | None = code.parent(node)
            return isinstance(parent, ast.If) and parent.orelse == [node] and self._is_elif(code, parent)
        if isinstance(node, ast.For | ast.AsyncFor | ast.While):
            return bool(node.orelse)
        return False

    def _colon_compound(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Compound statements whose body is on the line of the header (PEP 8 E701: not `def`, unless `include_def`;
            with `allow_simple_if`, an `if` without other clauses is accepted, as Google 3.14 states).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the colon.
        """
        for colon in self._one_line_colons(code, False, bool(parameters.get("include_def")), bool(parameters.get("allow_simple_if"))):
            yield finding(path, token_position(colon), data={"detail": "multiple statements on one line (colon)"})

    def _multi_clause_one_line(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Clauses of multi-clause statements (`if`/`else`, `try`/`except`/`finally`, loops with `else`) whose body is
            on the line of the clause header.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the colon.
        """
        for colon in self._one_line_colons(code, True):
            yield finding(path, token_position(colon), data={"detail": "clause of a multi-clause statement on one line"})

    def _semicolons(self, code: Code) -> Iterator[tuple[Any, bool]]:
        """
            Semicolon tokens, and whether a statement follows each on its line.

            Parameters
            ----------
            code : Code
                The file.

            Returns
            ----------
            Iterator[tuple[Any, bool]]
                (token, followed).
        """
        tokens: tuple[Any, ...] = code.tokens
        for index, token in enumerate(tokens):
            if token.kind != "punctuator" or token.text != ";":
                continue
            following: Any = None
            for item in tokens[index + 1:]:
                if item.kind not in INLINE_TRIVIA_KINDS:
                    following = item
                    break
            yield token, following is not None and following.kind not in LINE_BREAK_KINDS and following.kind != "dedent"

    def _semicolon_compound(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Several statements on one line, separated by semicolons (PEP 8 E702; a trailing semicolon is not reported).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the semicolon.
        """
        for token, followed in self._semicolons(code):
            if followed:
                yield finding(path, token_position(token), data={"detail": "multiple statements on one line (semicolon)"})

    def _semicolon(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Every semicolon: ending a line or separating two statements (Google 3.1).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the semicolon.
        """
        for token, followed in self._semicolons(code):
            detail: str = "semicolon between two statements" if followed else "semicolon at the end of a line"
            yield finding(path, token_position(token), data={"detail": detail})

    def _wrapped(self, code: Code, node: ast.AST) -> Any:
        """
            Opening parenthesis that wraps a whole expression on one line (not a call, not a line continuation).

            Parameters
            ----------
            code : Code
                The file.
            node : ast.AST
                The expression.

            Returns
            ----------
            Any
                The opening token, or None.
        """
        opening: Any = code.token_before(code.offset(code.start(node)))
        if opening is None or opening.text != "(":
            return None
        closing: Any = code.matching(opening)
        after: Any = code.token_after(code.offset(code.stop(node)))
        if closing is None or after is None or closing.offset != after.offset or closing.line != opening.line:
            return None
        before: Any = code.token_before(opening.offset)
        if before is not None and (before.kind in ("identifier", "string") or before.text in (")", "]", "}")):
            return None
        return opening

    def _redundant_parens(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Parentheses around the condition of `if`, `elif`, `while`, around a `return` value or a `for` target or
            iterable, or around the operand of `not` in a condition, when they neither continue a line nor build a tuple
            (Google 3.3). The operand of `not` keeps its parentheses when it is a boolean operation, a comparison, a
            conditional expression, a lambda or an assignment expression (`not (a or b)`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the opening parenthesis.
        """
        candidates: list[tuple[ast.AST, str]] = []
        for node in code.nodes(ast.If, ast.While, ast.Return, ast.For, ast.AsyncFor):
            if isinstance(node, ast.If | ast.While):
                candidates.append((node.test, "condition"))
                for item in ast.walk(node.test):
                    if isinstance(item, ast.UnaryOp) and isinstance(item.op, ast.Not) and not isinstance(item.operand, NOT_GROUPED_OPERANDS):
                        candidates.append((item.operand, "operand of not"))
            elif isinstance(node, ast.Return):
                if node.value is not None and not isinstance(node.value, ast.Tuple):
                    candidates.append((node.value, "return value"))
            else:
                candidates.append((node.iter, "loop iterable"))
                if isinstance(node.target, ast.Tuple):
                    first: Any = code.token_after(code.offset(code.start(node.target)))
                    if first is not None and first.text == "(" and first.line == code.stop(node.target)[0]:
                        yield finding(path, token_position(first), data={"detail": "parentheses around the loop target"})
                else:
                    candidates.append((node.target, "loop target"))
        for expression, what in candidates:
            if isinstance(expression, ast.Tuple):
                continue
            opening: Any = self._wrapped(code, expression)
            if opening is not None:
                yield finding(path, token_position(opening), data={"detail": f"parentheses around the {what}"})


# ---------------------------------------------------------------------------
# python:imports
# ---------------------------------------------------------------------------


def import_key(node: ast.Import | ast.ImportFrom) -> str:
    """
        Full package path of an import, for sorting (`import a.b` -> `a.b`, `from .x import y` -> `.x`).

        Parameters
        ----------
        node : ast.Import | ast.ImportFrom
            The import.

        Returns
        ----------
        str
            The path.
    """
    if isinstance(node, ast.Import):
        return node.names[0].name
    return "." * node.level + (node.module or "")


# Aspects of `python:imports` that read other files of the project: their checks are of project scope.
PROJECT_ASPECTS: frozenset[str] = frozenset({"modules_only"})


class Imports(_CodePrimitive):
    """
        Imports: one per line, at the top of the file, grouped and sorted, no wildcard, no relative import, modules only,
        dunder placement.
        (Primitive)

        Attributes
        ----------
        kind : str
            `imports`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `groups`, `blank_between_groups`, `exempt_modules`, `from_imports`.
        data_keys : frozenset[str]
            `detail`, `group`, `previous`.
        default_message : str
            Message when the check sets none.
    """

    kind = "imports"
    aspects = ("one_per_line", "top_of_file", "groups", "sorted", "wildcard", "relative", "modules_only", "dunder_order")
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=aspects, description="What is checked."),
        ArgumentSpec("groups", ArgumentType.LIST, default=("stdlib", "third_party", "first_party"), item_type=ArgumentType.ENUM, choices=IMPORT_GROUPS,
                     description="Import groups in their order (`future`: the `__future__` group; without it, `__future__` is stdlib)."),
        ArgumentSpec("blank_between_groups", ArgumentType.BOOL, default=True, description="Require a blank line between two groups (aspect groups)."),
        ArgumentSpec("exempt_modules", ArgumentType.LIST, default=(), description="Modules whose names may be imported directly or several per line."),
        ArgumentSpec("from_imports", ArgumentType.BOOL, default=False, description="Aspect one_per_line also checks `from x import a, b`."),
    )
    data_keys = frozenset({"detail", "group", "previous"})
    default_message = "{code}: {detail}"

    @staticmethod
    def _top_imports(code: Code) -> list[ast.Import | ast.ImportFrom]:
        """
            Imports of the module body (not inside blocks).

            Parameters
            ----------
            code : Code
                The file.

            Returns
            ----------
            list[ast.Import | ast.ImportFrom]
                The imports, in source order.
        """
        assert code.module is not None
        return [node for node in code.module.body if isinstance(node, ast.Import | ast.ImportFrom)]

    def _one_per_line(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `import os, sys` (and, with `from_imports`, `from x import a, b` unless `x` is exempt).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the comma after the first name.
        """
        exempt: set[str] = set(parameters.get("exempt_modules") or ())
        for node in code.nodes(ast.Import, ast.ImportFrom):
            if len(node.names) < 2:
                continue
            if isinstance(node, ast.ImportFrom):
                if not parameters.get("from_imports") or (node.level == 0 and node.module in exempt):
                    continue
            comma: Any = code.token_after(code.offset(code.stop(node.names[0])), (",",))
            position: tuple[int, int] = token_position(comma) if comma is not None else code.start(node)
            yield finding(path, position, name=node.names[1].name, data={"detail": "multiple imports on one line"})

    def required_layer(self, check: Any) -> Layer:
        """
            PROJECT for the aspects that read other files of the project (`modules_only`: the module index tells a
            module from another name), so that the engine treats the check as one of project scope (the fixes count its
            findings on the whole project, plan 28 C5), else SYNTAX.

            Parameters
            ----------
            check : Any
                The check definition.

            Returns
            ----------
            Layer
                The layer.
        """
        written: Any = check.parameters.get("aspect")
        if written is not None and getattr(written, "reference", None) is not None:
            return Layer.PROJECT
        value: Any = getattr(written, "value", written)
        return Layer.PROJECT if value in PROJECT_ASPECTS else Layer.SYNTAX

    def _top_of_file(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Module-level imports after other code. Docstrings, dunder assignments and `if`, `try`, `with` blocks may come
            before imports (PEP 8 E402).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the import.
        """
        assert code.module is not None
        seen_code: bool = False
        seen_docstring: bool = False
        for statement in code.module.body:
            if isinstance(statement, ast.Import | ast.ImportFrom):
                if seen_code:
                    yield finding(path, code.start(statement), data={"detail": "module level import not at top of file"})
            elif isinstance(statement, ast.If | ast.Try | ast.TryStar | ast.With | ast.AsyncWith):
                continue
            elif self._is_dunder_assignment(statement):
                continue
            elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str | bytes):
                if seen_docstring:
                    seen_code = True
                seen_docstring = True
            else:
                seen_code = True

    @staticmethod
    def _is_dunder_assignment(statement: ast.AST) -> bool:
        """
            Whether a statement assigns a module-level dunder (`__all__ = ...`, `__version__: str = ...`).

            Parameters
            ----------
            statement : ast.AST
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

    def _classifier(self, path: str, context: Mapping[str, Any], parameters: Mapping[str, Any]) -> Any:
        """
            Function giving the group of an import.

            Parameters
            ----------
            path : str
                Path of the file (unused: relative imports are first party).
            context : Mapping[str, Any]
                Run and view.
            parameters : Mapping[str, Any]
                Check parameters.

            Returns
            ----------
            Any
                A function from an import to its group name.
        """
        first, third = self._party_names(context)
        groups: tuple[str, ...] = tuple(parameters.get("groups") or ())

        def group_of(node: ast.Import | ast.ImportFrom) -> str:
            if isinstance(node, ast.ImportFrom) and node.level:
                return "first_party"
            top: str = import_key(node).split(".")[0]
            if top == FUTURE_MODULE:
                return "future" if "future" in groups else "stdlib"
            if top in third:
                return "third_party"
            if top in first:
                return "first_party"
            if top in sys.stdlib_module_names:
                return "stdlib"
            return "third_party"

        return group_of

    @staticmethod
    def _party_names(context: Mapping[str, Any]) -> tuple[frozenset[str], frozenset[str]]:
        """
            First-party top-level names (module index of the project and `known_first_party`) and the third-party names
            of `known_third_party`.

            Parameters
            ----------
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            tuple[frozenset[str], frozenset[str]]
                First-party and third-party names.
        """
        cached: tuple[frozenset[str], frozenset[str], frozenset[str]] = _parties(context)
        return cached[0], cached[1]

    def _groups(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Module-level imports in group order, with a blank line between two groups.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the import.
        """
        assert code.module is not None
        groups: tuple[str, ...] = tuple(parameters.get("groups") or ())
        group_of: Any = self._classifier(path, context, parameters)
        order: dict[str, int] = {name: index for index, name in enumerate(groups)}
        previous: ast.AST | None = None
        previous_group: str | None = None
        highest: int = -1
        for statement in code.module.body:
            if not isinstance(statement, ast.Import | ast.ImportFrom):
                previous = statement
                previous_group = None
                continue
            group: str = group_of(statement)
            rank: int = order.get(group, order.get("stdlib", 0) if group == "future" else len(groups))
            if rank < highest:
                yield finding(path, code.start(statement), data={"detail": f"{group} import after a later group", "group": group, "previous": previous_group or ""})
            elif (parameters.get("blank_between_groups") and previous_group is not None and group != previous_group and previous is not None
                  and not self._blank_between(code, previous, statement)):
                yield finding(path, code.start(statement), data={"detail": f"no blank line between the {previous_group} and {group} imports", "group": group,
                                                                 "previous": previous_group})
            highest = max(highest, rank)
            previous = statement
            previous_group = group

    @staticmethod
    def _blank_between(code: Code, first: ast.AST, second: ast.AST) -> bool:
        """
            Whether a blank line separates two statements.

            Parameters
            ----------
            code : Code
                The file.
            first : ast.AST
                The statement above.
            second : ast.AST
                The statement below.

            Returns
            ----------
            bool
                True when one line between them is blank.
        """
        for line in range(code.stop(first)[0] + 1, code.start(second)[0]):
            if not code.lines[line - 1].strip():
                return True
        return False

    def _sorted(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Imports of one group sorted by full package path, ignoring case (Google 3.13).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the import out of order.
        """
        group_of: Any = self._classifier(path, context, parameters)
        last: dict[str, str] = {}
        for node in self._top_imports(code):
            group: str = group_of(node)
            key: str = import_key(node).casefold()
            previous: str | None = last.get(group)
            if previous is not None and key < previous:
                yield finding(path, code.start(node), name=import_key(node), data={"detail": f"import of {import_key(node)} not sorted", "group": group,
                                                                                    "previous": previous})
            else:
                last[group] = key

    def _wildcard(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `from module import *`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the import.
        """
        for node in code.nodes(ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                yield finding(path, code.start(node), name=import_key(node), data={"detail": f"wildcard import from {import_key(node)}"})

    def _relative(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Relative imports (`from . import x`, `from ..pkg import y`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the import.
        """
        for node in code.nodes(ast.ImportFrom):
            if node.level:
                yield finding(path, code.start(node), name=import_key(node), data={"detail": f"relative import {import_key(node)}"})

    def _modules_only(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `from x import y` where `y` is not a module (Google 2.2). Exact for first-party packages (module index); for
            other packages, names written in CapWords or UPPER_CASE (which cannot be modules) are reported, unless the
            package is exempt or `x.y` is a known standard library module.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the imported name.
        """
        exempt: set[str] = set(parameters.get("exempt_modules") or ())
        first, third, modules = _parties(context)
        for node in code.nodes(ast.ImportFrom):
            package: str = relative_package(path, node.level, node.module)
            if not package or package in exempt or package == FUTURE_MODULE:
                continue
            top: str = package.split(".")[0]
            first_party: bool = bool(node.level) or (top in first and top not in third)
            for alias in node.names:
                if alias.name == "*":
                    continue
                full: str = f"{package}.{alias.name}"
                if first_party and modules:
                    if full in modules:
                        continue
                    if package not in modules and not any(module.startswith(package + ".") for module in modules):
                        continue
                elif full in STDLIB_SUBMODULES or alias.name.lower() == alias.name:
                    continue
                yield finding(path, code.start(alias), name=alias.name, data={"detail": f"'{alias.name}' imported from {package} is not a module"})

    def _dunder_order(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Module-level dunder assignments after an import other than `from __future__` (PEP 8 Module Level Dunder
            Names).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the assignment.
        """
        assert code.module is not None
        imported: bool = False
        for statement in code.module.body:
            if isinstance(statement, ast.Import) or (isinstance(statement, ast.ImportFrom) and statement.module != FUTURE_MODULE):
                imported = True
            elif imported and self._is_dunder_assignment(statement):
                target: Any = statement.targets[0] if isinstance(statement, ast.Assign) else statement.target
                yield finding(path, code.start(statement), name=target.id, data={"detail": f"module level dunder {target.id} after the imports"})


# ---------------------------------------------------------------------------
# python:comparisons
# ---------------------------------------------------------------------------


class Comparisons(_CodePrimitive):
    """
        Comparisons: to singletons, of types, prefixes by slicing, sequence lengths as truth values.
        (Primitive)

        Attributes
        ----------
        kind : str
            `comparisons`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`.
        data_keys : frozenset[str]
            `detail`, `expected`.
        default_message : str
            Message when the check sets none.
    """

    kind = "comparisons"
    aspects = ("none_equality", "bool_equality", "bool_identity", "not_is", "type_equality", "len_truth", "slice_prefix")
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=aspects, description="What is checked."),
    )
    data_keys = frozenset({"detail", "expected"})
    default_message = "{code}: {detail}"

    @staticmethod
    def _pairs(code: Code) -> Iterator[tuple[ast.Compare, ast.AST, str, ast.AST]]:
        """
            Every (left, operator, right) of the comparisons of a file (chains give one pair per operator).

            Parameters
            ----------
            code : Code
                The file.

            Returns
            ----------
            Iterator[tuple[ast.Compare, ast.AST, str, ast.AST]]
                The comparison, left operand, operator class name, right operand.
        """
        for node in code.nodes(ast.Compare):
            left: ast.AST = node.left
            for operator, right in zip(node.ops, node.comparators):
                yield node, left, type(operator).__name__, right
                left = right

    @staticmethod
    def _operator(code: Code, left: ast.AST, operator: str) -> tuple[int, int]:
        """
            Position of the operator token after a left operand.

            Parameters
            ----------
            code : Code
                The file.
            left : ast.AST
                Left operand.
            operator : str
                Operator class name.

            Returns
            ----------
            tuple[int, int]
                Line and column.
        """
        token: Any = code.token_after(code.offset(code.stop(left)), (COMPARE_TEXTS[operator],))
        return token_position(token) if token is not None else code.stop(left)

    def _singleton(self, code: Code, path: str, operators: tuple[str, ...], values: tuple[Any, ...], expected: Mapping[str, str]) -> Iterator[Finding]:
        """
            Comparisons with some operators to some singletons.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            operators : tuple[str, ...]
                Operator class names.
            values : tuple[Any, ...]
                Singletons.
            expected : Mapping[str, str]
                What to write instead, per operator.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the operator.
        """
        for _node, left, operator, right in self._pairs(code):
            if operator not in operators:
                continue
            singleton: ast.AST | None = right if is_constant(right, *values) else left if is_constant(left, *values) else None
            if singleton is None:
                continue
            value: str = repr(singleton.value)
            yield finding(path, self._operator(code, left, operator), name=value,
                          data={"detail": f"comparison to {value} with {COMPARE_TEXTS[operator]}", "expected": expected[operator].format(value=value)})

    def _none_equality(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `x == None`, `x != None`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the operator.
        """
        yield from self._singleton(code, path, ("Eq", "NotEq"), (None,), {"Eq": "is None", "NotEq": "is not None"})

    def _bool_equality(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `x == True`, `x != False`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the operator.
        """
        yield from self._singleton(code, path, ("Eq", "NotEq"), (True, False), {"Eq": "the value itself", "NotEq": "the value itself"})

    def _bool_identity(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `x is True`, `x is not False`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the operator.
        """
        yield from self._singleton(code, path, ("Is", "IsNot"), (True, False), {"Is": "the value itself", "IsNot": "the value itself"})

    def _not_is(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `not x is y` instead of `x is not y` (the left operand a single word, as pycodestyle E714 reads it).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `not`.
        """
        for node in code.nodes(ast.UnaryOp):
            if not isinstance(node.op, ast.Not) or not isinstance(node.operand, ast.Compare):
                continue
            compare: ast.Compare = node.operand
            if len(compare.ops) != 1 or not isinstance(compare.ops[0], ast.Is | ast.IsNot):
                continue
            left: str = code.segment(compare.left)
            if not left or any(character in left for character in "()[]{} \t"):
                continue
            yield finding(path, code.start(node), data={"detail": "test for object identity written 'not x is y'", "expected": "x is not y"})

    def _type_equality(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `type(x) == type(y)`, `type(x) != int`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the operator.
        """
        for node, left, operator, right in self._pairs(code):
            if operator not in ("Eq", "NotEq") or sum(1 for item in (node.left, *node.comparators) if _is_slice(item)) > 1:
                continue
            if any(isinstance(side, ast.Call) and dotted(side.func) == "type" and len(side.args) == 1 for side in (left, right)):
                yield finding(path, self._operator(code, left, operator), data={"detail": "type comparison with " + COMPARE_TEXTS[operator],
                                                                                "expected": "isinstance()"})

    def _test_expressions(self, code: Code) -> Iterator[ast.AST]:
        """
            Expressions used as truth values: conditions of `if`, `while`, `assert`, conditional expressions and
            comprehension filters, and the operands of `not`, `and`, `or` inside them.

            Parameters
            ----------
            code : Code
                The file.

            Returns
            ----------
            Iterator[ast.AST]
                The expressions.
        """
        roots: list[ast.AST] = []
        for node in code.nodes(ast.If, ast.While, ast.Assert, ast.IfExp, ast.comprehension):
            if isinstance(node, ast.comprehension):
                roots.extend(node.ifs)
            else:
                roots.append(node.test)
        while roots:
            expression: ast.AST = roots.pop()
            yield expression
            if isinstance(expression, ast.BoolOp):
                roots.extend(expression.values)
            elif isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
                roots.append(expression.operand)

    def _len_truth(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `len(seq)` used as a truth value, or compared to 0 (`len(seq) == 0`, `len(seq) > 0`): empty sequences are
            false.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `len`.
        """
        seen: set[int] = set()
        for expression in self._test_expressions(code):
            if is_len_call(expression) and id(expression) not in seen:
                seen.add(id(expression))
                yield finding(path, code.start(expression), data={"detail": "len() used as a truth value", "expected": "the sequence itself"})
        for node in code.nodes(ast.Compare):
            if len(node.ops) != 1:
                continue
            operator: str = type(node.ops[0]).__name__
            left, right = node.left, node.comparators[0]
            length: ast.AST | None = None
            if is_len_call(left) and ((operator in ("Eq", "NotEq", "Gt") and is_constant(right, 0)) or (operator in ("GtE", "Lt") and is_constant(right, 1))):
                length = left
            elif is_len_call(right) and ((operator in ("Eq", "NotEq", "Lt") and is_constant(left, 0)) or (operator in ("LtE", "Gt") and is_constant(left, 1))):
                length = right
            if length is not None and id(length) not in seen:
                seen.add(id(length))
                yield finding(path, code.start(length), data={"detail": "length of a sequence compared to test emptiness", "expected": "the sequence itself"})

    def _slice_prefix(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `s[:3] == 'abc'`, `s[-3:] != suffix[...]`: prefix or suffix tests by slicing, compared to a string literal or
            sliced by the `len()` of the other operand. A comparison chain that compares two slices (`s[:1] == s[-1:] ==
            '"'`, a quoted string) is not a prefix test and is left alone (plan 37, HARDEN-24).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the sliced operand.
        """
        for node, left, operator, right in self._pairs(code):
            if operator not in ("Eq", "NotEq") or sum(1 for item in (node.left, *node.comparators) if _is_slice(item)) > 1:
                continue
            for sliced, other in ((left, right), (right, left)):
                kind: str | None = self._prefix_kind(code, sliced, other)
                if kind is not None:
                    expected: str = "str.startswith()" if kind == "prefix" else "str.endswith()"
                    yield finding(path, code.start(sliced), data={"detail": f"{kind} test by slicing", "expected": expected})
                    break

    @staticmethod
    def _prefix_kind(code: Code, sliced: ast.AST, other: ast.AST) -> str | None:
        """
            Whether an operand slices a prefix or a suffix compared to the other operand.

            Parameters
            ----------
            code : Code
                The file.
            sliced : ast.AST
                The candidate subscript.
            other : ast.AST
                The other operand.

            Returns
            ----------
            str | None
                `prefix`, `suffix` or None.
        """
        if not isinstance(sliced, ast.Subscript) or not isinstance(sliced.slice, ast.Slice) or sliced.slice.step is not None:
            return None
        lower, upper = sliced.slice.lower, sliced.slice.upper
        literal: bool = isinstance(other, ast.Constant) and isinstance(other.value, str)
        if lower is None and upper is not None:
            sized: bool = (literal and isinstance(upper, ast.Constant) and isinstance(upper.value, int)) or (
                is_len_call(upper) and code.segment(upper.args[0]) == code.segment(other))
            return "prefix" if sized else None
        if upper is None and lower is not None:
            if isinstance(lower, ast.UnaryOp) and isinstance(lower.op, ast.USub):
                operand: ast.AST = lower.operand
                sized = (literal and isinstance(operand, ast.Constant) and isinstance(operand.value, int)) or (
                    is_len_call(operand) and code.segment(operand.args[0]) == code.segment(other))
                return "suffix" if sized else None
        return None


def _is_slice(node: ast.AST) -> bool:
    """
        Whether an expression is a slice of a value (`s[:3]`, `s[-1:]`).

        Parameters
        ----------
        node : ast.AST
            The expression.

        Returns
        ----------
        bool
            True for a subscript by a slice.
    """
    return isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice)


# ---------------------------------------------------------------------------
# python:constructs
# ---------------------------------------------------------------------------


def _terminates(statements: Sequence[ast.stmt]) -> bool:
    """
        Whether control never falls off the end of a statement list (return, raise, exit calls, exhaustive branches,
        endless loops without break).

        Parameters
        ----------
        statements : Sequence[ast.stmt]
            The statements.

        Returns
        ----------
        bool
            True when the end is unreachable.
    """
    if not statements:
        return False
    last: ast.stmt = statements[-1]
    if isinstance(last, ast.Return | ast.Raise):
        return True
    if isinstance(last, ast.Expr) and is_call_to(last.value, EXIT_CALLS):
        return True
    if isinstance(last, ast.Assert) and is_constant(last.test, False):
        return True
    if isinstance(last, ast.If):
        return _terminates(last.body) and _terminates(last.orelse)
    if isinstance(last, ast.While):
        endless: bool = isinstance(last.test, ast.Constant) and bool(last.test.value)
        return endless and not any(isinstance(node, ast.Break) for node in _loop_nodes(last.body))
    if isinstance(last, ast.With | ast.AsyncWith):
        return _terminates(last.body)
    if isinstance(last, ast.Try | ast.TryStar):
        if _terminates(last.finalbody):
            return True
        main: bool = _terminates(last.orelse) if last.orelse else _terminates(last.body)
        return main and all(_terminates(handler.body) for handler in last.handlers)
    if isinstance(last, ast.Match):
        catch_all: bool = any(isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None and case.guard is None for case in last.cases)
        return catch_all and all(_terminates(case.body) for case in last.cases)
    return False


def _loop_nodes(statements: Sequence[ast.stmt]) -> Iterator[ast.AST]:
    """
        Nodes of a loop body that belong to that loop (not to nested loops, functions or classes).

        Parameters
        ----------
        statements : Sequence[ast.stmt]
            The body.

        Returns
        ----------
        Iterator[ast.AST]
            The nodes.
    """
    stack: list[ast.AST] = list(statements)
    while stack:
        node: ast.AST = stack.pop()
        yield node
        if isinstance(node, ast.For | ast.AsyncFor | ast.While):
            stack.extend(node.orelse)
            continue
        if isinstance(node, NESTED_SCOPE_CLASSES):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _is_mutable(node: ast.AST | None) -> bool:
    """
        Whether an expression builds a mutable object: list, dict or set displays and comprehensions, calls to `list()`,
        `dict()`, `set()`, `collections.defaultdict()`...

        Parameters
        ----------
        node : ast.AST | None
            The expression.

        Returns
        ----------
        bool
            True when it does.
    """
    if isinstance(node, ast.List | ast.Dict | ast.Set | ast.ListComp | ast.DictComp | ast.SetComp):
        return True
    return isinstance(node, ast.Call) and dotted(node.func) in MUTABLE_CALLS


class Constructs(_CodePrimitive):
    """
        Language constructs the guides restrict: exceptions, lambdas, defaults, returns, string building, logging,
        decorators, power features, resources, the main guard, annotations.
        (Primitive)

        Attributes
        ----------
        kind : str
            `constructs`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `names`.
        data_keys : frozenset[str]
            `detail`.
        default_message : str
            Message when the check sets none.
    """

    kind = "constructs"
    aspects = ("bare_except", "broad_except", "lambda_assignment", "mutable_default", "call_default", "base_exception", "exception_class",
               "finally_exit", "inconsistent_return", "string_concat_loop", "string_plus_format", "logging_format", "staticmethod", "power_feature",
               "dict_keys_iteration", "readlines_iteration", "open_without_with", "assert_statement", "total_ordering", "public_without_all",
               "mutable_global", "nested_function", "map_filter_lambda", "main_guard", "shebang_without_main", "implicit_optional",
               "missing_annotations")
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=aspects, description="What is checked."),
        ArgumentSpec("names", ArgumentType.LIST, default=(),
                     description="Dotted callables the aspect looks for: power_feature (`__import__`, `sys._getframe`), open_without_with (`open`)."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    # --- exceptions -------------------------------------------------------

    def _bare_except(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `except:` without an exception class.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `except`.
        """
        for handler in code.nodes(ast.ExceptHandler):
            if handler.type is None:
                yield finding(path, code.start(handler), data={"detail": "bare 'except:'"})

    def _broad_except(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Catch-all handlers (`except:`, `except Exception`, `except BaseException`) that do not re-raise.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `except`.
        """
        for handler in code.nodes(ast.ExceptHandler):
            caught: list[ast.AST] = list(handler.type.elts) if isinstance(handler.type, ast.Tuple) else [handler.type] if handler.type is not None else []
            names: list[str] = [dotted(item) for item in caught]
            broad: str | None = "bare 'except:'" if handler.type is None else next((f"'except {name}'" for name in names if name in
                                                                                    ("Exception", "BaseException", "builtins.Exception",
                                                                                     "builtins.BaseException")), None)
            if broad is None:
                continue
            if any(isinstance(node, ast.Raise) for node in walk_scope(handler.body)):
                continue
            yield finding(path, code.start(handler), data={"detail": f"catch-all {broad} without re-raising"})

    def _base_exception(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Classes deriving from `BaseException` instead of `Exception`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the base.
        """
        for node in code.nodes(ast.ClassDef):
            for base in node.bases:
                if dotted(base) in ("BaseException", "builtins.BaseException"):
                    yield finding(path, code.start(base), name=node.name, data={"detail": f"exception {node.name} derives from BaseException"})

    def _exception_class(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Exception classes: a class named `...Error` inherits from an exception class; an exception class name ends
            in `Error` and does not repeat the module name (`foo.FooError`). Warnings are not errors.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the class name.
        """
        stem: str = PurePosixPath(path).stem.replace("_", "").casefold()
        for node in code.nodes(ast.ClassDef):
            position: tuple[int, int] = code.name_token(node, node.name)
            if not node.bases and not node.keywords and node.name.endswith("Error"):
                yield finding(path, position, name=node.name, data={"detail": f"{node.name} does not inherit from an exception class"})
                continue
            if not is_exception_class(node) or node.name.endswith(WARNING_SUFFIX):
                continue
            if not node.name.endswith("Error"):
                yield finding(path, position, name=node.name, data={"detail": f"exception name {node.name} does not end in Error"})
            elif stem and len(node.name) > len("Error") and node.name.casefold().startswith(stem) and stem != "error":
                yield finding(path, position, name=node.name, data={"detail": f"exception name {node.name} repeats the module name"})

    def _assert_statement(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `assert` statements outside test files (`[addon:python] test_files`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `assert`.
        """
        if is_test_file(path, context_settings(context).test_files):
            return
        for node in code.nodes(ast.Assert):
            yield finding(path, code.start(node), data={"detail": "assert statement used outside tests"})

    def _finally_exit(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `return`, `break` or `continue` that jumps out of a `finally` block.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the statement.
        """
        for node in code.nodes(ast.Try, ast.TryStar):
            stack: list[tuple[ast.AST, bool]] = [(statement, False) for statement in node.finalbody]
            while stack:
                item, in_loop = stack.pop()
                if isinstance(item, ast.Return) or (isinstance(item, ast.Break | ast.Continue) and not in_loop):
                    word: str = type(item).__name__.lower()
                    yield finding(path, code.start(item), data={"detail": f"'{word}' inside 'finally' leaves the finally block"})
                if isinstance(item, NESTED_SCOPE_CLASSES):
                    continue
                loop: bool = in_loop or isinstance(item, ast.For | ast.AsyncFor | ast.While)
                stack.extend((child, loop if not (isinstance(item, ast.For | ast.AsyncFor | ast.While) and child in item.orelse) else in_loop)
                             for child in ast.iter_child_nodes(item))

    # --- functions ----------------------------------------------------------

    def _lambda_assignment(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            A lambda bound directly to a name (`f = lambda x: x`, `f: Callable = lambda: 0`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the statement.
        """
        for node in code.nodes(ast.Assign, ast.AnnAssign):
            targets: list[ast.AST] = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name) and isinstance(node.value, ast.Lambda):
                yield finding(path, code.start(node), name=targets[0].id, data={"detail": f"lambda assigned to {targets[0].id}"})

    @staticmethod
    def _defaults(code: Code) -> Iterator[tuple[ast.AST, ast.AST]]:
        """
            Default values of the parameters of every function and lambda.

            Parameters
            ----------
            code : Code
                The file.

            Returns
            ----------
            Iterator[tuple[ast.AST, ast.AST]]
                (function, default).
        """
        for node in code.nodes(ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda):
            for default in [*node.args.defaults, *node.args.kw_defaults]:
                if default is not None:
                    yield node, default

    def _mutable_default(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Mutable default values (`def f(a=[])`, `def f(b={})`, `def f(c=set())`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the default.
        """
        for _node, default in self._defaults(code):
            if _is_mutable(default):
                yield finding(path, code.start(default), data={"detail": f"mutable default value {code.segment(default)}"})

    def _call_default(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Default values computed by a call when the module loads (`def f(b=time.time())`), except mutable builders
            (aspect mutable_default) and immutable builtins (`frozenset()`, `tuple()`, `object()`...).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the default.
        """
        for _node, default in self._defaults(code):
            if isinstance(default, ast.Call) and not _is_mutable(default) and dotted(default.func) not in IMMUTABLE_CALLS:
                yield finding(path, code.start(default), data={"detail": f"default value computed at definition time: {code.segment(default)}"})

    def _inconsistent_return(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Functions that return a value somewhere but also use a bare `return`, or can fall off their end (PEP 8: all
            returns return an expression, or none does). Generators are skipped.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the bare return or on the function name.
        """
        for node in code.nodes(*FUNCTION_CLASSES):
            own: list[ast.AST] = code.scope(node.body)
            if any(isinstance(item, ast.Yield | ast.YieldFrom) for item in own):
                continue
            returns: list[ast.Return] = [item for item in own if isinstance(item, ast.Return)]
            if not any(item.value is not None for item in returns):
                continue
            for item in returns:
                if item.value is None:
                    yield finding(path, code.start(item), name=node.name, data={"detail": f"bare return in {node.name}, which returns a value elsewhere"})
            if not _terminates(node.body):
                yield finding(path, code.name_token(node, node.name), name=node.name,
                              data={"detail": f"{node.name} returns a value but can reach its end without a return"})

    def _staticmethod(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `@staticmethod` decorators.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the decorator name.
        """
        for node in code.nodes(*FUNCTION_CLASSES):
            for decorator in node.decorator_list:
                if dotted(decorator) in ("staticmethod", "builtins.staticmethod"):
                    yield finding(path, code.start(decorator), name=node.name, data={"detail": f"staticmethod {node.name}"})

    def _nested_function(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Functions nested in a function that close over no local value of the enclosing functions other than `self`
            and `cls` (Google 2.6: nest only to close over a value).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the nested function name.
        """
        for node in code.nodes(*FUNCTION_CLASSES):
            enclosing: list[ast.AST] = []
            parent: ast.AST | None = code.parent(node)
            while parent is not None:
                if isinstance(parent, (*FUNCTION_CLASSES, ast.Lambda)):
                    enclosing.append(parent)
                parent = code.parent(parent)
            if not enclosing:
                continue
            outer: set[str] = set()
            for function in enclosing:
                outer |= _local_names(function)
            outer -= {"self", "cls"}
            used: set[str] = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}
            own: set[str] = _local_names(node)
            if not (used - own) & outer:
                yield finding(path, code.name_token(node, node.name), name=node.name, data={"detail": f"nested function {node.name} closes over no local value"})

    # --- expressions --------------------------------------------------------

    def _string_concat_loop(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Strings accumulated with `+=` or `s = s + ...` inside a loop, where the added value or the initial value is a
            string (heuristic: no type information).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the statement.
        """
        assert code.module is not None
        scopes: list[list[ast.stmt]] = [code.module.body, *[node.body for node in code.nodes(*FUNCTION_CLASSES)]]
        for body in scopes:
            own: list[ast.AST] = code.scope(body)
            strings: set[str] = set()
            for item in own:
                if isinstance(item, ast.Assign) and is_string(item.value):
                    strings.update(name.id for target in item.targets for name in target_names(target))
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and is_string(item.value):
                    strings.add(item.target.id)
            for loop in own:
                if not isinstance(loop, ast.For | ast.AsyncFor | ast.While):
                    continue
                for item in _loop_nodes(loop.body):
                    name: str | None = None
                    if isinstance(item, ast.AugAssign) and isinstance(item.op, ast.Add) and isinstance(item.target, ast.Name):
                        if item.target.id in strings or is_string(item.value) or is_call_to(item.value, ("str",)):
                            name = item.target.id
                    elif (isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name) and isinstance(item.value, ast.BinOp)
                          and isinstance(item.value.op, ast.Add) and isinstance(item.value.left, ast.Name) and item.value.left.id == item.targets[0].id):
                        if item.targets[0].id in strings or is_string(item.value.right):
                            name = item.targets[0].id
                    if name is not None:
                        yield finding(path, code.start(item), name=name, data={"detail": f"string {name} built with + in a loop"})

    def _string_plus_format(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Strings formatted with `+`: a chain of three or more operands joined by `+` where one is a string literal or
            a `str()` call (a single `a + b` join is accepted).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the expression.
        """
        for node in code.nodes(ast.BinOp):
            if not isinstance(node.op, ast.Add):
                continue
            parent: ast.AST | None = code.parent(node)
            if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Add) and parent.left is node:
                continue
            operands: list[ast.AST] = []
            item: ast.AST = node
            while isinstance(item, ast.BinOp) and isinstance(item.op, ast.Add):
                operands.append(item.right)
                item = item.left
            operands.append(item)
            if len(operands) >= 3 and any(is_string(operand) or is_call_to(operand, ("str",)) for operand in operands):
                yield finding(path, code.start(node), data={"detail": "string formatted with the + operator"})

    def _logging_format(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Logging calls whose pattern string is already formatted: an f-string, `%` formatting, `str.format()` or `+`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the message argument.
        """
        for node in code.nodes(ast.Call):
            if not isinstance(node.func, ast.Attribute):
                continue
            method: str = node.func.attr
            receiver: str = dotted(node.func.value)
            if not receiver or LOGGER_PATTERN.search(receiver) is None:
                continue
            index: int = 1 if method == "log" else 0 if method in LOGGING_METHODS else -1
            if index < 0 or len(node.args) <= index:
                continue
            message: ast.AST = node.args[index]
            how: str | None = None
            if isinstance(message, ast.JoinedStr):
                how = "an f-string"
            elif isinstance(message, ast.BinOp) and isinstance(message.op, ast.Mod) and is_string(message.left):
                how = "% formatting"
            elif isinstance(message, ast.BinOp) and isinstance(message.op, ast.Add):
                how = "+ concatenation"
            elif isinstance(message, ast.Call) and isinstance(message.func, ast.Attribute) and message.func.attr == "format" and is_string(message.func.value):
                how = "str.format()"
            if how is not None:
                yield finding(path, code.start(message), data={"detail": f"logging message built with {how}"})

    def _power_feature(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Power features: custom metaclasses, `__del__` methods, and calls to the dotted callables of `names`
            (`__import__`, `sys._getframe`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        names: set[str] = set(parameters.get("names") or ())
        for node in code.nodes(ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Call):
            if isinstance(node, ast.ClassDef):
                for keyword in node.keywords:
                    if keyword.arg == "metaclass":
                        yield finding(path, code.start(keyword), name=node.name, data={"detail": f"custom metaclass on {node.name}"})
            elif isinstance(node, ast.Call):
                if dotted(node.func) in names:
                    yield finding(path, code.start(node), name=dotted(node.func), data={"detail": f"call to {dotted(node.func)}"})
            elif node.name == "__del__" and isinstance(code.parent(node), ast.ClassDef):
                yield finding(path, code.name_token(node, node.name), name=node.name, data={"detail": "__del__ method"})

    def _iteration_call(self, code: Code, path: str, method: str) -> Iterator[Finding]:
        """
            Loops, comprehensions and `in` tests over `x.<method>()` (no argument).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            method : str
                `keys` or `readlines`.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the call.
        """
        iterables: list[ast.AST] = []
        for node in code.nodes(ast.For, ast.AsyncFor, ast.comprehension, ast.Compare):
            if isinstance(node, ast.Compare):
                if method == "keys":
                    iterables.extend(right for operator, right in zip(node.ops, node.comparators) if isinstance(operator, ast.In | ast.NotIn))
            else:
                iterables.append(node.iter)
        for item in iterables:
            if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr == method and not item.args and not item.keywords:
                yield finding(path, code.start(item), data={"detail": f"iteration over {code.segment(item)}"})

    def _dict_keys_iteration(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `for key in adict.keys()`, `key in adict.keys()`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the call.
        """
        yield from self._iteration_call(code, path, "keys")

    def _readlines_iteration(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `for line in afile.readlines()`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the call.
        """
        yield from self._iteration_call(code, path, "readlines")

    def _map_filter_lambda(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `map(lambda ...)` and `filter(lambda ...)`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the call.
        """
        for node in code.nodes(ast.Call):
            if dotted(node.func) in ("map", "filter") and node.args and isinstance(node.args[0], ast.Lambda):
                yield finding(path, code.start(node), name=dotted(node.func), data={"detail": f"{dotted(node.func)}() with a lambda"})

    # --- classes and modules ------------------------------------------------

    def _total_ordering(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Classes that define some ordering comparison methods but not all six rich comparisons, without
            `functools.total_ordering`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the class name.
        """
        for node in code.nodes(ast.ClassDef):
            defined: set[str] = {item.name for item in node.body if isinstance(item, FUNCTION_CLASSES)}
            if not defined & ORDERING_METHODS:
                continue
            if any(last_name(decorator) == "total_ordering" for decorator in node.decorator_list):
                continue
            missing: list[str] = [name for name in RICH_COMPARISONS if name not in defined]
            if missing:
                yield finding(path, code.name_token(node, node.name), name=node.name,
                              data={"detail": f"{node.name} defines some rich comparisons but not {', '.join(missing)}"})

    def _public_without_all(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Modules with public top-level functions or classes and no `__all__` (scripts with a main guard, `__main__.py`
            and test files are skipped).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the first public definition.
        """
        assert code.module is not None
        if PurePosixPath(path).name == "__main__.py" or has_main_guard(code.module) or is_test_file(path, context_settings(context).test_files):
            return
        for node in walk_scope(code.module.body):
            targets: list[ast.AST] = (node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign | ast.AugAssign) else [])
            if any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets):
                return
        public: list[ast.AST] = [node for node in code.module.body if isinstance(node, DEFINITION_CLASSES) and not node.name.startswith("_")]
        if public:
            first: Any = public[0]
            yield finding(path, code.name_token(first, first.name), name=first.name,
                          data={"detail": f"module defines public names ({first.name}...) but no __all__"})

    def _mutable_global(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Public module-level names (not constants, not dunders) bound to a mutable object.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the name.
        """
        assert code.module is not None
        for node in walk_scope(code.module.body):
            if isinstance(node, ast.Assign):
                targets: list[ast.AST] = node.targets
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets = [node.target]
            else:
                continue
            if not _is_mutable(node.value):
                continue
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                name: str = target.id
                if name.startswith("_") or UPPER_SNAKE_PATTERN.fullmatch(name):
                    continue
                yield finding(path, code.start(target), name=name, data={"detail": f"public mutable global {name}"})

    def _main_guard(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Top-level statements that run the program (calls, loops, `with`), outside `if __name__ == '__main__':`, in
            modules that are not packages, test files or `__main__.py`. The first one is reported.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The finding, on the statement.
        """
        assert code.module is not None
        name: str = PurePosixPath(path).name
        if name in ("__init__.py", "__main__.py", "setup.py", "conftest.py") or is_test_file(path, context_settings(context).test_files):
            return
        for statement in code.module.body:
            running: bool = (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call | ast.Await)) or isinstance(
                statement, ast.For | ast.AsyncFor | ast.While | ast.With | ast.AsyncWith)
            if running:
                yield finding(path, code.start(statement), data={"detail": "top-level code runs on import; put it in main() behind a __main__ guard"})
                return

    def _shebang_without_main(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            A `#!` line in a module that is not meant to be executed (no `if __name__ == '__main__':`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The finding, on line 1.
        """
        assert code.module is not None
        if code.lines and code.lines[0].startswith("#!") and not has_main_guard(code.module):
            yield finding(path, (1, 1), data={"detail": "#! line in a module without a __main__ guard"})

    def _open_without_with(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Calls to the resource openers of `names` (`open`, `socket.socket`...) that are not the context expression of
            a `with` statement (directly or wrapped, such as `contextlib.closing(...)`), nor returned to the caller.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the call.
        """
        names: set[str] = set(parameters.get("names") or ())
        for node in code.nodes(ast.Call):
            if dotted(node.func) not in names:
                continue
            item: ast.AST = node
            managed: bool = False
            parent: ast.AST | None = code.parent(item)
            while parent is not None and not isinstance(parent, ast.stmt):
                if isinstance(parent, ast.withitem) and parent.context_expr is not None:
                    managed = True
                    break
                item, parent = parent, code.parent(parent)
            if managed or isinstance(parent, ast.Return | ast.With | ast.AsyncWith):
                continue
            yield finding(path, code.start(node), name=dotted(node.func), data={"detail": f"{dotted(node.func)}() outside a with statement"})

    # --- annotations --------------------------------------------------------

    @staticmethod
    def _accepts_none(annotation: ast.AST) -> bool:
        """
            Whether an annotation states that None is accepted (`X | None`, `Optional[X]`, `Union[X, None]`, `Any`,
            `object`, `None`), string annotations included.

            Parameters
            ----------
            annotation : ast.AST
                The annotation.

            Returns
            ----------
            bool
                True when it does.
        """
        if isinstance(annotation, ast.Constant):
            if annotation.value is None:
                return True
            if isinstance(annotation.value, str):
                try:
                    parsed: Any = quiet_parse(annotation.value, mode="eval")
                except SyntaxError:
                    return True
                return Constructs._accepts_none(parsed.body)
            return False
        if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
            return Constructs._accepts_none(annotation.left) or Constructs._accepts_none(annotation.right)
        name: str = last_name(annotation)
        if name in ("Any", "object", "Optional", "None", "NoneType"):
            return True
        if isinstance(annotation, ast.Subscript) and name == "Union":
            items: list[ast.AST] = list(annotation.slice.elts) if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
            return any(Constructs._accepts_none(item) for item in items)
        if isinstance(annotation, ast.Subscript) and name == "Annotated":
            first: ast.AST = annotation.slice.elts[0] if isinstance(annotation.slice, ast.Tuple) and annotation.slice.elts else annotation.slice
            return Constructs._accepts_none(first)
        return False

    def _implicit_optional(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Annotated parameters whose default is None and whose annotation does not accept None (`a: int = None`).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the parameter.
        """
        for node in code.nodes(*FUNCTION_CLASSES):
            arguments: ast.arguments = node.args
            positional: list[ast.arg] = [*arguments.posonlyargs, *arguments.args]
            pairs: list[tuple[ast.arg, ast.AST | None]] = [*zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults),
                                                           *zip(arguments.kwonlyargs, arguments.kw_defaults)]
            for argument, default in pairs:
                if argument.annotation is not None and is_constant(default, None) and not self._accepts_none(argument.annotation):
                    yield finding(path, code.start(argument), name=argument.arg,
                                  data={"detail": f"parameter {argument.arg} defaults to None but its type does not accept None"})

    def _missing_annotations(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Public functions and methods (module and class level) with a parameter or the return value not annotated;
            `self`, `cls` and the return of `__init__` need none.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the function name.
        """
        for node in code.nodes(*FUNCTION_CLASSES):
            if not _is_public_definition(code, node):
                continue
            arguments: ast.arguments = node.args
            items: list[ast.arg] = [*arguments.posonlyargs, *arguments.args]
            if isinstance(code.parent(node), ast.ClassDef) and items and not any(dotted(item) in ("staticmethod",) for item in node.decorator_list):
                items = items[1:]
            items += [*arguments.kwonlyargs, *([arguments.vararg] if arguments.vararg else []), *([arguments.kwarg] if arguments.kwarg else [])]
            missing: list[str] = [item.arg for item in items if item.annotation is None]
            if node.returns is None and node.name != "__init__":
                missing.append("return")
            if missing:
                yield finding(path, code.name_token(node, node.name), name=node.name, data={"detail": f"public {node.name} lacks annotations: {', '.join(missing)}"})


def _local_names(function: ast.AST) -> set[str]:
    """
        Names local to a function or lambda: its parameters and the names it binds (not `global` / `nonlocal` ones).

        Parameters
        ----------
        function : ast.AST
            The function.

        Returns
        ----------
        set[str]
            The names.
    """
    arguments: ast.arguments = function.args
    names: set[str] = {item.arg for item in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]}
    names.update(item.arg for item in (arguments.vararg, arguments.kwarg) if item is not None)
    body: list[ast.AST] = function.body if isinstance(function.body, list) else [function.body]
    declared: set[str] = set()
    for node in walk_scope(body):
        if isinstance(node, ast.Global | ast.Nonlocal):
            declared.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            names.add(node.id)
        elif isinstance(node, DEFINITION_CLASSES):
            names.add(node.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
    return names - declared


def _is_public_definition(code: Code, node: ast.AST) -> bool:
    """
        Whether a function or class is public: defined at module level or in a public class at module level, with a
        name without a leading underscore (dunders are public).

        Parameters
        ----------
        code : Code
            The file.
        node : ast.AST
            The definition.

        Returns
        ----------
        bool
            True when it is.
    """
    item: ast.AST | None = node
    while item is not None and not isinstance(item, ast.Module):
        if isinstance(item, FUNCTION_CLASSES) and item is not node:
            return False
        if isinstance(item, DEFINITION_CLASSES):
            name: str = item.name
            if name.startswith("_") and not (name.startswith("__") and name.endswith("__")):
                return False
        item = code.parent(item)
    return True


# ---------------------------------------------------------------------------
# python:naming
# ---------------------------------------------------------------------------


class Binding:
    """
        A name bound in the source: a class, a function, a parameter or a variable.

        Attributes
        ----------
        name : str
            The name.
        kind : str
            `class`, `function`, `argument` or `variable`.
        scope : str
            `module`, `class` or `function`.
        position : tuple[int, int]
            1-based line and column of the name.
        how : str
            How a variable is bound: `assign`, `augassign`, `annassign`, `for`, `with`, `except`, `import`, `walrus`,
            `global`, `comprehension`, `lambda` (for a lambda parameter), or "".
        node : ast.AST
            The definition, parameter or statement.
    """

    __slots__ = ("name", "kind", "scope", "position", "how", "node")

    def __init__(self, name: str, kind: str, scope: str, position: tuple[int, int], how: str, node: ast.AST) -> None:
        """
            Create a binding.

            Parameters
            ----------
            name : str
                The name.
            kind : str
                `class`, `function`, `argument` or `variable`.
            scope : str
                `module`, `class` or `function`.
            position : tuple[int, int]
                1-based line and column.
            how : str
                How it is bound.
            node : ast.AST
                The node.

            Returns
            ----------
            None
                Nothing.
        """
        self.name: str = name
        self.kind: str = kind
        self.scope: str = scope
        self.position: tuple[int, int] = position
        self.how: str = how
        self.node: ast.AST = node


def bindings(code: Code) -> list[Binding]:
    """
        Every binding of a file, in source order: definitions, parameters, and the variables bound in module, class and
        function scopes (comprehension targets with `how = comprehension`). Built once per view (`Code.memo`).

        Parameters
        ----------
        code : Code
            The file.

        Returns
        ----------
        list[Binding]
            The bindings (a new list each call).
    """
    found: tuple[Binding, ...] | None = code.memo.get(BINDINGS_MEMO_KEY)
    if found is None:
        found = tuple(_build_bindings(code))
        code.memo[BINDINGS_MEMO_KEY] = found
    return list(found)


def _build_bindings(code: Code) -> list[Binding]:
    """
        Every binding of a file, in source order (see `bindings`).

        Parameters
        ----------
        code : Code
            The file.

        Returns
        ----------
        list[Binding]
            The bindings.
    """
    assert code.module is not None
    found: list[Binding] = []
    scopes: list[tuple[list[ast.AST], str]] = [(code.module.body, "module")]
    while scopes:
        body, scope = scopes.pop()
        declared: set[str] = set()
        own: list[ast.AST] = code.scope(body)
        for node in own:
            if isinstance(node, ast.Global | ast.Nonlocal):
                declared.update(node.names)
        for node in own:
            if isinstance(node, DEFINITION_CLASSES):
                found.append(Binding(node.name, "class" if isinstance(node, ast.ClassDef) else "function", scope, code.name_token(node, node.name), "", node))
                if isinstance(node, ast.ClassDef):
                    scopes.append((node.body, "class"))
                else:
                    for argument in _arguments(node.args):
                        found.append(Binding(argument.arg, "argument", scope, code.start(argument), "", argument))
                    scopes.append((node.body, "function"))
            elif isinstance(node, ast.Lambda):
                for argument in _arguments(node.args):
                    found.append(Binding(argument.arg, "argument", scope, code.start(argument), "lambda", argument))
            elif isinstance(node, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
                for generator in node.generators:
                    for name in target_names(generator.target):
                        found.append(Binding(name.id, "variable", scope, code.start(name), "comprehension", generator))
            elif type(node) in BINDING_NODE_TYPES:
                found.extend(_statement_bindings(code, node, scope, declared))
    found.sort(key=lambda binding: binding.position)
    return found


def _arguments(arguments: ast.arguments) -> list[ast.arg]:
    """
        Every parameter of a signature, in order.

        Parameters
        ----------
        arguments : ast.arguments
            The signature.

        Returns
        ----------
        list[ast.arg]
            The parameters.
    """
    return [*arguments.posonlyargs, *arguments.args, *([arguments.vararg] if arguments.vararg else []), *arguments.kwonlyargs,
            *([arguments.kwarg] if arguments.kwarg else [])]


def _statement_bindings(code: Code, node: ast.AST, scope: str, declared: set[str]) -> Iterator[Binding]:
    """
        Variables bound by one node of a scope (names declared `global` or `nonlocal` are skipped, except on the
        declaration itself).

        Parameters
        ----------
        code : Code
            The file.
        node : ast.AST
            The node.
        scope : str
            `module`, `class` or `function`.
        declared : set[str]
            Names declared `global` or `nonlocal` in the scope.

        Returns
        ----------
        Iterator[Binding]
            The bindings.
    """
    targets: list[tuple[ast.AST, str]] = []
    if isinstance(node, ast.Assign):
        targets = [(target, "assign") for target in node.targets]
    elif isinstance(node, ast.AugAssign):
        targets = [(node.target, "augassign")]
    elif isinstance(node, ast.AnnAssign):
        targets = [(node.target, "annassign")]
    elif isinstance(node, ast.For | ast.AsyncFor):
        targets = [(node.target, "for")]
    elif isinstance(node, ast.withitem) and node.optional_vars is not None:
        targets = [(node.optional_vars, "with")]
    elif isinstance(node, ast.NamedExpr):
        targets = [(node.target, "walrus")]
    elif isinstance(node, ast.ExceptHandler) and node.name:
        if node.name not in declared:
            yield Binding(node.name, "variable", scope, _as_name(code, node, node.name), "except", node)
        return
    elif isinstance(node, ast.alias) and node.asname:
        yield Binding(node.asname, "variable", scope, _as_name(code, node, node.asname), "import", node)
        return
    elif isinstance(node, ast.Global | ast.Nonlocal):
        start: int = code.offset(code.start(node))
        for name in node.names:
            token: Any = code.token_after(start, (name,))
            yield Binding(name, "variable", scope, token_position(token) if token is not None else code.start(node), "global", node)
        return
    for target, how in targets:
        for name in target_names(target):
            if name.id not in declared:
                yield Binding(name.id, "variable", scope, code.start(name), how, node)


def _as_name(code: Code, node: ast.AST, name: str) -> tuple[int, int]:
    """
        Position of the name after `as` in an `except` handler or an import alias.

        Parameters
        ----------
        code : Code
            The file.
        node : ast.AST
            The handler or alias.
        name : str
            The bound name.

        Returns
        ----------
        tuple[int, int]
            Line and column.
    """
    keyword: Any = code.token_after(code.offset(code.start(node)), ("as",))
    if keyword is None:
        return code.start(node)
    token: Any = code.token_after(keyword.offset + 2, (name,))
    return token_position(token) if token is not None else code.start(node)


def _is_mixed_case(name: str) -> bool:
    """
        Whether a name is mixedCase: lower-case first letter and an upper-case letter later (`myVar`).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is.
    """
    core: str = name.strip("_")
    return bool(core) and core[0].islower() and core.lower() != core


def _is_type_binding(binding: Binding) -> bool:
    """
        Whether a variable binds a type: a call to a type factory (`namedtuple`, `TypeVar`, `NewType`...), a
        `TypeAlias` annotation, or a CapWords name bound to a subscripted or dotted type.

        Parameters
        ----------
        binding : Binding
            The binding.

        Returns
        ----------
        bool
            True when it does.
    """
    node: ast.AST = binding.node
    value: ast.AST | None = getattr(node, "value", None) if isinstance(node, ast.Assign | ast.AnnAssign) else None
    if isinstance(node, ast.AnnAssign) and last_name(node.annotation) == "TypeAlias":
        return True
    if isinstance(value, ast.Call) and last_name(value.func) in TYPE_FACTORIES:
        return True
    capwords: bool = binding.name.strip("_")[:1].isupper() and "_" not in binding.name.strip("_")
    return capwords and (isinstance(value, ast.Subscript) or (isinstance(value, ast.BinOp) and isinstance(value.op, ast.BitOr))
                         or (isinstance(value, ast.Name | ast.Attribute) and last_name(value)[:1].isupper()))


def _style_ok(name: str, style: str, constants: bool) -> bool:
    """
        Whether a name follows a style.

        Parameters
        ----------
        name : str
            The name.
        style : str
            `snake_case`, `cap_words`, `upper_snake`, `lower` or `no_mixed_case`.
        constants : bool
            Whether UPPER_CASE names are accepted too (class and global variables may be constants).

        Returns
        ----------
        bool
            True when it does.
    """
    if style == "cap_words":
        core: str = name.strip("_")
        return not core or (core[:1].isupper() and "_" not in core)
    if style == "upper_snake":
        return UPPER_SNAKE_PATTERN.fullmatch(name) is not None
    if style == "lower":
        return name.lower() == name or (constants and UPPER_SNAKE_PATTERN.fullmatch(name) is not None)
    if style == "no_mixed_case":
        return not _is_mixed_case(name)
    return SNAKE_CASE_PATTERN.fullmatch(name) is not None or (constants and UPPER_SNAKE_PATTERN.fullmatch(name) is not None)


# Expected form of each naming style, for messages.
STYLE_TEXTS: Mapping[str, str] = {"snake_case": "lower_case_with_underscores", "cap_words": "CapWords", "upper_snake": "UPPER_CASE_WITH_UNDERSCORES",
                                  "lower": "lowercase", "no_mixed_case": "not mixedCase"}


class Naming(_CodePrimitive):
    """
        Names of classes, exceptions, functions, methods, parameters, variables, constants and type variables; names to
        avoid. The `target` of the check chooses what is named.
        (Primitive)

        Attributes
        ----------
        kind : str
            `naming`.
        targets : tuple[str, ...]
            What is checked; the first is the default.
        parameters : tuple[ArgumentSpec, ...]
            `style`, `ignore_names`, `forbidden`, `allowed_single`, `suffix`, `type_suffixes`, `classmethod_decorators`,
            `staticmethod_decorators`, `method_kind`, `first_name`, `dunder_scope`.
        data_keys : frozenset[str]
            `class`, `expected`, `detail`.
        default_message : str
            Message when the check sets none.
    """

    kind = "naming"
    targets = ("class", "exception", "function", "method", "argument", "function_variable", "class_variable", "global_variable", "constant", "type_var",
               "first_argument", "dunder", "single_char", "mangled", "type_in_name")
    parameters = (
        ArgumentSpec("style", ArgumentType.ENUM, choices=tuple(STYLE_TEXTS),
                     description="Style of the names (`no_mixed_case` reports mixedCase only; not set: no style check)."),
        ArgumentSpec("ignore_names", ArgumentType.WORD_SET, default=(), description="Names never reported (compared ignoring case)."),
        ArgumentSpec("forbidden", ArgumentType.LIST, default=(), description="Target single_char: names reported where pycodestyle E741 reads them."),
        ArgumentSpec("allowed_single", ArgumentType.LIST, default=(), description="Target single_char without forbidden: one-letter names accepted."),
        ArgumentSpec("suffix", ArgumentType.STR, default="", description="Target exception: suffix every exception name ends with."),
        ArgumentSpec("type_suffixes", ArgumentType.LIST, default=("_dict", "_list", "_str", "_set", "_tuple", "_int"),
                     description="Target type_in_name: suffixes that repeat the type of a variable."),
        ArgumentSpec("classmethod_decorators", ArgumentType.LIST, default=("classmethod",), description="Decorators that make a class method."),
        ArgumentSpec("staticmethod_decorators", ArgumentType.LIST, default=("staticmethod",), description="Decorators that make a static method."),
        ArgumentSpec("method_kind", ArgumentType.ENUM, default="instance", choices=("instance", "class"),
                     description="Target first_argument: the methods checked (instance methods or class methods)."),
        ArgumentSpec("first_name", ArgumentType.STR, default="self", description="Target first_argument: expected name of the first parameter."),
        ArgumentSpec("dunder_scope", ArgumentType.ENUM, default="functions", choices=("functions", "all"),
                     description="Target dunder: functions outside classes only, or every name that is not a documented dunder."),
    )
    data_keys = frozenset({"class", "expected", "detail"})
    default_message = "{code}: {class} name '{name}' should be {expected}"

    def selector(self, run: CheckRun) -> str:
        """
            Target method run by a check.

            Parameters
            ----------
            run : CheckRun
                The run.

            Returns
            ----------
            str
                The target.
        """
        return run.selection.target or self.targets[0]

    @staticmethod
    def _ignored(name: str, parameters: Mapping[str, Any]) -> bool:
        """
            Whether a name is in `ignore_names`.

            Parameters
            ----------
            name : str
                The name.
            parameters : Mapping[str, Any]
                Check parameters.

            Returns
            ----------
            bool
                True when it is.
        """
        ignored: Any = parameters.get("ignore_names") or ()
        return name.casefold() in {str(item).casefold() for item in ignored}

    def _styled(self, path: str, items: Iterable[Binding], parameters: Mapping[str, Any], what: str, constants: bool = False) -> Iterator[Finding]:
        """
            Bindings whose name does not follow the `style` of the check.

            Parameters
            ----------
            path : str
                Path of the file.
            items : Iterable[Binding]
                The bindings.
            parameters : Mapping[str, Any]
                Check parameters.
            what : str
                What is named, for `{class}`.
            constants : bool
                Accept UPPER_CASE names too.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        style: str = str(parameters.get("style") or "")
        if not style:
            return
        for binding in items:
            if self._ignored(binding.name, parameters) or _style_ok(binding.name, style, constants):
                continue
            yield finding(path, binding.position, name=binding.name, data={"class": what, "expected": STYLE_TEXTS[style],
                                                                           "detail": f"{what} name '{binding.name}' should be {STYLE_TEXTS[style]}"})

    @staticmethod
    def _of(code: Code, kind: str, scopes: Iterable[str] = ("module", "class", "function")) -> list[Binding]:
        """
            Bindings of a kind in some scopes.

            Parameters
            ----------
            code : Code
                The file.
            kind : str
                `class`, `function`, `argument` or `variable`.
            scopes : Iterable[str]
                Accepted scopes.

            Returns
            ----------
            list[Binding]
                The bindings.
        """
        accepted: set[str] = set(scopes)
        return [binding for binding in bindings(code) if binding.kind == kind and binding.scope in accepted]

    def _class(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Class names.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        yield from self._styled(path, self._of(code, "class"), parameters, "class")

    def _exception(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Exception class names: the style, and the `suffix` (warnings excluded).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "class") if is_exception_class(binding.node)
                                and not binding.name.endswith(WARNING_SUFFIX)]
        yield from self._styled(path, items, parameters, "exception")
        suffix: str = str(parameters.get("suffix") or "")
        if suffix:
            for binding in items:
                if not binding.name.endswith(suffix) and not self._ignored(binding.name, parameters):
                    yield finding(path, binding.position, name=binding.name, data={"class": "exception", "expected": f"suffixed with {suffix}",
                                                                                   "detail": f"exception name '{binding.name}' should end with {suffix}"})

    def _function(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Function and method names.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "function") if not DUNDER_PATTERN.fullmatch(binding.name)]
        yield from self._styled(path, items, parameters, "function")

    def _method(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Method names (functions defined in a class).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "function", ("class",)) if not DUNDER_PATTERN.fullmatch(binding.name)]
        yield from self._styled(path, items, parameters, "method")

    def _argument(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Parameter names of functions and methods (not lambdas).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "argument") if binding.how != "lambda"]
        yield from self._styled(path, items, parameters, "argument")

    def _function_variable(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Variables bound in a function (types built by `namedtuple`, `TypeVar`... excepted).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "variable", ("function",)) if binding.how not in ("comprehension", "global", "import")
                                and not _is_type_binding(binding)]
        yield from self._styled(path, items, parameters, "variable in function")

    def _scope_variables(self, code: Code, path: str, parameters: Mapping[str, Any], scope: str, what: str) -> Iterator[Finding]:
        """
            Variables of the module or of a class body; UPPER_CASE constants and types are accepted.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            scope : str
                `module` or `class`.
            what : str
                What is named, for `{class}`.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        items: list[Binding] = [binding for binding in self._of(code, "variable", (scope,)) if binding.how not in ("comprehension", "global", "import")
                                and not _is_type_binding(binding) and not DUNDER_PATTERN.fullmatch(binding.name)]
        yield from self._styled(path, items, parameters, what, constants=True)

    def _class_variable(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Variables of class bodies.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        yield from self._scope_variables(code, path, parameters, "class", "variable in class scope")

    def _global_variable(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Module-level variables.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        yield from self._scope_variables(code, path, parameters, "module", "variable in global scope")

    def _constant(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Module-level constants (heuristic): a name bound once at module level, never rebound in a function, to a
            literal (number, string, bytes, boolean, tuple or frozenset of literals), whose name does not follow `style`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        every: list[Binding] = bindings(code)
        counts: dict[str, int] = {}
        for binding in every:
            if binding.kind == "variable" and binding.scope == "module":
                counts[binding.name] = counts.get(binding.name, 0) + 1
        rebound: set[str] = {binding.name for binding in every if binding.how == "global"}
        items: list[Binding] = []
        for binding in every:
            if binding.kind != "variable" or binding.scope != "module" or binding.how not in ("assign", "annassign"):
                continue
            if counts.get(binding.name) != 1 or binding.name in rebound or DUNDER_PATTERN.fullmatch(binding.name):
                continue
            node: Any = binding.node
            if not isinstance(node.value, ast.AST) or not _is_literal(node.value):
                continue
            if isinstance(node, ast.Assign) and (len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)):
                continue
            items.append(binding)
        yield from self._styled(path, items, parameters, "constant")

    def _type_var(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Type variables (`T = TypeVar('T')` and the type parameters of PEP 695): CapWords, short, optionally private,
            optionally suffixed `_co` or `_contra`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        names: list[tuple[str, tuple[int, int]]] = []
        for node in code.nodes(ast.Assign, ast.AnnAssign, ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple):
            if isinstance(node, ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple):
                names.append((node.name, code.start(node)))
                continue
            target: ast.AST = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else getattr(node, "target", None)
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Call) and last_name(node.value.func) in TYPE_VAR_FACTORIES:
                names.append((target.id, code.start(target)))
        for name, position in names:
            if self._ignored(name, parameters) or TYPE_VAR_PATTERN.fullmatch(name):
                continue
            yield finding(path, position, name=name, data={"class": "type variable", "expected": "CapWords (optional _co or _contra suffix)",
                                                           "detail": f"type variable name '{name}' should use CapWords"})

    @staticmethod
    def _method_kind(node: ast.AST, owner: ast.ClassDef, parameters: Mapping[str, Any]) -> str:
        """
            Kind of a method: `static`, `class` or `instance`.

            Parameters
            ----------
            node : ast.AST
                The method.
            owner : ast.ClassDef
                Its class.
            parameters : Mapping[str, Any]
                Check parameters (decorator lists).

            Returns
            ----------
            str
                The kind.
        """
        decorators: set[str] = {dotted(item.func if isinstance(item, ast.Call) else item) for item in node.decorator_list}
        last: set[str] = {name.rsplit(".", 1)[-1] for name in decorators}
        static: set[str] = {str(item) for item in parameters.get("staticmethod_decorators") or ()}
        classmethods: set[str] = {str(item) for item in parameters.get("classmethod_decorators") or ()}
        if decorators & static or last & static:
            return "static"
        if decorators & classmethods or last & classmethods or node.name in IMPLICIT_CLASSMETHODS:
            return "class"
        if any(last_name(base) in METACLASS_BASES for base in owner.bases):
            return "class"
        return "instance"

    def _first_argument(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            First parameter of the methods of `method_kind`: `self` for instance methods, `cls` for class methods
            (`__new__`, `__init_subclass__`, `__class_getitem__` and methods of metaclasses are class methods).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the first parameter or the method name.
        """
        wanted: str = str(parameters.get("method_kind") or "instance")
        expected: str = str(parameters.get("first_name") or "self")
        for node in code.nodes(*FUNCTION_CLASSES):
            owner: ast.AST | None = code.parent(node)
            if not isinstance(owner, ast.ClassDef) or self._ignored(node.name, parameters):
                continue
            if self._method_kind(node, owner, parameters) != wanted:
                continue
            positional: list[ast.arg] = [*node.args.posonlyargs, *node.args.args]
            if positional:
                if positional[0].arg != expected:
                    yield finding(path, code.start(positional[0]), name=positional[0].arg,
                                  data={"class": "first argument", "expected": f"'{expected}'",
                                        "detail": f"first argument of {node.name} should be named '{expected}'"})
            elif node.args.vararg is None:
                yield finding(path, code.name_token(node, node.name), name=node.name,
                              data={"class": "first argument", "expected": f"'{expected}'", "detail": f"{node.name} has no '{expected}' argument"})

    def _dunder(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Invented `__double_leading_and_trailing_underscore__` names: functions outside classes (except the
            documented module `__getattr__` and `__dir__`); with `dunder_scope = all`, also every method, class or module
            variable whose name is not a documented dunder.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        everything: bool = parameters.get("dunder_scope") == "all"
        for binding in bindings(code):
            if not DUNDER_PATTERN.fullmatch(binding.name) or len(binding.name) <= 4 or self._ignored(binding.name, parameters):
                continue
            if binding.kind == "function" and binding.scope != "class":
                if binding.scope == "module" and binding.name in MODULE_DUNDER_FUNCTIONS:
                    continue
            elif not everything or binding.kind == "argument" or binding.name in KNOWN_DUNDERS:
                continue
            yield finding(path, binding.position, name=binding.name, data={"class": binding.kind, "expected": "a name without leading and trailing __",
                                                                           "detail": f"invented dunder name '{binding.name}'"})

    def _single_char(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            One-letter names. With `forbidden`, only those names, where pycodestyle E741 reads them (the name before `=`
            or `:=`, after `for`, `as`, `global`, `nonlocal`, and parameters). Otherwise every one-letter variable or
            parameter not in `allowed_single`.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        forbidden: set[str] = {str(item) for item in parameters.get("forbidden") or ()}
        allowed: set[str] = {str(item) for item in parameters.get("allowed_single") or ()}
        for binding in bindings(code):
            if binding.kind not in ("variable", "argument") or len(binding.name) != 1 or self._ignored(binding.name, parameters):
                continue
            if forbidden:
                if binding.name not in forbidden or not _e741_position(code, binding):
                    continue
                detail: str = f"ambiguous variable name '{binding.name}'"
            else:
                if binding.name in allowed:
                    continue
                detail = f"single character name '{binding.name}'"
            yield finding(path, binding.position, name=binding.name, data={"class": "variable", "expected": "a descriptive name", "detail": detail})

    def _mangled(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Names with two leading underscores and no trailing ones (name mangling): methods, class variables and
            instance attributes (`self.__x = ...`, reported once per class).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the names.
        """
        found: list[tuple[str, tuple[int, int]]] = []
        for binding in bindings(code):
            if binding.scope == "class" and binding.kind in ("function", "variable"):
                found.append((binding.name, binding.position))
        for owner in code.nodes(ast.ClassDef):
            seen: set[str] = set()
            for node in walk_scope(owner.body):
                if isinstance(node, FUNCTION_CLASSES):
                    for item in ast.walk(node):
                        if (isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and isinstance(item.value, ast.Name)
                                and item.value.id in ("self", "cls") and item.attr not in seen):
                            seen.add(item.attr)
                            token: Any = code.token_after(code.offset(code.start(item)), (item.attr,))
                            found.append((item.attr, token_position(token) if token is not None else code.start(item)))
        for name, position in sorted(found, key=lambda item: item[1]):
            if name.startswith("__") and not name.endswith("__") and not self._ignored(name, parameters):
                yield finding(path, position, name=name, data={"class": "attribute", "expected": "a single leading underscore",
                                                               "detail": f"name '{name}' uses name mangling"})

    def _type_in_name(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Variables and parameters whose name ends with a type suffix (`id_to_name_dict`), once per name and scope.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the first binding of each name.
        """
        suffixes: tuple[str, ...] = tuple(str(item) for item in parameters.get("type_suffixes") or ())
        if not suffixes:
            return
        seen: set[tuple[str, str]] = set()
        for binding in bindings(code):
            if binding.kind not in ("variable", "argument") or self._ignored(binding.name, parameters):
                continue
            lowered: str = binding.name.lower()
            suffix: str | None = next((item for item in suffixes if lowered.endswith(item.lower()) and len(lowered) > len(item)), None)
            if suffix is None or (binding.scope, binding.name) in seen:
                continue
            seen.add((binding.scope, binding.name))
            yield finding(path, binding.position, name=binding.name, data={"class": binding.kind, "expected": "a name without its type",
                                                                           "detail": f"name '{binding.name}' includes its type ({suffix})"})


def _e741_position(code: Code, binding: Binding) -> bool:
    """
        Whether pycodestyle E741 reads a binding: the name right before `=` or `:=` (not augmented or annotated
        assignments), right after `for`, `as`, `global` or `nonlocal`, or a parameter.

        Parameters
        ----------
        code : Code
            The file.
        binding : Binding
            A one-letter variable or parameter.

        Returns
        ----------
        bool
            True when it does.
    """
    if binding.kind == "argument" or binding.how in ("except", "import"):
        return True
    offset: int = code.offset(binding.position)
    before: Any = code.token_before(offset)
    after: Any = code.token_after(offset + len(binding.name))
    if before is not None and before.text in ("for", "as", "global", "nonlocal"):
        return True
    if binding.how in ("assign", "walrus") and after is not None and after.text in ("=", ":="):
        return True
    return False


def _is_literal(node: ast.AST) -> bool:
    """
        Whether an expression is a literal constant: a number, string, bytes or boolean (possibly negated), or a tuple
        or `frozenset()` of literals.

        Parameters
        ----------
        node : ast.AST
            The expression.

        Returns
        ----------
        bool
            True when it is.
    """
    if isinstance(node, ast.Constant):
        return node.value is not None and node.value is not Ellipsis
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        return _is_literal(node.operand)
    if isinstance(node, ast.Tuple):
        return bool(node.elts) and all(_is_literal(item) for item in node.elts)
    if isinstance(node, ast.Call) and dotted(node.func) == "frozenset" and len(node.args) == 1 and not node.keywords:
        argument: ast.AST = node.args[0]
        return isinstance(argument, ast.Tuple | ast.List | ast.Set) and all(_is_literal(item) for item in argument.elts)
    return False


# ---------------------------------------------------------------------------
# python:metrics
# ---------------------------------------------------------------------------


def _statement_count(statements: Sequence[ast.stmt]) -> int:
    """
        Number of statements in a body, nested statements included (not those of nested functions and classes).

        Parameters
        ----------
        statements : Sequence[ast.stmt]
            The body.

        Returns
        ----------
        int
            The count.
    """
    return sum(1 for node in walk_scope(statements) if isinstance(node, ast.stmt))


class Metrics(_CodePrimitive):
    """
        Sizes the guides limit: comprehension clauses, lambda length, conditional expression lines, `try` body size.
        (Primitive)

        Attributes
        ----------
        kind : str
            `metrics`.
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `max`.
        data_keys : frozenset[str]
            `detail`.
        default_message : str
            Message when the check sets none.
    """

    kind = "metrics"
    aspects = ("comprehension_clauses", "lambda_length", "conditional_lines", "try_statements")
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, required=True, choices=aspects, description="What is measured."),
        ArgumentSpec("max", ArgumentType.INT, required=True, minimum=1, description="Largest accepted measure."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {value} {detail} (max {limit})"

    def _comprehension_clauses(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Comprehensions and generator expressions with more than `max` `for` clauses or more than `max` filters.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the comprehension.
        """
        limit: int = int(parameters["max"])
        for node in code.nodes(ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp):
            loops: int = len(node.generators)
            filters: int = sum(len(generator.ifs) for generator in node.generators)
            if loops > limit:
                yield finding(path, code.start(node), value=loops, limit=limit, data={"detail": "for clauses"})
            elif filters > limit:
                yield finding(path, code.start(node), value=filters, limit=limit, data={"detail": "filter expressions"})

    def _lambda_length(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Lambdas whose body is longer than `max` characters or spans several lines.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `lambda`.
        """
        limit: int = int(parameters["max"])
        for node in code.nodes(ast.Lambda):
            body: str = code.segment(node.body)
            if len(body) > limit:
                yield finding(path, code.start(node), value=len(body), limit=limit, data={"detail": "characters in its body"})
            elif code.start(node)[0] != code.stop(node)[0]:
                lines: int = code.stop(node)[0] - code.start(node)[0] + 1
                yield finding(path, code.start(node), value=lines, limit=1, data={"detail": "lines"})

    def _conditional_lines(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            Conditional expressions with a portion (true value, condition, false value) longer than `max` lines.

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on the expression.
        """
        limit: int = int(parameters["max"])
        for node in code.nodes(ast.IfExp):
            longest: int = max(code.stop(part)[0] - code.start(part)[0] + 1 for part in (node.body, node.test, node.orelse))
            if longest > limit:
                yield finding(path, code.start(node), value=longest, limit=limit, data={"detail": "lines in one portion"})

    def _try_statements(self, code: Code, path: str, parameters: Mapping[str, Any], context: Mapping[str, Any]) -> Iterator[Finding]:
        """
            `try` blocks with handlers whose body holds more than `max` statements (nested statements included).

            Parameters
            ----------
            code : Code
                The file.
            path : str
                Its path.
            parameters : Mapping[str, Any]
                Check parameters.
            context : Mapping[str, Any]
                Run and view.

            Returns
            ----------
            Iterator[Finding]
                The findings, on `try`.
        """
        limit: int = int(parameters["max"])
        for node in code.nodes(ast.Try, ast.TryStar):
            if not node.handlers:
                continue
            count: int = _statement_count(node.body)
            if count > limit:
                yield finding(path, code.start(node), value=count, limit=limit, data={"detail": "statements"})


# Primitive instances of this family, registered by `jccs_python.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Any, ...] = (Statements(), Imports(), Comparisons(), Constructs(), Naming(), Metrics())
