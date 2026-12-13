"""
    Scope resolver of the C++ addon (plan 28, CPP1): which tokens of a file name the entity a declaration introduces,
    so that a rename edits every reference and nothing else. Three bindings exist:

    - `local_binding`: a block-scope entity (local variable or constant, parameter, catch parameter, template
      parameter) is bound in the region of its scope, from its point of declaration to the end of the scope (the
      whole function, lambda, catch clause or template for a parameter); a member access (`.x`, `->x`) and a
      qualified name (`A::x`, `::x`) are not references. A name declared again inside the region, a name used inside
      a class defined in the region, and a name used in a directive or a macro body are refused.
    - `file_binding`: a namespace-scope entity or a member is bound everywhere in the file: every token of its
      spelling is a reference. It is refused when entities of different kinds share the spelling, when a qualified
      use names a scope the file does not declare (`std::x`), when a member access names something that is not a
      member of the file (or happens inside a template, where the object type is dependent), and when the spelling
      appears in a directive.
    - `macro_binding`: a macro is bound from its first `#define` to the end of the file: refused when its name appears
      before it, after an `#undef`, or when an `#include` follows the definition (an included header may test it).

    `clashes` tells whether a new spelling already means something in the place a binding is searched.
"""
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.declarations import SCOPED_STATEMENTS, Entity, collect_entities
from jccs_cpp.primitives.layout import syntax_before
from jccs_cpp.unit import CppUnit


__all__ = [
    "Binding", "binding_of", "clashes", "directive_name", "directive_of", "entity_at", "file_binding", "identifiers", "local_binding",
    "macro_binding", "scope_names", "spelling_references",
]


# Node kinds whose parameters are bound in the whole node (function, lambda, catch clause).
PARAMETER_OWNERS: frozenset[str] = frozenset({"function_definition", "function_declaration", "lambda", "catch"})

# Node kinds whose direct children are the outermost declarations of a file.
TOP_LEVEL_KINDS: frozenset[str] = frozenset({"file", "namespace_definition", "linkage_specification"})

# Tokens after which an identifier is a member name, not a reference to a local or global entity.
MEMBER_ACCESS: frozenset[str] = frozenset({".", "->", ".*", "->*"})

# Token after which an identifier is qualified by a scope.
SCOPE_OPERATOR: str = "::"

# Entity kinds a local binding covers.
LOCAL_TARGETS: frozenset[str] = frozenset({"variable", "constant", "parameter", "template_parameter"})

# Entity kinds that are members of a class (reached through `.` and `->`).
MEMBER_TARGETS: frozenset[str] = frozenset({"data_member", "method"})

# Kinds of entities that name a scope a qualified name can use (`A::x`).
SCOPE_TARGETS: frozenset[str] = frozenset({"type", "namespace"})

# Entity kinds a file binding covers.
FILE_TARGETS: frozenset[str] = frozenset({
    "type", "concept", "function", "method", "variable", "constant", "data_member", "enumerator", "namespace",
})


@dataclass(frozen=True, slots=True)
class Binding:
    """
        Where a declared name is bound in a file: the tokens a rename edits and the token range a new name must not
        appear in.
        (dataclass)

        Attributes
        ----------
        name : str
            The declared name.
        kind : str
            `local`, `file` or `macro`.
        declaration : int
            Index of the token of the declaration the binding starts from.
        references : tuple[int, ...]
            Indexes of every token bound to the entity (its declarations included), in order.
        region : tuple[int, int]
            Token index range (start, end exclusive) where a new name must not appear.
    """

    name: str
    kind: str
    declaration: int
    references: tuple[int, ...]
    region: tuple[int, int]


def entity_at(unit: CppUnit, line: int, column: int) -> Entity | None:
    """
        Entity whose name token starts at a position (the position of a `cpp:naming` diagnostic).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        Entity | None
            The entity, or None when no declared name starts there.
    """
    for entity in collect_entities(unit):
        token: CppToken | None = entity.token
        if token is not None and token.line == line and token.column == column:
            return entity
    return None


def identifiers(unit: CppUnit, name: str, start: int = 0, end: int | None = None) -> Iterator[CppToken]:
    """
        Identifier tokens of a spelling between two token indexes (directive lines included).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : str
            The spelling.
        start : int
            First index.
        end : int | None
            Index after the last one (None: the end of the file).

        Returns
        ----------
        Iterator[CppToken]
            The tokens, in order.
    """
    tokens: tuple[CppToken, ...] = unit.tokens
    for index in range(max(start, 0), len(tokens) if end is None else min(end, len(tokens))):
        token: CppToken = tokens[index]
        if token.kind == "identifier" and token.text == name:
            yield token


def _span(node: CppNode) -> tuple[int, int] | None:
    """
        Token index range of a node.

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        tuple[int, int] | None
            (first index, index after the last one), or None for an empty node.
    """
    if node.first is None or node.last is None:
        return None
    return node.first.index, node.last.index + 1


def _outermost(node: CppNode) -> CppNode:
    """
        Outermost declaration of a file or namespace that holds a node.

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        CppNode
            The node itself or its ancestor whose parent is the file, a namespace or a linkage specification.
    """
    current: CppNode = node
    while current.parent is not None and current.parent.kind not in TOP_LEVEL_KINDS:
        current = current.parent
    return current


