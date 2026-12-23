"""
    Rename fixer of the C++ addon (plan 28, C-38 to C-42): a name a `cpp:naming` check reports is written in the style
    of the check (`naming.conforming_name`, CPP6), at its declaration and at every reference the scope resolver binds to
    it (`scopes.binding_of`, CPP1). A block-scope name is renamed in its scope. A namespace-scope name, a member or a
    macro is renamed in its file when the file is a source file and no other file of the project names the old or the
    new spelling (`references` facts of the C++ index, CPP3, and the C uses of the project); without a project view only
    names of internal linkage are renamed. Otherwise (a header, or a name other files use) it is renamed in every file
    of the project that names it, as one multi-file fix (C-40, C6): only when the index lists every file's spellings,
    each such file is the header that declares the name (its home) or includes it, and each token of the spelling in
    each file may only name that entity (`scopes.spelling_references`). The backticked mentions of the old name in the
    comments of its region (`` `old` ``, as comment templates write them) are renamed too, and a file or project rename
    starts its declaration edit at the start of the declaration line, so that a comment template of the same pass
    waits for the next pass and writes the new name. The proof `references_bound` checks, in each edited file, that the
    fixed text holds the same tokens but the renamed ones (comments compared after mapping the mentions), and that the
    same tokens are bound to the renamed declaration.

    Every rename is refused when another name of the file, a macro of the project or, for a project rename, a name any
    project file references shares the collision key of the new name (`collision_key`: lower case, no underscores;
    plan 37, HARDEN-01): `fooBar` and `FooBar` never both become `foo_bar`. A name a file outside the project uses
    (`is_used_outside`, a public name of a library) is never renamed (plan 37, HARDEN-02).
"""
import bisect
import dataclasses
import posixpath
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.fixers import Edit, FixContext
from jccs_cpp.constants import FUNCTION_DECLARATION_KINDS, LANGUAGES, SCOPE_TARGETS, STD_TEMPLATES, STD_TYPES
from jccs_cpp.errors import CppSettingsError
from jccs_cpp.facts import transitive_includes
from jccs_cpp.fixers.common import (ProvenFixer, analysed, diagnostic_context, diagnostic_position, innermost, is_header, project_paths,
                                    project_sources, resolved_include)
from jccs_cpp.lexer import CppToken
from jccs_cpp.naming import conforming_name
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.declarations import CppNaming, Entity, ScanContext, collect_entities
from jccs_cpp.primitives.layout import declaration_start, line_start_offset
from jccs_cpp.scopes import (Binding, binding_of, clashes, directive_name, directive_of, entity_at, identifiers, scope_names,
                             spelling_references)
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import renamed_only


__all__ = ["LIBRARY_NAMES", "Rename", "RenamePlan", "collision_key", "key_collision", "mention", "named_elsewhere"]


# Names the language or the libraries need (special member names, range and container protocols, `main`): a
# namespace-scope name or a member with one of them is never renamed, and no name is renamed to one of them.
LIBRARY_NAMES: frozenset[str] = STD_TYPES | STD_TEMPLATES | frozenset({
    "main", "begin", "end", "cbegin", "cend", "rbegin", "rend", "size", "empty", "data", "swap", "get", "hash",
    "operator", "std", "what", "push_back", "emplace_back", "value_type", "iterator", "const_iterator", "reference",
    "pointer", "size_type", "difference_type", "key_type", "mapped_type", "element_type", "type", "value",
})

# Declarations a comment template documents (the template goes above their first line, `template<...>` included).
TEMPLATED_ITEMS: frozenset[str] = frozenset({
    "function_definition", "function_declaration", "class_definition", "enum_definition", "alias_declaration", "concept_definition",
    "variable_declaration", "field_declaration",
})

# Entity kinds whose calls may bind by overload resolution or argument-dependent lookup to another function.
CALLABLE_TARGETS: frozenset[str] = frozenset({"function", "method"})

# Most project rename plans kept in memory: the plan is asked by `propose` and by the proof of each edited file.
PLAN_CACHE_SIZE: int = 8

