"""
    Scope-aware renames of the Python addon (plan 28, PY3, P-44 to P-46). `scopes_of` reads the scopes of a module from
    its `ast` (module, functions and lambdas, classes, comprehensions), the names each one binds or declares `global` or
    `nonlocal`, and the position of every occurrence of a name; `resolve` gives the scope a name of a scope refers to,
    as Python resolves it (class bodies are skipped by the scopes nested in them).

    `plan_rename` plans a rename in one file: the edits that rename one binding and every occurrence that refers to it,
    or None when it must refuse (dynamic name access, `global` or `nonlocal` of a local, a bare `import`, a collision
    with a name of the region, a keyword or a builtin, a name another module can see). The fixers also refuse a new
    name whose collision key (`collision_key`: lower case, no underscores) another name of the file shares (plan 37,
    HARDEN-01), and a public name of a package (`public_name`) or a keyword parameter of its public functions and
    methods (`public_parameter`) unless `[jccs] rename_public` is on (HARDEN-02). A public module-level name is
    renamed across the project by `jccs_python.fixers.symbols` (plan 28, P-47), as one multi-file fix. The fixers
    `rename_local` and `rename_symbol` prove each edit, file by file, with the alpha proof (`alpha_proof`): the new
    tree, with the new name mapped back to the old one, is the old tree, and the old name is no longer bound where it
    was.
"""
import ast
import builtins
import keyword
import posixpath
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.naming import convert_case
from jccs_python.constants import BINDING_ROLES, DUNDER_PATTERN, LANGUAGE, PACKAGE_STEM, RENAME_PUBLIC_PARAMETER, TYPE_VAR_PATTERN
from jccs_python.fixers.code import char_offset, node_span, text_layout
from jccs_python.fixers.layout import file_layout
from jccs_python.fixers.proofs import parse
from jccs_python.primitives.code import _style_ok
from jccs_python.primitives.layout import FileLayout


__all__ = [
    "ALPHA_PROOF",
    "RENAME_FIXERS",
    "Occurrence",
    "RenameLocal",
    "RenamePlan",
    "RenameSymbol",
    "Scope",
    "Scopes",
    "alpha_proof",
    "collision_key",
    "key_collision",
    "plan_rename",
    "public_name",
    "public_parameter",
    "resolve",
    "scopes_of",
]


# Name of the proof of the rename fixers (`Fixer.proofs`): the trees are equal once the new name is mapped back.
ALPHA_PROOF: str = "alpha"

# Names whose use reads or writes the variables of a scope by name: a rename is refused in a scope that uses one.
DYNAMIC_NAMES: frozenset[str] = frozenset({"locals", "vars", "eval", "exec", "globals"})

# Builtin names: a rename never writes one (it would shadow the builtin).
BUILTIN_NAMES: frozenset[str] = frozenset(dir(builtins))

# Naming style of the `python:naming` checks, as the case converter writes it (plan 28, C7).
STYLE_CASES: Mapping[str, str] = {"lower": "snake_case", "snake_case": "snake_case", "no_mixed_case": "snake_case", "cap_words": "cap_words",
                                  "upper_snake": "upper_snake"}

# Decorators that keep the signature of a method (its keyword arguments can still be renamed).
PLAIN_DECORATORS: frozenset[str] = frozenset({"staticmethod", "classmethod"})

# Suffix of exception class names (PEP 8 N818, Google 3.16.4).
ERROR_SUFFIX: str = "Error"

# Functions that build a type variable from its name (`T = TypeVar("T")`).
TYPE_VAR_FACTORIES: frozenset[str] = frozenset({"TypeVar", "ParamSpec", "TypeVarTuple"})


@dataclass(frozen=True, slots=True)
class Occurrence:
    """
        One occurrence of a name in a scope.
        (dataclass)

        Attributes
        ----------
        name : str
            The name.
        offset : int
            Character offset of the identifier.
        role : str
            `load`, `store` (assignment, `del`, walrus), `arg`, `def` (function or class name), `except`, `alias`
            (`import x as name`), `import` (a bare `import name`), `match`, `global`, `nonlocal`.
    """

    name: str
    offset: int
    role: str


@dataclass(eq=False)
class Scope:
    """
        One scope of a module.
        (dataclass)

        Attributes
        ----------
        node : ast.AST
            The module, function, lambda, class or comprehension.
        kind : str
            `module`, `function`, `class` or `comprehension`.
        parent : Scope | None
            The enclosing scope.
        children : list[Scope]
            The scopes defined in it, in source order.
        bound : set[str]
            Names bound in it.
        declared_global : set[str]
            Names declared `global` in it.
        declared_nonlocal : set[str]
            Names declared `nonlocal` in it.
        occurrences : list[Occurrence]
            Occurrences of names that this scope resolves.
        index : int
            Rank of the scope in the module, in creation order (the same in a renamed text).
    """

    node: ast.AST
    kind: str
    parent: "Scope | None"
    children: list["Scope"] = field(default_factory=list)
    bound: set[str] = field(default_factory=set)
    declared_global: set[str] = field(default_factory=set)
    declared_nonlocal: set[str] = field(default_factory=set)
    occurrences: list[Occurrence] = field(default_factory=list)
    index: int = 0

    def descendants(self) -> Iterator["Scope"]:
        """
            This scope and every scope nested in it.

            Returns
            ----------
            Iterator[Scope]
                The scopes, depth first.
        """
        yield self
        for child in self.children:
            yield from child.descendants()


@dataclass(frozen=True, slots=True)
class Attribute:
    """
        One attribute access `value.attr` of a module.
        (dataclass)

        Attributes
        ----------
        node : ast.Attribute
            The access.
        offset : int
            Character offset of the attribute name.
        scope : Scope
            The scope the value is evaluated in.
    """

    node: ast.Attribute
    offset: int
    scope: Scope


@dataclass(frozen=True, slots=True)
class Keyword:
    """
        One keyword argument `name=value` of a call.
        (dataclass)

        Attributes
        ----------
        call : ast.Call
            The call.
        name : str
            The keyword.
        offset : int
            Character offset of the keyword.
        scope : Scope
            The scope of the call.
    """

    call: ast.Call
    name: str
    offset: int
    scope: Scope


