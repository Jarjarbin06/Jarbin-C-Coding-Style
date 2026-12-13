"""
    Scopes, bindings and references of a TypeScript file (plan 27, section 5.6), built once per unit in one iterative
    walk of the tree (`scopes(unit)`, through `unit_memo`), then resolved by scope-chain lookup.

    Scopes: `module` (the file), `function` (functions, methods, constructors, accessors, arrows, and the type-level
    signatures: their parameters are bindings flagged `signature`), `block`, `for` (the head of a `for` loop), `catch`,
    `class`, `type_parameters` (interfaces, type aliases, conditional types for `infer`, mapped types, and around the
    function scope of a generic function, so that its body's types shadow its type parameters), `signature` (the
    parameter and return types of a generic function: type parameters and parameters only), `enum`,
    `namespace` (namespace and module bodies, `declare global`) and `static_block`. `var` declarations are hoisted to
    the nearest `module`, `function`, `namespace` or `static_block` scope; function declarations bind in their block.

    Bindings have a kind (`var`, `let`, `const`, `using`, `parameter`, `catch`, `function`, `class`, `import`, `type`,
    `interface`, `enum`, `enum_member`, `namespace`, `type_parameter`) and the meanings of TypeScript's declaration
    spaces (VALUE, TYPE, NAMESPACE): `interface Foo` and `const Foo` are two bindings of one name, and a value reference
    resolves to the `const`, a type reference to the interface. Declarations that merge inside the file (interface and
    interface, interface and class, namespace with namespace, function, class or enum, enum and enum, function
    overloads, `var` redeclarations) are one binding with several `declarations`.

    References are classified `read`, `write` (assignment, destructuring assignment targets, `for...in` / `for...of`
    heads), `read_write` (compound assignment, `++`, `--`), `call` (callee of a call, `new` or tagged template) and
    `type` (type references and `typeof` queries; field `in_type`). A reference that resolves to no binding is a global.

    The model is kept in the unit memo, never in a module-level cache (plan 27, section 5.10), and the build never
    raises: an internal failure keeps what was built and sets `failure`.
"""
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from jccs_typescript.nodes import TYPE_KINDS, TsNode
from jccs_typescript.unit import unit_memo


__all__ = [
    "ANY",
    "Binding",
    "NAMESPACE",
    "READ",
    "READ_WRITE",
    "Reference",
    "SCOPES_KEY",
    "Scope",
    "ScopeModel",
    "CALL",
    "TYPE",
    "TYPE_REFERENCE",
    "VALUE",
    "WRITE",
    "build_scopes",
    "is_type_position",
    "is_value_position",
    "scopes",
]


# Memo key of the scope model of a unit (`unit_memo`).
SCOPES_KEY: str = "typescript:scopes"

# Meaning of a binding or a reference: the value space (variables, functions, classes, enums, namespaces).
VALUE: int = 1

# Meaning: the type space (interfaces, type aliases, classes, enums, type parameters).
TYPE: int = 2

# Meaning: the namespace space (namespaces, enums, the head of a qualified type name).
NAMESPACE: int = 4

# Every meaning (imports, whose target is unknown without the other file; export specifiers).
ANY: int = VALUE | TYPE | NAMESPACE

# Reference kind: the value is read.
READ: str = "read"

# Reference kind: the binding is assigned (`=`, destructuring assignment target, `for...in` / `for...of` head).
WRITE: str = "write"

# Reference kind: the binding is read and assigned (compound assignment, `++`, `--`).
READ_WRITE: str = "read_write"

# Reference kind: the binding is the callee of a call, a `new` or a tagged template.
CALL: str = "call"

# Reference kind: the name is used in a type position (type reference, `typeof` query).
TYPE_REFERENCE: str = "type"

# Reference kinds that count as a use of a binding (`ScopeModel.is_unused`): writes alone do not.
USE_KINDS: frozenset[str] = frozenset({READ, CALL, TYPE_REFERENCE})

# Reference kinds that assign a binding (`ScopeModel.is_reassigned`).
WRITE_KINDS: frozenset[str] = frozenset({WRITE, READ_WRITE})

# Meanings of each binding kind.
MEANINGS: dict[str, int] = {
    "var": VALUE, "let": VALUE, "const": VALUE, "using": VALUE, "parameter": VALUE, "catch": VALUE, "function": VALUE,
    "enum_member": VALUE, "class": VALUE | TYPE, "enum": ANY, "namespace": VALUE | NAMESPACE, "interface": TYPE,
    "type": TYPE, "type_parameter": TYPE, "import": ANY,
}

# Pairs of binding kinds whose declarations of one name in one scope merge into one binding (declaration merging,
# overloads and `var` redeclarations).
MERGEABLE: frozenset[tuple[str, str]] = frozenset({
    ("function", "function"), ("var", "var"), ("interface", "interface"), ("interface", "class"), ("class", "interface"),
    ("namespace", "namespace"), ("namespace", "function"), ("function", "namespace"), ("namespace", "class"),
    ("class", "namespace"), ("namespace", "enum"), ("enum", "namespace"), ("enum", "enum"),
})

# Scope kinds that receive hoisted `var` declarations.
VAR_SCOPE_KINDS: frozenset[str] = frozenset({"module", "function", "namespace", "static_block"})

# Node kinds with parameters and a scope of their own (bodies, or type-level signatures without body).
FUNCTION_KINDS: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "arrow_function", "method_declaration", "constructor", "accessor",
    "method_signature", "call_signature", "construct_signature", "function_type", "constructor_type",
})

# Signature kinds: their parameters are never used by a body.
SIGNATURE_KINDS: frozenset[str] = frozenset({"method_signature", "call_signature", "construct_signature", "function_type", "constructor_type"})

# Comment-like nodes placed in the tree: no binding, no reference.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Wrappers that keep their operand an assignment target (`(a) = 1`, `a! = 1`, `(a as T) = 1`).
UNWRAP_KINDS: frozenset[str] = frozenset({"parenthesized", "non_null", "as_expression", "satisfies_expression", "type_assertion"})

# Node kinds whose subtree is a type position (`is_type_position`), besides the type kinds.
TYPE_POSITION_KINDS: frozenset[str] = TYPE_KINDS | {"type_parameter", "index_signature", "interface_declaration", "type_alias"}

# Node kinds that keep an assignment target mode for their operands (destructuring assignment patterns); any other
# node inside a target (`a.b`, `a[i]`) is read.
TARGET_KINDS: frozenset[str] = UNWRAP_KINDS | {"identifier", "array_literal", "object_literal", "spread", "property_assignment", "assignment"}

# Walk mode: an expression read in value position.
MODE_VALUE: int = 0

# Walk mode: inside a type.
MODE_TYPE: int = 1

# Walk mode: an assignment target (destructuring assignment pattern).
MODE_WRITE: int = 2

# Walk mode: an assignment target that is also read (compound assignment).
MODE_READ_WRITE: int = 3