# Project rename plans, by (path, text, line, column, parameters) of the diagnostic, with the index they were built on.
_PLANS: "OrderedDict[tuple[Any, ...], tuple[Any, RenamePlan | None]]" = OrderedDict()


@dataclass(frozen=True, slots=True)
class RenamePlan:
    """
        What a rename edits: the binding in the file of the diagnostic, and for a project rename (C-40) the tokens of
        each other file that names the entity.
        (dataclass)

        Attributes
        ----------
        binding : Binding
            Binding in the file of the diagnostic (kind `local`, `file`, `macro` or `project`).
        new : str
            The new name.
        target : str
            Entity kind of the renamed entity.
        others : tuple[tuple[str, tuple[int, ...]], ...]
            Other files of a project rename: (path, token indexes), in path order.
        units : Mapping[str, CppUnit]
            Units of the other files, by path.
        scopes : frozenset[str]
            Type and namespace names a qualified use may name (project rename).
    """

    binding: Binding
    new: str
    target: str
    others: tuple[tuple[str, tuple[int, ...]], ...] = ()
    units: Mapping[str, CppUnit] = dataclasses.field(default_factory=lambda: MappingProxyType({}))
    scopes: frozenset[str] = frozenset()


def _sorted_contains(items: list[str], name: str) -> bool:
    """
        Whether a sorted list holds a name.

        Parameters
        ----------
        items : list[str]
            Sorted names.
        name : str
            The name.

        Returns
        ----------
        bool
            True when present.
    """
    position: int = bisect.bisect_left(items, name)
    return position < len(items) and items[position] == name


def named_elsewhere(context: FixContext, names: Iterable[str]) -> bool:
    """
        Whether another file of the project names a spelling: a C++ file whose `references` facts hold it (CPP3), or a
        C file that uses it. Unknown facts count as naming it.

        Parameters
        ----------
        context : FixContext
            The context (its project view must be available).
        names : Iterable[str]
            The spellings.

        Returns
        ----------
        bool
            True when another file may name one of them.
    """
    wanted: tuple[str, ...] = tuple(names)
    index: Any = context.project.index()
    files: Mapping[str, Any] = index.data.get("facts", {}) if index is not None else MappingProxyType({})
    for path, facts in files.items():
        if path == context.source.path:
            continue
        references: Any = getattr(facts, "references", None)
        if references is None or any(_sorted_contains(references, name) for name in wanted):
            return True
    return any(context.project.is_used_outside(name) for name in wanted)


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


def key_collision(names: Iterable[str], old: str, new: str) -> bool:
    """
        Whether a name other than the renamed one shares the collision key of the new name (plan 37, HARDEN-01):
        renamed in the same pass, it could get the same new name (`fooBar` and `FooBar` both becoming `foo_bar`).

        Parameters
        ----------
        names : Iterable[str]
            Names in scope (identifiers of a file, macros and references of the project).
        old : str
            The renamed name.
        new : str
            Its new form.

        Returns
        ----------
        bool
            True when one does.
    """
    key: str = collision_key(new)
    return any(name != old and collision_key(name) == key for name in names)


def _project_macros(context: FixContext) -> frozenset[str]:
    """
        Macro names of the other files of the project (C++ facts and C macros).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        frozenset[str]
            The names (empty without a project view).
    """
    if not context.project.available:
        return frozenset()
    names: set[str] = set(context.project.macro_names())
    index: Any = context.project.index()
    files: Mapping[str, Any] = index.data.get("facts", {}) if index is not None else MappingProxyType({})
    for path, facts in files.items():
        if path != context.source.path:
            names.update(str(item.get("name") or "") for item in getattr(facts, "macros", ()))
    return frozenset(names - {""})


def _internal(entity: Entity) -> bool:
    """
        Whether a declaration has internal linkage or none outside the file: inside an unnamed namespace, or a `static`
        function or variable of namespace scope.

        Parameters
        ----------
        entity : Entity
            The entity.

        Returns
        ----------
        bool
            True when no other translation unit can name it.
    """
    node: CppNode | None = entity.node
    while node is not None:
        if node.kind == "namespace_definition" and node.fields.get("unnamed"):
            return True
        node = node.parent
    owner: CppNode = entity.node.parent if entity.node.kind == "declarator" and entity.node.parent is not None else entity.node
    return "static" in (owner.fields.get("storage") or ()) and owner.fields.get("scope") in ("file", "namespace")