@dataclass
class Scopes:
    """
        The scopes of a module with the facts a rename needs.
        (dataclass)

        Attributes
        ----------
        module : Scope
            The module scope.
        all : list[Scope]
            Every scope, in creation order.
        attributes : list[Attribute]
            Every attribute access.
        keywords : list[Keyword]
            Every keyword argument of a call.
        strings : set[str]
            Values of the string constants.
        unsupported : bool
            The module holds what the resolver does not model (type parameters, `type` aliases, `from m import *`).
    """

    module: Scope
    all: list[Scope] = field(default_factory=list)
    attributes: list[Attribute] = field(default_factory=list)
    keywords: list[Keyword] = field(default_factory=list)
    strings: set[str] = field(default_factory=set)
    unsupported: bool = False

    def scope_of(self, node: ast.AST) -> Scope | None:
        """
            Scope created by a node.

            Parameters
            ----------
            node : ast.AST
                A module, function, lambda, class or comprehension.

            Returns
            ----------
            Scope | None
                Its scope.
        """
        return next((scope for scope in self.all if scope.node is node), None)


class _Builder:
    """
        Builds the scopes of a module (see `scopes_of`).

        Attributes
        ----------
        layout : FileLayout
            The file.
        result : Scopes
            What is built.
    """

    def __init__(self, layout: FileLayout, tree: ast.Module) -> None:
        """
            Start a builder with the module scope.

            Parameters
            ----------
            layout : FileLayout
                The file.
            tree : ast.Module
                Its tree.

            Returns
            ----------
            None
                Nothing.
        """
        self.layout: FileLayout = layout
        module: Scope = Scope(tree, "module", None, index=0)
        self.result: Scopes = Scopes(module, [module])

    def _new(self, node: ast.AST, kind: str, parent: Scope) -> Scope:
        """
            A new scope nested in another.

            Parameters
            ----------
            node : ast.AST
                The node creating it.
            kind : str
                Its kind.
            parent : Scope
                The enclosing scope.

            Returns
            ----------
            Scope
                The scope.
        """
        scope: Scope = Scope(node, kind, parent, index=len(self.result.all))
        self.result.all.append(scope)
        parent.children.append(scope)
        return scope

    def offset(self, node: ast.AST) -> int:
        """
            Character offset of the start of a node.

            Parameters
            ----------
            node : ast.AST
                The node.

            Returns
            ----------
            int
                The offset.
        """
        return char_offset(self.layout, node.lineno, node.col_offset)

    def token(self, name: str, start: int, end: int, last: bool = False) -> int | None:
        """
            Offset of an identifier token of a span.

            Parameters
            ----------
            name : str
                Its text.
            start : int
                First offset of the span.
            end : int
                Offset just after the span.
            last : bool
                Take the last one instead of the first.

            Returns
            ----------
            int | None
                The offset, or None.
        """
        found: int | None = None
        for token in self.layout.tokens:
            if token.offset >= end:
                break
            if token.offset >= start and token.text == name and token.kind in ("identifier", "keyword"):
                if not last:
                    return token.offset
                found = token.offset
        return found

    def add(self, scope: Scope, name: str, offset: int | None, role: str) -> None:
        """
            Record an occurrence, and the binding it makes.

            Parameters
            ----------
            scope : Scope
                Its scope.
            name : str
                The name.
            offset : int | None
                Offset of the identifier (None: not found, the module is marked unsupported).
            role : str
                Its role.

            Returns
            ----------
            None
                Nothing.
        """
        if offset is None:
            self.result.unsupported = True
            return
        scope.occurrences.append(Occurrence(name, offset, role))
        if role in BINDING_ROLES:
            scope.bound.add(name)

    def visit_all(self, nodes: list[Any], scope: Scope) -> None:
        """
            Visit nodes in a scope.

            Parameters
            ----------
            nodes : list[Any]
                Nodes (None items skipped).
            scope : Scope
                The scope.

            Returns
            ----------
            None
                Nothing.
        """
        for node in nodes:
            if node is not None:
                self.visit(node, scope)

    def visit(self, node: ast.AST, scope: Scope) -> None:
        """
            Visit one node in a scope.

            Parameters
            ----------
            node : ast.AST
                The node.
            scope : Scope
                The scope it is evaluated in.

            Returns
            ----------
            None
                Nothing.
        """
        if getattr(node, "type_params", None) or type(node).__name__ == "TypeAlias":
            self.result.unsupported = True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            self._function(node, scope)
        elif isinstance(node, ast.Lambda):
            self.visit_all([*node.args.defaults, *node.args.kw_defaults], scope)
            inner: Scope = self._new(node, "function", scope)
            self._arguments(node.args, inner)
            self.visit(node.body, inner)
        elif isinstance(node, ast.ClassDef):
            self.visit_all([*node.decorator_list, *node.bases, *node.keywords], scope)
            self.add(scope, node.name, self.token(node.name, self.offset(node), node_span(self.layout, node)[1]), "def")
            inner = self._new(node, "class", scope)
            self.visit_all(node.body, inner)
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            self._comprehension(node, scope)
        elif isinstance(node, ast.Name):
            self.add(scope, node.id, self.offset(node), "load" if isinstance(node.ctx, ast.Load) else "store")
        elif isinstance(node, ast.NamedExpr):
            self.visit(node.value, scope)
            owner: Scope = scope
            while owner.kind == "comprehension" and owner.parent is not None:
                owner = owner.parent
            self.add(owner, node.target.id, self.offset(node.target), "store")
        elif isinstance(node, ast.Global | ast.Nonlocal):
            role: str = "global" if isinstance(node, ast.Global) else "nonlocal"
            start, end = node_span(self.layout, node)
            for name in node.names:
                (scope.declared_global if role == "global" else scope.declared_nonlocal).add(name)
                for token in self.layout.tokens:
                    if start <= token.offset < end and token.text == name and token.kind == "identifier":
                        scope.occurrences.append(Occurrence(name, token.offset, role))
        elif isinstance(node, ast.ExceptHandler):
            self.visit_all([node.type], scope)
            if node.name:
                end = self.offset(node.body[0]) if node.body else node_span(self.layout, node)[1]
                self.add(scope, node.name, self.token(node.name, self.offset(node), end, last=True), "except")
            self.visit_all(node.body, scope)
        elif isinstance(node, ast.alias):
            if node.name == "*":
                self.result.unsupported = True
            elif node.asname:
                start, end = node_span(self.layout, node)
                self.add(scope, node.asname, self.token(node.asname, start, end, last=True), "alias")
            else:
                top: str = node.name.split(".")[0]
                self.add(scope, top, self.token(top, *node_span(self.layout, node)), "import")
        elif isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
            self.visit_all([getattr(node, "pattern", None)], scope)
            self.add(scope, node.name, self.token(node.name, *node_span(self.layout, node), last=True), "match")
        elif isinstance(node, ast.MatchMapping):
            self.visit_all([*node.keys, *node.patterns], scope)
            if node.rest:
                self.add(scope, node.rest, self.token(node.rest, *node_span(self.layout, node), last=True), "match")
        elif isinstance(node, ast.Attribute):
            self.visit(node.value, scope)
            end = char_offset(self.layout, node.end_lineno or node.lineno, node.end_col_offset or 0)
            self.result.attributes.append(Attribute(node, end - len(node.attr), scope))
        elif isinstance(node, ast.Call):
            self.visit(node.func, scope)
            self.visit_all(node.args, scope)
            for item in node.keywords:
                if item.arg is not None:
                    self.result.keywords.append(Keyword(node, item.arg, self.offset(item), scope))
                self.visit(item.value, scope)
        else:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.result.strings.add(node.value)
            for child in ast.iter_child_nodes(node):
                self.visit(child, scope)

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope) -> None:
        """
            Visit a function definition: decorators, defaults and annotations in the enclosing scope, the name bound
            there, parameters and body in a new scope.

            Parameters
            ----------
            node : ast.FunctionDef | ast.AsyncFunctionDef
                The definition.
            scope : Scope
                The enclosing scope.

            Returns
            ----------
            None
                Nothing.
        """
        arguments: ast.arguments = node.args
        every: list[ast.arg] = [*arguments.posonlyargs, *arguments.args, *([arguments.vararg] if arguments.vararg else []), *arguments.kwonlyargs,
                                *([arguments.kwarg] if arguments.kwarg else [])]
        self.visit_all([*node.decorator_list, *arguments.defaults, *arguments.kw_defaults, *(item.annotation for item in every), node.returns], scope)
        body_start: int = self.offset(node.body[0]) if node.body else node_span(self.layout, node)[1]
        self.add(scope, node.name, self.token(node.name, self.offset(node), body_start), "def")
        inner: Scope = self._new(node, "function", scope)
        self._arguments(arguments, inner)
        self.visit_all(node.body, inner)

    def _arguments(self, arguments: ast.arguments, scope: Scope) -> None:
        """
            Bind the parameters of a function or lambda in its scope.

            Parameters
            ----------
            arguments : ast.arguments
                The signature.
            scope : Scope
                The function scope.

            Returns
            ----------
            None
                Nothing.
        """
        for item in [*arguments.posonlyargs, *arguments.args, *([arguments.vararg] if arguments.vararg else []), *arguments.kwonlyargs,
                     *([arguments.kwarg] if arguments.kwarg else [])]:
            self.add(scope, item.arg, self.offset(item), "arg")

    def _comprehension(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp, scope: Scope) -> None:
        """
            Visit a comprehension: the first iterable in the enclosing scope, the rest in a new scope.

            Parameters
            ----------
            node : ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
                The comprehension.
            scope : Scope
                The enclosing scope.

            Returns
            ----------
            None
                Nothing.
        """
        self.visit(node.generators[0].iter, scope)
        inner: Scope = self._new(node, "comprehension", scope)
        for position, generator in enumerate(node.generators):
            self.visit(generator.target, inner)
            if position:
                self.visit(generator.iter, inner)
            self.visit_all(generator.ifs, inner)
        self.visit_all([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt], inner)

    def build(self, tree: ast.Module) -> Scopes:
        """
            Visit a module and settle the `global` and `nonlocal` declarations.

            Parameters
            ----------
            tree : ast.Module
                The module.

            Returns
            ----------
            Scopes
                The scopes.
        """
        self.visit_all(tree.body, self.result.module)
        for scope in self.result.all:
            for name in scope.declared_global & scope.bound:
                self.result.module.bound.add(name)
            scope.bound -= scope.declared_global | scope.declared_nonlocal
        return self.result