def _in_directive(unit: CppUnit, name: str) -> bool:
    """
        Whether a spelling appears on a directive line (a macro body, a condition, an include).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : str
            The spelling.

        Returns
        ----------
        bool
            True when a directive token has it.
    """
    return any(token.in_directive for token in identifiers(unit, name))


def _local_scope(entity: Entity) -> tuple[CppNode, bool] | None:
    """
        Node whose region binds a block-scope entity, and whether the region starts at the point of declaration.

        Parameters
        ----------
        entity : Entity
            The entity.

        Returns
        ----------
        tuple[CppNode, bool] | None
            (scope node, starts at the declaration), or None when the entity is not block-scope.
    """
    node: CppNode = entity.node
    parent: CppNode | None = node.parent
    if node.kind == "template_parameter":
        return (parent, False) if parent is not None and parent.kind == "template_declaration" else None
    if node.kind == "parameter":
        return (parent, False) if parent is not None and parent.kind in PARAMETER_OWNERS else None
    if node.kind != "declarator" or parent is None or parent.kind != "variable_declaration" or parent.fields.get("scope") != "block":
        return None
    owner: CppNode | None = parent.parent
    while owner is not None and owner.kind not in SCOPED_STATEMENTS and owner.kind not in PARAMETER_OWNERS:
        owner = owner.parent
    return (owner, True) if owner is not None and owner.kind in SCOPED_STATEMENTS else None


def _is_reference(unit: CppUnit, token: CppToken) -> bool:
    """
        Whether an identifier of a local region names a local entity: not a member name (`.x`, `->x`) and not a
        qualified name (`A::x`, `::x`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The identifier.

        Returns
        ----------
        bool
            True for a reference.
    """
    before: CppToken | None = syntax_before(unit, token)
    return before is None or before.text not in MEMBER_ACCESS and before.text != SCOPE_OPERATOR


def local_binding(unit: CppUnit, entity: Entity) -> Binding | None:
    """
        Binding of a block-scope entity (plan 28, C-38).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        entity : Entity
            A local variable or constant, a parameter or a template parameter.

        Returns
        ----------
        Binding | None
            The binding, or None when the entity is not block-scope or a reference cannot be told apart.
    """
    if entity.target not in LOCAL_TARGETS or entity.token is None or entity.token.in_directive:
        return None
    scope: tuple[CppNode, bool] | None = _local_scope(entity)
    if scope is None:
        return None
    span: tuple[int, int] | None = _span(scope[0])
    if span is None or not span[0] <= entity.token.index < span[1]:
        return None
    start: int = entity.token.index if scope[1] else span[0]
    end: int = span[1]
    name: str = entity.name
    if _in_directive(unit, name):
        return None
    for other in collect_entities(unit):
        if other.name == name and other.token is not None and other.token.index != entity.token.index and start <= other.token.index < end:
            return None
    classes: list[tuple[int, int]] = [item for item in (_span(node) for node in scope[0].descendants("class_definition")) if item is not None]
    references: list[int] = []
    for token in identifiers(unit, name, start, end):
        if any(first <= token.index < last for first, last in classes):
            return None
        if token.index == entity.token.index or _is_reference(unit, token):
            references.append(token.index)
    top: tuple[int, int] | None = _span(_outermost(scope[0]))
    return Binding(name, "local", entity.token.index, tuple(references), top if top is not None else (start, end))


def _scope_names(entities: Iterable[Entity]) -> frozenset[str]:
    """
        Names of the types and namespaces a file declares (the scopes its qualified names may use).

        Parameters
        ----------
        entities : Iterable[Entity]
            Entities of the file.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return frozenset(entity.name for entity in entities if entity.target in SCOPE_TARGETS)


def _family(target: str) -> str:
    """
        Kind of entity a spelling must keep in a whole file: variables and constants are one family.

        Parameters
        ----------
        target : str
            Entity kind.

        Returns
        ----------
        str
            The family.
    """
    return "object" if target in ("variable", "constant") else target


def file_binding(unit: CppUnit, entity: Entity) -> Binding | None:
    """
        Binding of a namespace-scope entity or a member: every token of its spelling in the file (plan 28, C-39).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        entity : Entity
            The entity.

        Returns
        ----------
        Binding | None
            The binding, or None when a token of the spelling may name something else.
    """
    if entity.target not in FILE_TARGETS or entity.token is None or entity.token.in_directive or _local_scope(entity) is not None:
        return None
    references: tuple[int, ...] | None = spelling_references(unit, entity.name, entity.target, _scope_names(collect_entities(unit)))
    if references is None:
        return None
    return Binding(entity.name, "file", entity.token.index, references, (0, len(unit.tokens)))


def scope_names(unit: CppUnit) -> frozenset[str]:
    """
        Names of the types and namespaces a file declares (the scopes its qualified names may use).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    return _scope_names(collect_entities(unit))