@dataclass(slots=True, eq=False)
class Scope:
    """
        One scope of a file.
        (dataclass)

        Attributes
        ----------
        kind : str
            `module`, `function`, `block`, `for`, `catch`, `class`, `type_parameters`, `signature`, `enum`,
            `namespace` or `static_block`.
        node : TsNode
            The node that creates the scope (`file` for the module scope).
        parent : Scope | None
            The enclosing scope (None for the module scope).
        ambient : bool
            Whether the scope is ambient (`declare namespace`, `declare module`, `declare global`, a `.d.ts` file).
        bindings : dict[str, list[Binding]]
            Bindings by name (several when a name has a value and a type meaning that do not merge).
        children : list[Scope]
            Scopes directly inside.
        merged : list[Scope] | None
            For a namespace body: the bodies of every declaration of the same namespace in the same scope (itself
            included), whose exported bindings it sees; None otherwise.
        values : Scope | None
            For a `signature` scope: the function scope whose value bindings (the parameters) the signature sees, while
            its types see only the type parameters, as in TypeScript; None otherwise.
    """

    kind: str
    node: TsNode
    parent: "Scope | None" = None
    ambient: bool = False
    bindings: dict[str, list["Binding"]] = field(default_factory=dict)
    children: list["Scope"] = field(default_factory=list)
    merged: list["Scope"] | None = None
    values: "Scope | None" = None

    @property
    def is_var_scope(self) -> bool:
        """
            Whether `var` declarations inside are hoisted to this scope.

            Returns
            ----------
            bool
                True for `module`, `function`, `namespace` and `static_block` scopes.
        """
        return self.kind in VAR_SCOPE_KINDS

    def own(self, name: str, meaning: int = ANY) -> "Binding | None":
        """
            The binding of a name declared in this scope itself, with one of some meanings.

            Parameters
            ----------
            name : str
                The name.
            meaning : int
                Meanings accepted (VALUE, TYPE, NAMESPACE, combined with `|`).

            Returns
            ----------
            Binding | None
                The binding, or None.
        """
        for binding in self.bindings.get(name, ()):
            if binding.meaning & meaning:
                return binding
        return None

    def lookup(self, name: str, meaning: int = VALUE, skip_ambient: bool = False) -> "Binding | None":
        """
            The binding a name resolves to from this scope: the innermost declaration with one of the meanings.

            Parameters
            ----------
            name : str
                The name.
            meaning : int
                Meanings accepted.
            skip_ambient : bool
                Whether ambient bindings (`declare`) are ignored.

            Returns
            ----------
            Binding | None
                The binding, or None for a global.
        """
        scope: Scope | None = self
        while scope is not None:
            if scope.values is not None and meaning & VALUE:
                for binding in scope.values.bindings.get(name, ()):
                    if binding.meaning & VALUE and not (skip_ambient and binding.ambient):
                        return binding
            for binding in scope.bindings.get(name, ()):
                if binding.meaning & meaning and not (skip_ambient and binding.ambient):
                    return binding
            if scope.merged is not None:
                for other in scope.merged:
                    if other is scope:
                        continue
                    for binding in other.bindings.get(name, ()):
                        if binding.exported and binding.meaning & meaning and not (skip_ambient and binding.ambient):
                            return binding
            scope = scope.parent
        return None


@dataclass(slots=True, eq=False)
class Binding:
    """
        A name declared in a scope.
        (dataclass)

        Attributes
        ----------
        name : str
            The name.
        kind : str
            Kind of the first declaration (see the module documentation).
        scope : Scope
            The scope it is declared in.
        node : TsNode
            The node that names it: the `identifier` when there is one (type parameters, `infer` names, mapped-type
            keys and namespace heads included), else the declaration (`enum_member`).
        declaration : TsNode
            The first declaring node (`variable_declarator`, `parameter`, `function_declaration`, `import_specifier`...).
        meaning : int
            Meanings (VALUE, TYPE, NAMESPACE combined).
        declarations : list[TsNode]
            Every declaring node, merged declarations and overloads included.
        references : list[Reference]
            References resolved to it, in source order.
        exported : bool
            Whether it is exported (`export` on the declaration, `export { name }`, `export default name`, `export =`).
        ambient : bool
            Whether every declaration is ambient (`declare`, ambient namespace, `.d.ts` file).
        type_only : bool
            For imports: `import type` or an inline `type` specifier.
        signature : bool
            For parameters: a parameter of a function without body (overload, ambient, abstract, signature type).
        parameter_property : bool
            For parameters: a constructor parameter with a modifier (`private x`), which is also a class property.
        initialized : bool
            For variables and parameters: whether the declaration has an initializer (or a `for...in` / `for...of`
            head gives it a value).
    """

    name: str
    kind: str
    scope: Scope
    node: TsNode
    declaration: TsNode
    meaning: int
    declarations: list[TsNode] = field(default_factory=list)
    references: list["Reference"] = field(default_factory=list)
    exported: bool = False
    ambient: bool = False
    type_only: bool = False
    signature: bool = False
    parameter_property: bool = False
    initialized: bool = False

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<Binding let x 3:5>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<Binding {self.kind} {self.name} {self.node.line}:{self.node.column}>"


@dataclass(slots=True, eq=False)
class Reference:
    """
        A use of a name.
        (dataclass)

        Attributes
        ----------
        name : str
            The name (the head of a qualified name: `A` for `A.B`).
        node : TsNode
            The node that uses it: an `identifier`, a `type_reference`, a `type_query`, a JSX element, or the
            `property_assignment` of a shorthand property.
        kind : str
            READ, WRITE, READ_WRITE, CALL or TYPE_REFERENCE.
        meaning : int
            Meanings looked up (VALUE for expressions, TYPE for type references, NAMESPACE for qualified heads).
        scope : Scope
            The scope the name is looked up from.
        in_type : bool
            Whether the use is in a type position.
        owner : TsNode
            The function `this` and `arguments` refer to at this place: the nearest non-arrow function, the class of a
            property initializer, a static block, or the `file` node.
        binding : Binding | None
            The binding it resolves to (None: a global).
    """

    name: str
    node: TsNode
    kind: str
    meaning: int
    scope: Scope
    in_type: bool
    owner: TsNode
    binding: Binding | None = None

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<Reference read x 3:5>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<Reference {self.kind} {self.name} {self.node.line}:{self.node.column}>"