def scopes_of(layout: FileLayout, tree: ast.Module) -> Scopes:
    """
        Scopes of a module, with the occurrences of names they resolve, its attribute accesses and keyword arguments.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.

        Returns
        ----------
        Scopes
            The scopes.
    """
    return _Builder(layout, tree).build(tree)


def resolve(scopes: Scopes, scope: Scope, name: str) -> Scope | None:
    """
        Scope whose binding a name of a scope refers to, as Python resolves it.

        Parameters
        ----------
        scopes : Scopes
            The scopes of the module.
        scope : Scope
            Where the name occurs.
        name : str
            The name.

        Returns
        ----------
        Scope | None
            The binding scope, or None for a builtin or an unbound name.
    """
    if name in scope.declared_global:
        return scopes.module if name in scopes.module.bound else None
    current: Scope | None = scope
    if name in scope.declared_nonlocal:
        current = scope.parent
    elif name in scope.bound:
        return scope
    else:
        current = scope.parent
    while current is not None:
        if current.kind == "module":
            return current if name in current.bound else None
        if current.kind == "class":
            current = current.parent
            continue
        if name in current.declared_global:
            return scopes.module if name in scopes.module.bound else None
        if name in current.bound:
            return current
        current = current.parent
    return None


@dataclass(frozen=True, slots=True)
class RenamePlan:
    """
        A planned rename.
        (dataclass)

        Attributes
        ----------
        old : str
            The name.
        new : str
            Its new form.
        mode : str
            `local` (a function scope), `module` (a module-level name), `member` (a class attribute) or `mangled`.
        scope : int
            Index of the scope that binds the name (the class for `member` and `mangled`).
        offsets : tuple[int, ...]
            Offsets of the identifiers to rewrite.
        strings : bool
            Whether string constants equal to the name are rewritten too (the name of a `TypeVar`).
    """

    old: str
    new: str
    mode: str
    scope: int
    offsets: tuple[int, ...]
    strings: bool = False

    def edits(self) -> tuple[Edit, ...]:
        """
            Edits of the rename.

            Returns
            ----------
            tuple[Edit, ...]
                One edit per identifier.
        """
        return tuple(Edit(offset, offset + len(self.old), self.new) for offset in self.offsets)


def _identifiers(layout: FileLayout, start: int, end: int) -> set[str]:
    """
        Texts of the identifier tokens of a span.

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
        set[str]
            The identifiers.
    """
    return {token.text for token in layout.tokens if start <= token.offset < end and token.kind in ("identifier", "keyword")}


def _usable(new: str, old: str) -> bool:
    """
        Whether a new name may be written at all: an identifier other than the old name, not a keyword (soft keywords
        included) nor a builtin, and not a dunder.

        Parameters
        ----------
        new : str
            The new name.
        old : str
            The old name.

        Returns
        ----------
        bool
            True when it may.
    """
    return (new != old and new.isidentifier() and not keyword.iskeyword(new) and not keyword.issoftkeyword(new) and new not in BUILTIN_NAMES
            and DUNDER_PATTERN.fullmatch(new) is None)