def _may_override(unit: CppUnit, name: str) -> bool:
    """
        Whether a function of a spelling may override or be overridden from outside the file: marked `override` or
        `final`, or a method of a class with bases.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : str
            The spelling.

        Returns
        ----------
        bool
            True when it may.
    """
    for node in unit.nodes(*FUNCTION_DECLARATION_KINDS):
        if node.fields.get("name") != name:
            continue
        if node.fields.get("override") or node.fields.get("final"):
            return True
        owner: CppNode | None = node.nearest("class_definition")
        if owner is not None and owner.fields.get("bases"):
            return True
    return False


def _is_header(context: FixContext) -> bool:
    """
        Whether the file being fixed is a C++ header (its names are seen by every file that includes it).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        bool
            True for a header.
    """
    return not str(context.source.kind or "").endswith("source")


def mention(name: str) -> str:
    """
        How a comment template mentions a name: the name between backticks.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            `` `name` ``.
    """
    return f"`{name}`"


def _comment_edits(unit: CppUnit, binding: Binding, new: str) -> Iterator[Edit]:
    """
        Edits that rewrite the backticked mentions of the old name (`` `old` ``, as comment templates write them) in the
        comments of the region of a binding.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        binding : Binding
            The binding.
        new : str
            The new name.

        Returns
        ----------
        Iterator[Edit]
            One edit per mention.
    """
    old_text: str = mention(binding.name)
    start, end = binding.region
    for token in unit.tokens[start:end]:
        if token.kind != "comment":
            continue
        position: int = token.text.find(old_text)
        while position >= 0:
            yield Edit(token.offset + position, token.offset + position + len(old_text), mention(new))
            position = token.text.find(old_text, position + len(old_text))


def _anchored(text: str, unit: CppUnit, binding: Binding, edits: list[Edit]) -> tuple[Edit, ...]:
    """
        The edits of a file rename with those of its declaration line merged into one edit that starts where a comment
        template of the declaration would be inserted (the start of the line of the declaration): a template fix of the
        same pass then conflicts with the rename and waits for the next pass, which writes the new name.

        Parameters
        ----------
        text : str
            Text of the file.
        unit : CppUnit
            The unit.
        binding : Binding
            The binding (kind `file`).
        edits : list[Edit]
            The edits, sorted.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, sorted.
    """
    declaration: Any = unit.tokens[binding.declaration]
    item: CppNode | None = innermost(unit, TEMPLATED_ITEMS, declaration.line, declaration.column)
    if item is not None and (item.first is None or item.last is None or not item.first.index <= declaration.index <= item.last.index):
        item = None
    first: Any = declaration_start(item).first if item is not None else None
    start_token: Any = first if first is not None and first.index <= declaration.index else declaration
    offset: int = line_start_offset(unit, start_token.line)
    inside: list[Edit] = [edit for edit in edits if offset <= edit.start and edit.end <= declaration.end_offset]
    if any(edit.start < offset < edit.end or edit.start < declaration.end_offset < edit.end for edit in edits):
        return tuple(edits)
    segment: str = text[offset:declaration.end_offset]
    for edit in sorted(inside, reverse=True):
        segment = segment[:edit.start - offset] + edit.replacement + segment[edit.end - offset:]
    merged: list[Edit] = [edit for edit in edits if edit not in inside]
    merged.append(Edit(offset, declaration.end_offset, segment))
    return tuple(sorted(merged))


def _unit_of(context: FixContext, source: SourceFile) -> CppUnit:
    """
        Unit of another file of the project, analysed as the check did (`common.analysed`: the unit of the project
        view when it holds that content).

        Parameters
        ----------
        context : FixContext
            The context (its project view and settings are used).
        source : SourceFile
            The file.

        Returns
        ----------
        CppUnit
            The unit.
    """
    return analysed(dataclasses.replace(context, source=source))