def spelling_references(unit: CppUnit, name: str, target: str, scopes: Iterable[str],
                        declarations_only_in_templates: bool = False) -> tuple[int, ...] | None:
    """
        Every token of a spelling in a file, when each one may name a namespace-scope entity or a member of one kind
        (plan 28, C-39 in one file, C-40 in each file of a project rename): the entities of the file with that spelling
        are of the same family and none is block-scope, no token is on a directive line, a member access (`.x`, `->x`)
        names a member outside templates, and a qualified use (`A::x`) names one of the known scopes.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        name : str
            The spelling.
        target : str
            Entity kind of the renamed entity (`FILE_TARGETS`).
        scopes : Iterable[str]
            Names of the types and namespaces a qualified use may name.
        declarations_only_in_templates : bool
            Whether a token inside a template must be a declaration of the spelling (a call in a template may be
            dependent and bind to another function).

        Returns
        ----------
        tuple[int, ...] | None
            Token indexes, in order (empty when the file does not use the spelling), or None when a token may name
            something else.
    """
    if target not in FILE_TARGETS:
        return None
    known: frozenset[str] = frozenset(scopes)
    same: list[Entity] = [other for other in collect_entities(unit) if other.name == name]
    if any(_family(other.target) != _family(target) or _local_scope(other) is not None for other in same):
        return None
    declared: frozenset[int] = frozenset(other.token.index for other in same if other.token is not None)
    templates: list[tuple[int, int]] = [item for item in (_span(node) for node in unit.nodes("template_declaration")) if item is not None]
    references: list[int] = []
    for token in identifiers(unit, name):
        if token.in_directive:
            return None
        templated: bool = any(first <= token.index < last for first, last in templates)
        if templated and declarations_only_in_templates and token.index not in declared:
            return None
        before: CppToken | None = syntax_before(unit, token)
        operator: str = before.text if before is not None else ""
        if operator in MEMBER_ACCESS:
            if target not in MEMBER_TARGETS or templated:
                return None
        elif operator == SCOPE_OPERATOR:
            qualifier: CppToken | None = syntax_before(unit, before) if before is not None else None
            if qualifier is not None and qualifier.kind == "identifier" and qualifier.text not in known:
                return None
            if qualifier is not None and qualifier.text == ">":
                return None
        references.append(token.index)
    return tuple(references)


def macro_binding(unit: CppUnit, entity: Entity) -> Binding | None:
    """
        Binding of a macro defined in the file: every token of its spelling from its first `#define` (plan 28, C-41).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        entity : Entity
            A macro entity.

        Returns
        ----------
        Binding | None
            The binding, or None when the name appears before the definition or after an `#undef`, or when an
            `#include` follows the definition.
    """
    if entity.target != "macro" or entity.token is None:
        return None
    name: str = entity.name
    tokens: list[CppToken] = list(identifiers(unit, name))
    if not tokens or tokens[0].index != entity.token.index:
        return None
    undefined: bool = False
    for token in tokens:
        if undefined:
            return None
        directive: CppToken | None = directive_of(unit, token)
        if directive is not None and directive_name(directive) == "undef":
            undefined = True
    for node in unit.nodes("include"):
        if node.first is not None and node.first.index > entity.token.index:
            return None
    return Binding(name, "macro", entity.token.index, tuple(token.index for token in tokens), (0, len(unit.tokens)))


def directive_of(unit: CppUnit, token: CppToken) -> CppToken | None:
    """
        The `directive` token of the directive line a token belongs to.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            A token of a directive line.

        Returns
        ----------
        CppToken | None
            The directive token, or None outside directives.
    """
    if not token.in_directive:
        return None
    index: int = token.index
    while index >= 0:
        candidate: CppToken = unit.tokens[index]
        if candidate.kind == "directive":
            return candidate
        if not candidate.in_directive:
            return None
        index -= 1
    return None


def directive_name(directive: CppToken) -> str:
    """
        Name of a directive from its `directive` token (`# undef` gives `undef`).

        Parameters
        ----------
        directive : CppToken
            The `directive` token.

        Returns
        ----------
        str
            The name.
    """
    return directive.text.lstrip("#%:").strip()


def binding_of(unit: CppUnit, entity: Entity) -> Binding | None:
    """
        Binding of any reported entity: local, file or macro.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        entity : Entity
            The entity.

        Returns
        ----------
        Binding | None
            The binding, or None when the entity cannot be renamed safely.
    """
    if entity.target == "macro":
        return macro_binding(unit, entity)
    if _local_scope(entity) is not None:
        return local_binding(unit, entity)
    return file_binding(unit, entity)


def clashes(unit: CppUnit, binding: Binding, new: str, macros: Iterable[str] = ()) -> bool:
    """
        Whether a new spelling already appears where a binding is searched, or names a macro.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        binding : Binding
            The binding.
        new : str
            The new spelling.
        macros : Iterable[str]
            Macro names known outside the file (the project's).

        Returns
        ----------
        bool
            True when renaming to it could change what a token means.
    """
    if new in set(macros) or any(node.fields.get("name") == new for node in unit.nodes("macro_definition")):
        return True
    if _in_directive(unit, new):
        return True
    return next(identifiers(unit, new, *binding.region), None) is not None

