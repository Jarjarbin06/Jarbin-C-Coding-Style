"""
    Naming primitive (plan 27, section 7.3): `typescript:naming` checks the names a TypeScript file declares against
    styles, forbidden affixes, patterns and names, ASCII, acronyms, short names in long scopes, the `_` conventions and
    the form of local aliases. The names are collected once per unit (`naming_entities`, through `unit_memo`) and
    shared by every check; each check filters them by its target and its filters.

    Exemptions: members that override or implement a base member keep its name (`skip_overrides`, Google
    `#overridden-and-implemented-members`), checked with the module index of the project (an external base counts as
    declaring every name); quoted and computed names (`skip_quoted`); test files for the `_` checks and test function
    names with `_` (`skip_tests`, Google `#test-names`); names declared in `declare global` and `declare module "name"`
    blocks, which describe the names of other code, always.
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from jccs_api.naming import convert_case
from jccs_api.primitives import ArgumentSpec, ArgumentType, Finding, Layer
from jccs_typescript.constants import TSX_KIND
from jccs_typescript.facts import heritage_names
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.comments import TRISTATE, ScanContext, UnitPrimitive
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, unit_memo


__all__ = ["ENTITY_TARGETS", "PRIMITIVES", "STYLES", "NamingEntity", "TsNaming", "naming_entities", "style_matches"]


# Memo key of the naming entities of a unit.
ENTITIES_KEY: str = "typescript:naming_entities"

# Every naming style a check can require or forbid.
STYLES: tuple[str, ...] = ("upper_camel", "lower_camel", "constant_case", "single_upper_or_upper_camel", "any")

# How each naming style is written in messages.
STYLE_LABELS: Mapping[str, str] = {
    "upper_camel": "UpperCamelCase", "lower_camel": "lowerCamelCase", "constant_case": "CONSTANT_CASE",
    "single_upper_or_upper_camel": "a single upper-case letter or UpperCamelCase", "any": "any style",
}

# Regular expressions of the styles, applied to the name without its leading and trailing `_` and its trailing `$`.
STYLE_PATTERNS: Mapping[str, re.Pattern[str]] = {
    "upper_camel": re.compile(r"[A-Z][A-Za-z0-9]*"),
    "lower_camel": re.compile(r"[a-z][A-Za-z0-9]*"),
    "constant_case": re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*"),
    "single_upper_or_upper_camel": re.compile(r"[A-Z](?:[A-Za-z0-9]*)"),
}

# Longest run of capitals an UpperCamelCase name may be made of without a lower-case letter (`ID`, `IO`).
ALL_CAPS_MAX: int = 2

# Entities a naming check can target (`any`: every declared name).
ENTITY_TARGETS: tuple[str, ...] = (
    "class", "interface", "type_alias", "enum", "enum_member", "type_parameter", "decorator", "component", "function",
    "method", "property", "parameter", "local_variable", "module_variable", "constant", "namespace_import", "alias",
)

# How each entity is written in messages (`{class}`).
TARGET_LABELS: Mapping[str, str] = {
    "any": "identifier", "class": "class", "interface": "interface", "type_alias": "type alias", "enum": "enum",
    "enum_member": "enum member", "type_parameter": "type parameter", "decorator": "decorator", "component": "component",
    "function": "function", "method": "method", "property": "property", "parameter": "parameter",
    "local_variable": "local variable", "module_variable": "module variable", "constant": "constant",
    "namespace_import": "namespace import", "alias": "alias",
}

# Choices of `underscore`.
UNDERSCORE_CHOICES: tuple[str, ...] = ("ignore", "unused_only", "forbid_trailing", "trailing_unused")

# Choices of `scope`.
SCOPE_CHOICES: tuple[str, ...] = ("module", "local")

# Choices of `visibility`.
VISIBILITY_CHOICES: tuple[str, ...] = ("public", "private", "protected", "none")

# Targets whose names are functions: test files may write them with `_` between camel-case parts.
FUNCTION_TARGETS: frozenset[str] = frozenset({"function", "method"})

# Targets that are bindings with references (the `_` and short-name checks read their uses).
BINDING_TARGETS: frozenset[str] = frozenset({"parameter", "local_variable", "module_variable", "constant", "namespace_import", "function"})

# Converter style of each naming style a rename fix writes (plan 28, TS9; `jccs_api.naming.convert_case`).
CASE_OF_STYLES: Mapping[str, str] = {
    "upper_camel": "upper_camel", "lower_camel": "lower_camel", "constant_case": "upper_snake", "single_upper_or_upper_camel": "upper_camel",
}

# Interface marker prefix a rename fix drops (`IUser` becomes `User`; TSGOOGLE-N5, TSCORE-N2).
MARKER_PREFIX: str = "I"

# Name a rename fix gives a binding named `arguments` (TSGOOGLE-F14).
ARGUMENTS_NAME: str = "args"

# An identifier a rename may write: ASCII letters, digits, `_` and `$`, not starting with a digit.
IDENTIFIER_NAME: re.Pattern[str] = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

# Node kinds of class and interface members.
MEMBER_KINDS: frozenset[str] = frozenset({"property_declaration", "property_signature", "method_declaration", "method_signature", "accessor"})

# Node kinds whose value gives an object literal its type from the context (`skip_overrides`).
CONTEXTUAL_KINDS: frozenset[str] = frozenset({"as_expression", "satisfies_expression", "type_assertion", "call", "new_expression"})

# JSX node kinds a component returns.
JSX_RESULT_KINDS: frozenset[str] = frozenset({"jsx_element", "jsx_self_closing", "jsx_fragment"})

# Node kinds around a returned value that keep it JSX.
JSX_WRAPPERS: frozenset[str] = frozenset({"parenthesized", "conditional", "logical"})


@dataclass(slots=True, eq=False)
class NamingEntity:
    """
        One name a TypeScript file declares, as `typescript:naming` checks it.
        (dataclass)

        Attributes
        ----------
        targets : frozenset[str]
            Entities it counts as (a static readonly property is a `property` and a `constant`).
        name : str
            The declared name.
        at : TsNode
            Node the finding is placed at (the name identifier when there is one).
        node : TsNode
            The declaring node.
        scope : str
            `module` (file and namespace level, and members of classes declared there) or `local` (functions and
            blocks, and members of classes declared there).
        visibility : str
            `public`, `private`, `protected` or `none`.
        static : bool
            Static member.
        readonly : bool
            `readonly` member, or `const` variable.
        exported : bool
            Exported declaration.
        optional : bool
            Optional member or parameter.
        quoted : bool
            Quoted or computed name.
        owner : TsNode | None
            The class, interface or object literal of a member; the function of a parameter.
        alias : str
            Name of the member a local alias copies (`const FOO = Bar.FOO`), "" for no alias.
        reassigned : bool
            Whether the binding is written after its declaration.
        external : bool
            Whether it is declared in `declare global` or `declare module "name"`: it describes names of other code.
    """

    targets: frozenset[str]
    name: str
    at: TsNode
    node: TsNode
    scope: str = "module"
    visibility: str = "none"
    static: bool = False
    readonly: bool = False
    exported: bool = False
    optional: bool = False
    quoted: bool = False
    owner: TsNode | None = None
    alias: str = ""
    reassigned: bool = False
    external: bool = False


def _core(name: str) -> str:
    """
        Name without its leading and trailing `_` and its trailing `$` (the observable suffix), the part a style is
        checked on.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            The core.
    """
    core: str = name.strip("_")
    if core.endswith("$"):
        core = core[:-1]
    return core.strip("_")


def style_matches(name: str, style: str) -> bool:
    """
        Whether a name is written in a style (its leading and trailing `_` and trailing `$` are ignored; an
        UpperCamelCase name may not be ALL_CAPS beyond ALL_CAPS_MAX capitals).

        Parameters
        ----------
        name : str
            The name.
        style : str
            One of STYLES.

        Returns
        ----------
        bool
            True when it matches.
    """
    if style == "any":
        return True
    core: str = _core(name)
    if not core:
        return True
    if style == "single_upper_or_upper_camel" and len(core) == 1:
        return core.isupper()
    if STYLE_PATTERNS[style].fullmatch(core) is None:
        return False
    if style in ("upper_camel", "single_upper_or_upper_camel"):
        return not (core.isupper() and sum(char.isalpha() for char in core) > ALL_CAPS_MAX)
    return True


def _is_constant_case(name: str) -> bool:
    """
        Whether a name is CONSTANT_CASE with at least two characters (`N` alone is not taken for a constant).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for CONSTANT_CASE.
    """
    core: str = _core(name)
    return len(core) >= 2 and STYLE_PATTERNS["constant_case"].fullmatch(core) is not None


def _longest_capitals(name: str) -> int:
    """
        Longest run of consecutive capital letters of a name.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        int
            The length.
    """
    longest: int = 0
    run: int = 0
    for char in name:
        run = run + 1 if "A" <= char <= "Z" else 0
        longest = max(longest, run)
    return longest


def _renamed(candidate: str, name: str) -> str:
    """
        A rename target when it is an identifier other than the name (TS9), else "".

        Parameters
        ----------
        candidate : str
            The proposed name.
        name : str
            The current name.

        Returns
        ----------
        str
            The candidate, or "".
    """
    return candidate if candidate != name and IDENTIFIER_NAME.fullmatch(candidate) is not None and candidate.strip("_$") else ""


def _in_style(name: str, style: str) -> str:
    """
        The name written in a naming style by the shared converter (C7), when the result matches the style.

        Parameters
        ----------
        name : str
            The name.
        style : str
            One of STYLES.

        Returns
        ----------
        str
            The new name, or "" when it cannot be converted.
    """
    case: str | None = CASE_OF_STYLES.get(style)
    converted: str | None = convert_case(name, case) if case is not None else None
    if converted is None or not style_matches(converted, style):
        return ""
    return _renamed(converted, name)


def _words_name(name: str, capitals: int) -> str:
    """
        The name with its acronyms written as words (`loadHTTPURL` becomes `loadHttpUrl`), in the camel case of its
        first letter.

        Parameters
        ----------
        name : str
            The name.
        capitals : int
            Longest run of capitals allowed.

        Returns
        ----------
        str
            The new name, or "".
    """
    core: str = _core(name)
    converted: str = _in_style(name, "upper_camel" if core[:1].isupper() else "lower_camel")
    return converted if converted and _longest_capitals(converted) <= capitals else ""


def _without_dollars(name: str, pattern: re.Pattern[str]) -> str:
    """
        The name without its `$` signs, except a trailing one (the observable suffix), when that clears a forbidden
        pattern (TSGOOGLE-N10); for a name without `$`, the name without its interface marker prefix `I` before a
        capital (`IUser` becomes `User`, TSGOOGLE-N5 and TSCORE-N2), when that clears the pattern.

        Parameters
        ----------
        name : str
            The name.
        pattern : re.Pattern[str]
            The forbidden pattern.

        Returns
        ----------
        str
            The new name, or "".
    """
    observable: bool = name.endswith("$") and len(name) > 1
    candidate: str = name[:-1].replace("$", "") + "$" if observable else name.replace("$", "")
    if candidate != name:
        return _renamed(candidate, name) if pattern.search(candidate) is None else ""
    if name.startswith(MARKER_PREFIX) and name[len(MARKER_PREFIX):len(MARKER_PREFIX) + 1].isupper():
        candidate = name[len(MARKER_PREFIX):]
        return _renamed(candidate, name) if pattern.search(candidate) is None else ""
    return ""


def _unwrap(node: Any) -> Any:
    """
        Expression inside parentheses.

        Parameters
        ----------
        node : Any
            A node or None.

        Returns
        ----------
        Any
            The node without its parentheses.
    """
    while isinstance(node, TsNode) and node.kind == "parenthesized":
        inner: Any = node.fields.get("expression")
        if not isinstance(inner, TsNode):
            break
        node = inner
    return node


def _is_jsx(node: Any) -> bool:
    """
        Whether an expression gives JSX (directly, in parentheses, or in a branch of `?:`, `&&`, `||`).

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        bool
            True for JSX.
    """
    pending: list[Any] = [node]
    while pending:
        item: Any = pending.pop()
        if not isinstance(item, TsNode):
            continue
        if item.kind in JSX_RESULT_KINDS:
            return True
        if item.kind in JSX_WRAPPERS:
            pending.extend(item.children)
    return False


def returns_jsx(function: TsNode) -> bool:
    """
        Whether a function returns JSX: a concise body that is JSX, or a `return` of JSX in its own body (nested
        functions excluded).

        Parameters
        ----------
        function : TsNode
            A function-like node.

        Returns
        ----------
        bool
            True for a component-like function.
    """
    body: Any = function.fields.get("body")
    if not isinstance(body, TsNode):
        return False
    if body.kind != "block":
        return _is_jsx(body)
    pending: list[TsNode] = list(body.children)
    while pending:
        node: TsNode = pending.pop()
        if node.kind == "return":
            if _is_jsx(node.fields.get("argument")):
                return True
            continue
        if node.kind in FUNCTION_LIKE_KINDS or node.kind in ("class_declaration", "class_expression"):
            continue
        pending.extend(node.children)
    return False


def _identifier(node: TsNode, name: str | None) -> TsNode:
    """
        The identifier child that names a node, else the node.

        Parameters
        ----------
        node : TsNode
            The declaring node.
        name : str | None
            The name.

        Returns
        ----------
        TsNode
            The identifier or the node.
    """
    for child in node.children:
        if child.kind == "identifier" and (name is None or child.name == name):
            return child
    return node


def _member_alias(initializer: Any, name: str) -> str:
    """
        Name of the member a value copies when the declared name is the same word (`FOO = Bar.FOO`, `fooBar =
        Bar.FOO_BAR`): a member access on names only, never on `this` or a call.

        Parameters
        ----------
        initializer : Any
            The initializer.
        name : str
            The declared name.

        Returns
        ----------
        str
            The member name, or "".
    """
    value: Any = _unwrap(initializer)
    if not isinstance(value, TsNode) or value.kind != "member_access":
        return ""
    member: Any = value.fields.get("member")
    current: Any = value.fields.get("object")
    while isinstance(current, TsNode) and current.kind == "member_access":
        current = current.fields.get("object")
    if not isinstance(member, str) or not isinstance(current, TsNode) or current.kind != "identifier":
        return ""
    return member if member.replace("_", "").lower() == name.replace("_", "").lower() else ""


class _Collector:
    """
        Builds the naming entities of a unit in one pass over its nodes.

        Attributes
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        entities : list[NamingEntity]
            Entities found so far.
    """

    def __init__(self, unit: TypeScriptUnit) -> None:
        """
            Prepare the collection.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.

            Returns
            ----------
            None
                Nothing.
        """
        self.unit: TypeScriptUnit = unit
        self.model: ScopeModel = scopes(unit)
        self.entities: list[NamingEntity] = []
        self.tsx: bool = unit.kind == TSX_KIND
        self.decorator_names: frozenset[str] = frozenset(
            str(node.fields.get("name")).split(".", 1)[0] for node in unit.nodes("decorator") if isinstance(node.fields.get("name"), str))

    def scope_kind(self, node: TsNode) -> str:
        """
            `module` or `local` for the place a node is declared in.

            Parameters
            ----------
            node : TsNode
                The node (a name identifier, or a declaration).

            Returns
            ----------
            str
                The scope kind.
        """
        binding: Binding | None = self.model.binding_of(node)
        scope: Any = binding.scope if binding is not None else self.model.scope_of(node)
        while scope is not None and scope.kind in ("class", "type_parameters", "enum"):
            scope = scope.parent
        return "module" if scope is None or scope.kind in ("module", "namespace") else "local"

    def binding(self, at: TsNode) -> Binding | None:
        """
            Binding of a name node.

            Parameters
            ----------
            at : TsNode
                The name identifier.

            Returns
            ----------
            Binding | None
                The binding.
        """
        return self.model.binding_of(at)

    def add(self, targets: set[str], name: Any, at: TsNode, node: TsNode, **values: Any) -> None:
        """
            Record one entity (an entity without name is dropped).

            Parameters
            ----------
            targets : set[str]
                Its targets.
            name : Any
                The name.
            at : TsNode
                Position node.
            node : TsNode
                Declaring node.
            **values : Any
                Other NamingEntity fields.

            Returns
            ----------
            None
                Nothing.
        """
        if isinstance(name, str) and name and targets:
            self.entities.append(NamingEntity(frozenset(targets), name, at, node, external=_augments(node), **values))

    def run(self) -> list[NamingEntity]:
        """
            Collect every entity, in source order.

            Returns
            ----------
            list[NamingEntity]
                The entities.
        """
        local_exports: set[str] = set()
        for child in self.unit.tree.children:
            if child.kind == "export_declaration" and child.fields.get("module") is None and child.fields.get("declaration") is None:
                for specifier in child.fields.get("specifiers", ()) or ():
                    local: Any = specifier.fields.get("local") or specifier.fields.get("name")
                    if isinstance(local, str):
                        local_exports.add(local)
        self.local_exports: frozenset[str] = frozenset(local_exports)
        seen_members: set[tuple[int, str]] = set()
        for node in self.unit.nodes():
            kind: str = node.kind
            if kind in ("class_declaration", "class_expression"):
                self.declaration(node, {"class"})
            elif kind == "interface_declaration":
                self.declaration(node, {"interface"})
            elif kind == "type_alias":
                self.declaration(node, {"type_alias"})
            elif kind == "enum_declaration":
                self.declaration(node, {"enum"})
            elif kind == "enum_member":
                quoted: bool = bool(node.fields.get("quoted_name") or node.fields.get("computed_name"))
                owner: TsNode | None = node.parent
                self.add({"enum_member"}, node.name, _identifier(node, node.name), node, quoted=quoted, owner=owner,
                         scope=self.scope_kind(owner) if owner is not None else "module")
            elif kind == "type_parameter":
                self.add({"type_parameter"}, node.name, _identifier(node, node.name), node, scope=self.scope_kind(node))
            elif kind == "function_declaration":
                self.function(node)
            elif kind in MEMBER_KINDS:
                self.member(node, seen_members)
            elif kind == "parameter":
                self.parameter(node)
            elif kind == "property_assignment":
                self.object_member(node)
            elif kind == "variable_declarator":
                self.variable(node)
            elif kind == "catch":
                binding: Any = node.fields.get("binding")
                if isinstance(binding, TsNode):
                    self.pattern(binding, node, "local_variable")
            elif kind == "import_declaration" and isinstance(node.fields.get("namespace"), str):
                name: str = node.fields["namespace"]
                self.add({"namespace_import"}, name, _identifier(node, name), node, scope="module")
        return self.entities

    def declaration(self, node: TsNode, targets: set[str]) -> None:
        """
            Record a class, interface, type alias or enum.

            Parameters
            ----------
            node : TsNode
                The declaration.
            targets : set[str]
                Its targets.

            Returns
            ----------
            None
                Nothing.
        """
        name: str | None = node.name
        at: TsNode = _identifier(node, name)
        exported: bool = bool(node.fields.get("exported")) or (name in self.local_exports if name else False)
        self.add(targets, name, at, node, scope=self.scope_kind(at), exported=exported)

    def function(self, node: TsNode) -> None:
        """
            Record a function declaration (the first signature of an overload group only): a component in a `.tsx` file
            when it returns JSX, a decorator when the file uses it as one.

            Parameters
            ----------
            node : TsNode
                The declaration.

            Returns
            ----------
            None
                Nothing.
        """
        name: str | None = node.name
        at: TsNode = _identifier(node, name)
        binding: Binding | None = self.binding(at)
        if binding is not None and binding.declarations and binding.declarations[0] is not node and binding.declarations[0].kind == "function_declaration":
            return
        targets: set[str] = {"function"}
        if name in self.decorator_names:
            targets = {"decorator"}
        elif self.tsx and returns_jsx(node):
            targets = {"component"}
        exported: bool = bool(node.fields.get("exported")) or (name in self.local_exports if name else False)
        self.add(targets, name, at, node, scope=self.scope_kind(at), exported=exported)

    def member(self, node: TsNode, seen: set[tuple[int, str]]) -> None:
        """
            Record a class or interface member (one entity per name and owner: overloads and accessor pairs once).

            Parameters
            ----------
            node : TsNode
                The member.
            seen : set[tuple[int, str]]
                (owner id, name) pairs already recorded.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Mapping[str, Any] = node.fields
        name: Any = fields.get("name")
        owner: TsNode | None = node.parent
        if not isinstance(name, str) or owner is None:
            return
        key: tuple[int, str] = (id(owner), name)
        if key in seen:
            return
        seen.add(key)
        private_name: bool = bool(fields.get("private_name"))
        visibility: str = "private" if private_name else str(fields.get("visibility", "none"))
        static: bool = bool(fields.get("static"))
        readonly: bool = bool(fields.get("readonly"))
        targets: set[str] = {"property"} if node.kind in ("property_declaration", "property_signature") else {"method"}
        if "property" in targets and static and readonly:
            targets.add("constant")
        alias: str = _member_alias(fields.get("initializer"), name) if node.kind == "property_declaration" else ""
        if alias:
            targets.add("alias")
        at: TsNode = _identifier(node, name)
        self.add(targets, name.lstrip("#") if private_name else name, at, node, scope=self.scope_kind(owner), visibility=visibility, static=static,
                 readonly=readonly, optional=bool(fields.get("optional")), quoted=bool(fields.get("quoted_name") or fields.get("computed_name")),
                 owner=owner, alias=alias)

    def parameter(self, node: TsNode) -> None:
        """
            Record a parameter: a parameter property is also a `property`; destructured names are parameters too.

            Parameters
            ----------
            node : TsNode
                The parameter.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Mapping[str, Any] = node.fields
        if fields.get("this_parameter"):
            return
        binding: Any = fields.get("binding")
        function: TsNode | None = node.parent
        if isinstance(binding, TsNode) and binding.kind != "identifier":
            self.pattern(binding, node, "parameter", function)
            return
        modifiers: list[str] = [getattr(item, "text", str(item)) for item in fields.get("property_modifiers", ()) or ()]
        targets: set[str] = {"parameter"}
        visibility: str = "none"
        if modifiers:
            targets.add("property")
            visibility = next((item for item in modifiers if item in ("public", "private", "protected")), "none")
        name: Any = fields.get("name")
        at: TsNode = binding if isinstance(binding, TsNode) else _identifier(node, name)
        reference: Binding | None = self.binding(at)
        self.add(targets, name, at, node, scope="local", visibility=visibility, readonly="readonly" in modifiers,
                 optional=bool(fields.get("optional")), owner=function, reassigned=reference is not None and self.model.is_reassigned(reference))

    def object_member(self, node: TsNode) -> None:
        """
            Record a property or method of an object literal (shorthand properties are named by their variable).

            Parameters
            ----------
            node : TsNode
                The `property_assignment`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Mapping[str, Any] = node.fields
        if fields.get("shorthand") or node.parent is None or node.parent.kind != "object_literal":
            return
        name: Any = fields.get("name")
        targets: set[str] = {"method"} if fields.get("method") else {"property"}
        self.add(targets, name, _identifier(node, name if isinstance(name, str) else None), node, scope=self.scope_kind(node.parent),
                 quoted=bool(fields.get("quoted") or fields.get("computed")), owner=node.parent)

    def variable(self, node: TsNode) -> None:
        """
            Record the names of a variable declarator: a module variable (and a constant for `const`) or a local
            variable; a component or a decorator when its function value is one; an alias when it copies a member of
            the same name.

            Parameters
            ----------
            node : TsNode
                The declarator.

            Returns
            ----------
            None
                Nothing.
        """
        binding: Any = node.fields.get("binding")
        statement: TsNode | None = node.parent
        keyword: str = str(statement.fields.get("keyword", "")) if statement is not None else ""
        if not isinstance(binding, TsNode):
            return
        if binding.kind != "identifier":
            self.pattern(binding, node, "", None, keyword)
            return
        name: Any = node.fields.get("name")
        if not isinstance(name, str):
            return
        scope: str = self.scope_kind(binding)
        reference: Binding | None = self.binding(binding)
        targets: set[str] = {"module_variable"} if scope == "module" else {"local_variable"}
        if scope == "module" and keyword == "const":
            targets.add("constant")
        initializer: Any = _unwrap(node.fields.get("initializer"))
        if isinstance(initializer, TsNode) and initializer.kind in ("arrow_function", "function_expression"):
            if name in self.decorator_names:
                targets = {"decorator"}
            elif self.tsx and returns_jsx(initializer):
                targets = {"component"}
        alias: str = _member_alias(node.fields.get("initializer"), name)
        if alias:
            targets.add("alias")
        exported: bool = bool(statement is not None and statement.fields.get("exported")) or name in self.local_exports
        self.add(targets, name, binding, node, scope=scope, readonly=keyword == "const", exported=exported, alias=alias,
                 reassigned=reference is not None and self.model.is_reassigned(reference))

    def pattern(self, pattern: TsNode, declaration: TsNode, target: str, function: TsNode | None = None, keyword: str = "") -> None:
        """
            Record the names bound by an identifier or a destructuring pattern (nested patterns included); a shorthand
            element copies the property of the same name, so it is an alias.

            Parameters
            ----------
            pattern : TsNode
                The `identifier` or `binding_pattern`.
            declaration : TsNode
                The declarator, parameter or `catch`.
            target : str
                `parameter`, `local_variable`, or "" to decide by the scope of each name.
            function : TsNode | None
                The function of a parameter.
            keyword : str
                `const`, `let`, `var` or "" (parameters and catch clauses).

            Returns
            ----------
            None
                Nothing.
        """
        pending: list[TsNode] = [pattern]
        while pending:
            item: TsNode = pending.pop()
            if item.kind == "binding_pattern":
                pending.extend(reversed(item.children))
                continue
            at: TsNode | None = None
            name: str | None = None
            shorthand: bool = False
            if item.kind == "identifier":
                at, name = item, item.name
            elif item.kind == "binding_element":
                inner: Any = item.fields.get("target")
                if isinstance(inner, TsNode) and inner.kind == "binding_pattern":
                    pending.append(inner)
                    continue
                name = item.fields.get("name") if isinstance(item.fields.get("name"), str) else None
                shorthand = bool(item.fields.get("shorthand"))
                identifiers: list[TsNode] = [child for child in item.children if child.kind == "identifier"]
                at = inner if isinstance(inner, TsNode) else (identifiers[-1] if identifiers else item)
            if at is None or not name:
                continue
            scope: str = "local" if target else self.scope_kind(at)
            targets: set[str] = {target} if target else ({"module_variable"} if scope == "module" else {"local_variable"})
            if not target and scope == "module" and keyword == "const":
                targets.add("constant")
            if shorthand and declaration.kind == "variable_declarator":
                targets.add("alias")
            reference: Binding | None = self.binding(at)
            self.add(targets, name, at, declaration, scope=scope, readonly=keyword == "const", owner=function,
                     alias=name if shorthand and declaration.kind == "variable_declarator" else "",
                     reassigned=reference is not None and self.model.is_reassigned(reference))