class ScopeModel:
    """
        Scopes, bindings and references of one unit, with the answers the rules need.

        Attributes
        ----------
        module : Scope
            The module scope.
        scopes : list[Scope]
            Every scope, in walk order (the module scope first).
        bindings : list[Binding]
            Every binding, in declaration order.
        all_references : list[Reference]
            Every reference, in walk order.
        unresolved : list[Reference]
            References to globals (no binding in the file).
        is_module : bool
            Whether the file is a module (a top-level `import`, `export` or `import x = require(...)`): top-level
            declarations of a script file are global.
        failure : str
            Reason of an internal failure of the build ("" when the build went through); the model then holds what was
            built before it.
    """

    __slots__ = ("module", "scopes", "bindings", "all_references", "unresolved", "is_module", "failure", "_owned", "_reference_of",
                 "_binding_of", "_this", "_new_target", "_arrow_owner")

    def __init__(self, module: Scope) -> None:
        """
            Create an empty model around its module scope.

            Parameters
            ----------
            module : Scope
                The module scope.

            Returns
            ----------
            None
                Nothing.
        """
        self.module: Scope = module
        self.scopes: list[Scope] = [module]
        self.bindings: list[Binding] = []
        self.all_references: list[Reference] = []
        self.unresolved: list[Reference] = []
        self.is_module: bool = False
        self.failure: str = ""
        self._owned: dict[int, Scope] = {id(module.node): module}
        self._reference_of: dict[int, Reference] = {}
        self._binding_of: dict[int, Binding] = {}
        self._this: dict[int, list[TsNode]] = {}
        self._new_target: dict[int, list[TsNode]] = {}
        self._arrow_owner: dict[int, TsNode] = {}

    def scope_of(self, node: TsNode) -> Scope:
        """
            The scope a node is in: the scope a reference or a binding name is looked up from, else the scope of the
            nearest enclosing node that creates one (the node itself included).

            Parameters
            ----------
            node : TsNode
                A node of the unit.

            Returns
            ----------
            Scope
                The scope (the module scope for a node outside every other one).
        """
        reference: Reference | None = self._reference_of.get(id(node))
        if reference is not None:
            return reference.scope
        binding: Binding | None = self._binding_of.get(id(node))
        if binding is not None:
            return binding.scope
        current: TsNode | None = node
        while current is not None:
            scope: Scope | None = self._owned.get(id(current))
            if scope is not None:
                return scope
            current = current.parent
        return self.module

    def binding_of(self, node: TsNode) -> Binding | None:
        """
            The binding of a node: the binding a reference resolves to, or the binding a declaring name creates.

            Parameters
            ----------
            node : TsNode
                An identifier, a type reference, a declaring node named by its first identifier (`type_parameter`,
                `infer_type`, `mapped_type`, `namespace_declaration`), an `enum_member`...

            Returns
            ----------
            Binding | None
                The binding, or None (a global, or a node that is neither a reference nor a binding name).
        """
        binding: Binding | None = self._binding_of.get(id(node))
        if binding is not None:
            return binding
        reference: Reference | None = self._reference_of.get(id(node))
        return reference.binding if reference is not None else None

    def reference_of(self, node: TsNode) -> Reference | None:
        """
            The reference a node makes, if any.

            Parameters
            ----------
            node : TsNode
                The node.

            Returns
            ----------
            Reference | None
                The reference, or None (a declaration name, a property name, a label...).
        """
        return self._reference_of.get(id(node))

    def lookup(self, name: str, at_node: TsNode, meaning: int = VALUE, skip_ambient: bool = False) -> Binding | None:
        """
            The binding a name resolves to at a place of the file.

            Parameters
            ----------
            name : str
                The name.
            at_node : TsNode
                The place.
            meaning : int
                Meanings accepted (VALUE by default).
            skip_ambient : bool
                Whether ambient bindings are ignored.

            Returns
            ----------
            Binding | None
                The binding, or None for a global.
        """
        return self.scope_of(at_node).lookup(name, meaning, skip_ambient)

    def is_shadowed(self, name: str, at_node: TsNode, meaning: int = VALUE) -> bool:
        """
            Whether a (usually built-in) name is bound by a declaration of the file visible at a place: a parameter
            named `Array`, `import {Error}`, a local `function parseInt`. Ambient declarations (`declare const window`)
            do not shadow: they describe the global that exists at run time.

            Parameters
            ----------
            name : str
                The name.
            at_node : TsNode
                The place.
            meaning : int
                Meanings that shadow (VALUE by default: an `interface Array` does not shadow the `Array` value).

            Returns
            ----------
            bool
                True when shadowed.
        """
        return self.scope_of(at_node).lookup(name, meaning, True) is not None

    def is_global(self, node: TsNode) -> bool:
        """
            Whether a reference node names a global: unbound in the file, or bound only by an ambient declaration.

            Parameters
            ----------
            node : TsNode
                The reference node (an identifier, a type reference...).

            Returns
            ----------
            bool
                True for a global; False for a bound name or a node that is not a reference.
        """
        reference: Reference | None = self._reference_of.get(id(node))
        if reference is None:
            return False
        return reference.binding is None or reference.binding.ambient

    def globals(self) -> dict[str, list[Reference]]:
        """
            References to names that no declaration of the file binds, by name.

            Returns
            ----------
            dict[str, list[Reference]]
                The references, in source order, by name.
        """
        result: dict[str, list[Reference]] = {}
        for reference in self.unresolved:
            result.setdefault(reference.name, []).append(reference)
        return result

    def bindings_named(self, name: str) -> list[Binding]:
        """
            Every binding of a name, in every scope.

            Parameters
            ----------
            name : str
                The name.

            Returns
            ----------
            list[Binding]
                The bindings, in declaration order.
        """
        return [binding for binding in self.bindings if binding.name == name]

    def references(self, binding: Binding) -> list[Reference]:
        """
            References resolved to a binding.

            Parameters
            ----------
            binding : Binding
                The binding.

            Returns
            ----------
            list[Reference]
                The references, in source order.
        """
        return binding.references

    def is_reassigned(self, binding: Binding) -> bool:
        """
            Whether a binding is written after its declaration: assignment, compound assignment, `++`, `--`,
            destructuring assignment target, `for...in` / `for...of` head that is not a declaration.

            Parameters
            ----------
            binding : Binding
                The binding.

            Returns
            ----------
            bool
                True when written.
        """
        return any(reference.kind in WRITE_KINDS for reference in binding.references)

    def is_read(self, binding: Binding) -> bool:
        """
            Whether a binding is used: read, called or named in a type (writes alone do not count).

            Parameters
            ----------
            binding : Binding
                The binding.

            Returns
            ----------
            bool
                True when used.
        """
        return any(reference.kind in USE_KINDS for reference in binding.references)

    def is_unused(self, binding: Binding) -> bool:
        """
            Whether a binding is declared and never used in the file (`is_read` false). Never unused: exported and
            ambient bindings, parameters of bodiless signatures, parameter properties, enum members, and top-level
            declarations of a script file (they are globals other files may use).

            Parameters
            ----------
            binding : Binding
                The binding.

            Returns
            ----------
            bool
                True when unused.
        """
        if binding.exported or binding.ambient or binding.signature or binding.parameter_property or binding.kind == "enum_member":
            return False
        if binding.scope is self.module and not self.is_module and binding.kind != "import":
            return False
        return not self.is_read(binding)

    def is_value_reference(self, node: TsNode) -> bool:
        """
            Whether a reference node uses its name as a value (not in a type position).

            Parameters
            ----------
            node : TsNode
                The reference node.

            Returns
            ----------
            bool
                True for a value use; False in a type position or for a node that is not a reference.
        """
        reference: Reference | None = self._reference_of.get(id(node))
        return reference is not None and not reference.in_type

    def _owner_nodes(self, table: dict[int, list[TsNode]], function: TsNode) -> list[TsNode]:
        """
            Nodes of a table by owner that belong to a function: its own for a non-arrow function, those of its
            enclosing owner inside its span for an arrow function.

            Parameters
            ----------
            table : dict[int, list[TsNode]]
                Nodes by id of their owner.
            function : TsNode
                The function.

            Returns
            ----------
            list[TsNode]
                The nodes, in source order.
        """
        if function.kind != "arrow_function":
            return list(table.get(id(function), ()))
        owner: TsNode | None = self._arrow_owner.get(id(function))
        if owner is None:
            return []
        start: int = function.start_offset
        end: int = function.end_offset
        return [node for node in table.get(id(owner), ()) if start <= node.start_offset < end]

    def this_uses(self, function: TsNode) -> list[TsNode]:
        """
            The `this` expressions of a function, without those of nested non-arrow functions and class members
            (arrows inside are searched; `this` types and `this` parameters are not expressions).

            Parameters
            ----------
            function : TsNode
                A function-like node, a `static_block`, a class (its property initializers) or the `file`.

            Returns
            ----------
            list[TsNode]
                The `this` nodes (and JSX elements named `this.x`), in source order.
        """
        return self._owner_nodes(self._this, function)

    def uses_this(self, function: TsNode) -> bool:
        """
            Whether a function uses `this` (see `this_uses`).

            Parameters
            ----------
            function : TsNode
                The function.

            Returns
            ----------
            bool
                True when it does.
        """
        return bool(self.this_uses(function))

    def uses_arguments(self, function: TsNode) -> bool:
        """
            Whether a function uses the `arguments` object: an unbound `arguments` in it, not in a nested non-arrow
            function (a parameter or variable named `arguments` is not the object).

            Parameters
            ----------
            function : TsNode
                The function.

            Returns
            ----------
            bool
                True when it does.
        """
        table: dict[int, list[TsNode]] = {}
        for reference in self.unresolved:
            if reference.name == "arguments" and not reference.in_type:
                table.setdefault(id(reference.owner), []).append(reference.node)
        return bool(self._owner_nodes(table, function))

    def uses_new_target(self, function: TsNode) -> bool:
        """
            Whether a function uses `new.target`, not in a nested non-arrow function.

            Parameters
            ----------
            function : TsNode
                The function.

            Returns
            ----------
            bool
                True when it does.
        """
        return bool(self._owner_nodes(self._new_target, function))


def is_type_position(node: TsNode) -> bool:
    """
        Whether a node is in a type position: inside a type, a type parameter, an index signature, an interface or a
        type alias, or an `implements` clause.

        Parameters
        ----------
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True in a type position.
    """
    current: TsNode | None = node
    while current is not None:
        kind: str = current.kind
        if kind in TYPE_POSITION_KINDS:
            return True
        if kind == "heritage_clause" and current.fields.get("token") == "implements":
            return True
        current = current.parent
    return False


def is_value_position(node: TsNode) -> bool:
    """
        Whether a node is in a value position (not in a type position, see `is_type_position`).

        Parameters
        ----------
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True in a value position.
    """
    return not is_type_position(node)