def collision_key(name: str) -> str:
    """
        Key two names share when a case conversion can give them the same new name: the name in lower case, without
        underscores (`fooBar`, `FooBar` and `foo_bar` share `foobar`; plan 37, HARDEN-01).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            The key.
    """
    return name.lower().replace("_", "")


def key_collision(names: Iterable[str], old: str, new: str) -> str | None:
    """
        A name other than the renamed one that shares the collision key of the new name (plan 37, HARDEN-01): renamed
        in the same pass, it could get the same new name (`fooBar` and `FooBar` both becoming `foo_bar`).

        Parameters
        ----------
        names : Iterable[str]
            Names in scope (the identifiers of a file; keywords are left out).
        old : str
            The renamed name.
        new : str
            Its new form.

        Returns
        ----------
        str | None
            The colliding name, or None.
    """
    key: str = collision_key(new)
    return next((name for name in sorted(set(names)) if name != old and not keyword.iskeyword(name) and collision_key(name) == key), None)


def _in_package(context: FixContext, path: str) -> bool:
    """
        Whether a module is part of a package: an `__init__.py` (or `.pyi`) sits beside it, in the project or on disk.

        Parameters
        ----------
        context : FixContext
            The fix context (its project view and root).
        path : str
            The module.

        Returns
        ----------
        bool
            True inside a package.
    """
    folder: str = posixpath.dirname(path.replace("\\", "/"))
    wanted: tuple[str, ...] = tuple(posixpath.join(folder, PACKAGE_STEM + suffix) for suffix in (".py", ".pyi"))
    project: Any = getattr(context, "project", None)
    if project is not None and getattr(project, "available", False):
        if any(item.path in wanted for item in project.files(LANGUAGE)):
            return True
    root: Path = Path(str(getattr(context, "root", "") or "."))
    return any((root / item).is_file() for item in wanted)


def public_name(context: FixContext, path: str, tree: ast.Module, scopes: "Scopes", offset: int) -> bool:
    """
        Whether the name bound at an offset is a public name of a package (plan 37, HARDEN-02): a module-level binding
        (class, function, constant, global) without a leading underscore or listed in `__all__`, in a module that has an
        `__init__.py` beside it. An unsafe rename leaves it alone unless `[jccs] rename_public` is on.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The module.
        tree : ast.Module
            Its tree.
        scopes : Scopes
            Its scopes.
        offset : int
            Offset of the name (the diagnostic).

        Returns
        ----------
        bool
            True for a public name of a package.
    """
    occurrence: Occurrence | None = next((item for item in scopes.module.occurrences if item.offset == offset and item.role in BINDING_ROLES), None)
    if occurrence is None or DUNDER_PATTERN.fullmatch(occurrence.name) is not None:
        return False
    listed: bool = occurrence.name in _listed_names(tree)
    return (listed or not occurrence.name.startswith("_")) and _in_package(context, path)


def public_parameter(context: FixContext, path: str, tree: ast.Module, scopes: "Scopes", offset: int) -> bool:
    """
        Whether the name bound at an offset is a parameter callers may pass by keyword to a public function or method of
        a package (plan 37, HARDEN-02): a parameter, not positional-only, not `*args` or `**kwargs`, of a public
        module-level function (`public_name`), or of a public method (no leading underscore, or a dunder such as
        `__init__`) of a public module-level class, the first parameter of a method (`self`, `cls`) excepted.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The module.
        tree : ast.Module
            Its tree.
        scopes : Scopes
            Its scopes.
        offset : int
            Offset of the name (the diagnostic).

        Returns
        ----------
        bool
            True for a keyword parameter of the public interface of a package.
    """
    scope: Scope | None = next((item for item in scopes.all for occurrence in item.occurrences if occurrence.offset == offset and occurrence.role == "arg"),
                               None)
    function: Any = scope.node if scope is not None and isinstance(scope.node, ast.FunctionDef | ast.AsyncFunctionDef) else None
    if scope is None or function is None or scope.parent is None:
        return False
    name: str = next(item.name for item in scope.occurrences if item.offset == offset)
    arguments: ast.arguments = function.args
    if name not in {item.arg for item in (*arguments.args, *arguments.kwonlyargs)}:
        return False
    owner: Scope = scope.parent
    if owner is scopes.module:
        return _public_module_name(tree, function.name) and _in_package(context, path)
    if owner.kind != "class" or owner.parent is not scopes.module or not isinstance(owner.node, ast.ClassDef):
        return False
    method_public: bool = not function.name.startswith("_") or DUNDER_PATTERN.fullmatch(function.name) is not None
    static: bool = any(isinstance(item, ast.Name) and item.id == "staticmethod" for item in function.decorator_list)
    first: bool = not static and bool(arguments.posonlyargs or arguments.args) and (arguments.posonlyargs or arguments.args)[0].arg == name
    return method_public and not first and _public_module_name(tree, owner.node.name) and _in_package(context, path)


def _public_module_name(tree: ast.Module, name: str) -> bool:
    """
        Whether a module-level name is public: listed in `__all__`, or without a leading underscore.

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when public.
    """
    return name in _listed_names(tree) or not name.startswith("_")


def _listed_names(tree: ast.Module) -> set[str]:
    """
        Names of the module-level `__all__` assignments of a module (literal strings of lists and tuples, `+=` too).

        Parameters
        ----------
        tree : ast.Module
            The module.

        Returns
        ----------
        set[str]
            The names.
    """
    names: set[str] = set()
    for statement in tree.body:
        targets: list[Any] = statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        value: Any = getattr(statement, "value", None)
        if any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets) and isinstance(value, ast.List | ast.Tuple):
            names.update(item.value for item in value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str))
    return names


def _module_private(tree: ast.Module, name: str) -> bool:
    """
        Whether a module-level name cannot be seen by another module as part of its interface: a private name (one
        leading underscore), or one left out of a literal `__all__`.

        Parameters
        ----------
        tree : ast.Module
            The module.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is private.
    """
    if name.startswith("_") and not name.startswith("__"):
        return True
    exported: set[str] | None = None
    for statement in tree.body:
        targets: list[ast.AST] = statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        if not any(isinstance(target, ast.Name) and target.id == "__all__" for target in targets):
            continue
        value: Any = getattr(statement, "value", None)
        if exported is not None or isinstance(statement, ast.AugAssign) or not isinstance(value, ast.List | ast.Tuple):
            return False
        if not all(isinstance(item, ast.Constant) and isinstance(item.value, str) for item in value.elts):
            return False
        exported = {item.value for item in value.elts}
    return exported is not None and name not in exported