def _declares(unit: CppUnit, entity: Entity) -> bool:
    """
        Whether a unit declares a name of the family of an entity outside block scope (the home of a project rename).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        entity : Entity
            The renamed entity.

        Returns
        ----------
        bool
            True when it does.
    """
    family: str = "object" if entity.target in ("variable", "constant") else entity.target
    for other in collect_entities(unit):
        other_family: str = "object" if other.target in ("variable", "constant") else other.target
        if other.name == entity.name and other_family == family:
            return True
    return False


def _includes(index: Any, path: str, home: str) -> bool:
    """
        Whether a file is the home header of a rename or includes it, directly or not.

        Parameters
        ----------
        index : Any
            The C++ index.
        path : str
            The file.
        home : str
            The home header.

        Returns
        ----------
        bool
            True when the file sees the declarations of the home header.
    """
    return path == home or home in transitive_includes(index, path)


def _home_include(context: FixContext, index: Any, unit: CppUnit, path: str, home: str) -> int | None:
    """
        Index of the first token of the first `#include` of a file that brings the home header in.

        Parameters
        ----------
        context : FixContext
            The context.
        index : Any
            The C++ index.
        unit : CppUnit
            Unit of the file.
        path : str
            The file.
        home : str
            The home header.

        Returns
        ----------
        int | None
            The token index, or None when no include of the file brings it.
    """
    paths: frozenset[str] = project_paths(context)
    for node in unit.nodes("include"):
        target: str | None = resolved_include(context, str(node.fields.get("target", "")), path, paths)
        if target is not None and node.first is not None and _includes(index, target, home):
            return node.first.index
    return None


