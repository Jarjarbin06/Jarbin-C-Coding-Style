"""
    Primitives of the C++ addon: declarations and naming family (plan 24, section 7.3). They read the syntax tree of
    `jccs_cpp` through `project_view(run)` and serve both rulesets through their parameters (CPP-11): naming styles,
    declarators, initialisation, shadowing, global variables, using-directives, header content, parameter passing and
    template constraints. Each primitive scans one unit at a time (`scan`), so that it can be tested without a project.
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, project_view
from jccs_cpp.constants import ADDON_NAME, CV_QUALIFIERS, LANGUAGES
from jccs_cpp.errors import CppArgumentError
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.settings import project_identifier, standard_of
from jccs_cpp.unit import CppUnit, unit_memo


__all__ = [
    "PRIMITIVES",
    "CppDeclarators",
    "CppGlobalVariables",
    "CppHeaderContent",
    "CppInitialization",
    "CppNaming",
    "CppParameterPassing",
    "CppShadowing",
    "CppTemplateConstraints",
    "CppUsingDirective",
    "Entity",
    "ScanContext",
    "collect_entities",
    "style_matches",
]


# Keywords that name a fundamental type (a declaration of one of them has no constructor).
BUILTIN_TYPE_WORDS: frozenset[str] = frozenset({
    "void", "bool", "char", "char8_t", "char16_t", "char32_t", "wchar_t", "short", "int", "long", "signed", "unsigned",
    "float", "double", "__int128", "__int64", "size_t", "ptrdiff_t", "int8_t", "int16_t", "int32_t", "int64_t",
    "uint8_t", "uint16_t", "uint32_t", "uint64_t", "intptr_t", "uintptr_t", "std::size_t", "std::ptrdiff_t",
    "std::int8_t", "std::int16_t", "std::int32_t", "std::int64_t", "std::uint8_t", "std::uint16_t", "std::uint32_t",
    "std::uint64_t", "std::intptr_t", "std::uintptr_t",
})

# Keywords of a declaration that say nothing about its type (skipped by the const-position scan).
NON_TYPE_SPECIFIERS: frozenset[str] = frozenset({
    "static", "extern", "mutable", "register", "thread_local", "inline", "virtual", "explicit", "friend", "constexpr",
    "consteval", "constinit", "typedef", "typename", "template",
})

# Tokens that end the decl-specifier part of a declaration at bracket depth 0 (the declarator starts).
DECLARATOR_START: frozenset[str] = frozenset({"*", "&", "&&", "^", "(", "=", ";", ",", "{", "[", ":", "...", ")"})

# Tokens whose following `(...)` belongs to the decl-specifiers (skipped by the const-position scan).
PARENTHESISED_SPECIFIERS: frozenset[str] = frozenset({
    "decltype", "alignas", "__attribute__", "__attribute", "__declspec", "explicit", "noexcept", "_Alignas",
})

# Every naming style a check can require or forbid.
STYLES: tuple[str, ...] = ("snake_case", "upper_camel", "lower_camel", "capitalized", "upper_snake", "k_camel", "any")

# How each naming style is written in messages.
STYLE_LABELS: Mapping[str, str] = MappingProxyType({
    "snake_case": "snake_case", "upper_camel": "UpperCamelCase", "lower_camel": "lowerCamelCase",
    "capitalized": "Capitalized", "upper_snake": "ALL_CAPS", "k_camel": "kCamelCase", "any": "any style",
})

# Regular expressions of the styles (`any` matches everything; `upper_camel` also refuses ALL_CAPS words).
STYLE_PATTERNS: Mapping[str, re.Pattern[str]] = MappingProxyType({
    "snake_case": re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"),
    "upper_camel": re.compile(r"[A-Z][A-Za-z0-9]*"),
    "lower_camel": re.compile(r"[a-z][A-Za-z0-9]*"),
    "capitalized": re.compile(r"[A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*"),
    "upper_snake": re.compile(r"_*[A-Z][A-Z0-9]*(?:_+[A-Z0-9]+)*_*"),
    "k_camel": re.compile(r"k[A-Z0-9][A-Za-z0-9]*"),
})

# Entities a naming check can target (`any`: every C++ name, macros excluded).
NAMING_TARGETS: tuple[str, ...] = (
    "type", "concept", "function", "method", "variable", "parameter", "data_member", "constant", "enumerator",
    "namespace", "template_parameter", "macro", "any",
)

# How each entity is written in messages (`{class}`).
TARGET_LABELS: Mapping[str, str] = MappingProxyType({
    "type": "type", "concept": "concept", "function": "function", "method": "method", "variable": "variable",
    "parameter": "parameter", "data_member": "data member", "constant": "constant", "enumerator": "enumerator",
    "namespace": "namespace", "template_parameter": "template parameter", "macro": "macro",
})

# Keys of the declarations a naming check can select with `key` (class keys, enumerations, aliases).
ENTITY_KEYS: tuple[str, ...] = ("class", "struct", "union", "enum", "alias", "typedef")

# Accesses a naming check can select with `access`.
ACCESSES: tuple[str, ...] = ("public", "protected", "private")

# Constness a naming check can select with `constness`.
CONSTNESS: tuple[str, ...] = ("any", "const", "mutable")

# Storage durations a naming check can select with `storage_duration`.
STORAGE_DURATIONS: tuple[str, ...] = ("any", "static", "automatic")

# Kinds of template parameters a naming check can select with `parameter_kind`.
TEMPLATE_PARAMETER_KINDS: tuple[str, ...] = ("type", "template", "constrained", "non_type")

# Placeholder of `prefix` and `suffix` replaced by `[addon:cpp] project_name` in upper case.
PROJECT_PLACEHOLDER: str = "{PROJECT}"

# Any `{...}` placeholder of `prefix` and `suffix`.
PLACEHOLDER_PATTERN: re.Pattern[str] = re.compile(r"\{[^{}]*\}")

# Characters a reader confuses, mapped to one representative (NL.19: `1`/`l`/`I`, `0`/`O`).
CONFUSABLE: Mapping[str, str] = MappingProxyType({"1": "1", "l": "1", "I": "1", "0": "0", "O": "0"})

# Node kinds that open a scope for the confusable-name comparison of `cpp:naming`.
NAMING_SCOPE_KINDS: frozenset[str] = frozenset({
    "file", "namespace_definition", "class_definition", "block", "function_definition", "function_declaration", "lambda",
    "template_declaration", "enum_definition", "linkage_specification",
})

# Aspects of `cpp:global_variables`.
GLOBAL_ASPECTS: tuple[str, ...] = ("mutable", "non_trivial")

# Standard types with a non-trivial destructor (Google: static storage objects must be trivially destructible).
DEFAULT_NON_TRIVIAL_TYPES: frozenset[str] = frozenset({
    "std::string", "std::wstring", "std::u8string", "std::u16string", "std::u32string", "std::vector", "std::map",
    "std::multimap", "std::unordered_map", "std::unordered_multimap", "std::set", "std::multiset", "std::unordered_set",
    "std::unordered_multiset", "std::list", "std::forward_list", "std::deque", "std::queue", "std::stack",
    "std::priority_queue", "std::function", "std::unique_ptr", "std::shared_ptr", "std::weak_ptr", "std::regex",
    "std::ostringstream", "std::istringstream", "std::stringstream", "std::ofstream", "std::ifstream", "std::fstream",
    "std::any", "std::thread", "std::mutex", "std::basic_string",
})

# Standard types that are expensive to copy (F.16: pass them by reference to const).
DEFAULT_EXPENSIVE_TYPES: frozenset[str] = frozenset({
    "std::string", "std::wstring", "std::u8string", "std::u16string", "std::u32string", "std::basic_string",
    "std::vector", "std::map", "std::multimap", "std::unordered_map", "std::unordered_multimap", "std::set",
    "std::multiset", "std::unordered_set", "std::unordered_multiset", "std::list", "std::forward_list", "std::deque",
    "std::function", "std::valarray",
})

# Scopes of `cpp:using_directive`: every scope, file scope only, namespace bodies only, or both of them (not local).
USING_SCOPES: tuple[str, ...] = ("any", "global", "namespace", "nonlocal")

# Scopes whose names `cpp:shadowing` compares with the local names of a function (ES.12 Enforcement bullets).
SHADOWING_SCOPES: tuple[str, ...] = ("function", "class", "global")

# Statements that open a scope of their own (their init-statement or declaration lives in it).
SCOPED_STATEMENTS: frozenset[str] = frozenset({
    "block", "for_statement", "range_for_statement", "if", "while_statement", "switch", "catch", "do_statement",
})

# Macros accepted in place of `constinit` on a `thread_local` variable (Google's own annotation).
DEFAULT_CONSTINIT_MACROS: tuple[str, ...] = ("ABSL_CONST_INIT",)

# Choices of the `void_parameter`, `empty_parens_declaration` and `thread_local_constinit` switches.
FORBID_CHOICES: tuple[str, ...] = ("ignore", "forbid")

# Choices of `const_position`.
CONST_POSITIONS: tuple[str, ...] = ("any", "west")

# Choices of `trailing_return`.
TRAILING_RETURN_CHOICES: tuple[str, ...] = ("any", "only_when_needed")

# Choices of `thread_local_constinit`.
CONSTINIT_CHOICES: tuple[str, ...] = ("ignore", "require")

# Choices of `cpp:initialization` `scope`.
INITIALIZATION_SCOPES: tuple[str, ...] = ("local",)

# Function names that move or forward a parameter (a by-value parameter moved from is a sink, F.18).
MOVE_NAMES: frozenset[str] = frozenset({"move", "forward"})

# Key of the naming entities in the memo of a unit (`unit_memo`, plan 26 SPEED-01).
ENTITIES_MEMO_KEY: str = "declarations.entities"

# Prefix of the keys of the node lists by kinds in the memo of a unit (the kinds follow, comma-separated).
NODES_MEMO_PREFIX: str = "declarations.nodes:"

# Key of the declaration nodes `cpp:declarators` reads, in the memo of a unit.
DECLARATOR_NODES_MEMO_KEY: str = "declarations.declarator_nodes"

# Key of the nodes `cpp:shadowing` reads (outermost functions and lambdas, field declarations), in the memo of a unit.
SHADOWING_NODES_MEMO_KEY: str = "declarations.shadowing_nodes"

# Node kinds `cpp:declarators` reports on (every other node gives no finding).
DECLARATOR_KINDS: frozenset[str] = frozenset({
    "variable_declaration", "field_declaration", "typedef", "parameter", "function_definition", "function_declaration", "alias_declaration",
})


@dataclass(frozen=True, slots=True)
class ScanContext:
    """
        What a primitive needs besides the unit: the bound parameters of the check, its selection and the project.
        (dataclass)

        Attributes
        ----------
        parameters : Mapping[str, Any]
            Bound parameter values (missing keys take the primitive default).
        selection : Any
            `target` and `where.*` of the check (None: no selection, every item).
        settings : Mapping[str, Any]
            Typed `[addon:cpp]` values.
        root_name : str
            Name of the project root directory (the default of `{PROJECT}`).
    """

    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    selection: Any = None
    settings: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    root_name: str = ""


@dataclass(frozen=True, slots=True)
class Entity:
    """
        One name a C++ file declares, as `cpp:naming` checks it.
        (dataclass)

        Attributes
        ----------
        target : str
            Entity kind (one of NAMING_TARGETS but `any`).
        name : str
            The declared name.
        token : CppToken | None
            Token of the name (None when it cannot be found).
        node : CppNode
            Node that declares it.
        key : str
            `class`, `struct`, `union`, `enum`, `alias` or `typedef` for types; the key of the enclosing class for
            members; "" otherwise.
        access : str
            Access of a member ("" outside classes).
        const : bool
            Whether the object is const (`const` or `constexpr`, a pointer itself `const`).
        static_storage : bool
            Whether the object has static storage duration (namespace scope or `static`).
        storage : frozenset[str]
            Storage class specifiers of the declaration.
        parameter_kind : str
            Kind of a template parameter (`type`, `template`, `constrained`, `non_type`), else "".
        scope : int
            Identity of the scope that holds the name (confusable names are compared inside one scope).
    """

    target: str
    name: str
    token: CppToken | None
    node: CppNode
    key: str = ""
    access: str = ""
    const: bool = False
    static_storage: bool = False
    storage: frozenset[str] = frozenset()
    parameter_kind: str = ""
    scope: int = 0


def style_matches(name: str, style: str) -> bool:
    """
        Whether a name is written in a naming style.

        Parameters
        ----------
        name : str
            The name.
        style : str
            One of STYLES.

        Returns
        ----------
        bool
            True when it matches (`any` always matches; `upper_camel` refuses names with two letters or more that are
            all upper case, which are ALL_CAPS).
    """
    if style == "any":
        return True
    pattern: re.Pattern[str] | None = STYLE_PATTERNS.get(style)
    if pattern is None or not pattern.fullmatch(name):
        return False
    if style == "upper_camel":
        letters: list[str] = [char for char in name if char.isalpha()]
        return len(letters) < 2 or any(char.islower() for char in letters)
    return True


def _all_caps(name: str) -> bool:
    """
        Whether a name is an ALL_CAPS word: two letters or more, no lower-case letter (a single upper-case letter such
        as a template parameter `T` is not).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for ALL_CAPS names.
    """
    letters: list[str] = [char for char in name if char.isalpha()]
    return len(letters) >= 2 and style_matches(name, "upper_snake")


def _significant_tokens(unit: CppUnit, start: int, end: int) -> Iterator[CppToken]:
    """
        Tokens the parser reads (no trivia, no line splice, no directive line) between two indexes of the stream.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        start : int
            First index.
        end : int
            Index after the last one.

        Returns
        ----------
        Iterator[CppToken]
            The tokens, in order.
    """
    tokens: tuple[CppToken, ...] = unit.tokens
    for index in range(max(start, 0), min(end, len(tokens))):
        token: CppToken = tokens[index]
        if token.is_significant:
            yield token


def _name_token(unit: CppUnit, node: CppNode, name: str) -> CppToken | None:
    """
        Token of a name inside a node: the `name_token` field, else the first identifier of the node with that text.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The node.
        name : str
            The name.

        Returns
        ----------
        CppToken | None
            The token, or None.
    """
    token: Any = node.fields.get("name_token")
    if isinstance(token, CppToken) and token.text == name:
        return token
    if node.first is None or node.last is None:
        return None
    for candidate in _significant_tokens(unit, node.first.index, node.last.index + 1):
        if candidate.kind == "identifier" and candidate.text == name:
            return candidate
    return None


def _finding(path: str, token: CppToken | None, node: CppNode, name: str, **values: Any) -> Finding:
    """
        Finding on the token of a name (on the node when the token is unknown).

        Parameters
        ----------
        path : str
            File of the item.
        token : CppToken | None
            Token of the name.
        node : CppNode
            Node of the item.
        name : str
            Name of the item.
        **values : Any
            Other Finding fields (value, limit, data...).

        Returns
        ----------
        Finding
            The finding (`node_key` identifies the node and the name).
    """
    if token is not None:
        return Finding(path, token.line, token.column, token.end_line, token.end_column, name=name, node_key=(id(node), name), **values)
    return Finding(path, node.line, node.column, node.end_line, node.end_column, name=name, node_key=(id(node), name), **values)


def _enclosing_class(node: CppNode) -> CppNode | None:
    """
        Class whose body directly holds a member (through a template or friend declaration).

        Parameters
        ----------
        node : CppNode
            The member node.

        Returns
        ----------
        CppNode | None
            The `class_definition`, or None outside class bodies.
    """
    parent: CppNode | None = node.parent
    while parent is not None and parent.kind in ("template_declaration", "friend_declaration"):
        parent = parent.parent
    return parent if parent is not None and parent.kind == "class_definition" else None


def _scope_of(node: CppNode) -> int:
    """
        Identity of the scope that holds a declaration.

        Parameters
        ----------
        node : CppNode
            The declaring node.

        Returns
        ----------
        int
            `id` of the nearest scope node (0 when none).
    """
    scope: CppNode | None = node.nearest(*NAMING_SCOPE_KINDS)
    return id(scope) if scope is not None else 0


def _object_const(specifiers: frozenset[str], pointer: str) -> bool:
    """
        Whether the declared object itself is const: `constexpr`, a pointer whose last `*` is followed by `const`, or a
        non-pointer object (or reference) declared `const`.

        Parameters
        ----------
        specifiers : frozenset[str]
            Specifier words of the declaration (`const`, `constexpr`...).
        pointer : str
            Pointer operators of the declarator (`*`, `* const`, `&`).

        Returns
        ----------
        bool
            True for const objects.
    """
    if "constexpr" in specifiers:
        return True
    if "*" in pointer:
        return pointer.replace(" ", "").endswith("const")
    return "const" in specifiers


def _static_storage(declaration: CppNode) -> bool:
    """
        Whether the variables of a declaration have static storage duration: namespace scope, or `static`.

        Parameters
        ----------
        declaration : CppNode
            A `variable_declaration` or `field_declaration`.

        Returns
        ----------
        bool
            True for static storage.
    """
    specifiers: frozenset[str] = declaration.fields.get("specifiers") or frozenset()
    return declaration.fields.get("scope") in ("file", "namespace") or "static" in specifiers


def _declarators(declaration: CppNode) -> list[CppNode]:
    """
        Declarators of a declaration.

        Parameters
        ----------
        declaration : CppNode
            A declaration node.

        Returns
        ----------
        list[CppNode]
            Its `declarator` children.
    """
    return [child for child in declaration.children if child.kind == "declarator"]


def _function_entity(unit: CppUnit, node: CppNode) -> Entity | None:
    """
        Naming entity of a function node: free functions and methods named at their first declaration (qualified
        out-of-class definitions, constructors, destructors, operators and overriding methods are skipped).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `function_definition` or `function_declaration`.

        Returns
        ----------
        Entity | None
            The entity, or None.
    """
    fields: dict[str, Any] = node.fields
    name: str = str(fields.get("name") or "")
    role: str = str(fields.get("role") or "")
    if not name or "::" in str(fields.get("qualified_name") or "") or role not in ("free", "method"):
        return None
    if fields.get("override") or fields.get("final") or fields.get("scope") == "block":
        return None
    owner: CppNode | None = _enclosing_class(node)
    target: str = "method" if role == "method" and owner is not None else "function"
    return Entity(target, name, _name_token(unit, node, name), node, key=str(owner.fields.get("key") or "") if owner is not None else "",
                  access=str(fields.get("access") or ""), storage=frozenset(fields.get("storage") or ()), scope=_scope_of(node))


def _declaration_entities(unit: CppUnit, node: CppNode) -> Iterator[Entity]:
    """
        Naming entities of a variable, field or typedef declaration (structured bindings are skipped).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `variable_declaration`, `field_declaration` or `typedef`.

        Returns
        ----------
        Iterator[Entity]
            The entities.
    """
    specifiers: frozenset[str] = node.fields.get("specifiers") or frozenset()
    storage: frozenset[str] = frozenset(node.fields.get("storage") or ())
    scope: int = _scope_of(node)
    owner: CppNode | None = _enclosing_class(node) if node.kind != "variable_declaration" else None
    key: str = str(owner.fields.get("key") or "") if owner is not None else ""
    for declarator in _declarators(node):
        name: str = str(declarator.fields.get("name") or "")
        if not name:
            continue
        token: CppToken | None = _name_token(unit, declarator, name)
        if node.kind == "typedef":
            yield Entity("type", name, token, declarator, key="typedef", access=str(node.fields.get("access") or ""), scope=scope)
            continue
        const: bool = _object_const(specifiers, str(declarator.fields.get("pointer") or ""))
        static: bool = _static_storage(node)
        target: str = "constant" if const and static else "data_member" if node.kind == "field_declaration" else "variable"
        yield Entity(target, name, token, declarator, key=key, access=str(node.fields.get("access") or ""), const=const,
                     static_storage=static, storage=storage, scope=scope)


def _namespace_entities(unit: CppUnit, node: CppNode) -> Iterator[Entity]:
    """
        Naming entities of a namespace definition: one per component of a nested name (`a::b`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            A `namespace_definition`.

        Returns
        ----------
        Iterator[Entity]
            The entities.
    """
    opening: Any = node.fields.get("open")
    end: int = opening.index if isinstance(opening, CppToken) else (node.last.index + 1 if node.last is not None else 0)
    start: int = node.first.index if node.first is not None else 0
    for token in _significant_tokens(unit, start, end):
        if token.kind == "identifier":
            yield Entity("namespace", token.text, token, node, scope=_scope_of(node))


def _nodes(unit: CppUnit, *kinds: str) -> list[CppNode]:
    """
        Nodes of some kinds, in source order, built once per unit and shared by every check (callers never change the
        list).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        *kinds : str
            Kinds kept.

        Returns
        ----------
        list[CppNode]
            The nodes.
    """
    return unit_memo(unit, NODES_MEMO_PREFIX + ",".join(kinds), lambda: unit.nodes(*kinds))


def collect_entities(unit: CppUnit) -> list[Entity]:
    """
        Every name a C++ file declares, in source order: types, concepts, functions, methods, variables, constants,
        data members, parameters, enumerators, namespaces, template parameters and macros. Built once per unit and
        shared by every check (callers never change the list).

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[Entity]
            The entities.
    """
    return unit_memo(unit, ENTITIES_MEMO_KEY, lambda: _entities(unit))


def _entities(unit: CppUnit) -> list[Entity]:
    """
        Build the list of `collect_entities`.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[Entity]
            The entities, in source order.
    """
    entities: list[Entity] = []
    for node in unit.tree.walk():
        kind: str = node.kind
        fields: dict[str, Any] = node.fields
        name: str = str(fields.get("name") or "")
        if kind == "class_definition" and name and "<" not in str(fields.get("qualified_name") or ""):
            entities.append(Entity("type", name, _name_token(unit, node, name), node, key=str(fields.get("key") or ""),
                                   access=str(fields.get("access") or ""), scope=_scope_of(node)))
        elif kind == "enum_definition" and name and not fields.get("opaque") and "::" not in name:
            entities.append(Entity("type", name, _name_token(unit, node, name), node, key="enum", access=str(fields.get("access") or ""),
                                   scope=_scope_of(node)))
        elif kind == "alias_declaration" and name:
            target: str = "namespace" if fields.get("namespace_alias") else "type"
            entities.append(Entity(target, name, _name_token(unit, node, name), node, key="alias" if target == "type" else "",
                                   access=str(fields.get("access") or ""), scope=_scope_of(node)))
        elif kind == "concept_definition" and name:
            entities.append(Entity("concept", name, _name_token(unit, node, name), node, scope=_scope_of(node)))
        elif kind in ("function_definition", "function_declaration"):
            entity: Entity | None = _function_entity(unit, node)
            if entity is not None:
                entities.append(entity)
        elif kind in ("variable_declaration", "field_declaration", "typedef"):
            entities.extend(_declaration_entities(unit, node))
        elif kind == "parameter" and name and node.parent is not None and node.parent.kind != "catch":
            entities.append(Entity("parameter", name, _name_token(unit, node, name), node, scope=_scope_of(node)))
        elif kind == "parameter" and name:
            entities.append(Entity("variable", name, _name_token(unit, node, name), node, scope=_scope_of(node)))
        elif kind == "enumerator" and name:
            entities.append(Entity("enumerator", name, _name_token(unit, node, name), node, scope=_scope_of(node)))
        elif kind == "namespace_definition" and name:
            entities.extend(_namespace_entities(unit, node))
        elif kind == "template_parameter" and name:
            entities.append(Entity("template_parameter", name, _name_token(unit, node, name), node,
                                   parameter_kind=str(fields.get("parameter_kind") or ""), scope=_scope_of(node)))
        elif kind == "macro_definition" and name:
            token: Any = fields.get("name_token")
            entities.append(Entity("macro", name, token if isinstance(token, CppToken) else None, node, scope=0))
    entities.sort(key=lambda item: (item.token.offset if item.token is not None else item.node.start_offset))
    return entities


def _selected(selection: Any, name: str, storage: frozenset[str]) -> bool:
    """
        Whether an item passes `where.name` and `where.storage` of a check.

        Parameters
        ----------
        selection : Any
            The selection of the check (None: every item).
        name : str
            Name of the item.
        storage : frozenset[str]
            Storage class specifiers of the item.

        Returns
        ----------
        bool
            True when selected.
    """
    if selection is None:
        return True
    pattern: Any = getattr(selection, "name", None)
    if pattern is not None and not pattern.search(name):
        return False
    matcher: Any = getattr(selection, "storage_matches", None)
    return matcher is None or bool(matcher(storage))


def _type_base(type_text: str) -> str:
    """
        Base name of a type text, lower-cased: cv-qualifiers, `typename` and template arguments removed (`const
        std::vector<int>` gives `std::vector`).

        Parameters
        ----------
        type_text : str
            Text of the type specifiers.

        Returns
        ----------
        str
            The base name.
    """
    text: str = type_text.split("<", 1)[0]
    words: list[str] = [word for word in text.replace("\t", " ").split(" ") if word and word not in CV_QUALIFIERS and word != "typename"]
    return "".join(words).lstrip(":").lower()


def _type_in(type_text: str, words: frozenset[str]) -> bool:
    """
        Whether the base name of a type is one of a set of names; a `std::` name also matches its unqualified spelling
        (after `using namespace std;`).

        Parameters
        ----------
        type_text : str
            Text of the type specifiers.
        words : frozenset[str]
            Lower-cased qualified names.

        Returns
        ----------
        bool
            True when it matches.
    """
    base: str = _type_base(type_text)
    if not base:
        return False
    return base in words or any(word.removeprefix("std::") == base for word in words if word.startswith("std::"))


class _UnitPrimitive(Primitive):
    """
        Base of the primitives of the family: `run` hands every C++ unit of the check to `scan` with a ScanContext.
        (Primitive)

        Attributes
        ----------
        languages : tuple[str, ...]
            `cpp` only.
    """

    languages = LANGUAGES

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Scan every C++ unit of the files of the check.

            Parameters
            ----------
            run : CheckRun
                Project, files, parameters and selection.

            Returns
            ----------
            Iterator[Finding]
                The findings of every file.
        """
        view: Any = project_view(run)
        settings: Mapping[str, Any] = view.settings(ADDON_NAME)
        context: ScanContext = ScanContext(run.parameters, run.selection, settings, view.root.name)
        for source in run.files:
            unit: Any = view.unit(source.path)
            if isinstance(unit, CppUnit):
                yield from self.scan(source.path, unit, context)

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Findings of one unit (overridden by every primitive).

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        return iter(())

    def value(self, context: ScanContext, key: str) -> Any:
        """
            Bound value of a parameter, or its declared default.

            Parameters
            ----------
            context : ScanContext
                The context.
            key : str
                Parameter name.

            Returns
            ----------
            Any
                The value.
        """
        if key in context.parameters and context.parameters[key] is not None:
            return context.parameters[key]
        spec: ArgumentSpec | None = self.parameter(key)
        return spec.default if spec is not None else None


class CppNaming(_UnitPrimitive):
    """
        Names of C++ entities: required styles, forbidden styles, forbidden names and patterns, prefix and suffix,
        confusable names in one scope (NL.5, NL.9, NL.10, NL.17, NL.19, Enum.5; Google naming).
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `naming`.
        layer : Layer
            SYNTAX.
        targets : tuple[str, ...]
            Entity kinds; the default `any` is every C++ name but macros.
        where_keys : frozenset[str]
            `name`, `storage`.
        data_keys : frozenset[str]
            `class` (entity kind), `expected` (accepted styles), `problem` (what is wrong).
        parameters : tuple[ArgumentSpec, ...]
            Styles, filters, names and affixes.
        default_message : str
            Message when the check sets none.
    """

    kind = "naming"
    layer = Layer.SYNTAX
    targets = ("any", *NAMING_TARGETS[:-1])
    where_keys = frozenset({"name", "storage"})
    data_keys = frozenset({"class", "expected", "problem"})
    default_message = "{code}: {class} name '{name}' {problem}"
    parameters = (
        ArgumentSpec("style", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=STYLES, description="Accepted styles (any of them; empty: any style)."),
        ArgumentSpec("forbid_style", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=STYLES[:-1], description="Forbidden styles (ALL_CAPS needs two letters or more)."),
        ArgumentSpec("prefix", ArgumentType.STR, default="", description="Required prefix, `{PROJECT}` is the project name in upper case."),
        ArgumentSpec("suffix", ArgumentType.STR, default="", description="Required suffix (stripped before the style is checked)."),
        ArgumentSpec("suffix_required", ArgumentType.BOOL, default=True, description="Whether the suffix is required (false: optional)."),
        ArgumentSpec("forbid_names", ArgumentType.LIST, default=(), description="Forbidden names, case-sensitive."),
        ArgumentSpec("forbid_pattern", ArgumentType.REGEX, default=None, description="Forbidden names: a regular expression searched in the name."),
        ArgumentSpec("allow_names", ArgumentType.LIST, default=(), description="Names never reported, case-sensitive."),
        ArgumentSpec("forbid_confusable", ArgumentType.BOOL, default=False, description="Report a name that differs from an earlier one of its scope only by 1/l/I or 0/O."),
        ArgumentSpec("key", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=ENTITY_KEYS, description="Only types of these keys, or members of classes of these keys (empty: every key)."),
        ArgumentSpec("access", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=ACCESSES, description="Only members of these accesses (empty: every access)."),
        ArgumentSpec("constness", ArgumentType.ENUM, default="any", choices=CONSTNESS, description="Only const (or constexpr) objects, only mutable ones, or both."),
        ArgumentSpec("storage_duration", ArgumentType.ENUM, default="any", choices=STORAGE_DURATIONS, description="Only objects of static or of automatic storage duration, or both."),
        ArgumentSpec("parameter_kind", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=TEMPLATE_PARAMETER_KINDS, description="Only template parameters of these kinds (empty: every kind)."),
        ArgumentSpec("allow_accessors", ArgumentType.BOOL, default=False, description="Accept snake_case for a method named like a data member of its class without its suffix, or `set_` and that name."),
    )

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse an unknown placeholder in `prefix` or `suffix`, and a prefix with `style = any` (plan 24, cpp:E0002).

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : Any
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                The combination cannot be used.
        """
        problem: str | None = affix_problem(parameters)
        if problem is not None:
            raise ValueError(problem)

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every selected name that breaks the check.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per name.

            Raises
            ----------
            CppArgumentError
                The affixes of the check cannot be used (`cpp:E0002`).
        """
        problem: str | None = affix_problem(context.parameters)
        if problem is not None:
            raise CppArgumentError(problem)
        target: str = (getattr(context.selection, "target", None) or "any") if context.selection is not None else "any"
        prefix: str = self._affix(str(self.value(context, "prefix")), context)
        suffix: str = self._affix(str(self.value(context, "suffix")), context)
        entities: list[Entity] = collect_entities(unit)
        members: dict[int, frozenset[str]] = {}
        seen: dict[tuple[int, str], Entity] = {}
        for entity in entities:
            if not self._wanted(entity, target, context):
                continue
            label: str = TARGET_LABELS.get(entity.target, entity.target)
            reason: tuple[str, str] | None = self._problem(entity, prefix, suffix, context, members)
            if reason is None and self.value(context, "forbid_confusable"):
                normalised: str = "".join(CONFUSABLE.get(char, char) for char in entity.name)
                earlier: Entity | None = seen.get((entity.scope, normalised))
                if earlier is not None and earlier.name != entity.name:
                    line: int = earlier.token.line if earlier.token is not None else earlier.node.line
                    reason = (f"is easily confused with '{earlier.name}' (line {line})", f"distinct from '{earlier.name}'")
                elif earlier is None:
                    seen[(entity.scope, normalised)] = entity
            if reason is not None:
                yield _finding(path, entity.token, entity.node, entity.name, value=entity.name,
                               data={"class": label, "problem": reason[0], "expected": reason[1]})

    @staticmethod
    def _affix(value: str, context: ScanContext) -> str:
        """
            A prefix or a suffix with `{PROJECT}` replaced by the project name in upper case. Without a project name
            (`[addon:cpp] project_name` empty and a root without a name, as in rule examples), an affix that holds the
            placeholder is not checked.

            Parameters
            ----------
            value : str
                The affix as written.
            context : ScanContext
                The context.

            Returns
            ----------
            str
                The affix to require ("" for none).

            Raises
            ----------
            CppSettingsError
                `project_name` gives an empty identifier (`cpp:E0001`).
        """
        if PROJECT_PLACEHOLDER not in value:
            return value
        project: str = project_identifier(context.settings, context.root_name)
        return value.replace(PROJECT_PLACEHOLDER, project) if project else ""

    def _wanted(self, entity: Entity, target: str, context: ScanContext) -> bool:
        """
            Whether an entity is selected by the target, the filters and `where.*` of the check.

            Parameters
            ----------
            entity : Entity
                The entity.
            target : str
                Target of the check.
            context : ScanContext
                The context.

            Returns
            ----------
            bool
                True when selected.
        """
        if target == "any":
            if entity.target == "macro":
                return False
        elif entity.target != target:
            return False
        keys: Sequence[str] = self.value(context, "key")
        if keys and entity.key not in keys:
            return False
        accesses: Sequence[str] = self.value(context, "access")
        if accesses and entity.access not in accesses:
            return False
        constness: str = self.value(context, "constness")
        if constness == "const" and not entity.const or constness == "mutable" and entity.const:
            return False
        duration: str = self.value(context, "storage_duration")
        if duration == "static" and not entity.static_storage or duration == "automatic" and entity.static_storage:
            return False
        kinds: Sequence[str] = self.value(context, "parameter_kind")
        if kinds and entity.target == "template_parameter" and entity.parameter_kind not in kinds:
            return False
        if entity.name in self.value(context, "allow_names"):
            return False
        return _selected(context.selection, entity.name, entity.storage)

    def _problem(self, entity: Entity, prefix: str, suffix: str, context: ScanContext, members: dict[int, frozenset[str]]) -> tuple[str, str] | None:
        """
            First problem of a name: forbidden name, forbidden pattern, forbidden style, missing prefix or suffix, style.

            Parameters
            ----------
            entity : Entity
                The entity.
            prefix : str
                Required prefix ("" for none), placeholders replaced.
            suffix : str
                Required suffix ("" for none), placeholders replaced.
            context : ScanContext
                The context.
            members : dict[int, frozenset[str]]
                Cache of the data member names of the classes, by class identity.

            Returns
            ----------
            tuple[str, str] | None
                The problem and the expected form, or None when the name is fine.
        """
        name: str = entity.name
        if name in self.value(context, "forbid_names"):
            return ("is easily misread or forbidden", "another name")
        pattern: Any = self.value(context, "forbid_pattern")
        if pattern is not None and pattern.search(name):
            return ("encodes its type or matches a forbidden pattern", "a name without that pattern")
        for style in self.value(context, "forbid_style"):
            if (_all_caps(name) if style == "upper_snake" else style_matches(name, style)):
                return (f"is {STYLE_LABELS[style]}", f"not {STYLE_LABELS[style]}")
        styles: Sequence[str] = self.value(context, "style")
        expected: str = " or ".join(STYLE_LABELS[style] for style in styles) if styles else "any style"
        core: str = name
        if prefix:
            if not core.startswith(prefix):
                return (f"lacks the prefix '{prefix}'", f"{expected} with the prefix '{prefix}'")
            core = core[len(prefix):]
        if suffix:
            if core.endswith(suffix) and len(core) > len(suffix):
                core = core[:-len(suffix)]
            elif self.value(context, "suffix_required"):
                return (f"lacks the suffix '{suffix}'", f"{expected} with the suffix '{suffix}'")
        if not styles or any(style_matches(core, style) for style in styles):
            return None
        if self.value(context, "allow_accessors") and entity.target == "method" and style_matches(name, "snake_case") and self._accessor(entity, members):
            return None
        return (f"is not {expected}", expected)

    @staticmethod
    def _accessor(entity: Entity, members: dict[int, frozenset[str]]) -> bool:
        """
            Whether a method is an accessor or a mutator: named like a data member of its class without the trailing
            `_`, or `set_` and that name (Google, Function Names).

            Parameters
            ----------
            entity : Entity
                The method.
            members : dict[int, frozenset[str]]
                Cache of the data member names of the classes.

            Returns
            ----------
            bool
                True for an accessor or a mutator.
        """
        owner: CppNode | None = _enclosing_class(entity.node)
        if owner is None:
            return False
        names: frozenset[str] | None = members.get(id(owner))
        if names is None:
            found: set[str] = set()
            for child in owner.children:
                if child.kind == "field_declaration":
                    found.update(str(declarator.fields.get("name") or "").rstrip("_") for declarator in _declarators(child))
            names = frozenset(found - {""})
            members[id(owner)] = names
        return entity.name in names or entity.name.removeprefix("set_") in names


def affix_problem(parameters: Mapping[str, Any]) -> str | None:
    """
        Problem of the `prefix`, `suffix` and `style` parameters of a naming check, if any (`cpp:E0002`).

        Parameters
        ----------
        parameters : Mapping[str, Any]
            Bound parameter values.

        Returns
        ----------
        str | None
            The message, or None when they can be used.
    """
    for key in ("prefix", "suffix"):
        value: str = str(parameters.get(key) or "")
        for placeholder in PLACEHOLDER_PATTERN.findall(value):
            if placeholder != PROJECT_PLACEHOLDER:
                return f"Unknown placeholder {placeholder} in {key} = {value!r}: only {PROJECT_PLACEHOLDER} is known."
    styles: Any = parameters.get("style") or ()
    if parameters.get("prefix") and "any" in styles:
        return f"prefix = {parameters.get('prefix')!r} cannot be used with style = any: name the styles the rest of the name follows."
    return None


class CppDeclarators(_UnitPrimitive):
    """
        Declarators and declarations: names per declaration, pointers in multiple declarations, `(void)` parameter
        lists, `const` after the type, `T x();` in a block, needless trailing return types, `thread_local` without
        `constinit` (NL.21, NL.25, NL.26, ES.23; Google L7, F3, S8). Every switch is off by default: a check turns on
        the one it checks.
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `declarators`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`, `storage`.
        data_keys : frozenset[str]
            `aspect` (what is reported).
        parameters : tuple[ArgumentSpec, ...]
            One switch per aspect.
        default_message : str
            Message when the check sets none.
    """

    kind = "declarators"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name", "storage"})
    data_keys = frozenset({"aspect"})
    default_message = "{code}: {aspect} in the declaration of '{name}'"
    parameters = (
        ArgumentSpec("max_names", ArgumentType.INT, default=0, minimum=0, description="Most names declared by one declaration (0: no limit)."),
        ArgumentSpec("forbid_pointer_in_multi", ArgumentType.BOOL, default=False, description="Report a declaration of several names when one of them is a pointer or a reference."),
        ArgumentSpec("void_parameter", ArgumentType.ENUM, default="ignore", choices=FORBID_CHOICES, description="Report a `(void)` parameter list."),
        ArgumentSpec("const_position", ArgumentType.ENUM, default="any", choices=CONST_POSITIONS, description="`west`: `const` and `volatile` come before the type they qualify."),
        ArgumentSpec("empty_parens_declaration", ArgumentType.ENUM, default="ignore", choices=FORBID_CHOICES, description="Report a function declared with `()` inside a block (`T x();`)."),
        ArgumentSpec("trailing_return", ArgumentType.ENUM, default="any", choices=TRAILING_RETURN_CHOICES, description="`only_when_needed`: report a trailing return type without `decltype` on an unqualified function."),
        ArgumentSpec("thread_local_constinit", ArgumentType.ENUM, default="ignore", choices=CONSTINIT_CHOICES, description="`require`: a `thread_local` variable at namespace or class scope is `constinit` or `constexpr`."),
        ArgumentSpec("constinit_macros", ArgumentType.LIST, default=DEFAULT_CONSTINIT_MACROS, description="Macros accepted in place of `constinit`."),
    )

    def validate(self, parameters: Mapping[str, Any], check: Any) -> None:
        """
            Refuse a check that turns on no aspect.

            Parameters
            ----------
            parameters : Mapping[str, Any]
                Bound parameter values.
            check : Any
                The check definition.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                No aspect is on.
        """
        if not any((parameters.get("max_names"), parameters.get("forbid_pointer_in_multi"), parameters.get("void_parameter") == "forbid",
                    parameters.get("const_position") == "west", parameters.get("empty_parens_declaration") == "forbid",
                    parameters.get("trailing_return") == "only_when_needed", parameters.get("thread_local_constinit") == "require")):
            raise ValueError("cpp:declarators needs one aspect: max_names, forbid_pointer_in_multi, void_parameter, const_position, "
                             "empty_parens_declaration, trailing_return or thread_local_constinit.")

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the declarations that break the aspects turned on.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                The findings, in source order.
        """
        findings: list[Finding] = []
        max_names: int = int(self.value(context, "max_names") or 0)
        for node, name, storage in unit_memo(unit, DECLARATOR_NODES_MEMO_KEY, lambda: self._candidates(unit)):
            kind: str = node.kind
            if not _selected(context.selection, name, storage):
                continue
            if kind in ("variable_declaration", "field_declaration"):
                findings.extend(self._multiple(path, unit, node, max_names, context))
                findings.extend(self._thread_local(path, unit, node, context))
            if kind in ("function_definition", "function_declaration"):
                findings.extend(self._function(path, unit, node, context))
            if self.value(context, "const_position") == "west" and kind in ("variable_declaration", "field_declaration", "typedef", "parameter",
                                                                             "function_definition", "function_declaration", "alias_declaration"):
                token: CppToken | None = self._east_const(unit, node)
                if token is not None:
                    findings.append(_finding(path, token, node, name or token.text, data={"aspect": f"'{token.text}' after the type"}))
        findings.sort(key=lambda item: (item.line, item.column))
        return iter(findings)

    @staticmethod
    def _candidates(unit: CppUnit) -> list[tuple[CppNode, str, frozenset[str]]]:
        """
            Nodes `scan` reports on (kinds of DECLARATOR_KINDS), in source order, with their name and storage.

            Parameters
            ----------
            unit : CppUnit
                The unit.

            Returns
            ----------
            list[tuple[CppNode, str, frozenset[str]]]
                Node, name ("" for none) and storage class specifiers.
        """
        return [(node, str(node.fields.get("name") or ""), frozenset(node.fields.get("storage") or ())) for node in unit.tree.walk() if node.kind in DECLARATOR_KINDS]

    def _multiple(self, path: str, unit: CppUnit, node: CppNode, max_names: int, context: ScanContext) -> Iterator[Finding]:
        """
            Findings of a declaration of several names: over `max_names`, or with a pointer among them.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            node : CppNode
                A variable or field declaration.
            max_names : int
                Most names (0: no limit).
            context : ScanContext
                The context.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        declarators: list[CppNode] = [item for item in _declarators(node) if item.fields.get("name") or item.fields.get("bindings")]
        if max_names and len(declarators) > max_names:
            extra: CppNode = declarators[max_names]
            name: str = str(extra.fields.get("name") or "")
            yield _finding(path, _name_token(unit, extra, name) if name else extra.first, extra, name or "[...]", value=len(declarators),
                           limit=max_names, data={"aspect": f"{len(declarators)} names (max {max_names})"})
        if self.value(context, "forbid_pointer_in_multi") and len(declarators) > 1:
            for declarator in declarators:
                if declarator.fields.get("pointer"):
                    name = str(declarator.fields.get("name") or "")
                    yield _finding(path, _name_token(unit, declarator, name), declarator, name, value=len(declarators),
                                   data={"aspect": f"pointer or reference '{declarator.fields.get('pointer')}' among several names"})
                    break

    def _thread_local(self, path: str, unit: CppUnit, node: CppNode, context: ScanContext) -> Iterator[Finding]:
        """
            Finding of a `thread_local` variable at namespace or class scope without `constinit` or `constexpr`.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            node : CppNode
                A variable or field declaration.
            context : ScanContext
                The context.

            Returns
            ----------
            Iterator[Finding]
                The finding, if any.
        """
        if self.value(context, "thread_local_constinit") != "require":
            return
        specifiers: frozenset[str] = node.fields.get("specifiers") or frozenset()
        if "thread_local" not in specifiers or node.fields.get("scope") not in ("file", "namespace", "class"):
            return
        if specifiers & {"constinit", "constexpr"}:
            return
        macros: Sequence[str] = self.value(context, "constinit_macros")
        if any(child.kind == "macro_specifier" and child.name in macros for child in node.children):
            return
        declarators: list[CppNode] = _declarators(node)
        target: CppNode = declarators[0] if declarators else node
        name: str = str(target.fields.get("name") or node.fields.get("name") or "")
        yield _finding(path, _name_token(unit, target, name), target, name, data={"aspect": "thread_local without constinit"})

    def _function(self, path: str, unit: CppUnit, node: CppNode, context: ScanContext) -> Iterator[Finding]:
        """
            Findings of a function: `(void)` parameters, `T x();` in a block, needless trailing return type.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            node : CppNode
                A function definition or declaration.
            context : ScanContext
                The context.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        fields: dict[str, Any] = node.fields
        name: str = str(fields.get("name") or "")
        if self.value(context, "void_parameter") == "forbid" and fields.get("void_parameter"):
            yield _finding(path, self._void_token(unit, node), node, name, data={"aspect": "'(void)' parameter list"})
        if (self.value(context, "empty_parens_declaration") == "forbid" and node.kind == "function_declaration" and fields.get("scope") == "block"
                and not fields.get("parameters") and not fields.get("void_parameter")):
            yield _finding(path, _name_token(unit, node, name), node, name, data={"aspect": "'()' declares a function, not an initialised variable"})
        trailing: str = str(fields.get("trailing_return") or "")
        if (self.value(context, "trailing_return") == "only_when_needed" and trailing and "decltype" not in trailing
                and "::" not in str(fields.get("qualified_name") or "")):
            yield _finding(path, _name_token(unit, node, name), node, name, value=trailing, data={"aspect": f"trailing return type '{trailing}' where a leading one works"})

    @staticmethod
    def _void_token(unit: CppUnit, node: CppNode) -> CppToken | None:
        """
            The `void` token of a `(void)` parameter list.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            node : CppNode
                The function node.

            Returns
            ----------
            CppToken | None
                The token, or None.
        """
        start: Any = node.fields.get("name_token") or node.first
        if not isinstance(start, CppToken) or node.last is None:
            return None
        previous: str = ""
        for token in _significant_tokens(unit, start.index, node.last.index + 1):
            if token.text == "void" and previous == "(":
                return token
            previous = token.text
        return None

    @staticmethod
    def _east_const(unit: CppUnit, node: CppNode) -> CppToken | None:
        """
            First `const` or `volatile` written after the type it qualifies in the decl-specifiers of a declaration
            (`int const x`); pointer operators end the scan, so `int* const p` is fine.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            node : CppNode
                The declaration, parameter or function node.

            Returns
            ----------
            CppToken | None
                The token, or None.
        """
        if node.first is None or node.last is None:
            return None
        start: int = node.first.index
        end: int = node.last.index + 1
        if node.kind == "alias_declaration":
            if node.fields.get("namespace_alias"):
                return None
            for token in _significant_tokens(unit, start, end):
                if token.text == "=":
                    start = token.index + 1
                    break
        elif node.kind in ("variable_declaration", "field_declaration", "typedef"):
            declarators: list[CppNode] = _declarators(node)
            if declarators and declarators[0].first is not None:
                end = declarators[0].first.index
        elif node.kind in ("function_definition", "function_declaration"):
            name_token: Any = node.fields.get("name_token")
            if isinstance(name_token, CppToken):
                end = name_token.index
        depth: int = 0
        seen_type: bool = False
        skip_parens: int = 0
        previous: CppToken | None = None
        tokens: list[CppToken] = list(_significant_tokens(unit, start, end))
        position: int = 0
        while position < len(tokens):
            token: CppToken = tokens[position]
            text: str = token.text
            position += 1
            if skip_parens:
                skip_parens += 1 if text == "(" else -1 if text == ")" else 0
                previous = token
                continue
            if text == "[" and position < len(tokens) and tokens[position].text == "[":
                while position < len(tokens) and not (tokens[position].text == "]" and position + 1 < len(tokens) and tokens[position + 1].text == "]"):
                    position += 1
                position += 2
                continue
            if text == "<":
                depth += 1
            elif text == ">":
                depth -= 1
            elif text == ">>":
                depth -= 2
            elif depth <= 0:
                depth = 0
                if text == "(" and previous is not None and previous.text in PARENTHESISED_SPECIFIERS:
                    skip_parens = 1
                elif text in DECLARATOR_START:
                    return None
                elif text in CV_QUALIFIERS:
                    if seen_type:
                        return token
                elif token.kind == "identifier" or (token.kind == "keyword" and text not in NON_TYPE_SPECIFIERS and text not in CV_QUALIFIERS):
                    seen_type = True
            previous = token
        return None


class CppInitialization(_UnitPrimitive):
    """
        Local variables declared without an initialiser (ES.20; Google Local Variables). Variables of class types are
        never reported (a default constructor may initialise them) unless `builtin_only` is false; static,
        thread-local and extern locals, range-for variables and structured bindings are skipped.
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `initialization`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`, `storage`.
        parameters : tuple[ArgumentSpec, ...]
            `scope`, `builtin_only`.
        default_message : str
            Message when the check sets none.
    """

    kind = "initialization"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name", "storage"})
    default_message = "{code}: '{name}' is declared without an initializer"
    parameters = (
        ArgumentSpec("scope", ArgumentType.ENUM, default="local", choices=INITIALIZATION_SCOPES, description="Variables checked: local variables."),
        ArgumentSpec("builtin_only", ArgumentType.BOOL, default=True, description="Only variables of built-in, pointer and enumeration types."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every uninitialised local variable of the selected types.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per variable.
        """
        builtin_only: bool = bool(self.value(context, "builtin_only"))
        enums: frozenset[str] = frozenset(str(node.fields.get("name") or "").split("::")[-1] for node in _nodes(unit, "enum_definition")) - {""}
        for node in _nodes(unit, "variable_declaration"):
            parent: CppNode | None = node.parent
            if node.fields.get("scope") != "block" or (parent is not None and parent.kind == "range_for_statement"):
                continue
            specifiers: frozenset[str] = node.fields.get("specifiers") or frozenset()
            if specifiers & {"static", "thread_local", "extern", "constexpr"}:
                continue
            type_text: str = str(node.fields.get("type") or "")
            base: str = _type_base(type_text)
            if base in ("auto", "decltype(auto)"):
                continue
            plain: bool = all(word in BUILTIN_TYPE_WORDS for word in type_text.replace("const", " ").replace("volatile", " ").split()) and bool(type_text.split())
            enum: bool = type_text.startswith("enum ") or base.split("::")[-1] in {name.lower() for name in enums}
            for declarator in _declarators(node):
                name: str = str(declarator.fields.get("name") or "")
                if not name or declarator.fields.get("initializer") is not None or declarator.fields.get("bindings"):
                    continue
                if declarator.fields.get("function_pointer") and not declarator.fields.get("pointer"):
                    continue
                pointer: bool = "*" in str(declarator.fields.get("pointer") or "")
                if builtin_only and not (plain or pointer or enum):
                    continue
                if not _selected(context.selection, name, frozenset(node.fields.get("storage") or ())):
                    continue
                yield _finding(path, _name_token(unit, declarator, name), declarator, name, value=type_text)


class CppShadowing(_UnitPrimitive):
    """
        Names reused in nested scopes (ES.12): a local variable or a lambda parameter with the name of a variable or a
        parameter of an enclosing scope (`function`), a local variable with the name of a data member of the class of
        the member function (`class`), a local variable or a data member with the name of a namespace-scope variable of
        the file (`global`).
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `shadowing`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`.
        data_keys : frozenset[str]
            `outer` (what is hidden), `outer_line` (its line).
        parameters : tuple[ArgumentSpec, ...]
            `scopes`.
        default_message : str
            Message when the check sets none.
    """

    kind = "shadowing"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name"})
    data_keys = frozenset({"outer", "outer_line"})
    default_message = "{code}: '{name}' hides the {outer} declared on line {outer_line}"
    parameters = (
        ArgumentSpec("scopes", ArgumentType.LIST, default=("function",), item_type=ArgumentType.ENUM, choices=SHADOWING_SCOPES, description="Names compared with the local names."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every local name that hides another one.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per hiding name, in source order.
        """
        scopes: Sequence[str] = self.value(context, "scopes")
        globals_: dict[str, tuple[str, int]] = {}
        if "global" in scopes:
            for node in _nodes(unit, "variable_declaration"):
                if node.fields.get("scope") in ("file", "namespace"):
                    for declarator in _declarators(node):
                        name: str = str(declarator.fields.get("name") or "")
                        if name and name not in globals_:
                            globals_[name] = ("global variable", declarator.line)
        findings: list[Finding] = []
        for node in unit_memo(unit, SHADOWING_NODES_MEMO_KEY, lambda: self._candidates(unit)):
            if node.kind in ("function_definition", "lambda"):
                outer: dict[str, tuple[str, int]] = dict(globals_)
                if "class" in scopes and node.kind == "function_definition":
                    outer.update(self._members(unit, node))
                self._function(path, unit, node, [outer, {}], "function" in scopes, context, findings)
            elif node.kind == "field_declaration" and globals_:
                for declarator in _declarators(node):
                    name = str(declarator.fields.get("name") or "")
                    if name in globals_ and _selected(context.selection, name, frozenset()):
                        label, line = globals_[name]
                        findings.append(_finding(path, _name_token(unit, declarator, name), declarator, name, data={"outer": label, "outer_line": line}))
        findings.sort(key=lambda item: (item.line, item.column))
        return iter(findings)

    @staticmethod
    def _candidates(unit: CppUnit) -> list[CppNode]:
        """
            Nodes `scan` reads, in source order: outermost function definitions and lambdas, field declarations.

            Parameters
            ----------
            unit : CppUnit
                The unit.

            Returns
            ----------
            list[CppNode]
                The nodes.
        """
        return [node for node in unit.tree.walk() if node.kind == "field_declaration"
                or node.kind in ("function_definition", "lambda") and node.nearest("function_definition", "lambda") is None]

    @staticmethod
    def _members(unit: CppUnit, function: CppNode) -> dict[str, tuple[str, int]]:
        """
            Data members of the class of a member function: its enclosing class, or the class of the file named by its
            qualifier.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            function : CppNode
                A function definition.

            Returns
            ----------
            dict[str, tuple[str, int]]
                Member name -> ("data member", line).
        """
        owner: CppNode | None = _enclosing_class(function)
        member_of: str = str(function.fields.get("member_of") or "").split("<")[0].split("::")[-1]
        if owner is None and member_of:
            owner = next((node for node in _nodes(unit, "class_definition") if node.fields.get("name") == member_of), None)
        result: dict[str, tuple[str, int]] = {}
        if owner is None:
            return result
        for child in owner.children:
            if child.kind == "field_declaration":
                for declarator in _declarators(child):
                    name: str = str(declarator.fields.get("name") or "")
                    if name:
                        result.setdefault(name, ("data member", declarator.line))
        return result

    def _function(self, path: str, unit: CppUnit, function: CppNode, stack: list[dict[str, tuple[str, int]]], nested: bool,
                  context: ScanContext, findings: list[Finding]) -> None:
        """
            Walk a function or a lambda: its parameters and its body share one scope.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            function : CppNode
                A function definition or a lambda.
            stack : list[dict[str, tuple[str, int]]]
                Names of the enclosing scopes (the first one: members and globals; the last one: the current scope).
            nested : bool
                Whether names of enclosing local scopes are compared (`function` scope).
            context : ScanContext
                The context.
            findings : list[Finding]
                Receives the findings.

            Returns
            ----------
            None
                Nothing.
        """
        parameters: Any = function.fields.get("parameters") or ()
        for parameter in parameters:
            name: str = str(parameter.fields.get("name") or "")
            if name:
                if function.kind == "lambda" and nested:
                    self._declare(path, unit, parameter, name, stack, nested, context, findings, label="parameter")
                else:
                    stack[-1][name] = ("parameter", parameter.line)
        body: Any = function.fields.get("body")
        if isinstance(body, CppNode):
            for child in body.children:
                self._visit(path, unit, child, stack, nested, context, findings)

    def _declare(self, path: str, unit: CppUnit, node: CppNode, name: str, stack: list[dict[str, tuple[str, int]]], nested: bool,
                 context: ScanContext, findings: list[Finding], label: str = "local variable") -> None:
        """
            Compare a new local name with the enclosing scopes, then add it to the current one.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            node : CppNode
                Its declarator or parameter node.
            name : str
                The name.
            stack : list[dict[str, tuple[str, int]]]
                Names of the enclosing scopes.
            nested : bool
                Whether enclosing local scopes are compared.
            context : ScanContext
                The context.
            findings : list[Finding]
                Receives the finding.
            label : str
                What the name is (`local variable`, `parameter`).

            Returns
            ----------
            None
                Nothing.
        """
        candidates: list[dict[str, tuple[str, int]]] = stack[1:-1] if nested else []
        hidden: tuple[str, int] | None = None
        for scope in reversed(candidates):
            if name in scope:
                hidden = scope[name]
                break
        if hidden is None and name in stack[0]:
            hidden = stack[0][name]
        if hidden is not None and _selected(context.selection, name, frozenset()):
            findings.append(_finding(path, _name_token(unit, node, name), node, name, data={"outer": hidden[0], "outer_line": hidden[1]}))
        stack[-1][name] = (label, node.line)

    def _visit(self, path: str, unit: CppUnit, node: CppNode, stack: list[dict[str, tuple[str, int]]], nested: bool, context: ScanContext,
               findings: list[Finding]) -> None:
        """
            Walk one statement or expression of a function body.

            Parameters
            ----------
            path : str
                Relative path.
            unit : CppUnit
                The unit.
            node : CppNode
                The node.
            stack : list[dict[str, tuple[str, int]]]
                Names of the enclosing scopes.
            nested : bool
                Whether enclosing local scopes are compared.
            context : ScanContext
                The context.
            findings : list[Finding]
                Receives the findings.

            Returns
            ----------
            None
                Nothing.
        """
        kind: str = node.kind
        if kind in ("class_definition", "function_definition", "error"):
            return
        if kind == "lambda":
            self._function(path, unit, node, [*stack, {}], nested, context, findings)
            return
        if kind == "variable_declaration":
            for child in node.children:
                if child.kind != "declarator":
                    self._visit(path, unit, child, stack, nested, context, findings)
                    continue
                for grandchild in child.children:
                    self._visit(path, unit, grandchild, stack, nested, context, findings)
                for name in (str(child.fields.get("name") or ""), *child.fields.get("bindings", ())):
                    if name:
                        self._declare(path, unit, child, name, stack, nested, context, findings)
            return
        if kind == "parameter" and node.parent is not None and node.parent.kind == "catch":
            name: str = str(node.fields.get("name") or "")
            if name:
                self._declare(path, unit, node, name, stack, nested, context, findings)
            return
        if kind in SCOPED_STATEMENTS:
            stack.append({})
            try:
                for child in node.children:
                    self._visit(path, unit, child, stack, nested, context, findings)
            finally:
                stack.pop()
            return
        for child in node.children:
            self._visit(path, unit, child, stack, nested, context, findings)


class CppGlobalVariables(_UnitPrimitive):
    """
        Variables of namespace scope (I.2, R.6; Google Static and Global Variables): `mutable` reports the non-const
        ones and the pointers and references to non-const data; `non_trivial` reports objects of static storage
        duration whose type is a standard type with a non-trivial destructor (pointers and references are not objects).
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `global_variables`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`, `storage`.
        data_keys : frozenset[str]
            `type` (type of the variable).
        parameters : tuple[ArgumentSpec, ...]
            `aspect`, `allow`, `non_trivial_types`.
        default_message : str
            Message when the check sets none.
    """

    kind = "global_variables"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name", "storage"})
    data_keys = frozenset({"type"})
    default_message = "{code}: global variable '{name}' can be modified"
    parameters = (
        ArgumentSpec("aspect", ArgumentType.ENUM, default="mutable", choices=GLOBAL_ASPECTS, description="`mutable`: non-const globals; `non_trivial`: static objects of non-trivially destructible standard types."),
        ArgumentSpec("allow", ArgumentType.LIST, default=("const", "constexpr"), item_type=ArgumentType.ENUM, choices=("const", "constexpr", "constinit"), description="Specifiers that make a global acceptable (mutable aspect)."),
        ArgumentSpec("non_trivial_types", ArgumentType.WORD_SET, default=DEFAULT_NON_TRIVIAL_TYPES, description="Types with a non-trivial destructor (non_trivial aspect)."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the global variables of the aspect.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per variable.
        """
        non_trivial: bool = self.value(context, "aspect") == "non_trivial"
        allow: frozenset[str] = frozenset(self.value(context, "allow"))
        words: frozenset[str] = frozenset(self.value(context, "non_trivial_types"))
        for node in _nodes(unit, "variable_declaration", "field_declaration"):
            specifiers: frozenset[str] = node.fields.get("specifiers") or frozenset()
            storage: frozenset[str] = frozenset(node.fields.get("storage") or ())
            scope: str = str(node.fields.get("scope") or "")
            type_text: str = str(node.fields.get("type") or "")
            for declarator in _declarators(node):
                name: str = str(declarator.fields.get("name") or "")
                if not name or not _selected(context.selection, name, storage):
                    continue
                if "extern" in specifiers and declarator.fields.get("initializer") is None:
                    continue
                pointer: str = str(declarator.fields.get("pointer") or "")
                if non_trivial:
                    static: bool = (scope in ("file", "namespace") or "static" in specifiers) and not (node.kind == "field_declaration" and "inline" not in specifiers)
                    if static and not pointer and "constexpr" not in specifiers and _type_in(type_text, words):
                        yield _finding(path, _name_token(unit, declarator, name), declarator, name, value=type_text, data={"type": type_text})
                    continue
                if node.kind != "variable_declaration" or scope not in ("file", "namespace"):
                    continue
                if self._mutable(specifiers, pointer, allow):
                    yield _finding(path, _name_token(unit, declarator, name), declarator, name, value=type_text, data={"type": type_text})

    @staticmethod
    def _mutable(specifiers: frozenset[str], pointer: str, allow: frozenset[str]) -> bool:
        """
            Whether a global gives write access: the object is not const, or it points or refers to non-const data.

            Parameters
            ----------
            specifiers : frozenset[str]
                Specifier words of the declaration.
            pointer : str
                Pointer operators of the declarator.
            allow : frozenset[str]
                Specifiers that make the object acceptable.

            Returns
            ----------
            bool
                True for a mutable global.
        """
        pointee_const: bool = "const" in specifiers
        if "*" in pointer:
            pointer_const: bool = pointer.replace(" ", "").endswith("const") or bool({"constexpr"} & allow & specifiers)
            return not (pointer_const and pointee_const)
        if "&" in pointer:
            return not pointee_const
        return not specifiers & allow


class CppUsingDirective(_UnitPrimitive):
    """
        `using namespace` directives (SF.6, SF.7; Google Namespaces), by the scope they are written in: `global` (file
        scope), `namespace` (inside a namespace body), `nonlocal` (both) or `any` (local scopes too). Namespaces of
        `allow_namespaces` and their nested namespaces are accepted.
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `using_directive`.
        layer : Layer
            SYNTAX.
        data_keys : frozenset[str]
            `scope` (where the directive is).
        parameters : tuple[ArgumentSpec, ...]
            `scope`, `allow_namespaces`.
        default_message : str
            Message when the check sets none.
    """

    kind = "using_directive"
    layer = Layer.SYNTAX
    data_keys = frozenset({"scope"})
    default_message = "{code}: 'using namespace {name}' at {scope} scope"
    parameters = (
        ArgumentSpec("scope", ArgumentType.ENUM, default="any", choices=USING_SCOPES, description="Scopes where a directive is reported: every scope, file scope, namespace bodies, or both of them."),
        ArgumentSpec("allow_namespaces", ArgumentType.LIST, default=(), description="Namespaces accepted, with their nested namespaces."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every using-directive of the selected scopes.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per directive.
        """
        wanted: str = self.value(context, "scope")
        allowed: tuple[str, ...] = tuple(item.replace(" ", "").lstrip(":") for item in self.value(context, "allow_namespaces"))
        for node in _nodes(unit, "using_directive"):
            name: str = str(node.fields.get("name") or "").replace(" ", "").lstrip(":")
            if any(name == item or name.startswith(item + "::") for item in allowed):
                continue
            scope: str = "local"
            ancestor: CppNode | None = node.parent
            while ancestor is not None:
                if ancestor.kind in ("block", "function_definition", "lambda", "class_definition"):
                    scope = "local"
                    break
                if ancestor.kind == "namespace_definition":
                    scope = "namespace"
                    break
                ancestor = ancestor.parent
            else:
                scope = "global"
            if wanted != "any" and (scope == "local" or wanted not in (scope, "nonlocal")):
                continue
            if _selected(context.selection, name, frozenset()):
                yield _finding(path, node.first, node, name, data={"scope": "file" if scope == "global" else scope})


class CppHeaderContent(_UnitPrimitive):
    """
        Definitions a header must not hold (SF.2): non-inline function definitions and object definitions at namespace
        scope. Inline, `constexpr` and template definitions, `const` objects, `extern` declarations and members defined
        in their class are accepted. The rule limits it to headers with `applies_to`.
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `header_content`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`, `storage`.
        data_keys : frozenset[str]
            `what` (`function` or `object`).
        parameters : tuple[ArgumentSpec, ...]
            `allow_inline`, `allow_templates`, `allow_constexpr`, `allow_const`.
        default_message : str
            Message when the check sets none.
    """

    kind = "header_content"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name", "storage"})
    data_keys = frozenset({"what"})
    default_message = "{code}: the header defines the {what} '{name}'"
    parameters = (
        ArgumentSpec("allow_inline", ArgumentType.BOOL, default=True, description="Accept inline functions and variables."),
        ArgumentSpec("allow_templates", ArgumentType.BOOL, default=True, description="Accept templates (explicit specialisations are not templates)."),
        ArgumentSpec("allow_constexpr", ArgumentType.BOOL, default=True, description="Accept constexpr and consteval definitions."),
        ArgumentSpec("allow_const", ArgumentType.BOOL, default=True, description="Accept const objects (internal linkage)."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the non-inline function definitions and the object definitions at namespace scope.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per definition.
        """
        for node in _nodes(unit, "function_definition", "function_declaration", "variable_declaration"):
            fields: dict[str, Any] = node.fields
            if fields.get("scope") not in ("file", "namespace"):
                continue
            specifiers: frozenset[str] = fields.get("specifiers") or frozenset()
            storage: frozenset[str] = frozenset(fields.get("storage") or ())
            if self._accepted(node, specifiers, context):
                continue
            if node.kind == "variable_declaration":
                for declarator in _declarators(node):
                    name: str = str(declarator.fields.get("name") or "")
                    if not name or not _selected(context.selection, name, storage):
                        continue
                    if "extern" in specifiers and declarator.fields.get("initializer") is None:
                        continue
                    if self.value(context, "allow_const") and _object_const(specifiers, str(declarator.fields.get("pointer") or "")):
                        continue
                    yield _finding(path, _name_token(unit, declarator, name), declarator, name, data={"what": "object"})
                continue
            name = str(fields.get("qualified_name") or fields.get("name") or "")
            if node.kind == "function_declaration" and not ((fields.get("default") or fields.get("delete")) and "::" in name):
                continue
            if fields.get("delete") or not _selected(context.selection, name, storage):
                continue
            yield _finding(path, _name_token(unit, node, str(fields.get("name") or "")), node, name, data={"what": "non-inline function"})

    def _accepted(self, node: CppNode, specifiers: frozenset[str], context: ScanContext) -> bool:
        """
            Whether a definition is accepted whatever its declarators: inline, constexpr or template.

            Parameters
            ----------
            node : CppNode
                The definition.
            specifiers : frozenset[str]
                Its specifier words.
            context : ScanContext
                The context.

            Returns
            ----------
            bool
                True when accepted.
        """
        if self.value(context, "allow_inline") and "inline" in specifiers:
            return True
        if self.value(context, "allow_constexpr") and specifiers & {"constexpr", "consteval"}:
            return True
        if self.value(context, "allow_templates") and node.fields.get("template"):
            parent: CppNode | None = node.parent
            return not (parent is not None and parent.kind == "template_declaration" and parent.fields.get("specialisation"))
        return False


class CppParameterPassing(_UnitPrimitive):
    """
        Parameters of an expensive-to-copy type passed by value (F.16): a parameter of a function definition whose
        type is in `expensive_types`, without pointer or reference, that the body does not move or forward (a sink).
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `parameter_passing`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`.
        data_keys : frozenset[str]
            `type` (type of the parameter).
        parameters : tuple[ArgumentSpec, ...]
            `expensive_types`.
        default_message : str
            Message when the check sets none.
    """

    kind = "parameter_passing"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name"})
    data_keys = frozenset({"type"})
    default_message = "{code}: parameter '{name}' of type '{type}' is copied: pass it by reference to const"
    parameters = (
        ArgumentSpec("expensive_types", ArgumentType.WORD_SET, default=DEFAULT_EXPENSIVE_TYPES, description="Types that are expensive to copy."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the by-value parameters of expensive types.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per parameter.
        """
        words: frozenset[str] = frozenset(self.value(context, "expensive_types"))
        for function in _nodes(unit, "function_definition"):
            body: Any = function.fields.get("body")
            moved: frozenset[str] = self._moved(unit, body) if isinstance(body, CppNode) else frozenset()
            for parameter in function.fields.get("parameters") or ():
                fields: dict[str, Any] = parameter.fields
                name: str = str(fields.get("name") or "")
                type_text: str = str(fields.get("type") or "")
                if not name or fields.get("pointer") or fields.get("pack") or fields.get("array") or fields.get("function"):
                    continue
                if name in moved or not _type_in(type_text, words) or not _selected(context.selection, name, frozenset()):
                    continue
                yield _finding(path, _name_token(unit, parameter, name), parameter, name, value=type_text, data={"type": type_text})

    @staticmethod
    def _moved(unit: CppUnit, body: CppNode) -> frozenset[str]:
        """
            Names passed to `move(...)` or `forward(...)` (qualified or not) in a body.

            Parameters
            ----------
            unit : CppUnit
                The unit.
            body : CppNode
                The body block.

            Returns
            ----------
            frozenset[str]
                The names.
        """
        if body.first is None or body.last is None:
            return frozenset()
        tokens: list[CppToken] = list(_significant_tokens(unit, body.first.index, body.last.index + 1))
        names: set[str] = set()
        for position, token in enumerate(tokens[:-2]):
            if token.text in MOVE_NAMES:
                following: int = position + 1
                if tokens[following].text == "<":
                    while following < len(tokens) and tokens[following].text not in (">", ">>"):
                        following += 1
                    following += 1
                if following + 1 < len(tokens) and tokens[following].text == "(" and tokens[following + 1].kind == "identifier":
                    names.add(tokens[following + 1].text)
        return frozenset(names)


class CppTemplateConstraints(_UnitPrimitive):
    """
        Type template parameters without a concept (T.10): a `typename T` or `class T` parameter that no `requires`
        clause of its template names. Nothing is reported below `min_standard` (`[addon:cpp] standard`).
        (_UnitPrimitive)

        Attributes
        ----------
        kind : str
            `template_constraints`.
        layer : Layer
            SYNTAX.
        where_keys : frozenset[str]
            `name`.
        parameters : tuple[ArgumentSpec, ...]
            `min_standard`.
        default_message : str
            Message when the check sets none.
    """

    kind = "template_constraints"
    layer = Layer.SYNTAX
    where_keys = frozenset({"name"})
    default_message = "{code}: template parameter '{name}' has no concept"
    parameters = (
        ArgumentSpec("min_standard", ArgumentType.INT, default=20, minimum=11, maximum=23, description="Smallest C++ standard the check runs with."),
    )

    def scan(self, path: str, unit: CppUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report the unconstrained type template parameters.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : CppUnit
                Its analysis.
            context : ScanContext
                Parameters, selection and project settings.

            Returns
            ----------
            Iterator[Finding]
                One finding per parameter.
        """
        if standard_of(context.settings) < int(self.value(context, "min_standard")):
            return
        for template in _nodes(unit, "template_declaration"):
            clauses: list[CppNode] = [child for child in template.children if child.kind == "requires_clause"]
            declaration: Any = template.fields.get("declaration")
            if isinstance(declaration, CppNode):
                clauses.extend(child for child in declaration.children if child.kind == "requires_clause")
            constrained: set[str] = set()
            for clause in clauses:
                if clause.first is not None and clause.last is not None:
                    constrained.update(token.text for token in _significant_tokens(unit, clause.first.index, clause.last.index + 1) if token.kind == "identifier")
            for parameter in template.fields.get("parameters") or ():
                name: str = str(parameter.fields.get("name") or "")
                if not name or parameter.fields.get("parameter_kind") != "type" or name in constrained:
                    continue
                if _selected(context.selection, name, frozenset()):
                    yield _finding(path, _name_token(unit, parameter, name), parameter, name)


# Primitive instances of this family, registered by `jccs_cpp.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Any, ...] = (
    CppNaming(), CppDeclarators(), CppInitialization(), CppShadowing(), CppGlobalVariables(), CppUsingDirective(),
    CppHeaderContent(), CppParameterPassing(), CppTemplateConstraints(),
)