def _dynamic(scopes: list[Scope]) -> bool:
    """
        Whether scopes read their names dynamically (`locals`, `vars`, `eval`, `exec`, `globals`).

        Parameters
        ----------
        scopes : list[Scope]
            The scopes.

        Returns
        ----------
        bool
            True when one does.
    """
    return any(occurrence.name in DYNAMIC_NAMES and occurrence.role == "load" for scope in scopes for occurrence in scope.occurrences)


def _affected(scopes: Scopes, owner: Scope, name: str) -> list[Scope]:
    """
        Scopes nested in a scope (itself included) where a name refers to the binding of that scope.

        Parameters
        ----------
        scopes : Scopes
            The scopes of the module.
        owner : Scope
            The binding scope.
        name : str
            The name.

        Returns
        ----------
        list[Scope]
            The scopes.
    """
    return [scope for scope in owner.descendants() if resolve(scopes, scope, name) is owner]


def _occurrence_offsets(affected: list[Scope], name: str, roles: frozenset[str]) -> list[int] | None:
    """
        Offsets of the occurrences of a name in scopes, or None when one has a refused role.

        Parameters
        ----------
        affected : list[Scope]
            The scopes.
        name : str
            The name.
        roles : frozenset[str]
            Roles that refuse the rename.

        Returns
        ----------
        list[int] | None
            The offsets.
    """
    offsets: list[int] = []
    for scope in affected:
        for occurrence in scope.occurrences:
            if occurrence.name != name:
                continue
            if occurrence.role in roles:
                return None
            offsets.append(occurrence.offset)
    return offsets


def _function_of(scopes: Scopes, scope: Scope) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """
        Function definition of a function scope.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        scope : Scope
            The scope.

        Returns
        ----------
        ast.FunctionDef | ast.AsyncFunctionDef | None
            The definition (None for a lambda or another scope).
    """
    return scope.node if isinstance(scope.node, ast.FunctionDef | ast.AsyncFunctionDef) else None


def _keyword_offsets(scopes: Scopes, scope: Scope, old: str, first: bool) -> list[int] | None:
    """
        Keyword arguments of the calls of the file that pass a parameter of a function by name, when every one of them
        can be found: the parameter is positional-only, `*args`, `**kwargs` or the first parameter of a method (never
        passed by name); else the function is nested in a function, or private at module level, has no decorator,
        is only called by its name, and no other call of the file passes that keyword.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        scope : Scope
            The function scope.
        old : str
            The parameter.
        first : bool
            Whether the parameter is the first one of a method renamed to `self` or `cls`.

        Returns
        ----------
        list[int] | None
            Offsets of the keywords to rename, or None when the rename must be refused.
    """
    function: ast.FunctionDef | ast.AsyncFunctionDef | None = _function_of(scopes, scope)
    if function is None:
        return None
    arguments: ast.arguments = function.args
    if first or old in {item.arg for item in arguments.posonlyargs} or (arguments.vararg and arguments.vararg.arg == old) or (
            arguments.kwarg and arguments.kwarg.arg == old):
        return []
    owner: Scope | None = scope.parent
    if owner is None or owner.kind == "comprehension" or old in scopes.strings:
        return None
    if owner.kind == "class":
        private: bool = function.name.startswith("_") and not function.name.startswith("__")
        return [] if private and not any(item.name == old for item in scopes.keywords) else None
    if owner.kind == "module" and not _module_private(scopes.module.node, function.name):
        return None
    if any(not (isinstance(item, ast.Name) and item.id in PLAIN_DECORATORS) for item in function.decorator_list) or _escapes(scopes, function.name):
        return None
    offsets: list[int] = []
    for item in scopes.keywords:
        if item.name != old:
            continue
        callee: ast.AST = item.call.func
        if not isinstance(callee, ast.Name) or callee.id != function.name or resolve(scopes, item.scope, function.name) is not owner:
            return None
        offsets.append(item.offset)
    return offsets


def _escapes(scopes: Scopes, name: str) -> bool:
    """
        Whether a function is used other than by calling it by its name (passed, stored, returned...): its keyword
        arguments could then be given elsewhere.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        name : str
            Its name.

        Returns
        ----------
        bool
            True when it may be.
    """
    called: set[int] = {id(node.func) for node in ast.walk(scopes.module.node) if isinstance(node, ast.Call)}
    return any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load) and id(node) not in called
               for node in ast.walk(scopes.module.node))


def _local_offsets(scopes: Scopes, layout: FileLayout, scope: Scope, old: str, new: str) -> list[int] | None:
    """
        Occurrences of a name bound in a function scope, in that scope and the scopes nested in it that see the binding
        (the keyword arguments of the calls are not included).

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        layout : FileLayout
            The file.
        scope : Scope
            The function scope.
        old : str
            The name.
        new : str
            Its new form (refused when the function already uses it).

        Returns
        ----------
        list[int] | None
            Offsets of the identifiers, or None (refused: dynamic access, `global`, `nonlocal`, an import, a collision).
    """
    affected: list[Scope] = _affected(scopes, scope, old)
    if not affected or _dynamic(affected):
        return None
    offsets: list[int] | None = _occurrence_offsets(affected, old, frozenset({"global", "nonlocal", "import"}))
    if offsets is None:
        return None
    start, end = node_span(layout, scope.node)
    if new in _identifiers(layout, start, end):
        return None
    return offsets


def _local(scopes: Scopes, layout: FileLayout, scope: Scope, old: str, new: str, argument: bool, first: bool) -> RenamePlan | None:
    """
        Plan the rename of a name bound in a function scope (a variable, a parameter, a nested function or class).

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        layout : FileLayout
            The file.
        scope : Scope
            The function scope.
        old : str
            The name.
        new : str
            Its new form.
        argument : bool
            Whether the name is a parameter of the function.
        first : bool
            Whether it is the first parameter of a method renamed to `self` or `cls`.

        Returns
        ----------
        RenamePlan | None
            The plan, or None (refused).
    """
    offsets: list[int] | None = _local_offsets(scopes, layout, scope, old, new)
    if offsets is None:
        return None
    if argument:
        keywords: list[int] | None = _keyword_offsets(scopes, scope, old, first)
        if keywords is None:
            return None
        offsets.extend(keywords)
    return RenamePlan(old, new, "local", scope.index, tuple(sorted(set(offsets))))


