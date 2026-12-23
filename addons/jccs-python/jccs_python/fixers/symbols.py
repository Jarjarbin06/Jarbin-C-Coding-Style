"""
    Project-wide renames of the Python addon (plan 28, P-47): a public module-level name (a class, a function, a
    constant, a global, a type variable) is renamed in the module that defines it and in every first-party module that
    reaches it through its imports, as one multi-file fix (plan 28, C6). The files are found with the project symbol
    index (`jccs_python.frontend.SymbolIndex`, PY4, read through `FixContext.project.index()`).

    The modules that export the name start with the defining module (and its stub); a module that imports the name at
    module level without renaming it (`from m import name`) exports it too and joins them, until nothing changes. In
    each file the plan renames:

    - the bindings of the name in an exporting module, every use of them, and its entries in a literal `__all__`;
    - the imported name of `from m import name as other` (the local name is kept);
    - the binding made by `from m import name` inside a function, and every use of it there;
    - `alias.name` when `alias` is bound to an exporting module (`import pkg.m as alias`, `from pkg import m`,
      `import pkg.m` then `pkg.m.name`).

    It refuses rather than guesses: a `from m import *` of an exporting module or of a package holding one, a module
    object used as a value (`getattr(m, ...)`, `f(m)`, `vars(m)`), a binding of the module name rebound, `name`
    reached through another first-party import it cannot follow, a string holding the name or the dotted module (an
    `importlib` or `getattr` use, a string annotation), dynamic name access, a Python file that does not parse or is
    not analysed and mentions the name, a project file (`pyproject.toml`, `setup.cfg`) naming it (an entry point), a
    module declared third party, and any collision with the new name, a name of a touched file that shares its
    collision key included (`fooBar` and `FooBar`, plan 37 HARDEN-01). Users outside the project are not seen (open
    question 3 of plan 28). A public name of a package is only renamed with `[jccs] rename_public` (plan 37, HARDEN-02,
    checked by `jccs_python.fixers.rename.RenameFixer`).

    Every file is proven by the alpha proof of its own part (`project_alpha_proof`): its new tree, with the new name
    mapped back, is its old tree, and each renamed binding is now bound under the new name only, used as often.
    A parameter of a public module-level function (plan 31, FIXQ-04, `plan_argument_rename`) is renamed in the function
    and in the keyword arguments of the calls that resolve to it in every file of the project, with the same refusals.
"""
import ast
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_python.constants import BINDING_ROLES, LANGUAGE, SYMBOL_INDEX_KEY
from jccs_python.fixers.code import char_offset, node_span, parent_map
from jccs_python.fixers.project import fix_hints
from jccs_python.fixers.proofs import parse
from jccs_python.fixers.rename import (Scope, Scopes, _affected, _dump, _dynamic, _escapes, _function_of, _identifiers,
                                       _local_offsets, _map_back, _module_private, _reference_count, _type_var_strings, _usable, key_collision, resolve,
                                       scopes_of)
from jccs_python.frontend import ImportFacts, PythonFrontend, SymbolIndex, relative_package
from jccs_python.primitives.layout import FileLayout


__all__ = ["FileRename", "ProjectRename", "plan_argument_rename", "plan_project_rename", "project_alpha_proof", "project_rename_target"]


# Name of the `__all__` list of a module.
ALL_NAME: str = "__all__"

# Project files that may name a module-level object by its dotted path (entry points, plugins).
ENTRY_POINT_FILES: tuple[str, ...] = ("pyproject.toml", "setup.cfg")

# Pattern of a string literal holding exactly one word (`'name'`, `"pkg.mod"`), filled in with re.escape.
QUOTED_TEMPLATE: str = r"""(['"]){}\1"""

# Roles of an occurrence that make a module binding the rename cannot follow when they rebind an imported module name.
REBINDING_ROLES: frozenset[str] = BINDING_ROLES | frozenset({"global", "nonlocal"})


@dataclass(frozen=True, slots=True)
class FileRename:
    """
        The part of a project rename in one file.
        (dataclass)

        Attributes
        ----------
        path : str
            The file.
        offsets : tuple[int, ...]
            Offsets of the identifiers (and string contents) to rewrite.
        scopes : tuple[int, ...]
            Indexes of the scopes whose binding of the name is renamed (the module for an exporting module).
        strings : bool
            Whether string constants equal to the name are rewritten (`__all__` entries, the name of a `TypeVar`).
    """

    path: str
    offsets: tuple[int, ...]
    scopes: tuple[int, ...] = ()
    strings: bool = False