def _augments(node: TsNode) -> bool:
    """
        Whether a node is inside `declare global { ... }` or `declare module "name" { ... }`, which describe the names
        of other code (globals of the runtime, augmented packages).

        Parameters
        ----------
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True inside such a block.
    """
    current: TsNode | None = node.parent
    while current is not None:
        if current.kind == "namespace_declaration" and (current.fields.get("global") or current.fields.get("string_name")):
            return True
        current = current.parent
    return False


def naming_entities(unit: TypeScriptUnit) -> list[NamingEntity]:
    """
        The naming entities of a unit, collected once and shared through the unit memo.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[NamingEntity]
            The entities, in source order.
    """
    return unit_memo(unit, ENTITIES_KEY, lambda: _Collector(unit).run())


class _Overrides:
    """
        Whether a member name may come from a base (Google `#overridden-and-implemented-members`), with the base members
        of each class computed once.

        Attributes
        ----------
        unit : TypeScriptUnit
            The unit.
        index : Any
            The module index, or None.
    """

    def __init__(self, unit: TypeScriptUnit, index: Any) -> None:
        """
            Index the classes and interfaces of the unit by name.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            index : Any
                The module index (`ModuleIndex`), or None.

            Returns
            ----------
            None
                Nothing.
        """
        self.index: Any = index
        self.local: dict[str, list[TsNode]] = {}
        for node in unit.nodes("class_declaration", "interface_declaration", "class_expression"):
            if node.name:
                self.local.setdefault(node.name, []).append(node)
        self.cache: dict[int, frozenset[str] | None] = {}

    def _names_of(self, name: str, seen: set[str]) -> frozenset[str] | None:
        """
            Member names of a base and of its own bases, transitively (None when a base is outside the project).

            Parameters
            ----------
            name : str
                The base name.
            seen : set[str]
                Names already visited.

            Returns
            ----------
            frozenset[str] | None
                The names, or None when unknown.
        """
        simple: str = name.split("<", 1)[0].rsplit(".", 1)[-1].strip()
        if simple in seen:
            return frozenset()
        seen.add(simple)
        names: set[str] = set()
        local: list[TsNode] = self.local.get(simple, [])
        if local:
            for node in local:
                own: frozenset[str] | None = self.members(node, seen)
                if own is None:
                    return None
                names |= own
                names |= {child.name for child in node.children if child.name and child.kind in MEMBER_KINDS}
            return frozenset(names)
        found: Any = self.index.base_chain(simple) if self.index is not None else ()
        if not found:
            return None
        for item in found:
            names |= {member.get("name") for member in item.get("members", ()) if member.get("name")}
        return frozenset(names)

    def members(self, owner: TsNode, seen: set[str] | None = None) -> frozenset[str] | None:
        """
            Member names an owner inherits from its bases (None: a base is outside the project, so any name may be
            inherited).

            Parameters
            ----------
            owner : TsNode
                A class or interface.
            seen : set[str] | None
                Names already visited.

            Returns
            ----------
            frozenset[str] | None
                The names.
        """
        if seen is None and id(owner) in self.cache:
            return self.cache[id(owner)]
        bases: list[str] = heritage_names(owner, "extends") + heritage_names(owner, "implements")
        if any(child.kind == "heritage_clause" for child in owner.children) and not bases:
            result: frozenset[str] | None = None
        else:
            names: set[str] = set()
            result = frozenset()
            for base in bases:
                inherited: frozenset[str] | None = self._names_of(base, set(seen or ()) | ({owner.name} if owner.name else set()))
                if inherited is None:
                    result = None
                    break
                names |= inherited
            if result is not None:
                result = frozenset(names)
        if seen is None:
            self.cache[id(owner)] = result
        return result

    def overrides(self, entity: NamingEntity) -> bool:
        """
            Whether an entity takes its name from somewhere else: `override`, a member a base declares (or a member of
            a class with a base outside the project), or a member of an object literal typed by its context.

            Parameters
            ----------
            entity : NamingEntity
                The entity.

            Returns
            ----------
            bool
                True when the name is not first declared here.
        """
        node: TsNode = entity.node
        owner: TsNode | None = entity.owner
        if node.fields.get("override") or ("override" in [getattr(item, "text", str(item)) for item in node.fields.get("property_modifiers", ()) or ()]):
            return True
        if owner is None:
            return False
        if owner.kind == "object_literal":
            return _contextually_typed(owner)
        if node.kind == "parameter" and owner.kind == "constructor":
            owner = owner.parent
            if owner is None:
                return False
        if owner.kind not in ("class_declaration", "class_expression", "interface_declaration"):
            return False
        inherited: frozenset[str] | None = self.members(owner)
        return inherited is None or entity.name in inherited