def _module(scopes: Scopes, layout: FileLayout, old: str, new: str, strings: bool) -> RenamePlan | None:
    """
        Plan the rename of a module-level name that another module cannot see (private, or left out of `__all__`), in
        every scope that refers to it, `global` declarations included.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        layout : FileLayout
            The file.
        old : str
            The name.
        new : str
            Its new form.
        strings : bool
            Whether the string arguments of a `TypeVar` call naming the variable are renamed too.

        Returns
        ----------
        RenamePlan | None
            The plan, or None (refused).
    """
    module: Scope = scopes.module
    tree: Any = module.node
    if not _module_private(tree, old) or _dynamic(scopes.all) or new in _identifiers(layout, 0, len(layout.text)) or new in scopes.strings:
        return None
    if any(item.node.attr == old for item in scopes.attributes) or any(item.name == old for item in scopes.keywords):
        return None
    affected: list[Scope] = _affected(scopes, module, old)
    offsets: list[int] | None = _occurrence_offsets(affected, old, frozenset({"import", "nonlocal"}))
    if offsets is None:
        return None
    string_offsets: list[int] = _type_var_strings(layout, tree, old) if strings else []
    if old in scopes.strings and len(string_offsets) != sum(1 for node in ast.walk(tree) if isinstance(node, ast.Constant) and node.value == old):
        return None
    return RenamePlan(old, new, "module", module.index, tuple(sorted(set(offsets + string_offsets))), strings)


def _type_var_strings(layout: FileLayout, tree: ast.Module, name: str) -> list[int]:
    """
        Offsets of the names inside the string arguments of the `TypeVar` calls that build a variable (`"T"` of
        `T = TypeVar("T")`), for strings without prefix and escapes.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            The module.
        name : str
            The variable.

        Returns
        ----------
        list[int]
            The offsets.
    """
    found: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args or not isinstance(node.args[0], ast.Constant) or node.args[0].value != name:
            continue
        callee: ast.AST = node.func
        callee_name: str = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
        if callee_name not in TYPE_VAR_FACTORIES:
            continue
        start, end = node_span(layout, node.args[0])
        if layout.text[start:end] in (f'"{name}"', f"'{name}'"):
            found.append(start + 1)
    return found


def _class_member(scopes: Scopes, layout: FileLayout, owner: Scope, old: str, new: str) -> RenamePlan | None:
    """
        Plan the rename of a private class attribute (a method or a class variable `_name`): its bindings in the class
        body and its `self.`, `cls.` and `ClassName.` accesses. Refused for a class with bases, keywords or decorators,
        and when another access to an attribute of that name, a keyword or a string of that name exists in the file.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        layout : FileLayout
            The file.
        owner : Scope
            The class scope.
        old : str
            The name.
        new : str
            Its new form.

        Returns
        ----------
        RenamePlan | None
            The plan, or None (refused).
    """
    node: Any = owner.node
    if not (old.startswith("_") and not old.startswith("__")) or node.bases or node.keywords or node.decorator_list or _dynamic(scopes.all):
        return None
    if any(isinstance(other, ast.ClassDef) and any(isinstance(base, ast.Name) and base.id == node.name for base in other.bases)
           for other in ast.walk(scopes.module.node)):
        return None
    if new in _identifiers(layout, 0, len(layout.text)) or new in scopes.strings or old in scopes.strings or any(item.name == old for item in scopes.keywords):
        return None
    offsets: list[int] | None = _occurrence_offsets([owner], old, frozenset({"global", "nonlocal", "import"}))
    if offsets is None:
        return None
    class_start, class_end = node_span(layout, node)
    for item in scopes.attributes:
        if item.node.attr != old:
            continue
        value: ast.AST = item.node.value
        inside: bool = class_start <= item.offset < class_end
        if isinstance(value, ast.Name) and ((inside and value.id in ("self", "cls")) or (value.id == node.name and resolve(scopes, item.scope, node.name) is owner.parent)):
            offsets.append(item.offset)
            continue
        return None
    return RenamePlan(old, new, "member", owner.index, tuple(sorted(set(offsets))))


def _mangled(scopes: Scopes, layout: FileLayout, owner: Scope, old: str, new: str) -> RenamePlan | None:
    """
        Plan the rename of a mangled name `__x` of a class to `_x`: every identifier `__x` inside the class (Python
        mangles them all). Refused when a nested class uses the name, when the mangled form `_Class__x` appears in the
        file, or when `_x` is already a name or a string of the file.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        layout : FileLayout
            The file.
        owner : Scope
            The class scope.
        old : str
            The name.
        new : str
            Its new form.

        Returns
        ----------
        RenamePlan | None
            The plan, or None (refused).
    """
    node: Any = owner.node
    mangled: str = f"_{node.name.lstrip('_')}{old}"
    every: set[str] = _identifiers(layout, 0, len(layout.text))
    if new in every or mangled in every or new in scopes.strings or mangled in scopes.strings or _dynamic(scopes.all):
        return None
    start, end = node_span(layout, node)
    for inner in ast.walk(node):
        if inner is not node and isinstance(inner, ast.ClassDef):
            inner_start, inner_end = node_span(layout, inner)
            if old in _identifiers(layout, inner_start, inner_end):
                return None
    offsets: list[int] = [token.offset for token in layout.tokens if start <= token.offset < end and token.text == old and token.kind == "identifier"]
    if not offsets:
        return None
    return RenamePlan(old, new, "mangled", owner.index, tuple(offsets))


def plan_rename(layout: FileLayout, tree: ast.Module, offset: int, new: str, *, first: bool = False, strings: bool = False) -> RenamePlan | None:
    """
        Plan the rename of the name at an offset (its binding, or a `self.__x` access for a mangled name).

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        offset : int
            Offset of the identifier (the diagnostic).
        new : str
            The new name.
        first : bool
            The name is the first parameter of a method, renamed to `self` or `cls`.
        strings : bool
            The name is a type variable: the name string of its `TypeVar` call is renamed too.

        Returns
        ----------
        RenamePlan | None
            The plan, or None when the rename must be refused.
    """
    scopes: Scopes = scopes_of(layout, tree)
    if scopes.unsupported:
        return None
    old: str = ""
    owner: Scope | None = None
    role: str = ""
    for scope in scopes.all:
        for occurrence in scope.occurrences:
            if occurrence.offset == offset and occurrence.role in BINDING_ROLES:
                old, owner, role = occurrence.name, scope, occurrence.role
    if owner is None:
        attribute: Attribute | None = next((item for item in scopes.attributes if item.offset == offset), None)
        if attribute is None or not attribute.node.attr.startswith("__") or attribute.node.attr.endswith("__"):
            return None
        old = attribute.node.attr
        owner = _enclosing_class(scopes, attribute.scope)
        if owner is None or not _usable(new, old):
            return None
        return _mangled(scopes, layout, owner, old, new)
    if not _usable(new, old) or role in ("import", "global", "nonlocal"):
        return None
    if owner.kind == "class" and old.startswith("__") and not old.endswith("__"):
        return _mangled(scopes, layout, owner, old, new)
    if owner.kind == "function":
        return _local(scopes, layout, owner, old, new, role == "arg", first)
    if owner.kind == "module":
        return _module(scopes, layout, old, new, strings)
    if owner.kind == "class":
        return _class_member(scopes, layout, owner, old, new)
    return None