@dataclass(frozen=True, slots=True)
class ProjectRename:
    """
        A planned project rename (plan 28, P-47).
        (dataclass)

        Attributes
        ----------
        old : str
            The name.
        new : str
            Its new form.
        path : str
            The file that defines it (the file of the diagnostic).
        files : tuple[FileRename, ...]
            The part of each file, the defining file first.
    """

    old: str
    new: str
    path: str
    files: tuple[FileRename, ...]

    def part(self, path: str) -> FileRename | None:
        """
            Part of a file.

            Parameters
            ----------
            path : str
                The file.

            Returns
            ----------
            FileRename | None
                Its part, or None when the rename does not touch it.
        """
        return next((item for item in self.files if item.path == path), None)

    def edits(self) -> tuple[Edit, ...]:
        """
            Edits of the rename: those of the defining file without a path, the others with theirs.

            Returns
            ----------
            tuple[Edit, ...]
                One edit per identifier.
        """
        return tuple(Edit(offset, offset + len(self.old), self.new, "" if item.path == self.path else item.path)
                     for item in self.files for offset in item.offsets)


@dataclass
class _Model:
    """
        One file read for a project rename.
        (dataclass)

        Attributes
        ----------
        path : str
            The file.
        layout : FileLayout
            Its text and tokens.
        tree : ast.Module
            Its syntax tree.
        scopes : Scopes
            Its scopes.
        parents : dict[int, ast.AST]
            Parent of each node, by `id`.
    """

    path: str
    layout: FileLayout
    tree: ast.Module
    scopes: Scopes
    parents: dict[int, ast.AST] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _ImportBinding:
    """
        A name bound by an import.
        (dataclass)

        Attributes
        ----------
        name : str
            The bound name.
        scope : Scope
            The scope it is bound in.
        offset : int
            Offset of the bound identifier.
        target : str
            Dotted path of what it is bound to (`pkg.m` for `import pkg.m as m`, `pkg` for `import pkg.m`,
            `pkg.m.f` for `from pkg.m import f`).
        first_party : bool
            Whether that path belongs to the project.
    """

    name: str
    scope: Scope
    offset: int
    target: str
    first_party: bool


def _source_of(context: FixContext, path: str) -> Any:
    """
        Python file of the project at a path.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file.

        Returns
        ----------
        Any
            The SourceFile, or None.
    """
    if path == context.source.path:
        return context.source
    return next((item for item in context.project.files(LANGUAGE) if item.path == path), None)


def _model(context: FixContext, path: str, layout: FileLayout | None = None) -> _Model | None:
    """
        Read a file of the project: its unit as the check analysed it, its tree and its scopes.

        Parameters
        ----------
        context : FixContext
            The fix context.
        path : str
            The file.
        layout : FileLayout | None
            Its layout when already read (the file of the diagnostic).

        Returns
        ----------
        _Model | None
            The model, or None when the file cannot be read or parsed.
    """
    if layout is None:
        source: Any = _source_of(context, path)
        if source is None or source.skipped is not None or source.binary:
            return None
        unit: Any = context.project.unit(path)
        if unit is None or not hasattr(unit, "tokens"):
            unit = PythonFrontend().analyse(source, {})
        layout = FileLayout(source.text, unit.tokens)
    tree: ast.Module | None = parse(layout.text)
    if tree is None:
        return None
    return _Model(path, layout, tree, scopes_of(layout, tree), parent_map(tree))