def _unwrap(node: TsNode) -> TsNode:
    """
        The operand of parentheses, `!` and type assertions around an assignment target (`(a)`, `a!`, `a as T`).

        Parameters
        ----------
        node : TsNode
            The target.

        Returns
        ----------
        TsNode
            The innermost operand.
    """
    current: TsNode = node
    while current.kind in UNWRAP_KINDS:
        inner: Any = current.fields.get("expression")
        if not isinstance(inner, TsNode):
            break
        current = inner
    return current


def _head(name: Any) -> str:
    """
        The first part of a dotted name (`A` for `A.B.C`).

        Parameters
        ----------
        name : Any
            The name (a string, or None).

        Returns
        ----------
        str
            The head ("" when there is no name).
    """
    return name.split(".", 1)[0] if isinstance(name, str) else ""


# One pending visit of the walk: (node, scope, mode, owner of `this`).
Item = tuple[TsNode, Scope, int, TsNode]


class _Builder:
    """
        One build of a `ScopeModel`: an explicit-stack walk that creates the scopes, declares the bindings and records
        the references, then the resolution of every reference.

        Attributes
        ----------
        model : ScopeModel
            The model being built.
        stack : list[Item]
            Pending visits (the last one is visited next).
        exports : list[Reference]
            References that export their binding (`export { x }`, `export default x`, `export = x`).
        namespaces : dict[tuple[int, str], list[Scope]]
            Bodies of the declarations of each namespace, by (id of the enclosing scope, name), for merging.
    """

    __slots__ = ("model", "stack", "exports", "namespaces")

    def __init__(self, tree: TsNode, ambient: bool) -> None:
        """
            Prepare the build of a tree.

            Parameters
            ----------
            tree : TsNode
                The `file` node.
            ambient : bool
                Whether the file is a declaration file (every declaration ambient).

            Returns
            ----------
            None
                Nothing.
        """
        self.model: ScopeModel = ScopeModel(Scope("module", tree, None, ambient))
        self.stack: list[Item] = []
        self.exports: list[Reference] = []
        self.namespaces: dict[tuple[int, str], list[Scope]] = {}

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def push(self, items: Sequence[Item]) -> None:
        """
            Schedule visits, visited in the given order.

            Parameters
            ----------
            items : Sequence[Item]
                The visits.

            Returns
            ----------
            None
                Nothing.
        """
        stack: list[Item] = self.stack
        for item in reversed(items):
            if isinstance(item[0], TsNode):
                stack.append(item)

    def scope(self, kind: str, node: TsNode, parent: Scope, ambient: bool = False, own: bool = True) -> Scope:
        """
            Create a scope.

            Parameters
            ----------
            kind : str
                Its kind.
            node : TsNode
                The node that creates it.
            parent : Scope
                The enclosing scope.
            ambient : bool
                Whether it is ambient (an ambient parent makes it ambient too).
            own : bool
                Whether the node is recorded as owning the scope (`ScopeModel.scope_of`).

            Returns
            ----------
            Scope
                The scope.
        """
        scope: Scope = Scope(kind, node, parent, ambient or parent.ambient)
        parent.children.append(scope)
        self.model.scopes.append(scope)
        if own:
            self.model._owned.setdefault(id(node), scope)
        return scope

    def declare(self, scope: Scope, name: Any, kind: str, node: TsNode, declaration: TsNode, exported: bool = False,
                ambient: bool = False, **flags: bool) -> Binding | None:
        """
            Declare a name in a scope, merging it with an earlier declaration when TypeScript merges them.

            Parameters
            ----------
            scope : Scope
                The scope.
            name : Any
                The name (nothing is declared without a non-empty string).
            kind : str
                The binding kind.
            node : TsNode
                The node that names it.
            declaration : TsNode
                The declaring node.
            exported : bool
                Whether the declaration is exported.
            ambient : bool
                Whether the declaration is ambient.
            **flags : bool
                `type_only`, `signature`, `parameter_property`, `initialized`.

            Returns
            ----------
            Binding | None
                The binding, or None without a name.
        """
        if not isinstance(name, str) or not name:
            return None
        ambient = ambient or scope.ambient
        model: ScopeModel = self.model
        existing: list[Binding] | None = scope.bindings.get(name)
        if existing is not None:
            for binding in existing:
                if (binding.kind, kind) in MERGEABLE:
                    binding.declarations.append(declaration)
                    binding.meaning |= MEANINGS.get(kind, VALUE)
                    binding.exported = binding.exported or exported
                    binding.ambient = binding.ambient and ambient
                    model._binding_of[id(node)] = binding
                    return binding
        binding = Binding(name, kind, scope, node, declaration, MEANINGS.get(kind, VALUE), [declaration], [], exported, ambient,
                          flags.get("type_only", False), flags.get("signature", False), flags.get("parameter_property", False),
                          flags.get("initialized", False))
        if existing is None:
            scope.bindings[name] = [binding]
        else:
            existing.append(binding)
        model.bindings.append(binding)
        model._binding_of[id(node)] = binding
        return binding

    def name_declare(self, scope: Scope, declaration: TsNode, kind: str, exported: bool = False, ambient: bool = False,
                     name: Any = None) -> Binding | None:
        """
            Declare the name of a declaration whose first `identifier` child names it (`type_parameter`,
            `infer_type`, `mapped_type`, `namespace_declaration`): the binding node is that identifier, and
            `binding_of` finds the binding from the declaration node too.

            Parameters
            ----------
            scope : Scope
                The scope.
            declaration : TsNode
                The declaring node.
            kind : str
                The binding kind.
            exported : bool
                Whether the declaration is exported.
            ambient : bool
                Whether the declaration is ambient.
            name : Any
                The name (None: field `name` of the declaration).

            Returns
            ----------
            Binding | None
                The binding, or None without a name.
        """
        node: TsNode = declaration
        for child in declaration.children:
            if child.kind == "identifier":
                node = child
                break
        binding: Binding | None = self.declare(scope, declaration.fields.get("name") if name is None else name, kind, node, declaration,
                                               exported, ambient)
        if binding is not None:
            self.model._binding_of[id(declaration)] = binding
        return binding

    def refer(self, name: Any, node: TsNode, kind: str, meaning: int, scope: Scope, owner: TsNode) -> Reference | None:
        """
            Record a reference (resolved after the walk).

            Parameters
            ----------
            name : Any
                The name (nothing is recorded without a non-empty string).
            node : TsNode
                The node that uses it.
            kind : str
                READ, WRITE, READ_WRITE, CALL or TYPE_REFERENCE.
            meaning : int
                Meanings looked up.
            scope : Scope
                The scope it is looked up from.
            owner : TsNode
                The owner of `this` at this place.

            Returns
            ----------
            Reference | None
                The reference, or None.
        """
        if not isinstance(name, str) or not name:
            return None
        reference: Reference = Reference(name, node, kind, meaning, scope, kind == TYPE_REFERENCE, owner)
        self.model.all_references.append(reference)
        self.model._reference_of[id(node)] = reference
        return reference

    def target(self, node: TsNode, kind: str, scope: Scope, owner: TsNode) -> list[Item]:
        """
            A simple assignment target: an identifier becomes a reference of a kind; anything else is visited as an
            expression.

            Parameters
            ----------
            node : TsNode
                The target.
            kind : str
                The reference kind of an identifier (WRITE, READ_WRITE, CALL).
            scope : Scope
                The scope.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            list[Item]
                Visits to schedule.
        """
        inner: TsNode = _unwrap(node)
        if inner.kind == "identifier" and not inner.fields.get("private"):
            self.refer(inner.name, inner, kind, VALUE, scope, owner)
            return [] if inner is node else [(child, scope, MODE_TYPE, owner) for child in self.wrapper_types(node)]
        return [(node, scope, MODE_VALUE, owner)]

    def wrapper_types(self, node: TsNode) -> list[TsNode]:
        """
            The type operands of the wrappers around an assignment target (`(a as T)` gives `T`).

            Parameters
            ----------
            node : TsNode
                The wrapped target.

            Returns
            ----------
            list[TsNode]
                The type nodes.
        """
        types: list[TsNode] = []
        current: TsNode = node
        while current.kind in UNWRAP_KINDS:
            annotation: Any = current.fields.get("type")
            if isinstance(annotation, TsNode):
                types.append(annotation)
            inner: Any = current.fields.get("expression")
            if not isinstance(inner, TsNode):
                break
            current = inner
        return types

    def pattern(self, target: Any, kind: str, declaration: TsNode, scope: Scope, value_scope: Scope, owner: TsNode,
                exported: bool = False, ambient: bool = False, **flags: bool) -> list[Item]:
        """
            Declare the names of a binding target (an identifier or a destructuring pattern, nested to any depth,
            without recursion); default values and computed keys are visited as expressions.

            Parameters
            ----------
            target : Any
                The `identifier` or `binding_pattern` node.
            kind : str
                The binding kind.
            declaration : TsNode
                The declaring node.
            scope : Scope
                The scope the names are declared in.
            value_scope : Scope
                The scope default values are evaluated in.
            owner : TsNode
                The owner of `this`.
            exported : bool
                Whether the declaration is exported.
            ambient : bool
                Whether the declaration is ambient.
            **flags : bool
                Flags of `declare`.

            Returns
            ----------
            list[Item]
                Visits to schedule.
        """
        visits: list[Item] = []
        if not isinstance(target, TsNode):
            return visits
        pending: list[TsNode] = [target]
        while pending:
            node: TsNode = pending.pop()
            node_kind: str = node.kind
            if node_kind == "identifier":
                self.declare(scope, node.name, kind, node, declaration, exported, ambient, **flags)
                continue
            if node_kind != "binding_pattern":
                visits.append((node, value_scope, MODE_VALUE, owner))
                continue
            object_shape: bool = node.fields.get("shape") == "object"
            nested: list[TsNode] = []
            for element in node.children:
                if element.kind != "binding_element":
                    visits.append((element, value_scope, MODE_VALUE, owner))
                    continue
                fields: Any = element.fields
                inner: Any = fields.get("target")
                if object_shape and not fields.get("rest"):
                    key: Any = fields.get("property")
                    if inner is None:
                        inner = key
                    elif isinstance(key, TsNode) and fields.get("computed"):
                        visits.append((key, value_scope, MODE_VALUE, owner))
                if isinstance(inner, TsNode):
                    nested.append(inner)
                initializer: Any = fields.get("initializer")
                if isinstance(initializer, TsNode):
                    visits.append((initializer, value_scope, MODE_VALUE, owner))
            pending.extend(reversed(nested))
        return visits

    # -----------------------------------------------------------------------
    # Walk
    # -----------------------------------------------------------------------

    def run(self) -> ScopeModel:
        """
            Walk the tree and resolve the references.

            Returns
            ----------
            ScopeModel
                The model.
        """
        model: ScopeModel = self.model
        tree: TsNode = model.module.node
        model.is_module = any(child.kind == "export_declaration" or child.kind == "import_declaration"
                              or (child.kind == "import_equals" and child.fields.get("external")) for child in tree.children)
        try:
            self.push([(child, model.module, MODE_VALUE, tree) for child in tree.children])
            self.walk()
        except Exception as error:  # noqa: BLE001 - the model never raises (plan 20, section 4.1)
            model.failure = f"{type(error).__name__}: {error}"
        try:
            self.resolve()
        except Exception as error:  # noqa: BLE001 - the model never raises
            model.failure = model.failure or f"{type(error).__name__}: {error}"
        return model

    def resolve(self) -> None:
        """
            Resolve every reference by scope-chain lookup; a qualified head that finds no namespace takes any meaning;
            export references mark their binding exported.

            Returns
            ----------
            None
                Nothing.
        """
        model: ScopeModel = self.model
        for reference in model.all_references:
            binding: Binding | None = reference.scope.lookup(reference.name, reference.meaning)
            if binding is None and reference.meaning != ANY and reference.meaning & NAMESPACE:
                binding = reference.scope.lookup(reference.name, ANY)
            reference.binding = binding
            if binding is None:
                model.unresolved.append(reference)
            else:
                binding.references.append(reference)
        for reference in self.exports:
            if reference.binding is not None:
                reference.binding.exported = True

    def walk(self) -> None:
        """
            The walk: visit pending nodes until none is left.

            Returns
            ----------
            None
                Nothing.
        """
        stack: list[Item] = self.stack
        pop: Any = stack.pop
        while stack:
            node, scope, mode, owner = pop()
            kind: str = node.kind
            if kind in COMMENT_KINDS:
                continue
            if mode != MODE_TYPE and kind in TYPE_KINDS:
                mode = MODE_TYPE
            elif mode >= MODE_WRITE and kind not in TARGET_KINDS:
                mode = MODE_VALUE
            handler: Any = HANDLERS.get(kind)
            if handler is not None:
                handler(self, node, scope, mode, owner)
            elif node.children:
                self.push([(child, scope, mode, owner) for child in node.children])

    # -----------------------------------------------------------------------
    # Expressions
    # -----------------------------------------------------------------------

    def visit_identifier(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            An identifier in expression or type position: a reference.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        if node.fields.get("private"):
            return
        if mode == MODE_TYPE:
            self.refer(node.name, node, TYPE_REFERENCE, ANY, scope, owner)
        elif mode == MODE_WRITE:
            self.refer(node.name, node, WRITE, VALUE, scope, owner)
        elif mode == MODE_READ_WRITE:
            self.refer(node.name, node, READ_WRITE, VALUE, scope, owner)
        else:
            self.refer(node.name, node, READ, VALUE, scope, owner)

    def visit_this(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `this` as an expression (the `this` type is a `this_type` node, the binding of a `this` parameter is
            never visited).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        self.model._this.setdefault(id(owner), []).append(node)

    def visit_member_access(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `a.b`: the object is read, the member name is not a reference; `new.target` is recorded.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        if fields.get("meta") == "new" and fields.get("member") == "target":
            self.model._new_target.setdefault(id(owner), []).append(node)
            return
        self.push([(fields.get("object"), scope, MODE_VALUE if mode != MODE_TYPE else mode, owner)])

    def visit_call(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A call, `new` or tagged template: an identifier callee is a CALL reference.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        callee: Any = fields.get("tag") if node.kind == "tagged_template" else fields.get("callee")
        visits: list[Item] = []
        handled: set[int] = set()
        if isinstance(callee, TsNode):
            handled.add(id(callee))
            inner: TsNode = _unwrap(callee)
            if inner.kind == "identifier" and not inner.fields.get("private"):
                self.refer(inner.name, inner, CALL, VALUE, scope, owner)
                visits.extend((child, scope, MODE_TYPE, owner) for child in self.wrapper_types(callee))
            else:
                visits.append((callee, scope, MODE_VALUE, owner))
        visits.extend((child, scope, MODE_VALUE, owner) for child in node.children if id(child) not in handled)
        self.push(visits)

    def visit_assignment(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `a = b` (the target is written, patterns included) and compound assignments (the target is read and
            written).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        left: Any = fields.get("left")
        right: Any = fields.get("right")
        visits: list[Item] = []
        if isinstance(left, TsNode):
            if fields.get("operator") == "=":
                visits.append((left, scope, MODE_WRITE, owner))
            else:
                visits.extend(self.target(left, READ_WRITE, scope, owner))
        visits.append((right, scope, MODE_VALUE, owner))
        self.push(visits)

    def visit_update(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `++` and `--`: the operand is read and written.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        argument: Any = node.fields.get("argument")
        if isinstance(argument, TsNode):
            self.push(self.target(argument, READ_WRITE, scope, owner))

    def visit_wrapper(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            Parentheses, `!` and type assertions: in an assignment target, the operand stays a target.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        if mode in (MODE_WRITE, MODE_READ_WRITE):
            inner: Any = node.fields.get("expression")
            annotation: Any = node.fields.get("type")
            self.push([(inner, scope, mode, owner), (annotation, scope, MODE_TYPE, owner)])
            return
        self.push([(child, scope, mode, owner) for child in node.children])

    def visit_property_assignment(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A member of an object literal (or of a destructuring assignment pattern): a shorthand name is a reference,
            a computed name is read, a plain name is not a reference; methods have a function scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        if fields.get("method"):
            self.visit_function(node, scope, mode, owner)
            return
        if not node.children:
            return
        name: TsNode = node.children[0]
        visits: list[Item] = []
        if fields.get("computed"):
            visits.append((name, scope, MODE_VALUE, owner))
        elif fields.get("shorthand") and name.kind == "identifier":
            write: bool = mode in (MODE_WRITE, MODE_READ_WRITE)
            self.refer(name.name, name, WRITE if write else READ, VALUE, scope, owner)
        value: Any = fields.get("value")
        visits.append((value, scope, mode if mode in (MODE_WRITE, MODE_READ_WRITE) else MODE_VALUE, owner))
        visits.append((fields.get("initializer"), scope, MODE_VALUE, owner))
        self.push(visits)

    def visit_jsx(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A JSX element: a component tag name (capitalised, dotted, `_` or `$`) reads its head (the reference node
            is the element); `this.x` uses `this`; intrinsic tags (`div`) and namespaced names are not references. The
            `identifier` children of the tag names are not visited.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        name: Any = node.fields.get("name")
        if isinstance(name, str) and name and ":" not in name:
            head: str = _head(name)
            if head == "this":
                self.model._this.setdefault(id(owner), []).append(node)
            elif "." in name or head[:1].isupper() or head[:1] in ("_", "$"):
                self.refer(head, node, READ, VALUE, scope, owner)
        self.push([(child, scope, MODE_VALUE, owner) for child in node.children if child.kind != "identifier"])

    # -----------------------------------------------------------------------
    # Types
    # -----------------------------------------------------------------------

    def visit_type_reference(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A type reference: its head is a TYPE reference (a NAMESPACE one for a qualified name; the reference node is
            the `type_reference`); the type arguments are visited, the `identifier` children of the name are not.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        name: Any = node.fields.get("name")
        qualified: bool = isinstance(name, str) and "." in name
        self.refer(_head(name), node, TYPE_REFERENCE, NAMESPACE if qualified else TYPE, scope, owner)
        arguments: Any = node.fields.get("type_arguments")
        if arguments:
            self.push([(child, scope, MODE_TYPE, owner) for child in arguments])

    def visit_type_query(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `typeof x.y` in a type: the head is a value (or namespace) used in a type position.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        name: Any = node.fields.get("name")
        if isinstance(name, str) and _head(name) != "this":
            self.refer(_head(name), node, TYPE_REFERENCE, VALUE | NAMESPACE, scope, owner)
        self.push([(child, scope, MODE_TYPE, owner) for child in node.children])

    def visit_conditional_type(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `C extends E ? T : F`: the `infer` names of `E` are visible in `E` and `T` only.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("type_parameters", node, scope)
        self.push([(fields.get("check"), scope, MODE_TYPE, owner), (fields.get("extends"), inner, MODE_TYPE, owner),
                   (fields.get("true_type"), inner, MODE_TYPE, owner), (fields.get("false_type"), scope, MODE_TYPE, owner)])

    def visit_infer_type(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `infer X`: a type parameter of the enclosing conditional type.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        self.name_declare(scope, node, "type_parameter")
        self.push([(node.fields.get("constraint"), scope, MODE_TYPE, owner)])

    def visit_mapped_type(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `{ [K in T as N]: V }`: `K` is visible in `N` and `V`.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("type_parameters", node, scope)
        self.name_declare(inner, node, "type_parameter")
        self.push([(fields.get("constraint"), scope, MODE_TYPE, owner), (fields.get("as"), inner, MODE_TYPE, owner),
                   (fields.get("type"), inner, MODE_TYPE, owner)])

    def visit_property_signature(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A property of an interface or a type literal: a computed name is read, the type is visited.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        visits: list[Item] = []
        if fields.get("computed_name") and node.children:
            visits.append((node.children[0], scope, MODE_VALUE, owner))
        visits.append((fields.get("type"), scope, MODE_TYPE, owner))
        self.push(visits)

    def visit_index_signature(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `[key: K]: T`: the key is not a binding; its type and the value type are visited.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        parameter: Any = node.fields.get("parameter")
        key_type: Any = parameter.fields.get("type") if isinstance(parameter, TsNode) else None
        self.push([(child, scope, MODE_VALUE, owner) for child in node.children if child.kind == "decorator"]
                  + [(key_type, scope, MODE_TYPE, owner), (node.fields.get("type"), scope, MODE_TYPE, owner)])

    def type_parameters(self, parameters: Any, scope: Scope, owner: TsNode) -> list[Item]:
        """
            Declare type parameters in a scope; their constraints and defaults are visited in it.

            Parameters
            ----------
            parameters : Any
                The `type_parameter` nodes (a tuple, or anything else for none).
            scope : Scope
                The scope.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            list[Item]
                Visits to schedule.
        """
        visits: list[Item] = []
        if not isinstance(parameters, tuple):
            return visits
        for parameter in parameters:
            if not isinstance(parameter, TsNode):
                continue
            self.name_declare(scope, parameter, "type_parameter")
            visits.append((parameter.fields.get("constraint"), scope, MODE_TYPE, owner))
            visits.append((parameter.fields.get("default"), scope, MODE_TYPE, owner))
        return visits

    # -----------------------------------------------------------------------
    # Functions and classes
    # -----------------------------------------------------------------------

    def visit_function(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A function-like node: its name (bound in the enclosing scope for a declaration, in its own scope for a
            function expression; a member name is not a binding), decorators, parameters, return type and body in a
            function scope. Type parameters live in a `type_parameters` scope around the function scope (not owned by
            the node), so that a type declared in the body shadows them (`function f<T>() { type T = number; }`); the
            parameter types and the return type of a generic function are resolved from a `signature` scope that sees
            the type parameters and the parameters (`typeof`), never the types of the body, as TypeScript does. A
            non-arrow function owns `this`; an arrow keeps the enclosing owner.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        kind: str = node.kind
        fields: Any = node.fields
        body: Any = fields.get("body")
        arrow: bool = kind == "arrow_function"
        signature: bool = kind in SIGNATURE_KINDS or not isinstance(body, TsNode)
        inner_owner: TsNode = owner if arrow else node
        if arrow:
            self.model._arrow_owner[id(node)] = owner
        type_parameters: Any = fields.get("type_parameters")
        generic: bool = isinstance(type_parameters, tuple) and bool(type_parameters)
        parameter_scope: Scope = self.scope("type_parameters", node, scope, own=False) if generic else scope
        function_scope: Scope = self.scope("function", node, parameter_scope)
        signature_scope: Scope = function_scope
        if generic:
            signature_scope = self.scope("signature", node, parameter_scope, own=False)
            signature_scope.values = function_scope
        visits: list[Item] = []
        parameters: Any = fields.get("parameters")
        member_name: bool = kind in ("method_declaration", "accessor", "method_signature", "property_assignment")
        named: bool = False
        for child in node.children:
            child_kind: str = child.kind
            if child_kind == "decorator":
                visits.append((child, scope, MODE_VALUE, owner))
            elif member_name and not named and child_kind not in COMMENT_KINDS:
                named = True
                if fields.get("computed_name") or fields.get("computed"):
                    visits.append((child, scope, MODE_VALUE, owner))
            elif child_kind == "identifier" and not named and kind in ("function_declaration", "function_expression"):
                named = True
                if kind == "function_declaration":
                    self.declare(scope, child.name, "function", child, node, bool(fields.get("exported")),
                                 bool(fields.get("ambient") or fields.get("declare")))
                else:
                    self.declare(function_scope, child.name, "function", child, node)
            else:
                named = True
                if child_kind == "error":
                    visits.append((child, function_scope, MODE_VALUE, inner_owner))
        visits.extend(self.type_parameters(type_parameters, parameter_scope, inner_owner))
        if isinstance(parameters, tuple):
            for parameter in parameters:
                if isinstance(parameter, TsNode):
                    visits.extend(self.parameter(parameter, function_scope, signature, inner_owner, signature_scope))
        visits.append((fields.get("return_type"), signature_scope, MODE_TYPE, inner_owner))
        if isinstance(body, TsNode):
            if body.kind == "block":
                self.model._owned.setdefault(id(body), function_scope)
                visits.extend((child, function_scope, MODE_VALUE, inner_owner) for child in body.children)
            else:
                visits.append((body, function_scope, MODE_VALUE, inner_owner))
        self.push(visits)

    def parameter(self, node: TsNode, scope: Scope, signature: bool, owner: TsNode, type_scope: Scope | None = None) -> list[Item]:
        """
            One parameter: its names are declared in the function scope (not a `this` parameter), its decorators,
            type and default value are visited.

            Parameters
            ----------
            node : TsNode
                The `parameter` node.
            scope : Scope
                The function scope.
            signature : bool
                Whether the function has no body.
            owner : TsNode
                The owner of `this` in the function.
            type_scope : Scope | None
                Scope of the type annotation (the `signature` scope of a generic function; None: the function scope).

            Returns
            ----------
            list[Item]
                Visits to schedule.
        """
        if node.kind != "parameter":
            return [(node, scope, MODE_VALUE, owner)]
        fields: Any = node.fields
        visits: list[Item] = [(child, scope, MODE_VALUE, owner) for child in node.children if child.kind == "decorator"]
        binding: Any = fields.get("binding")
        initializer: Any = fields.get("initializer")
        if isinstance(binding, TsNode) and not fields.get("this_parameter"):
            visits.extend(self.pattern(binding, "parameter", node, scope, scope, owner, signature=signature,
                                       parameter_property=bool(fields.get("property_modifiers")), initialized=initializer is not None))
        visits.append((fields.get("type"), scope if type_scope is None else type_scope, MODE_TYPE, owner))
        visits.append((initializer, scope, MODE_VALUE, owner))
        return visits

    def visit_class(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A class: decorators in the enclosing scope; the name bound in the enclosing scope (declaration) or in the
            class scope (named expression); type parameters, heritage and members in the class scope, where property
            initializers own `this`.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        class_scope: Scope = self.scope("class", node, scope)
        visits: list[Item] = []
        named: bool = fields.get("name") is None
        for child in node.children:
            child_kind: str = child.kind
            if child_kind == "decorator":
                visits.append((child, scope, MODE_VALUE, owner))
            elif child_kind == "identifier" and not named:
                named = True
                if node.kind == "class_declaration":
                    self.declare(scope, child.name, "class", child, node, bool(fields.get("exported")),
                                 bool(fields.get("ambient") or fields.get("declare")))
                else:
                    self.declare(class_scope, child.name, "class", child, node)
            elif child_kind == "type_parameter":
                visits.extend(self.type_parameters((child,), class_scope, owner))
            elif child_kind == "heritage_clause":
                visits.append((child, class_scope, MODE_VALUE, owner))
            else:
                visits.append((child, class_scope, MODE_VALUE, node))
        self.push(visits)

    def visit_property_declaration(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A class property: decorators and a computed name are read, the type is visited, the initializer is read
            with the class as owner of `this`.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                The class scope.
            mode : int
                The walk mode.
            owner : TsNode
                The class.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        visits: list[Item] = []
        named: bool = False
        for child in node.children:
            if child.kind == "decorator":
                visits.append((child, scope, MODE_VALUE, owner))
            elif not named and child.kind not in COMMENT_KINDS:
                named = True
                if fields.get("computed_name"):
                    visits.append((child, scope, MODE_VALUE, owner))
        visits.append((fields.get("type"), scope, MODE_TYPE, owner))
        visits.append((fields.get("initializer"), scope, MODE_VALUE, owner))
        self.push(visits)

    def visit_static_block(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `static { ... }`: a scope of its own that owns `this` (the class).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                The class scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        block_scope: Scope = self.scope("static_block", node, scope)
        body: Any = node.fields.get("body")
        visits: list[Item] = [(child, scope, MODE_VALUE, owner) for child in node.children if child.kind == "decorator"]
        if isinstance(body, TsNode):
            self.model._owned.setdefault(id(body), block_scope)
            visits.extend((child, block_scope, MODE_VALUE, node) for child in body.children)
        self.push(visits)

    # -----------------------------------------------------------------------
    # Declarations
    # -----------------------------------------------------------------------

    def visit_variable_statement(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `var`, `let`, `const`, `using`, `await using`: `var` names are hoisted to the nearest var scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        keyword: Any = fields.get("keyword")
        kind: str = "using" if isinstance(keyword, str) and "using" in keyword else keyword if keyword in ("var", "let", "const") else "let"
        target: Scope = scope
        if kind == "var":
            while not target.is_var_scope and target.parent is not None:
                target = target.parent
        exported: bool = bool(fields.get("exported"))
        ambient: bool = bool(fields.get("ambient") or fields.get("declare"))
        in_head: bool = node.parent is not None and node.parent.kind in ("for_in_statement", "for_of_statement") and node.parent.fields.get("left") is node
        visits: list[Item] = []
        for declarator in node.children:
            if declarator.kind != "variable_declarator":
                visits.append((declarator, scope, MODE_VALUE, owner))
                continue
            declarator_fields: Any = declarator.fields
            initializer: Any = declarator_fields.get("initializer")
            visits.extend(self.pattern(declarator_fields.get("binding"), kind, declarator, target, scope, owner, exported, ambient,
                                       initialized=initializer is not None or in_head))
            visits.append((declarator_fields.get("type"), scope, MODE_TYPE, owner))
            visits.append((initializer, scope, MODE_VALUE, owner))
        self.push(visits)

    def visit_interface(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            An interface: its name in the enclosing scope (merging with other interfaces and classes), type
            parameters, heritage and members in a `type_parameters` scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        self.named_type(node, scope, owner, "interface")

    def visit_type_alias(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A type alias: its name in the enclosing scope, type parameters and value in a `type_parameters` scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        self.named_type(node, scope, owner, "type")

    def named_type(self, node: TsNode, scope: Scope, owner: TsNode, kind: str) -> None:
        """
            An interface or a type alias (see `visit_interface`, `visit_type_alias`).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            owner : TsNode
                The owner of `this`.
            kind : str
                `interface` or `type`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("type_parameters", node, scope)
        visits: list[Item] = []
        named: bool = False
        for child in node.children:
            if child.kind == "identifier" and not named:
                named = True
                self.declare(scope, child.name, kind, child, node, bool(fields.get("exported")),
                             bool(fields.get("ambient") or fields.get("declare")))
            elif child.kind == "type_parameter":
                visits.extend(self.type_parameters((child,), inner, owner))
            else:
                visits.append((child, inner, MODE_TYPE, owner))
        self.push(visits)

    def visit_enum(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            An enumeration: its name in the enclosing scope, its members in an `enum` scope (initializers may name
            earlier members).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("enum", node, scope)
        visits: list[Item] = []
        named: bool = False
        for child in node.children:
            if child.kind == "identifier" and not named:
                named = True
                self.declare(scope, child.name, "enum", child, node, bool(fields.get("exported")),
                             bool(fields.get("ambient") or fields.get("declare")))
            elif child.kind == "enum_member":
                self.declare(inner, child.fields.get("name"), "enum_member", child, child)
                if child.fields.get("computed_name") and child.children:
                    visits.append((child.children[0], inner, MODE_VALUE, owner))
                visits.append((child.fields.get("initializer"), inner, MODE_VALUE, owner))
            else:
                visits.append((child, inner, MODE_VALUE, owner))
        self.push(visits)

    def visit_namespace(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A namespace or module: the first part of an identifier name is bound in the enclosing scope (not for
            `declare module "x"` and `declare global`); the body is a `namespace` scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        ambient: bool = bool(fields.get("ambient") or fields.get("declare"))
        inner: Scope = self.scope("namespace", node, scope, ambient)
        name: Any = fields.get("name")
        if not fields.get("string_name") and not fields.get("global"):
            binding: Binding | None = self.name_declare(scope, node, "namespace", bool(fields.get("exported")), ambient, _head(name))
            if binding is not None and isinstance(name, str) and "." not in name:
                merged: list[Scope] = self.namespaces.setdefault((id(scope), name), [])
                merged.append(inner)
                inner.merged = merged
        body: Any = fields.get("body")
        if isinstance(body, TsNode):
            self.model._owned.setdefault(id(body), inner)
            self.push([(child, inner, MODE_VALUE, node) for child in body.children])

    def visit_import(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `import` declarations: default, namespace and named imports are `import` bindings (type-only ones
            flagged); the module string and the attributes are not references.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        type_only: bool = bool(fields.get("type_only"))
        exported: bool = bool(fields.get("exported"))
        for child in node.children:
            if child.kind == "identifier":
                self.declare(scope, child.name, "import", child, node, exported, type_only=type_only)
            elif child.kind == "import_specifier":
                names: list[TsNode] = [part for part in child.children if part.kind == "identifier"]
                if names:
                    local: TsNode = names[-1]
                    self.declare(scope, child.fields.get("local") or local.name, "import", local, child, exported,
                                 type_only=type_only or bool(child.fields.get("type_only")))

    def visit_import_equals(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `import x = require("m")` and `import x = A.B`: `x` is an `import` binding; `A` is read.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        children: tuple[TsNode, ...] = node.children
        if children and children[0].kind == "identifier":
            self.declare(scope, children[0].name, "import", children[0], node, bool(fields.get("exported")),
                         type_only=bool(fields.get("type_only")))
        if not fields.get("external") and len(children) > 1:
            head: TsNode = children[1]
            while head.kind == "member_access" and isinstance(head.fields.get("object"), TsNode):
                head = head.fields["object"]
            if head.kind == "identifier":
                self.refer(_head(head.name), head, READ, NAMESPACE | VALUE, scope, owner)

    def visit_export(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `export` declarations: a declaration is visited (it carries field `exported`); `export { x }` without
            `from`, `export default x` and `export = x` read `x` and export its binding; re-exports name nothing
            local.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        form: Any = fields.get("form")
        visits: list[Item] = []
        for child in node.children:
            child_kind: str = child.kind
            if child_kind == "export_specifier":
                if form == "named" and fields.get("module") is None and child.children and child.children[0].kind == "identifier":
                    reference: Reference | None = self.refer(child.fields.get("local"), child.children[0], READ, ANY, scope, owner)
                    if reference is not None:
                        self.exports.append(reference)
            elif form in ("star", "as_namespace", "reexport"):
                continue
            elif child_kind == "identifier" and form in ("default", "assignment"):
                reference = self.refer(child.name, child, READ, ANY, scope, owner)
                if reference is not None:
                    self.exports.append(reference)
            else:
                visits.append((child, scope, MODE_VALUE, owner))
        self.push(visits)

    # -----------------------------------------------------------------------
    # Statements
    # -----------------------------------------------------------------------

    def visit_block(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            A block statement: a `block` scope (function, namespace and static-block bodies never get here).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        inner: Scope = self.scope("block", node, scope)
        self.push([(child, inner, MODE_VALUE, owner) for child in node.children])

    def visit_for(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `for`, `for...in`, `for...of`: a `for` scope for the head; an expression head of `for...in` / `for...of`
            is written.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("for", node, scope)
        if node.kind == "for_statement":
            self.push([(child, inner, MODE_VALUE, owner) for child in node.children])
            return
        left: Any = fields.get("left")
        visits: list[Item] = []
        if isinstance(left, TsNode):
            visits.append((left, inner, MODE_VALUE if left.kind == "variable_statement" else MODE_WRITE, owner))
        visits.extend((child, inner, MODE_VALUE, owner) for child in node.children if child is not left)
        self.push(visits)

    def visit_switch(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `switch`: the discriminant in the enclosing scope, the clauses in one `block` scope.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        discriminant: Any = node.fields.get("discriminant")
        inner: Scope = self.scope("block", node, scope)
        self.push([(child, scope if child is discriminant else inner, MODE_VALUE, owner) for child in node.children])

    def visit_catch(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            `catch (e: T) { ... }`: a `catch` scope holds the binding and the body.

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        fields: Any = node.fields
        inner: Scope = self.scope("catch", node, scope)
        visits: list[Item] = self.pattern(fields.get("binding"), "catch", node, inner, inner, owner, initialized=True)
        visits.append((fields.get("type"), inner, MODE_TYPE, owner))
        body: Any = fields.get("body")
        if isinstance(body, TsNode):
            self.model._owned.setdefault(id(body), inner)
            visits.extend((child, inner, MODE_VALUE, owner) for child in body.children)
        self.push(visits)

    def visit_skip_children(self, node: TsNode, scope: Scope, mode: int, owner: TsNode) -> None:
        """
            Nodes whose children are names, not references (`break label`, `continue label`, `;` class elements).

            Parameters
            ----------
            node : TsNode
                The node.
            scope : Scope
                Its scope.
            mode : int
                The walk mode.
            owner : TsNode
                The owner of `this`.

            Returns
            ----------
            None
                Nothing.
        """
        return None


# Visit method of each node kind with a handler (the others visit their children with the same scope and mode).
HANDLERS: dict[str, Any] = {
    "identifier": _Builder.visit_identifier,
    "this": _Builder.visit_this,
    "member_access": _Builder.visit_member_access,
    "call": _Builder.visit_call,
    "new_expression": _Builder.visit_call,
    "tagged_template": _Builder.visit_call,
    "assignment": _Builder.visit_assignment,
    "update": _Builder.visit_update,
    "parenthesized": _Builder.visit_wrapper,
    "non_null": _Builder.visit_wrapper,
    "as_expression": _Builder.visit_wrapper,
    "satisfies_expression": _Builder.visit_wrapper,
    "type_assertion": _Builder.visit_wrapper,
    "property_assignment": _Builder.visit_property_assignment,
    "jsx_element": _Builder.visit_jsx,
    "jsx_self_closing": _Builder.visit_jsx,
    "type_reference": _Builder.visit_type_reference,
    "type_query": _Builder.visit_type_query,
    "conditional_type": _Builder.visit_conditional_type,
    "infer_type": _Builder.visit_infer_type,
    "mapped_type": _Builder.visit_mapped_type,
    "property_signature": _Builder.visit_property_signature,
    "index_signature": _Builder.visit_index_signature,
    "class_declaration": _Builder.visit_class,
    "class_expression": _Builder.visit_class,
    "property_declaration": _Builder.visit_property_declaration,
    "static_block": _Builder.visit_static_block,
    "variable_statement": _Builder.visit_variable_statement,
    "interface_declaration": _Builder.visit_interface,
    "type_alias": _Builder.visit_type_alias,
    "enum_declaration": _Builder.visit_enum,
    "namespace_declaration": _Builder.visit_namespace,
    "import_declaration": _Builder.visit_import,
    "import_equals": _Builder.visit_import_equals,
    "export_declaration": _Builder.visit_export,
    "block": _Builder.visit_block,
    "for_statement": _Builder.visit_for,
    "for_in_statement": _Builder.visit_for,
    "for_of_statement": _Builder.visit_for,
    "switch": _Builder.visit_switch,
    "catch": _Builder.visit_catch,
    "break": _Builder.visit_skip_children,
    "continue": _Builder.visit_skip_children,
    "semicolon_element": _Builder.visit_skip_children,
    **{kind: _Builder.visit_function for kind in FUNCTION_KINDS},
}


def build_scopes(tree: TsNode, ambient: bool = False) -> ScopeModel:
    """
        Build the scope model of a tree (no memo: `scopes(unit)` is the shared entry point). Never raises.

        Parameters
        ----------
        tree : TsNode
            The `file` node.
        ambient : bool
            Whether the file is a declaration file.

        Returns
        ----------
        ScopeModel
            The model.
    """
    return _Builder(tree, ambient).run()


def scopes(unit: Any) -> ScopeModel:
    """
        The scope model of a unit, built once and shared through the unit memo (SCOPES_KEY).

        Parameters
        ----------
        unit : Any
            The unit (`TypeScriptUnit`).

        Returns
        ----------
        ScopeModel
            The model.
    """
    return unit_memo(unit, SCOPES_KEY, lambda: build_scopes(unit.tree, getattr(unit, "kind", "") == "declaration"))