def _enclosing_class(scopes: Scopes, scope: Scope) -> Scope | None:
    """
        Innermost class around a scope.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        scope : Scope
            The scope.

        Returns
        ----------
        Scope | None
            The class scope.
    """
    current: Scope | None = scope
    while current is not None and current.kind != "class":
        current = current.parent
    return current


# Fields of the `ast` nodes that hold an identifier, by node class (the alpha proof maps them back).
IDENTIFIER_FIELDS: Mapping[type[ast.AST], tuple[str, ...]] = {
    ast.Name: ("id",),
    ast.arg: ("arg",),
    ast.FunctionDef: ("name",),
    ast.AsyncFunctionDef: ("name",),
    ast.ClassDef: ("name",),
    ast.keyword: ("arg",),
    ast.alias: ("asname",),
    ast.ExceptHandler: ("name",),
    ast.Attribute: ("attr",),
    ast.MatchAs: ("name",),
    ast.MatchStar: ("name",),
    ast.MatchMapping: ("rest",),
}


def _map_back(tree: ast.AST, old: str, new: str, strings: bool) -> None:
    """
        Write the old name back in every identifier field (and string constant, when asked) holding the new one.

        Parameters
        ----------
        tree : ast.AST
            The tree, changed in place.
        old : str
            The old name.
        new : str
            The new name.
        strings : bool
            Map the string constants equal to the new name too.

        Returns
        ----------
        None
            Nothing.
    """
    for node in ast.walk(tree):
        for name in IDENTIFIER_FIELDS.get(type(node), ()):
            if getattr(node, name, None) == new:
                setattr(node, name, old)
        if isinstance(node, ast.Global | ast.Nonlocal):
            node.names = [old if item == new else item for item in node.names]
        if strings and isinstance(node, ast.Constant) and node.value == new:
            node.value = old


def _dump(tree: ast.AST) -> str | None:
    """
        `ast.dump` without positions.

        Parameters
        ----------
        tree : ast.AST
            The tree.

        Returns
        ----------
        str | None
            The dump, or None when it is too deep.
    """
    try:
        return ast.dump(tree, include_attributes=False)
    except (RecursionError, ValueError):
        return None


def alpha_proof(before: FileLayout, after: FileLayout, plan: RenamePlan) -> bool:
    """
        Alpha proof of a rename: the new name is no identifier nor string of the old text, the new tree with the new
        name mapped back is the old tree, and the old name is no longer bound by the renamed scope (nor written in the
        class, for a class attribute) while the new one is.

        Parameters
        ----------
        before : FileLayout
            The file before the rename.
        after : FileLayout
            The file after it.
        plan : RenamePlan
            The rename.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old_tree: ast.Module | None = parse(before.text)
    new_tree: ast.Module | None = parse(after.text)
    mapped: ast.Module | None = parse(after.text)
    if old_tree is None or new_tree is None or mapped is None or plan.new in _identifiers(before, 0, len(before.text)):
        return False
    if any(isinstance(node, ast.Constant) and node.value == plan.new for node in ast.walk(old_tree)):
        return False
    _map_back(mapped, plan.old, plan.new, plan.strings)
    expected: str | None = _dump(old_tree)
    if expected is None or _dump(mapped) != expected:
        return False
    scopes: Scopes = scopes_of(after, new_tree)
    old_scopes: Scopes = scopes_of(before, old_tree)
    if plan.scope >= len(scopes.all) or len(scopes.all) != len(old_scopes.all):
        return False
    scope: Scope = scopes.all[plan.scope]
    if plan.mode in ("member", "mangled"):
        start, end = node_span(after, scope.node)
        return plan.old not in _identifiers(after, start, end) and plan.new in _identifiers(after, start, end)
    if plan.old in scope.bound or plan.new not in scope.bound:
        return False
    return _reference_count(scopes, scope, plan.new) == _reference_count(old_scopes, old_scopes.all[plan.scope], plan.old)


def _reference_count(scopes: Scopes, owner: Scope, name: str) -> int:
    """
        Number of occurrences of a name that refer to the binding of a scope.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        owner : Scope
            The binding scope.
        name : str
            The name.

        Returns
        ----------
        int
            The count.
    """
    return sum(1 for scope in _affected(scopes, owner, name) for occurrence in scope.occurrences if occurrence.name == name)


def target_name(name: str, parameters: Mapping[str, Any], data: Mapping[str, Any]) -> tuple[str | None, bool, bool]:
    """
        New name a `python:naming` (or `exception_class`) diagnostic asks for.

        Parameters
        ----------
        name : str
            The reported name.
        parameters : Mapping[str, Any]
            Check parameters.
        data : Mapping[str, Any]
            Data of the diagnostic (`class`, `expected`, `detail`).

        Returns
        ----------
        tuple[str | None, bool, bool]
            (new name or None, whether it is the first parameter of a method, whether it is a type variable).
    """
    what: str = str(data.get("class", ""))
    detail: str = str(data.get("detail", ""))
    first_name: Any = parameters.get("first_name")
    if what == "first argument" and first_name:
        return (str(first_name) if "should be named" in detail else None), True, False
    if what == "attribute" and name.startswith("__") and not name.endswith("__"):
        return name[1:], False, False
    if what == "type variable":
        new: str | None = convert_case(name, "cap_words", allow_reserved=True)
        return (new if new is not None and TYPE_VAR_PATTERN.fullmatch(new) else None), False, True
    if (what == "exception" and "should end with" in detail) or "does not end in Error" in detail:
        suffix: str = str(parameters.get("suffix") or ERROR_SUFFIX)
        new = convert_case(name, "cap_words", suffix=suffix, allow_reserved=True)
        return (new if new is not None and new.endswith(suffix) and new.startswith(name.rstrip("_")) else None), False, False
    style: str = str(parameters.get("style") or "")
    case: str | None = STYLE_CASES.get(style)
    if case is None:
        return None, False, False
    new = convert_case(name, case, allow_reserved=True)
    if new is None or not _style_ok(new, style, False):
        return None, False, False
    return new, False, False


class RenameFixer(Fixer):
    """
        Rename the name of a naming diagnostic in its file (plan 28, PY3), or a public module-level name in the
        project (P-47): the case of the check's style, `self` or `cls` for the first parameter of a method, the
        `Error` suffix of an exception, one underscore for a mangled name. Every edit is proven by the alpha proof.
        Refused: a new name whose collision key another name of the file shares (plan 37, HARDEN-01), and a public
        name of a package (`public_name`) or a keyword parameter of its public functions and methods
        (`public_parameter`) unless the `rename_public` parameter is true (HARDEN-02). Renames are unsafe:
        a name used outside the project, or by reflection with a computed name, is not seen.
        (Fixer)

        Attributes
        ----------
        languages : tuple[str, ...]
            `python` only.
        proofs : tuple[str, ...]
            `alpha`.
    """

    languages = (LANGUAGE,)
    proofs = (ALPHA_PROOF,)

    def _plan(self, context: FixContext) -> Any:
        """
            Rename of the diagnostic: in its file (`plan_rename`), else, for a public module-level name, in the project
            (`plan_project_rename`, plan 28 P-47), else, for a parameter of a public module-level function, with the
            keyword arguments of its calls in every file (`plan_argument_rename`, plan 31 FIXQ-04). Called with the context of any file of a project rename (its
            proof), it plans from the file of the diagnostic.

            Parameters
            ----------
            context : FixContext
                The fix context.

            Returns
            ----------
            Any
                The RenamePlan or ProjectRename, or None (refused).
        """
        location: Any = context.diagnostic.location
        path: str = str(getattr(location, "path", "") or context.source.path)
        layout: FileLayout | None = file_layout(context) if path == context.source.path else _project_layout(context, path)
        tree: ast.Module | None = parse(layout.text) if layout is not None else None
        if layout is None or tree is None or location.line < 1 or location.line > len(layout.text.splitlines()) + 1:
            return None
        offset: int = layout.row_start(location.line) + location.column - 1
        token: Any = next((item for item in layout.tokens if item.offset == offset and item.kind == "identifier"), None)
        if token is None:
            return None
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        new, first, strings = target_name(token.text, context.parameters, data)
        if new is None:
            return None
        if not context.parameters.get(RENAME_PUBLIC_PARAMETER):
            scopes: Scopes = scopes_of(layout, tree)
            if public_name(context, path, tree, scopes, offset) or public_parameter(context, path, tree, scopes, offset):
                return None
        if key_collision((item.text for item in layout.tokens if item.kind == "identifier"), token.text, new) is not None:
            return None
        plan: RenamePlan | None = plan_rename(layout, tree, offset, new, first=first, strings=strings) if path == context.source.path else None
        if plan is not None:
            return plan
        from jccs_python.fixers.symbols import plan_argument_rename, plan_project_rename  # noqa: PLC0415 - symbols imports this module
        key: tuple[Any, ...] = _project_key(context, path, offset, new, strings)
        if _PROJECT_PLANS and _PROJECT_PLANS[0][0] == key:
            return _PROJECT_PLANS[0][1]
        project: Any = plan_project_rename(context, path, layout, tree, offset, new, strings=strings) or plan_argument_rename(context, path, layout, tree, offset, new)
        _PROJECT_PLANS[:] = [(key, project)]
        return project

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the rename (those of the other files of a project rename carry their path).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or nothing (refused).
        """
        plan: Any = self._plan(context)
        return plan.edits() if plan is not None else ()

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Alpha proof of the rename, in the file of the context (each file of a project rename is proven alone).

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
        plan: Any = self._plan(context)
        if isinstance(plan, RenamePlan):
            return alpha_proof(file_layout(context), text_layout(context, after), plan)
        if plan is None:
            return False
        from jccs_python.fixers.symbols import project_alpha_proof  # noqa: PLC0415 - symbols imports this module
        part: Any = plan.part(context.source.path)
        return part is not None and project_alpha_proof(file_layout(context), text_layout(context, after), plan.old, plan.new, part)