def _symbol_index(context: FixContext) -> SymbolIndex | None:
    """
        Project symbol index of the fix context (plan 28, PY4).

        Parameters
        ----------
        context : FixContext
            The fix context.

        Returns
        ----------
        SymbolIndex | None
            The index, or None without a project.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not getattr(project, "available", False):
        return None
    try:
        index: Any = project.index(LANGUAGE)
    except Exception:  # noqa: BLE001 - no index: the rename is refused
        return None
    value: Any = index.data.get(SYMBOL_INDEX_KEY) if index is not None else None
    return value if isinstance(value, SymbolIndex) else None


def _token_offset(layout: FileLayout, name: str, start: int, end: int) -> int | None:
    """
        Offset of the first identifier token of a span with a given text.

        Parameters
        ----------
        layout : FileLayout
            The file.
        name : str
            The text.
        start : int
            First offset of the span.
        end : int
            Offset just after it.

        Returns
        ----------
        int | None
            The offset, or None.
    """
    return next((token.offset for token in layout.tokens if start <= token.offset < end and token.text == name and token.kind == "identifier"), None)


def _occurrence_scope(scopes: Scopes, offset: int) -> tuple[Scope, str] | None:
    """
        Scope and role of the occurrence at an offset.

        Parameters
        ----------
        scopes : Scopes
            The scopes.
        offset : int
            The offset.

        Returns
        ----------
        tuple[Scope, str] | None
            (scope, role), or None.
    """
    for scope in scopes.all:
        for occurrence in scope.occurrences:
            if occurrence.offset == offset:
                return scope, occurrence.role
    return None


def _first_party(target: str, relative: bool, tops: frozenset[str], index: SymbolIndex) -> bool:
    """
        Whether an imported path belongs to the project.

        Parameters
        ----------
        target : str
            Dotted path.
        relative : bool
            The import is relative.
        tops : frozenset[str]
            First-party top-level names.
        index : SymbolIndex
            The symbol index.

        Returns
        ----------
        bool
            True when it does.
    """
    return relative or target.split(".", 1)[0] in tops or target.split(".", 1)[0] in index.modules.tops


def _import_bindings(model: _Model, tops: frozenset[str], index: SymbolIndex) -> list[_ImportBinding] | None:
    """
        Names bound by the imports of a file.

        Parameters
        ----------
        model : _Model
            The file.
        tops : frozenset[str]
            First-party top-level names.
        index : SymbolIndex
            The symbol index.

        Returns
        ----------
        list[_ImportBinding] | None
            The bindings, or None when one cannot be located.
    """
    found: list[_ImportBinding] = []
    for node in ast.walk(model.tree):
        if not isinstance(node, ast.Import | ast.ImportFrom):
            continue
        package: str = relative_package(model.path, node.level, node.module) if isinstance(node, ast.ImportFrom) else ""
        for alias in node.names:
            if alias.name == "*":
                continue
            start, end = node_span(model.layout, alias)
            bound: str = alias.asname or alias.name.split(".", 1)[0]
            offset: int | None = None
            for token in model.layout.tokens:
                if start <= token.offset < end and token.text == bound and token.kind == "identifier":
                    offset = token.offset
            located: tuple[Scope, str] | None = _occurrence_scope(model.scopes, offset) if offset is not None else None
            if offset is None or located is None:
                return None
            if isinstance(node, ast.ImportFrom):
                target: str = f"{package}.{alias.name}" if package else alias.name
                relative: bool = node.level > 0
            else:
                target, relative = (alias.name if alias.asname else bound), False
            found.append(_ImportBinding(bound, located[0], offset, target, _first_party(target, relative, tops, index)))
    return found


def _within(module: str, base: str) -> bool:
    """
        Whether a dotted module is a package or under it.

        Parameters
        ----------
        module : str
            The module.
        base : str
            The package.

        Returns
        ----------
        bool
            True when it is.
    """
    return module == base or module.startswith(base + ".")


def _chain(model: _Model, name: ast.Name) -> list[ast.Attribute]:
    """
        Attribute accesses chained on a name (`a.b.c` gives the accesses of `b` and `c`).

        Parameters
        ----------
        model : _Model
            The file.
        name : ast.Name
            The name.

        Returns
        ----------
        list[ast.Attribute]
            The accesses, innermost first.
    """
    chain: list[ast.Attribute] = []
    node: ast.AST = name
    parent: ast.AST | None = model.parents.get(id(node))
    while isinstance(parent, ast.Attribute) and parent.value is node:
        chain.append(parent)
        node, parent = parent, model.parents.get(id(parent))
    return chain


def _names_at(model: _Model) -> dict[int, ast.Name]:
    """
        Name nodes of a file by offset.

        Parameters
        ----------
        model : _Model
            The file.

        Returns
        ----------
        dict[int, ast.Name]
            The names.
    """
    return {char_offset(model.layout, node.lineno, node.col_offset): node for node in ast.walk(model.tree) if isinstance(node, ast.Name)}


def _module_uses(model: _Model, binding: _ImportBinding, siblings: list[_ImportBinding], exporters: frozenset[str], old: str,
                 names: dict[int, ast.Name], attributes: Mapping[int, int]) -> list[int] | None:
    """
        Attributes to rename on the uses of a name bound to an exporting module or to a package holding one: in
        `alias.old`, `pkg.m.old`, the identifier `old`. Refused when the module (or a package on its path) is used as
        a value, or the name is rebound.

        Parameters
        ----------
        model : _Model
            The file.
        binding : _ImportBinding
            The import binding.
        siblings : list[_ImportBinding]
            Every import binding of the file (`import pkg.a` and `import pkg.b` both bind `pkg`).
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        old : str
            The name.
        names : dict[int, ast.Name]
            Name nodes by offset.
        attributes : Mapping[int, int]
            Offset of the attribute name of each access, by `id` of the access.

        Returns
        ----------
        list[int] | None
            Offsets of the attributes, or None (refused).
    """
    offsets: list[int] = []
    base: list[str] = binding.target.split(".")
    reached: list[list[str]] = [module.split(".") for module in exporters if _within(module, binding.target)]
    same: set[int] = {item.offset for item in siblings if item.name == binding.name and item.scope is binding.scope and item.target == binding.target}
    for scope in _affected(model.scopes, binding.scope, binding.name):
        for occurrence in scope.occurrences:
            if occurrence.name != binding.name or occurrence.offset in same:
                continue
            if occurrence.role in REBINDING_ROLES or occurrence.offset not in names:
                return None
            chain: list[ast.Attribute] = _chain(model, names[occurrence.offset])
            path: list[str] = base + [item.attr for item in chain]
            for module in reached:
                if path[:len(module)] == module:
                    if len(path) == len(module):
                        return None
                    if path[len(module)] == old:
                        attribute: int | None = attributes.get(id(chain[len(module) - len(base)]))
                        if attribute is None:
                            return None
                        offsets.append(attribute)
                elif module[:len(path)] == path:
                    return None
    return offsets


def _all_entries(model: _Model, old: str) -> list[int] | None:
    """
        Offsets of the contents of the entries of a module-level `__all__` (a literal list or tuple, assigned or
        extended with `+=`) equal to a name, written as plain strings.

        Parameters
        ----------
        model : _Model
            The file.
        old : str
            The name.

        Returns
        ----------
        list[int] | None
            The offsets, or None when an entry holding the name has a prefix or escapes.
    """
    offsets: list[int] = []
    text: str = model.layout.text
    for statement in model.tree.body:
        targets: list[Any] = statement.targets if isinstance(statement, ast.Assign) else [getattr(statement, "target", None)]
        if not any(isinstance(target, ast.Name) and target.id == ALL_NAME for target in targets):
            continue
        value: Any = getattr(statement, "value", None)
        if not isinstance(value, ast.List | ast.Tuple):
            continue
        for item in value.elts:
            if not (isinstance(item, ast.Constant) and item.value == old):
                continue
            start, end = node_span(model.layout, item)
            if end - start != len(old) + 2 or text[start] not in "'\"" or text[end - 1] != text[start]:
                return None
            offsets.append(start + 1)
    return offsets


def _strings_mention(tree: ast.AST, old: str, modules: frozenset[str]) -> Iterator[ast.Constant]:
    """
        String constants that may name the renamed object: equal to the name or to an exporting module, or parsing as
        an expression that uses the name (a string annotation).

        Parameters
        ----------
        tree : ast.AST
            The tree.
        old : str
            The name.
        modules : frozenset[str]
            Dotted names of the exporting modules.

        Returns
        ----------
        Iterator[ast.Constant]
            The constants.
    """
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if node.value == old or node.value in modules:
            yield node
            continue
        if old not in node.value:
            continue
        try:
            expression: ast.AST = ast.parse(node.value.strip(), mode="eval")
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        if any((isinstance(item, ast.Name) and item.id == old) or (isinstance(item, ast.Attribute) and item.attr == old) for item in ast.walk(expression)):
            yield node


def _file_part(model: _Model, old: str, new: str, exporters: frozenset[str], exporting: bool, defining: bool, extra: list[int], tops: frozenset[str],
               index: SymbolIndex) -> FileRename | None:
    """
        Part of a project rename in one file.

        Parameters
        ----------
        model : _Model
            The file.
        old : str
            The name.
        new : str
            Its new form.
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        exporting : bool
            Whether the file is an exporting module: its module-level binding is renamed.
        defining : bool
            Whether it is the file of the diagnostic.
        extra : list[int]
            Offsets of the strings of the defining file to rewrite (the name of a `TypeVar`).
        tops : frozenset[str]
            First-party top-level names.
        index : SymbolIndex
            The symbol index.

        Returns
        ----------
        FileRename | None
            The part (without offsets when the file needs no edit), or None (refused).
    """
    scopes: Scopes = model.scopes
    if scopes.unsupported:
        return None
    bindings: list[_ImportBinding] | None = _import_bindings(model, tops, index)
    if bindings is None:
        return None
    offsets: set[int] = set(extra)
    binding_scopes: set[int] = set()
    allowed_imports: set[int] = set()
    names: dict[int, ast.Name] = _names_at(model)
    attributes: dict[int, int] = {id(item.node): item.offset for item in scopes.attributes}
    for node in ast.walk(model.tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        package: str = relative_package(model.path, node.level, node.module)
        if package not in exporters:
            continue
        for alias in node.names:
            if alias.name != old:
                continue
            start, end = node_span(model.layout, alias)
            offset: int | None = _token_offset(model.layout, old, start, end)
            if offset is None:
                return None
            offsets.add(offset)
            if alias.asname and alias.asname != old:
                continue
            binding: _ImportBinding | None = next((item for item in bindings if item.name == old and start <= item.offset < end), None)
            if binding is None or binding.scope.kind == "class" or (binding.scope.kind == "module" and not exporting):
                return None
            allowed_imports.add(binding.offset)
            binding_scopes.add(binding.scope.index)
    if exporting and old in scopes.module.bound:
        binding_scopes.add(scopes.module.index)
    for scope_index in binding_scopes:
        owner: Scope = scopes.all[scope_index]
        affected: list[Scope] = _affected(scopes, owner, old)
        if _dynamic(affected):
            return None
        refused: frozenset[str] = frozenset({"nonlocal"}) if owner.kind == "module" else frozenset({"nonlocal", "global"})
        for scope in affected:
            for occurrence in scope.occurrences:
                if occurrence.name != old:
                    continue
                if occurrence.role in refused or (occurrence.role in ("import", "alias") and occurrence.offset not in allowed_imports):
                    return None
                offsets.add(occurrence.offset)
    followed: set[int] = set()
    for binding in bindings:
        if not any(_within(module, binding.target) for module in exporters):
            continue
        found: list[int] | None = _module_uses(model, binding, bindings, exporters, old, names, attributes)
        if found is None:
            return None
        offsets.update(found)
        followed.update(found)
    for item in scopes.attributes:
        if item.node.attr != old or item.offset in followed:
            continue
        if defining:
            return None
        root: ast.AST = item.node.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if not isinstance(root, ast.Name):
            continue
        owner_scope: Scope | None = resolve(scopes, item.scope, root.id)
        if any(binding.first_party and binding.name == root.id and binding.scope is owner_scope for binding in bindings):
            return None
    if defining and any(item.name == old for item in scopes.keywords):
        return None
    strings: list[int] = []
    if exporting:
        entries: list[int] | None = _all_entries(model, old)
        if entries is None:
            return None
        strings = entries + list(extra)
    rewritten: set[int] = set(strings)
    for constant in _strings_mention(model.tree, old, exporters):
        start = node_span(model.layout, constant)[0] + 1
        if constant.value != old or start not in rewritten:
            return None
    offsets.update(strings)
    names: set[str] = _identifiers(model.layout, 0, len(model.layout.text))
    if offsets and (new in names or new in scopes.strings or key_collision(names, old, new) is not None):
        return None
    return FileRename(model.path, tuple(sorted(offsets)), tuple(sorted(binding_scopes)), bool(strings))


def _unknown_users(context: FixContext, index: SymbolIndex, old: str, exporters: frozenset[str], touched: set[str]) -> bool:
    """
        Whether a file the plan does not read may use the name: a Python file that is not analysed or does not parse
        and holds the word, any other Python file holding it or an exporting module as a quoted string, or a project
        file of the root naming it (an entry point).

        Parameters
        ----------
        context : FixContext
            The fix context.
        index : SymbolIndex
            The symbol index.
        old : str
            The name.
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        touched : set[str]
            Files the plan read.

        Returns
        ----------
        bool
            True when one may (the rename is refused).
    """
    word: re.Pattern[str] = re.compile(rf"\b{re.escape(old)}\b")
    quoted: list[re.Pattern[str]] = [re.compile(QUOTED_TEMPLATE.format(re.escape(item))) for item in sorted({old, *exporters})]
    for source in context.project.files(LANGUAGE):
        if source.path in touched:
            continue
        text: str = "" if source.binary else source.text
        facts: ImportFacts | None = index.files.get(source.path)
        if source.skipped is not None or source.binary or facts is None or facts.broken:
            if source.binary or word.search(text):
                return True
            continue
        if any(pattern.search(text) for pattern in quoted):
            return True
    texts: dict[str, str] = dict(index.project_files)
    root: str = str(getattr(context, "root", "."))
    for name in ENTRY_POINT_FILES:
        if name in texts or root == ".":
            continue
        try:
            texts[name] = (Path(root) / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return any(word.search(text) for text in texts.values())


def _module_aliases(facts: ImportFacts, modules: frozenset[str]) -> set[str]:
    """
        Dotted paths under which a module makes exporting modules reachable: a module-level import of an exporting
        module, or of a package holding one, binds it as an attribute of the importing module (`from pkg import m as
        geometry` in `pkg/__init__.py` makes `pkg.geometry` the module `pkg.m`). A path already reached through the same
        binding is not extended again: `import pkg.m` in `pkg.use` gives `pkg.use.pkg.m` once, never
        `pkg.use.pkg.use.pkg.m` and so on (`_exporters` looped; plan 31, FIXQ-04).

        Parameters
        ----------
        facts : ImportFacts
            Imports of the importing module.
        modules : frozenset[str]
            Dotted names of the exporting modules.

        Returns
        ----------
        set[str]
            The new dotted paths.
    """
    bound: list[tuple[str, str]] = []
    for package, name, asname, top in facts.imports:
        if top:
            bound.append((asname or name, f"{package}.{name}"))
    for dotted, asname, top in facts.modules:
        if top:
            bound.append((asname, dotted) if asname else (dotted.split(".", 1)[0], dotted.split(".", 1)[0]))
    found: set[str] = set()
    for name, target in bound:
        for module in modules:
            if _within(module, target):
                found.update(f"{owner}.{name}{module[len(target):]}" for owner in facts.names
                             if not _within(module, f"{owner}.{name}"))
    return found


def _exporters(index: SymbolIndex, path: str, old: str) -> tuple[frozenset[str], frozenset[str]] | None:
    """
        Modules that export the name: the defining module (and every file of the same module, a stub), then each
        module that imports the name at module level from one of them without renaming it, and the paths under which
        a module binds one of them (`_module_aliases`), until nothing changes.

        Parameters
        ----------
        index : SymbolIndex
            The symbol index.
        path : str
            The defining file.
        old : str
            The name.

        Returns
        ----------
        tuple[frozenset[str], frozenset[str]] | None
            (dotted names of the exporting modules, paths of the exporting files), or None when the defining file is
            not indexed.
    """
    own: ImportFacts | None = index.files.get(path)
    if own is None or own.broken:
        return None
    modules: set[str] = set(own.names)
    paths: set[str] = {path}
    changed: bool = True
    while changed:
        size: tuple[int, int] = (len(modules), len(paths))
        paths.update(index.files_of(frozenset(modules)))
        for other in index.importers(frozenset(modules)):
            facts: ImportFacts = index.files[other]
            if any(top and name == old and package in modules and asname in (None, old) for package, name, asname, top in facts.imports):
                paths.add(other)
                modules.update(facts.names)
            modules.update(_module_aliases(facts, frozenset(modules)))
        changed = (len(modules), len(paths)) != size
    return frozenset(modules), frozenset(paths)


def project_rename_target(layout: FileLayout, tree: ast.Module, offset: int) -> str | None:
    """
        Public module-level name bound at an offset (a definition or an assignment), the names a project rename is
        for.

        Parameters
        ----------
        layout : FileLayout
            The file.
        tree : ast.Module
            Its tree.
        offset : int
            Offset of the identifier.

        Returns
        ----------
        str | None
            The name, or None.
    """
    scopes: Scopes = scopes_of(layout, tree)
    occurrence: Any = next((item for item in scopes.module.occurrences if item.offset == offset), None)
    if occurrence is None or occurrence.role not in ("def", "store") or _module_private(tree, occurrence.name):
        return None
    return str(occurrence.name)


def plan_project_rename(context: FixContext, path: str, layout: FileLayout, tree: ast.Module, offset: int, new: str, *,
                        strings: bool = False) -> ProjectRename | None:
    """
        Plan the rename of a public module-level name in its module and every first-party module that reaches it.

        Parameters
        ----------
        context : FixContext
            The fix context (its project view).
        path : str
            The defining file (the file of the diagnostic).
        layout : FileLayout
            Its layout.
        tree : ast.Module
            Its tree.
        offset : int
            Offset of the binding (the diagnostic).
        new : str
            The new name.
        strings : bool
            The name is a type variable: the name string of its `TypeVar` call is renamed too.

        Returns
        ----------
        ProjectRename | None
            The plan, or None when it must be refused.
    """
    old: str | None = project_rename_target(layout, tree, offset)
    index: SymbolIndex | None = _symbol_index(context)
    if old is None or index is None or not _usable(new, old):
        return None
    found: tuple[frozenset[str], frozenset[str]] | None = _exporters(index, path, old)
    if found is None:
        return None
    exporters, exporting = found
    hints: Any = fix_hints(context)
    if any(module.split(".", 1)[0] in hints.third_party for module in exporters):
        return None
    tops: frozenset[str] = frozenset(hints.first_party)
    touched: list[str] = sorted({*exporting, *index.importers(exporters)} - {path})
    parts: list[FileRename] = []
    for other in [path, *touched]:
        defining: bool = other == path
        model: _Model | None = _model(context, other, layout if defining else None)
        if model is None:
            return None
        extra: list[int] = _type_var_strings(layout, tree, old) if defining and strings else []
        part: FileRename | None = _file_part(model, old, new, exporters, other in exporting, defining, extra, tops, index)
        if part is None:
            return None
        if part.offsets:
            parts.append(part)
    if not parts or parts[0].path != path or _unknown_users(context, index, old, exporters, {path, *touched}):
        return None
    return ProjectRename(old, new, path, tuple(parts))


def _map_imports(tree: ast.AST, old: str, new: str) -> None:
    """
        Write the old name back in the imported names (`from m import new`) holding the new one.

        Parameters
        ----------
        tree : ast.AST
            The tree, changed in place.
        old : str
            The old name.
        new : str
            The new name.

        Returns
        ----------
        None
            Nothing.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.alias) and node.name == new:
            node.name = old