def _project_scopes(files: Mapping[str, Any], units: Iterable[CppUnit]) -> frozenset[str]:
    """
        Names a qualified use may name in a project rename: the classes and namespaces of the facts of every C++ file,
        and the types and namespaces the units of the edited files declare.

        Parameters
        ----------
        files : Mapping[str, Any]
            Facts by path.
        units : Iterable[CppUnit]
            Units of the edited files.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    names: set[str] = set()
    for facts in files.values():
        names.update(str(item.get("name") or "") for item in getattr(facts, "classes", ()))
        for item in getattr(facts, "namespaces", ()):
            names.update(str(item.get("name") or "").split("::"))
    for unit in units:
        names.update(scope_names(unit))
    return frozenset(names - {""})


def _macro_tokens(context: FixContext, index: Any, units: Mapping[str, CppUnit], name: str, home: str,
                  entity: Entity) -> dict[str, tuple[int, ...]] | None:
    """
        Tokens of a macro defined in a header, in every file that names it (C-40): refused when the header names it
        before its `#define` (a default of a build flag), when another file defines it, when any file `#undef`s it, and
        when a file names it before the include that brings the header in.

        Parameters
        ----------
        context : FixContext
            The context.
        index : Any
            The C++ index.
        units : Mapping[str, CppUnit]
            Units of the files that name it, the header included.
        name : str
            The macro name.
        home : str
            The header that defines it.
        entity : Entity
            The macro entity of the header.

        Returns
        ----------
        dict[str, tuple[int, ...]] | None
            Token indexes by path, or None when a token may not be the macro.
    """
    result: dict[str, tuple[int, ...]] = {}
    for path, unit in units.items():
        tokens: list[CppToken] = list(identifiers(unit, name))
        if path == home:
            if not tokens or entity.token is None or tokens[0].index != entity.token.index:
                return None
        else:
            start: int | None = _home_include(context, index, unit, path, home)
            if start is None or any(token.index < start for token in tokens):
                return None
            if any(node.fields.get("name") == name for node in unit.nodes("macro_definition")):
                return None
        for token in tokens:
            directive: CppToken | None = directive_of(unit, token)
            if directive is not None and directive_name(directive) == "undef":
                return None
        result[path] = tuple(token.index for token in tokens)
    return result


def _cached_plan(key: tuple[Any, ...], index: Any) -> tuple[bool, "RenamePlan | None"]:
    """
        A project plan built before on the same index.

        Parameters
        ----------
        key : tuple[Any, ...]
            Key of the diagnostic.
        index : Any
            The C++ index of the run.

        Returns
        ----------
        tuple[bool, RenamePlan | None]
            (found, plan).
    """
    entry: tuple[Any, RenamePlan | None] | None = _PLANS.get(key)
    if entry is None or entry[0] is not index:
        return False, None
    _PLANS.move_to_end(key)
    return True, entry[1]


def _remember_plan(key: tuple[Any, ...], index: Any, plan: "RenamePlan | None") -> "RenamePlan | None":
    """
        Keep a project plan for the proofs of its files.

        Parameters
        ----------
        key : tuple[Any, ...]
            Key of the diagnostic.
        index : Any
            The C++ index of the run.
        plan : RenamePlan | None
            The plan.

        Returns
        ----------
        RenamePlan | None
            The plan.
    """
    _PLANS[key] = (index, plan)
    while len(_PLANS) > PLAN_CACHE_SIZE:
        _PLANS.popitem(last=False)
    return plan


def project_plan(context: FixContext, unit: CppUnit, entity: Entity, new: str) -> "RenamePlan | None":
    """
        Plan of a project rename (plan 28, C-40): the entity is renamed in every C++ file of the project that names it,
        as one multi-file fix. Refused: no project view or index, a file whose spellings are unknown (the index cannot
        list every reference), a new name any file already names or a macro of the project, a name a C file uses,
        a library name; no home header (the file of the diagnostic when it is a header, else a header it includes that
        declares the name), a file naming it that does not include the home header; for a function or a method, an
        override or a method of a class with bases, a call in a template, a `using namespace` of a namespace outside the
        project; a name of internal linkage in a source file; a token of the spelling that may name something else
        (`scopes.spelling_references`). A macro must be defined in a header (see `_macro_tokens`).

        Parameters
        ----------
        context : FixContext
            Context of the file of the diagnostic.
        unit : CppUnit
            Its unit.
        entity : Entity
            The reported entity.
        new : str
            The new name.

        Returns
        ----------
        RenamePlan | None
            The plan, or None when the rename is refused.
    """
    project: Any = context.project
    if not project.available or entity.token is None or entity.name in LIBRARY_NAMES or new in LIBRARY_NAMES:
        return None
    index: Any = project.index()
    if index is None:
        return None
    key: tuple[Any, ...] = (context.source.path, context.source.text, entity.token.index, entity.target, new)
    found, cached = _cached_plan(key, index)
    if found:
        return cached
    return _remember_plan(key, index, _build_project_plan(context, unit, entity, new, index))


def _build_project_plan(context: FixContext, unit: CppUnit, entity: Entity, new: str, index: Any) -> "RenamePlan | None":
    """
        Build the plan of `project_plan` (not cached).

        Parameters
        ----------
        context : FixContext
            Context of the file of the diagnostic.
        unit : CppUnit
            Its unit.
        entity : Entity
            The reported entity.
        new : str
            The new name.
        index : Any
            The C++ index.

        Returns
        ----------
        RenamePlan | None
            The plan, or None.
    """
    project: Any = context.project
    main: str = context.source.path
    name: str = entity.name
    files: Mapping[str, Any] = index.data.get("facts", {})
    if main not in files or entity.token is None:
        return None
    naming: list[str] = []
    macros: set[str] = set(project.macro_names())
    for path, facts in files.items():
        references: Any = getattr(facts, "references", None)
        if references is None or _sorted_contains(references, new) or key_collision(references, name, new):
            return None
        if _sorted_contains(references, name):
            naming.append(path)
        macros.update(str(item.get("name") or "") for item in getattr(facts, "macros", ()))
    if main not in naming or new in macros or project.is_used_outside(name) or project.is_used_outside(new):
        return None
    if entity.target != "macro" and name in macros:
        return None
    sources: dict[str, SourceFile] = project_sources(context)
    if any(path not in sources for path in naming if path != main):
        return None
    units: dict[str, CppUnit] = {path: unit if path == main else _unit_of(context, sources[path]) for path in naming}
    if is_header(context):
        home: str | None = main
    elif entity.target == "macro":
        home = None
    else:
        home = next((path for path in transitive_includes(index, main) if path in units and not str(sources[path].kind or "").endswith("source")
                     and _declares(units[path], entity)), None)
    if home is None or any(not _includes(index, path, home) for path in naming):
        return None
    if entity.target == "macro":
        tokens: dict[str, tuple[int, ...]] | None = _macro_tokens(context, index, units, name, home, entity)
        if tokens is None:
            return None
        scopes: frozenset[str] = frozenset()
    else:
        scopes = _project_scopes(files, units.values())
        tokens = {}
        for path in naming:
            other: CppUnit = units[path]
            if entity.target in CALLABLE_TARGETS and (_may_override(other, name) or any(
                    str(node.fields.get("name") or "").lstrip(":").split("::")[0] not in scopes for node in other.nodes("using_directive"))):
                return None
            source_file: bool = str(sources[path].kind if path in sources else context.source.kind or "").endswith("source")
            if source_file and any(_internal(item) for item in collect_entities(other) if item.name == name):
                return None
            found: tuple[int, ...] | None = spelling_references(other, name, entity.target, scopes, entity.target in CALLABLE_TARGETS)
            if found is None:
                return None
            tokens[path] = found
    if entity.token.index not in tokens.get(main, ()):
        return None
    binding: Binding = Binding(name, "project", entity.token.index, tokens[main], (0, len(unit.tokens)))
    others: tuple[tuple[str, tuple[int, ...]], ...] = tuple((path, tokens[path]) for path in sorted(tokens) if path != main and tokens[path])
    return RenamePlan(binding, new, entity.target, others, MappingProxyType({path: units[path] for path, _ in others}), scopes)


class Rename(ProvenFixer):
    """
        Rename a reported name in the style of its check (plan 28, C-38 to C-42): block-scope entities in their scope,
        namespace-scope entities and members in the whole file when no other file can name them, macros from their
        `#define` when nothing before names them and no include follows; otherwise, in every file of the project that
        names them, as one multi-file fix (C-40, `project_plan`). A type prefix matched by `forbid_pattern` (NL.5) is
        dropped. Refused: a new name that is a keyword, reserved, a library name, a macro, or already used where the
        binding is searched; overloads that may override a base; names the check allows (`allow_names`).
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `rename`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `references_bound`.
    """

    kind = "rename"
    description = "Rename the name in the style of the rule, at its declaration and every reference in the project."
    proofs = ("references_bound",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rename the entity at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit per reference (the edits of other files carry their path), or none.
        """
        unit: CppUnit = analysed(context)
        plan: RenamePlan | None = self.plan(context, unit)
        if plan is None:
            return ()
        binding: Binding = plan.binding
        new: str = plan.new
        edits: list[Edit] = [Edit(unit.tokens[index].offset, unit.tokens[index].end_offset, new) for index in binding.references]
        edits.extend(_comment_edits(unit, binding, new))
        edits.sort()
        result: tuple[Edit, ...] = _anchored(context.source.text, unit, binding, edits) if binding.kind in ("file", "project") else tuple(edits)
        extra: list[Edit] = []
        for path, references in plan.others:
            other: CppUnit = plan.units[path]
            region: Binding = Binding(binding.name, "project", -1, references, (0, len(other.tokens)))
            extra.extend(Edit(other.tokens[index].offset, other.tokens[index].end_offset, new, path) for index in references)
            extra.extend(Edit(edit.start, edit.end, edit.replacement, path) for edit in _comment_edits(other, region, new))
        return result + tuple(sorted(extra))

    def plan(self, context: FixContext, unit: CppUnit) -> RenamePlan | None:
        """
            What the rename of the reported entity edits and its new name, when the rename is allowed.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CppUnit
                Unit of the text.

            Returns
            ----------
            RenamePlan | None
                The plan, or None when the entity is not renamed.
        """
        line, column = diagnostic_position(context)
        entity: Entity | None = entity_at(unit, line, column)
        if entity is None:
            return None
        parameters: Mapping[str, Any] = context.parameters
        settings: Mapping[str, Any] = context.project.settings() if context.project.available else MappingProxyType({})
        root_name: str = posixpath.basename(str(context.root).replace("\\", "/").rstrip("/")) if context.root not in ("", ".") else ""
        scan: ScanContext = ScanContext(parameters, None, settings, root_name)
        naming: CppNaming = CppNaming()
        if entity.name in (naming.value(scan, "allow_names") or ()):
            return None
        try:
            prefix: str = CppNaming._affix(str(naming.value(scan, "prefix") or ""), scan)
            suffix: str = CppNaming._affix(str(naming.value(scan, "suffix") or ""), scan)
        except CppSettingsError:
            return None
        new: str | None = conforming_name(entity, parameters, prefix, suffix, settings, root_name)
        if new is None or key_collision({token.text for token in unit.tokens if token.kind == "identifier"} | _project_macros(context), entity.name, new):
            return None
        binding: Binding | None = binding_of(unit, entity)
        if binding is not None and binding.kind == "local":
            return None if clashes(unit, binding, new, _project_macros(context)) else RenamePlan(binding, new, entity.target)
        if (binding is not None and not clashes(unit, binding, new, _project_macros(context))
                and self._file_rename_allowed(context, unit, entity, new)):
            return RenamePlan(binding, new, entity.target)
        if entity.target in ("function", "method") and _may_override(unit, entity.name):
            return None
        return project_plan(context, unit, entity, new)

    @staticmethod
    def _file_rename_allowed(context: FixContext, unit: CppUnit, entity: Entity, new: str) -> bool:
        """
            Whether a namespace-scope name, a member or a macro may be renamed in its file alone.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : CppUnit
                The unit.
            entity : Entity
                The entity.
            new : str
                The new name.

            Returns
            ----------
            bool
                True when no other file can see the old or the new name.
        """
        if _is_header(context) or entity.name in LIBRARY_NAMES or new in LIBRARY_NAMES:
            return False
        if entity.target in ("function", "method") and _may_override(unit, entity.name):
            return False
        if context.project.available:
            return not named_elsewhere(context, (entity.name, new))
        if entity.target == "macro":
            return True
        return all(_internal(other) for other in collect_entities(unit) if other.name == entity.name)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            References bound as before, in the file of the context (the file of the diagnostic, or another file of a
            project rename): the fixed text holds the same tokens but the renamed ones, and the same tokens are bound
            to the renamed declaration (the scope resolver in one file, `spelling_references` in each file of a project
            rename).

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        main: FixContext | None = diagnostic_context(context)
        if main is None:
            return "the file of the diagnostic is not in the project"
        plan: RenamePlan | None = self.plan(main, before if main is context else analysed(main))
        if plan is None:
            return "the name cannot be renamed"
        binding: Binding = plan.binding
        if main is context:
            references: tuple[int, ...] = binding.references
        else:
            references = dict(plan.others).get(context.source.path, ())
            if not references:
                return "the rename does not edit this file"
        reason: str | None = renamed_only(before, after, binding.name, plan.new, references, comments=True)
        if reason is not None:
            return reason
        if binding.kind == "project":
            return None if self._rebound(plan, after) == references else "the renamed name binds other tokens"
        renamed: Entity | None = next((entity for entity in collect_entities(after)
                                       if entity.token is not None and entity.token.index == binding.declaration), None)
        rebound: Binding | None = binding_of(after, renamed) if renamed is not None else None
        if rebound is None or rebound.references != binding.references:
            return "the renamed declaration binds other tokens"
        return None

    @staticmethod
    def _rebound(plan: RenamePlan, after: CppUnit) -> tuple[int, ...] | None:
        """
            Tokens of the new spelling a file of a project rename binds after the fix, found as the plan found the old
            ones.

            Parameters
            ----------
            plan : RenamePlan
                The plan (kind `project`).
            after : CppUnit
                Unit of one edited file after the fix.

            Returns
            ----------
            tuple[int, ...] | None
                Token indexes, or None when a token may name something else.
        """
        if plan.target == "macro":
            return tuple(token.index for token in identifiers(after, plan.new))
        scopes: frozenset[str] = plan.scopes
        if plan.target in SCOPE_TARGETS:
            scopes = (scopes - {plan.binding.name}) | {plan.new}
        return spelling_references(after, plan.new, plan.target, scopes, plan.target in CALLABLE_TARGETS)