# Last project rename planned (`RenameFixer._plan`): its key and plan, so that the proof of each file of a multi-file
# fix does not plan it again.
_PROJECT_PLANS: list[tuple[tuple[Any, ...], Any]] = []


def _project_layout(context: FixContext, path: str) -> FileLayout | None:
    """
        Layout of another Python file of the project (the file of the diagnostic, read from the proof of another
        file of a project rename).

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file.

        Returns
        ----------
        FileLayout | None
            The layout, or None when the project does not hold it.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not getattr(project, "available", False):
        return None
    source: Any = next((item for item in project.files(LANGUAGE) if item.path == path), None)
    if source is None or source.skipped is not None or source.binary:
        return None
    unit: Any = project.unit(path)
    return FileLayout(source.text, unit.tokens) if unit is not None and hasattr(unit, "tokens") else None


def _project_key(context: FixContext, path: str, offset: int, new: str, strings: bool) -> tuple[Any, ...]:
    """
        Key of a project rename: the diagnostic, the new name, the project root and the content of every Python file
        of the project.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file of the diagnostic.
        offset : int
            Offset of the name.
        new : str
            The new name.
        strings : bool
            Whether the name strings of a `TypeVar` are renamed.

        Returns
        ----------
        tuple[Any, ...]
            The key.
    """
    project: Any = getattr(context, "project", None)
    files: tuple[Any, ...] = ()
    if project is not None and getattr(project, "available", False):
        files = tuple((item.path, item.skipped, hash(item.raw)) for item in project.files(LANGUAGE))
    return (path, offset, new, strings, str(getattr(context, "root", ".")), files)


class RenameLocal(RenameFixer):
    """
        Rename a name that only its function, or its module for a private global, can see (plan 28, P-44, P-45):
        function variables (N806, Google N4 `local`), the first parameter of a method (N804 `cls`, N805 `self`),
        parameters with their keyword arguments in the calls of the file (N803, Google N4 `argument`), private globals
        (N816, Google N4 `global`) and mangled names (Google N8); a public global in the project (P-47).
        (RenameFixer)

        Attributes
        ----------
        kind : str
            `rename_local`.
    """

    kind = "rename_local"
    description = "Rename the variable in the expected style everywhere it is used."


class RenameSymbol(RenameFixer):
    """
        Rename a class, function, constant, type variable or class attribute in its file (plan 28, P-46) when no other
        module can see it: a private or nested name, or one left out of `__all__` (N801, N802, N808, N815, N818, P901;
        Google N2, N3, N4 `class`, N5, E4); a public module-level name in its module and every module of the project
        that reaches it (P-47).
        (RenameFixer)

        Attributes
        ----------
        kind : str
            `rename_symbol`.
    """

    kind = "rename_symbol"
    description = "Rename the definition in the expected style everywhere it is used."


# Rename fixers of the addon, registered by `jccs_python.fixers.FIXERS`.
RENAME_FIXERS: tuple[Fixer, ...] = (RenameLocal(), RenameSymbol())