def project_alpha_proof(before: FileLayout, after: FileLayout, old: str, new: str, part: FileRename) -> bool:
    """
        Alpha proof of the part of a project rename in one file: the new name is no identifier nor string of the old
        text, the new tree with the new name mapped back (identifiers, imported names and, for a part that rewrites
        strings, string constants) is the old tree, and each renamed binding is bound under the new name only and used
        as often as before.

        Parameters
        ----------
        before : FileLayout
            The file before the rename.
        after : FileLayout
            The file after it.
        old : str
            The old name.
        new : str
            The new name.
        part : FileRename
            The part of the file.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old_tree: ast.Module | None = parse(before.text)
    new_tree: ast.Module | None = parse(after.text)
    mapped: ast.Module | None = parse(after.text)
    if old_tree is None or new_tree is None or mapped is None or new in _identifiers(before, 0, len(before.text)):
        return False
    if any(isinstance(node, ast.Constant) and node.value == new for node in ast.walk(old_tree)):
        return False
    _map_back(mapped, old, new, part.strings)
    _map_imports(mapped, old, new)
    expected: str | None = _dump(old_tree)
    if expected is None or _dump(mapped) != expected or _dump(new_tree) == expected:
        return False
    old_scopes: Scopes = scopes_of(before, old_tree)
    new_scopes: Scopes = scopes_of(after, new_tree)
    if len(old_scopes.all) != len(new_scopes.all):
        return False
    for position in part.scopes:
        if position >= len(new_scopes.all):
            return False
        scope: Scope = new_scopes.all[position]
        if old in scope.bound or new not in scope.bound:
            return False
        if _reference_count(new_scopes, scope, new) != _reference_count(old_scopes, old_scopes.all[position], old):
            return False
    return True


def _call_target(model: _Model, call: ast.Call, scope: Scope, bindings: list[_ImportBinding], exporters: frozenset[str], function: str) -> bool:
    """
        Whether a call of a file resolves to a function of the exporting modules: `f(...)` with `f` bound by an import of
        it (`from m import f`, `from m import f as g`), or `alias.f(...)` with `alias` bound to an exporting module or a
        package holding one (`import m`, `import pkg.m`, `from pkg import m`).

        Parameters
        ----------
        model : _Model
            The file.
        call : ast.Call
            The call.
        scope : Scope
            The scope of the call.
        bindings : list[_ImportBinding]
            Import bindings of the file.
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        function : str
            The function name.

        Returns
        ----------
        bool
            True when the call is a call of the function.
    """
    path: list[str] = []
    node: ast.AST = call.func
    while isinstance(node, ast.Attribute):
        path.insert(0, node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return False
    owner: Scope | None = resolve(model.scopes, scope, node.id)
    for binding in bindings:
        if binding.name != node.id or binding.scope is not owner:
            continue
        dotted: str = ".".join([binding.target, *path])
        if any(dotted == f"{module}.{function}" for module in exporters):
            return True
    return False


def _escaping_import(model: _Model, bindings: list[_ImportBinding], exporters: frozenset[str], function: str) -> bool:
    """
        Whether a file uses an imported binding of the function, or a module attribute that reaches it, other than by
        calling it (passed, stored, wrapped in `partial`): its keyword arguments could then be given where the plan
        cannot see them.

        Parameters
        ----------
        model : _Model
            The file.
        bindings : list[_ImportBinding]
            Import bindings of the file.
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        function : str
            The function name.

        Returns
        ----------
        bool
            True when one is.
    """
    targets: set[str] = {f"{module}.{function}" for module in exporters}
    names: set[str] = {binding.name for binding in bindings if binding.target in targets}
    called: set[int] = {id(node.func) for node in ast.walk(model.tree) if isinstance(node, ast.Call)}
    for node in ast.walk(model.tree):
        if id(node) in called or not isinstance(getattr(node, "ctx", None), ast.Load):
            continue
        if isinstance(node, ast.Name) and node.id in names:
            return True
        if isinstance(node, ast.Attribute) and node.attr == function and not isinstance(model.parents.get(id(node)), ast.Attribute):
            path: list[str] = []
            root: ast.AST = node
            while isinstance(root, ast.Attribute):
                path.insert(0, root.attr)
                root = root.value
            if isinstance(root, ast.Name) and any(binding.name == root.id and ".".join([binding.target, *path]) in targets for binding in bindings):
                return True
    return False


def _keyword_part(model: _Model, old: str, exporters: frozenset[str], function: str, tops: frozenset[str], index: SymbolIndex,
                  defining: bool) -> list[int] | None:
    """
        Keyword arguments `old=` of the calls of a file that resolve to the function, when the function is only called
        in the file (`_escaping_import`, and `_escapes` in its own module: then no other callable can be it, so the
        `old=` of another call is left alone), no call of it unpacks a mapping (`**kwargs`), and no string of the file
        holds its name (`getattr(m, "f")`).

        Parameters
        ----------
        model : _Model
            The file.
        old : str
            The parameter.
        exporters : frozenset[str]
            Dotted names of the exporting modules.
        function : str
            The function name.
        tops : frozenset[str]
            First-party top-level names.
        index : SymbolIndex
            The symbol index.
        defining : bool
            Whether the file defines the function (its calls are by its plain name, bound at module level).

        Returns
        ----------
        list[int] | None
            Offsets of the keywords, or None (refused).
    """
    scopes: Scopes = model.scopes
    if scopes.unsupported:
        return None
    bindings: list[_ImportBinding] | None = _import_bindings(model, tops, index)
    if bindings is None or (not defining and _escaping_import(model, bindings, exporters, function)) or (defining and _escapes(scopes, function)):
        return None
    def targets(call: ast.Call, scope: Scope) -> bool:
        if defining and isinstance(call.func, ast.Name) and call.func.id == function:
            return resolve(scopes, scope, function) is scopes.module
        return _call_target(model, call, scope, bindings, exporters, function)

    if _named_in_strings(model, function):
        return None
    offsets: list[int] = [item.offset for item in scopes.keywords if item.name == old and targets(item.call, item.scope)]
    if any(isinstance(node, ast.Call) and _names_function(node, function) and any(keyword.arg is None for keyword in node.keywords)
           for node in ast.walk(model.tree)):
        return None
    return offsets


def _named_in_strings(model: _Model, name: str) -> bool:
    """
        Whether a string constant of a file other than an entry of `__all__` is a name (`getattr(m, "f")`, a registry
        key): the function may then be reached where the plan cannot see it.

        Parameters
        ----------
        model : _Model
            The file.
        name : str
            The name.

        Returns
        ----------
        bool
            True when one is.
    """
    for node in ast.walk(model.tree):
        if not (isinstance(node, ast.Constant) and node.value == name):
            continue
        owner: ast.AST | None = model.parents.get(id(node))
        while owner is not None and not isinstance(owner, ast.Assign | ast.AugAssign | ast.AnnAssign | ast.stmt):
            owner = model.parents.get(id(owner))
        targets: list[ast.AST] = list(owner.targets) if isinstance(owner, ast.Assign) else [owner.target] if isinstance(owner, ast.AugAssign | ast.AnnAssign) else []
        if not any(isinstance(target, ast.Name) and target.id == ALL_NAME for target in targets):
            return True
    return False


def _names_function(call: ast.Call, function: str) -> bool:
    """
        Whether a call names the function by its last name (`f(...)`, `m.f(...)`): such a call with `**` is refused,
        whatever it resolves to.

        Parameters
        ----------
        call : ast.Call
            The call.
        function : str
            The function name.

        Returns
        ----------
        bool
            True when it may be.
    """
    node: ast.AST = call.func
    return (isinstance(node, ast.Name) and node.id == function) or (isinstance(node, ast.Attribute) and node.attr == function)


def plan_argument_rename(context: FixContext, path: str, layout: FileLayout, tree: ast.Module, offset: int, new: str) -> ProjectRename | None:
    """
        Plan the rename of a parameter of a public module-level function (plan 31, FIXQ-04, IDEAS 1.7): the parameter in
        the function, and the keyword arguments `old=` of the calls that resolve to the function in its module and in
        every first-party module that reaches it (`_exporters`). Refused: a decorated function, a parameter that `new`
        already names, the function used other than by calling it, a call of it with `**`, a string holding the
        parameter in a file that reaches it or an unread file mentioning it (`_unknown_users`), a string holding the
        function name, a third-party module, and every refusal of a local rename. The `old=` of a call of another
        callable is left alone: the function is only called by its names, so no other callable can be it.

        Parameters
        ----------
        context : FixContext
            The fix context (its project view).
        path : str
            The defining file (the file of the diagnostic).
        layout : FileLayout
            Its layout.
        tree : ast.Module
            Its tree.
        offset : int
            Offset of the parameter (the diagnostic).
        new : str
            The new name.

        Returns
        ----------
        ProjectRename | None
            The plan (the defining file first), or None when it must be refused.
    """
    scopes: Scopes = scopes_of(layout, tree)
    if scopes.unsupported:
        return None
    located: tuple[Scope, str] | None = _occurrence_scope(scopes, offset)
    if located is None or located[1] != "arg":
        return None
    scope: Scope = located[0]
    function: ast.FunctionDef | ast.AsyncFunctionDef | None = _function_of(scopes, scope)
    old: str = next((item.name for item in scope.occurrences if item.offset == offset), "")
    if function is None or scope.parent is not scopes.module or function.decorator_list or _module_private(tree, function.name) or not _usable(new, old):
        return None
    arguments: ast.arguments = function.args
    names: set[str] = {item.arg for item in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}
    names.update(item.arg for item in (arguments.vararg, arguments.kwarg) if item is not None)
    if new in names or old in scopes.strings:
        return None
    local: list[int] | None = _local_offsets(scopes, layout, scope, old, new)
    index: SymbolIndex | None = _symbol_index(context)
    if local is None or index is None:
        return None
    found: tuple[frozenset[str], frozenset[str]] | None = _exporters(index, path, function.name)
    if found is None:
        return None
    exporters, exporting = found
    hints: Any = fix_hints(context)
    if any(module.split(".", 1)[0] in hints.third_party for module in exporters):
        return None
    tops: frozenset[str] = frozenset(hints.first_party)
    touched: list[str] = sorted({*exporting, *index.importers(exporters)} - {path})
    defining_model: _Model = _Model(path, layout, tree, scopes, parent_map(tree))
    own: list[int] | None = _keyword_part(defining_model, old, exporters, function.name, tops, index, True)
    if own is None:
        return None
    parts: list[FileRename] = [FileRename(path, tuple(sorted({*local, *own})), (scope.index,))]
    for other in touched:
        model: _Model | None = _model(context, other)
        if model is None or old in model.scopes.strings:
            return None
        keywords: list[int] | None = _keyword_part(model, old, exporters, function.name, tops, index, False)
        if keywords is None:
            return None
        if keywords:
            names: set[str] = _identifiers(model.layout, 0, len(model.layout.text))
            if new in names or key_collision(names, old, new) is not None:
                return None
            parts.append(FileRename(other, tuple(sorted(keywords))))
    if _unknown_users(context, index, old, exporters, {path, *touched}):
        return None
    return ProjectRename(old, new, path, tuple(parts))