def _contextually_typed(literal: TsNode) -> bool:
    """
        Whether an object literal gets its type from its context: an annotated variable, an assertion, a call argument,
        a return, a property of such a literal, an array element of one.

        Parameters
        ----------
        literal : TsNode
            The `object_literal`.

        Returns
        ----------
        bool
            True when typed by the context.
    """
    node: TsNode = literal
    parent: TsNode | None = node.parent
    while parent is not None and parent.kind in ("parenthesized", "array_literal", "property_assignment", "object_literal", "conditional", "logical"):
        node, parent = parent, parent.parent
    if parent is None:
        return False
    if parent.kind in CONTEXTUAL_KINDS or parent.kind in ("return", "jsx_expression", "arrow_function"):
        return parent.kind != "arrow_function" or parent.fields.get("return_type") is not None
    if parent.kind in ("variable_declarator", "property_declaration", "parameter"):
        return parent.fields.get("type") is not None
    if parent.kind == "assignment":
        return True
    return False


class TsNaming(UnitPrimitive):
    """
        Names of TypeScript declarations (Google `#naming`, TypeScript wiki `#names`): required and forbidden styles,
        forbidden prefixes, suffixes, patterns and names, ASCII only, runs of capitals, short names in long scopes,
        the `_` conventions, and local aliases that change the format or the mutability of what they copy.
        (UnitPrimitive)

        Attributes
        ----------
        kind : str
            `naming`.
        layer : Layer
            SYNTAX.
        targets : tuple[str, ...]
            `any` (every declared name) and ENTITY_TARGETS.
        where_keys : frozenset[str]
            `name`.
        data_keys : frozenset[str]
            `class` (entity), `problem` (what is wrong), `expected` (accepted form), `rename` (the name the
            `typescript:rename` fixer writes, "" when none is proposed; plan 28, TS9).
        parameters : tuple[ArgumentSpec, ...]
            Styles, affixes, names, patterns, exemptions and filters.
        default_message : str
            Message when the check sets none.
        needs_index : bool
            True: `skip_overrides` reads the bases of the project classes.
    """

    kind = "naming"
    layer = Layer.SYNTAX
    needs_index = True
    targets = ("any", *ENTITY_TARGETS)
    where_keys = frozenset({"name"})
    data_keys = frozenset({"class", "problem", "expected", "rename"})
    default_message = "{code}: {class} name '{name}' {problem}"
    parameters = (
        ArgumentSpec("style", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=STYLES, description="Accepted styles (any of them; empty: any style)."),
        ArgumentSpec("forbid_style", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=STYLES[:-1], description="Forbidden styles (CONSTANT_CASE needs two characters)."),
        ArgumentSpec("forbid_prefix", ArgumentType.LIST, default=(), description="Forbidden prefixes."),
        ArgumentSpec("forbid_suffix", ArgumentType.LIST, default=(), description="Forbidden suffixes (a name equal to the suffix is not reported)."),
        ArgumentSpec("forbid_pattern", ArgumentType.REGEX, default=None, description="Forbidden names: a regular expression searched in the name."),
        ArgumentSpec("forbid_names", ArgumentType.LIST, default=(), description="Forbidden names, case-sensitive."),
        ArgumentSpec("allow_names", ArgumentType.LIST, default=(), description="Names never reported, case-sensitive."),
        ArgumentSpec("ascii_only", ArgumentType.BOOL, default=False, description="Report names with a character outside ASCII."),
        ArgumentSpec("max_consecutive_capitals", ArgumentType.INT, default=0, minimum=0, description="Longest run of capitals in a name that is not CONSTANT_CASE (0: off)."),
        ArgumentSpec("short_name_max_scope_lines", ArgumentType.INT, default=0, minimum=0, description="Report one-character names whose scope is longer than this many lines (0: off)."),
        ArgumentSpec("underscore", ArgumentType.ENUM, default="ignore", choices=UNDERSCORE_CHOICES,
                     description="`unused_only`: a `_` prefix on a used binding; `forbid_trailing`: a `_` suffix; `trailing_unused`: `_`-prefixed trailing parameters."),
        ArgumentSpec("alias_form", ArgumentType.BOOL, default=False, description="Report aliases that change the format of their source, or are not const or readonly."),
        ArgumentSpec("skip_overrides", ArgumentType.BOOL, default=True, description="Skip members whose name comes from a base or from the type of an object literal."),
        ArgumentSpec("skip_quoted", ArgumentType.BOOL, default=True, description="Skip quoted and computed member names."),
        ArgumentSpec("skip_aliases", ArgumentType.BOOL, default=False, description="Skip aliases of members of the same name (`const FOO = Bar.FOO`)."),
        ArgumentSpec("skip_tests", ArgumentType.BOOL, default=True, description="In test files: skip the `_` checks and accept `_` between camel-case parts of function names."),
        ArgumentSpec("scope", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=SCOPE_CHOICES, description="Only names declared at these scopes (empty: every scope)."),
        ArgumentSpec("visibility", ArgumentType.LIST, default=(), item_type=ArgumentType.ENUM, choices=VISIBILITY_CHOICES, description="Only members of these visibilities (empty: every one)."),
        ArgumentSpec("static", ArgumentType.ENUM, default="any", choices=TRISTATE, description="Only static members, only others, or both."),
        ArgumentSpec("readonly", ArgumentType.ENUM, default="any", choices=TRISTATE, description="Only readonly members and const variables, only others, or both."),
        ArgumentSpec("exported", ArgumentType.ENUM, default="any", choices=TRISTATE, description="Only exported declarations, only others, or both."),
        ArgumentSpec("optional", ArgumentType.ENUM, default="any", choices=TRISTATE, description="Only optional members and parameters, only others, or both."),
    )

    def scan(self, path: str, unit: TypeScriptUnit, context: ScanContext) -> Iterator[Finding]:
        """
            Report every selected name that breaks the check.

            Parameters
            ----------
            path : str
                Relative path of the file.
            unit : TypeScriptUnit
                Its analysis.
            context : ScanContext
                Parameters, selection, settings and index.

            Returns
            ----------
            Iterator[Finding]
                One finding per name.
        """
        selection: Any = context.selection
        target: str = (getattr(selection, "target", None) or "any") if selection is not None else "any"
        test_file: bool = context.is_test(path)
        underscore: str = self.value(context, "underscore")
        if test_file and underscore != "ignore" and self.value(context, "skip_tests"):
            return
        overrides: _Overrides | None = _Overrides(unit, context.index) if self.value(context, "skip_overrides") else None
        model: ScopeModel | None = scopes(unit) if underscore in ("unused_only", "trailing_unused") or self.value(context, "short_name_max_scope_lines") else None
        label: str = TARGET_LABELS.get(target, target)
        for entity in naming_entities(unit):
            if entity.external or target != "any" and target not in entity.targets:
                continue
            if not self._wanted(entity, target, context, selection):
                continue
            if overrides is not None and entity.targets & {"method", "property"} and overrides.overrides(entity):
                continue
            problem: tuple[str, str, str] | None = self._problem(entity, target, context, test_file, model)
            if problem is not None:
                at: TsNode = entity.at
                yield Finding(path, at.line, at.column, at.end_line, at.end_column, name=entity.name, value=entity.name, node_key=id(at),
                              data={"class": label if target != "any" else TARGET_LABELS[sorted(entity.targets)[0]], "problem": problem[0], "expected": problem[1],
                                    "rename": problem[2]})

    def _wanted(self, entity: NamingEntity, target: str, context: ScanContext, selection: Any) -> bool:
        """
            Whether an entity passes the filters of the check.

            Parameters
            ----------
            entity : NamingEntity
                The entity.
            target : str
                Target of the check.
            context : ScanContext
                The context.
            selection : Any
                The selection (`where.name`).

            Returns
            ----------
            bool
                True when selected.
        """
        if entity.name in self.value(context, "allow_names"):
            return False
        if entity.quoted and self.value(context, "skip_quoted"):
            return False
        if entity.alias and target != "alias" and self.value(context, "skip_aliases"):
            return False
        scopes_wanted: Sequence[str] = self.value(context, "scope")
        if scopes_wanted and entity.scope not in scopes_wanted:
            return False
        visibilities: Sequence[str] = self.value(context, "visibility")
        if visibilities and entity.visibility not in visibilities:
            return False
        for key, actual in (("static", entity.static), ("readonly", entity.readonly), ("exported", entity.exported), ("optional", entity.optional)):
            wanted: str = self.value(context, key)
            if wanted != "any" and (wanted == "true") != actual:
                return False
        name_matches: Any = getattr(selection, "name_matches", None)
        return name_matches is None or bool(name_matches(entity.name))

    def _problem(self, entity: NamingEntity, target: str, context: ScanContext, test_file: bool, model: ScopeModel | None) -> tuple[str, str, str] | None:
        """
            First problem of a name.

            Parameters
            ----------
            entity : NamingEntity
                The entity.
            target : str
                Target of the check.
            context : ScanContext
                The context.
            test_file : bool
                Whether the file is a test file.
            model : ScopeModel | None
                Scopes of the unit (for the `_` and short-name checks).

            Returns
            ----------
            tuple[str, str, str] | None
                The problem, the expected form and the name a rename fix writes ("" when no name is proposed: TS9),
                or None when the name is fine.
        """
        name: str = entity.name
        if name in self.value(context, "forbid_names"):
            return ("is forbidden: it shadows or misleads", "another name", ARGUMENTS_NAME if name == "arguments" else "")
        if self.value(context, "ascii_only") and not name.isascii():
            return ("has characters outside ASCII", "ASCII letters, digits and '_'", "")
        for prefix in self.value(context, "forbid_prefix"):
            if prefix and name.startswith(prefix) and name != prefix:
                return (f"starts with '{prefix}'", f"a name without the prefix '{prefix}'", _renamed(name[len(prefix):], name))
        for suffix in self.value(context, "forbid_suffix"):
            if suffix and name.endswith(suffix) and name != suffix:
                return (f"ends with '{suffix}'", f"a name without the suffix '{suffix}'", _renamed(name[:-len(suffix)], name))
        pattern: Any = self.value(context, "forbid_pattern")
        if pattern is not None and pattern.search(name):
            return (f"matches the forbidden pattern '{pattern.pattern}'", "a name without that pattern", _without_dollars(name, pattern))
        for style in self.value(context, "forbid_style"):
            if (_is_constant_case(name) if style == "constant_case" else style_matches(name, style)):
                return (f"is {STYLE_LABELS[style]}", f"not {STYLE_LABELS[style]}", _in_style(name, "lower_camel") if style == "constant_case" else "")
        capitals: int = int(self.value(context, "max_consecutive_capitals"))
        if capitals and not _is_constant_case(name) and _longest_capitals(name) > capitals:
            return (f"has more than {capitals} capitals in a row: write acronyms as words", "acronyms written as words (loadHttpUrl)", _words_name(name, capitals))
        styles: Sequence[str] = self.value(context, "style")
        if styles and not any(style_matches(name, style) for style in styles):
            if not (test_file and self.value(context, "skip_tests") and entity.targets & FUNCTION_TARGETS
                    and all(any(style_matches(part, style) for style in styles) for part in name.split("_") if part)):
                expected: str = " or ".join(STYLE_LABELS[style] for style in styles)
                return (f"is not {expected}", expected, _in_style(name, styles[0]))
        underscore: str = self.value(context, "underscore")
        if underscore == "forbid_trailing" and name.endswith("_") and name.strip("_"):
            return ("ends with '_'", "a name without a trailing '_'", _renamed(name.rstrip("_"), name))
        if underscore == "unused_only" and model is not None and name.startswith("_") and len(name) > 1:
            binding: Binding | None = model.binding_of(entity.at)
            if binding is not None and model.is_read(binding):
                return ("starts with '_' but is used", "a name without the '_' prefix, which marks unused names", _renamed(name.lstrip("_"), name))
        if underscore == "trailing_unused" and model is not None and self._trailing_unused(entity):
            return ("is an unused trailing parameter", "the parameter left out", "")
        lines: int = int(self.value(context, "short_name_max_scope_lines"))
        if lines and model is not None and len(name) == 1 and name != "_":
            binding = model.binding_of(entity.at)
            if binding is not None:
                scope_node: TsNode = binding.scope.node
                span: int = scope_node.end_line - scope_node.line + 1
                if span > lines:
                    return (f"is a one-character name used in a scope of {span} lines", f"a descriptive name (short names only in scopes of {lines} lines or fewer)", "")
        if self.value(context, "alias_form") and entity.alias:
            if entity.alias != name:
                return (f"changes the format of '{entity.alias}', which it aliases", f"'{entity.alias}'", "")
            if entity.node.kind == "variable_declarator" and not entity.readonly and not entity.reassigned:
                return ("is an alias declared with let or var", "a const alias", "")
            if entity.node.kind == "property_declaration" and not entity.readonly:
                return ("is an alias field without readonly", "a readonly alias", "")
        return None

    @staticmethod
    def _trailing_unused(entity: NamingEntity) -> bool:
        """
            Whether a parameter is `_`-prefixed and followed only by `_`-prefixed parameters, in a function with a body
            that is not a method meant to be overridden (a method of an abstract class, or with `override`).

            Parameters
            ----------
            entity : NamingEntity
                A parameter entity.

            Returns
            ----------
            bool
                True for an unused trailing parameter.
        """
        node: TsNode = entity.node
        function: TsNode | None = entity.owner
        if "parameter" not in entity.targets or node.kind != "parameter" or function is None or not entity.name.startswith("_"):
            return False
        if node.fields.get("property_modifiers") or node.fields.get("rest") or not isinstance(function.fields.get("body"), TsNode):
            return False
        if function.kind in ("method_declaration", "accessor"):
            owner: TsNode | None = function.parent
            if function.fields.get("override") or (owner is not None and owner.fields.get("abstract")):
                return False
        parameters: list[TsNode] = [child for child in function.children if child.kind == "parameter" and not child.fields.get("this_parameter")]
        if node not in parameters:
            return False
        for later in parameters[parameters.index(node):]:
            later_name: Any = later.fields.get("name")
            if not isinstance(later_name, str) or not later_name.startswith("_"):
                return False
        return True


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (TsNaming(),)
