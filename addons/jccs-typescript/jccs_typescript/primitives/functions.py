"""
    Function primitives (plan 27, section 7.5): `typescript:functions`, which reports the function forms the Google
    guide and the TypeScript team guidance discourage (function expressions, named arrow constants, concise bodies used
    for their effect, `this` rebinding, method references, the `arguments` object...).

    The module also holds the helpers shared by the expression and control-flow primitives of this family: the files of
    a run with their units, findings with a `{detail}`, parentheses unwrapping, and the global-name test built on the
    scope model (a shadowed built-in is never reported).
"""
from collections.abc import Iterator
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, ProjectView, project_view
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.scopes import Binding, Reference, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit


__all__ = [
    "DETAIL",
    "DETAIL_MESSAGE",
    "Functions",
    "PRIMITIVES",
    "detail_finding",
    "dotted_name",
    "global_root",
    "is_global_name",
    "typescript_units",
    "unwrap",
]


# Data key of the rendered detail of a finding (`{detail}` in messages).
DETAIL: str = "detail"

# Default message of the primitives of this family.
DETAIL_MESSAGE: str = "{code}: {detail}"

# What `typescript:functions` can check, in the order of the plan (section 7.5).
FUNCTION_CHECKS: tuple[str, ...] = (
    "function_expressions", "prefer_declarations", "concise_body_value", "this_rebinding", "bind_this", "callback_references",
    "arrow_properties", "method_references", "event_handler_bind", "parameter_initializer_effects", "arguments_object", "apply_calls",
    "this_usage",
)

# Functions `typescript:functions` can skip: generators (no arrow form) and functions that use `this`.
FUNCTION_SKIPS: tuple[str, ...] = ("generator", "uses_this")

# Wrappers that do not change the value of an expression: parentheses, and the type-only wrappers.
VALUE_WRAPPERS: frozenset[str] = frozenset({"parenthesized", "non_null", "as_expression", "satisfies_expression", "type_assertion"})

# Kinds of the functions that own a `this` and an `arguments` (non-arrow functions).
NON_ARROW_FUNCTIONS: frozenset[str] = frozenset({"function_declaration", "function_expression"})

# Kinds of the function-like nodes (their bodies run later, not where they are written).
FUNCTION_NODES: frozenset[str] = frozenset({
    "function_declaration", "function_expression", "arrow_function", "method_declaration", "constructor", "accessor", "class_expression",
})

# Concise arrow bodies whose value is an effect, not a result (Google `#arrow-function-bodies`).
EFFECT_BODY_KINDS: frozenset[str] = frozenset({"assignment", "update", "delete"})

# Array methods that call their callback with (value, index, array) (Google `#prefer-passing-arrow-functions-as-callbacks`).
CALLBACK_METHODS: frozenset[str] = frozenset({
    "every", "filter", "find", "findIndex", "findLast", "findLastIndex", "flatMap", "forEach", "from", "map", "reduce",
    "reduceRight", "some",
})

# Global functions that take a second optional parameter and so misbehave as array callbacks.
UNSAFE_GLOBAL_CALLBACKS: frozenset[str] = frozenset({"parseInt"})

# Methods that install or remove an event handler (Google `#event-handlers`).
EVENT_INSTALLERS: frozenset[str] = frozenset({"addEventListener", "removeEventListener"})

# Expression kinds whose evaluation has a side effect, in a parameter initializer (Google `#parameter-initializers`).
EFFECT_KINDS: frozenset[str] = frozenset({"call", "assignment", "update", "delete", "await", "yield", "tagged_template"})

# Methods that call a function with an explicit `this` (a function expression on which they are called exists to
# rebind `this`).
REBINDING_METHODS: frozenset[str] = frozenset({"bind", "call", "apply"})

# Global objects a dotted built-in name may be read through (`window.eval`, `globalThis.parseInt`).
GLOBAL_OBJECTS: tuple[str, ...] = ("globalThis.", "window.", "self.")


# ---------------------------------------------------------------------------
# Helpers shared by the primitives of this family
# ---------------------------------------------------------------------------

def typescript_units(run: CheckRun) -> Iterator[tuple[SourceFile, TypeScriptUnit]]:
    """
        The files of a check run that have a TypeScript unit, with their units.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        Iterator[tuple[SourceFile, TypeScriptUnit]]
            (file, unit) pairs, in the order of the run.
    """
    view: ProjectView = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, TypeScriptUnit):
            yield source, unit


def detail_finding(path: str, place: TsNode | TsToken, detail: str, name: str | None = None) -> Finding:
    """
        Finding at the first token of a node (or at a token), with a rendered detail.

        Parameters
        ----------
        path : str
            File.
        place : TsNode | TsToken
            The node or token.
        detail : str
            `{detail}` of the message.
        name : str | None
            `{name}` (default: the name of the node, or the text of the token).

        Returns
        ----------
        Finding
            The finding.
    """
    if isinstance(place, TsToken):
        label: str | None = name if name is not None else place.text
        return Finding(path, place.line, place.column, name=label, node_key=(place.line, place.column), data=MappingProxyType({DETAIL: detail}))
    label = name if name is not None else place.name
    return Finding(path, place.line, place.column, name=label, node_key=(place.line, place.column), data=MappingProxyType({DETAIL: detail}))


def unwrap(node: Any) -> Any:
    """
        The expression inside parentheses and type-only wrappers (`(x)`, `x!`, `x as T`, `<T>x`).

        Parameters
        ----------
        node : Any
            An expression node (or None).

        Returns
        ----------
        Any
            The innermost expression (the node itself when it is not wrapped).
    """
    current: Any = node
    while isinstance(current, TsNode) and current.kind in VALUE_WRAPPERS:
        inner: Any = current.fields.get("expression")
        if not isinstance(inner, TsNode):
            break
        current = inner
    return current


def dotted_name(node: Any) -> tuple[TsNode | None, str]:
    """
        Root identifier and dotted name of an identifier or a chain of member accesses on identifiers (`Number.parseFloat`).

        Parameters
        ----------
        node : Any
            An expression node.

        Returns
        ----------
        tuple[TsNode | None, str]
            (root identifier, dotted name); (None, "") for any other expression.
    """
    parts: list[str] = []
    current: Any = unwrap(node)
    while isinstance(current, TsNode) and current.kind == "member_access" and not current.fields.get("optional"):
        member: Any = current.fields.get("member")
        if not isinstance(member, str):
            return None, ""
        parts.append(member)
        current = unwrap(current.fields.get("object"))
    if not isinstance(current, TsNode) or current.kind != "identifier" or not current.name:
        return None, ""
    parts.append(str(current.name))
    return current, ".".join(reversed(parts))


def is_global_name(model: ScopeModel, identifier: TsNode) -> bool:
    """
        Whether an identifier reference names a global: no declaration of the file binds it where it is used (ambient
        declarations describe the global and do not shadow it).

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        identifier : TsNode
            The identifier node.

        Returns
        ----------
        bool
            True for a global.
    """
    if model.reference_of(identifier) is not None:
        return model.is_global(identifier)
    return not model.is_shadowed(str(identifier.name), identifier)


def global_root(model: ScopeModel, node: Any) -> str:
    """
        Dotted name of an expression rooted at a global identifier, without a leading global object (`window.eval` is
        `eval`).

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        node : Any
            The expression.

        Returns
        ----------
        str
            The dotted name, or "" when the expression is not a dotted name or its root is bound in the file.
    """
    root, name = dotted_name(node)
    if root is None or not is_global_name(model, root):
        return ""
    for prefix in GLOBAL_OBJECTS:
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _parameters(node: TsNode) -> list[TsNode]:
    """
        Parameter nodes of a function-like node.

        Parameters
        ----------
        node : TsNode
            The function.

        Returns
        ----------
        list[TsNode]
            The parameters, in order.
    """
    return [item for item in node.fields.get("parameters", ()) or () if isinstance(item, TsNode)]


def _has_this_parameter(node: TsNode) -> bool:
    """
        Whether a function declares an explicit `this` parameter (`function f(this: T)`).

        Parameters
        ----------
        node : TsNode
            The function.

        Returns
        ----------
        bool
            True when it does.
    """
    return any(parameter.fields.get("this_parameter") for parameter in _parameters(node))


def _rebinding_target(node: TsNode) -> bool:
    """
        Whether a function expression is the object of `.bind`, `.call` or `.apply` (it exists to rebind `this`).

        Parameters
        ----------
        node : TsNode
            The function expression.

        Returns
        ----------
        bool
            True when it is.
    """
    current: TsNode = node
    while current.parent is not None and current.parent.kind == "parenthesized":
        current = current.parent
    parent: TsNode | None = current.parent
    return (parent is not None and parent.kind == "member_access" and parent.fields.get("object") is current
            and parent.fields.get("member") in REBINDING_METHODS)


def _effect(initializer: TsNode) -> TsNode | None:
    """
        First node of an initializer whose evaluation has a side effect, without entering nested functions (their bodies
        run later).

        Parameters
        ----------
        initializer : TsNode
            The initializer expression.

        Returns
        ----------
        TsNode | None
            The node, or None.
    """
    stack: list[TsNode] = [initializer]
    while stack:
        node: TsNode = stack.pop()
        if node.kind in EFFECT_KINDS:
            return node
        if node.kind in FUNCTION_NODES:
            continue
        stack.extend(reversed(node.children))
    return None


def _multi_parameter_function(binding: Binding | None) -> bool:
    """
        Whether a binding is a function of the file with more than one parameter, or with an optional, default or rest
        parameter (a callback that receives the index and the array would misbehave).

        Parameters
        ----------
        binding : Binding | None
            The binding the callback name resolves to.

        Returns
        ----------
        bool
            True when it is such a function.
    """
    if binding is None:
        return False
    declaration: TsNode = binding.declaration
    function: Any = None
    if binding.kind == "function":
        function = declaration
    elif binding.kind in ("const", "let", "var") and declaration.kind == "variable_declarator":
        function = unwrap(declaration.fields.get("initializer"))
    if not isinstance(function, TsNode) or function.kind not in ("function_declaration", "function_expression", "arrow_function"):
        return False
    parameters: list[TsNode] = [item for item in _parameters(function) if not item.fields.get("this_parameter")]
    return len(parameters) > 1 or any(item.fields.get("optional") or item.fields.get("rest") or item.fields.get("initializer") is not None
                                      for item in parameters)


def _class_methods(node: TsNode) -> frozenset[str]:
    """
        Names of the methods of a class that are not also declared as properties or accessors.

        Parameters
        ----------
        node : TsNode
            A `class_declaration` or `class_expression`.

        Returns
        ----------
        frozenset[str]
            The method names.
    """
    methods: set[str] = set()
    others: set[str] = set()
    for member in node.fields.get("members", ()) or ():
        if not isinstance(member, TsNode) or not member.name or member.fields.get("computed_name"):
            continue
        if member.kind == "method_declaration":
            methods.add(str(member.name))
        else:
            others.add(str(member.name))
    return frozenset(methods - others)


def _module_level(statement: TsNode) -> bool:
    """
        Whether a statement is at the top level of the file (directly, or under `export`).

        Parameters
        ----------
        statement : TsNode
            The statement.

        Returns
        ----------
        bool
            True at module level.
    """
    parent: TsNode | None = statement.parent
    if parent is not None and parent.kind == "export_declaration":
        parent = parent.parent
    return parent is not None and parent.kind == "file"


# ---------------------------------------------------------------------------
# typescript:functions
# ---------------------------------------------------------------------------

class Functions(Primitive):
    """
        Function forms the guides discourage (plan 27, section 7.5): `function_expressions` (Google
        `#do-not-use-function-expressions`, core `#style`), `prefer_declarations` (a module-level constant holding an
        arrow or a function expression, without a type annotation), `concise_body_value` (a concise arrow body that is
        an assignment, `++`, `--` or `delete`), `this_rebinding` (`const self = this`), `bind_this` (`f.bind(this)`),
        `callback_references` (a multi-parameter function or `parseInt` passed to an array method),
        `arrow_properties` (an instance property initialised to an arrow), `method_references` (`this.method` read
        without a call), `event_handler_bind` (`bind` in the expression that installs an event handler),
        `parameter_initializer_effects` (a call, assignment or other effect in a parameter initializer),
        `arguments_object` (the `arguments` object), `apply_calls` (`f.apply(thisArg, args)`), and `this_usage`
        (`this` in a function declaration or expression without a `this` parameter, or at the top level).
        (Primitive)

        Attributes
        ----------
        kind : str
            `functions`.
        layer : Layer
            SYNTAX.
    """

    kind = "functions"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=(FUNCTION_CHECKS[0],), item_type=ArgumentType.ENUM, choices=FUNCTION_CHECKS,
                     description="What is checked."),
        ArgumentSpec("skip", ArgumentType.LIST, default=FUNCTION_SKIPS, item_type=ArgumentType.ENUM, choices=FUNCTION_SKIPS,
                     description="Function expressions not reported: generators (no arrow form) and functions that use `this` or "
                                 "`new.target` (`uses_this` also applies to `prefer_declarations`)."),
        ArgumentSpec("anonymous_only", ArgumentType.BOOL, default=False, description="`function_expressions`: report anonymous function expressions only."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the discouraged function forms selected by `check`.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, check by check, in source order.
        """
        checks: tuple[str, ...] = tuple(run.parameters.get("check", ()) or ())
        skip: frozenset[str] = frozenset(run.parameters.get("skip", ()) or ())
        anonymous_only: bool = bool(run.parameters.get("anonymous_only"))
        for source, unit in typescript_units(run):
            model: ScopeModel = scopes(unit)
            for check in checks:
                yield from getattr(self, f"_{check}")(source.path, unit, model, skip, anonymous_only)

    @staticmethod
    def _function_expressions(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Function expressions an arrow function can replace.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            skip : frozenset[str]
                Skipped functions.
            anonymous_only : bool
                Whether named function expressions are left alone.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("function_expression"):
            if anonymous_only and node.fields.get("named"):
                continue
            if "generator" in skip and node.fields.get("generator"):
                continue
            if "uses_this" in skip and (model.uses_this(node) or model.uses_new_target(node)):
                continue
            label: str = f"function expression '{node.name}'" if node.fields.get("named") and node.name else "function expression"
            yield detail_finding(path, node, f"{label}: use an arrow function", name=node.name or "function")

    @staticmethod
    def _prefer_declarations(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Module-level variables initialised to an arrow function or a function expression, with no type annotation.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            skip : frozenset[str]
                Skipped functions (`uses_this` only).
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the variable names.
        """
        for statement in unit.nodes("variable_statement"):
            if statement.fields.get("ambient") or not _module_level(statement):
                continue
            for declarator in statement.children:
                if declarator.kind != "variable_declarator" or declarator.fields.get("type") is not None or not declarator.name:
                    continue
                function: Any = unwrap(declarator.fields.get("initializer"))
                if not isinstance(function, TsNode) or function.kind not in ("arrow_function", "function_expression"):
                    continue
                if "uses_this" in skip and model.uses_this(function):
                    continue
                place: TsNode = declarator.children[0] if declarator.children else declarator
                yield detail_finding(path, place, f"'{declarator.name}' is a named function: write a function declaration", name=declarator.name)

    @staticmethod
    def _concise_body_value(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Concise arrow bodies whose expression is an assignment, `++`, `--` or `delete` (without `void`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the bodies.
        """
        for node in unit.nodes("arrow_function"):
            if not node.fields.get("concise"):
                continue
            body: Any = unwrap(node.fields.get("body"))
            if isinstance(body, TsNode) and body.kind in EFFECT_BODY_KINDS:
                yield detail_finding(path, body, f"concise arrow body returns the value of {body.kind if body.kind != 'update' else 'an increment'}: "
                                                 "use a block body or prefix it with void", name=body.kind)

    @staticmethod
    def _this_rebinding(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Variables that alias `this` (`const self = this;`, `that = this`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the aliases.
        """
        for node in unit.nodes("variable_declarator", "assignment"):
            if node.kind == "variable_declarator":
                value: Any = unwrap(node.fields.get("initializer"))
                target: Any = node.children[0] if node.children else None
            else:
                if node.fields.get("operator") != "=":
                    continue
                value = unwrap(node.fields.get("right"))
                target = unwrap(node.fields.get("left"))
            if isinstance(value, TsNode) and value.kind == "this" and isinstance(target, TsNode) and target.kind == "identifier":
                yield detail_finding(path, target, f"'{target.name}' aliases this: use an arrow function instead", name=target.name)

    @staticmethod
    def _bind_this(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Calls `f.bind(this, ...)`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the calls.
        """
        for node in unit.nodes("call"):
            callee: Any = node.fields.get("callee")
            arguments: list[Any] = list(node.fields.get("arguments", ()) or ())
            if (isinstance(callee, TsNode) and callee.kind == "member_access" and callee.fields.get("member") == "bind" and arguments
                    and isinstance(unwrap(arguments[0]), TsNode) and unwrap(arguments[0]).kind == "this"):
                yield detail_finding(path, node, "bind(this): use an arrow function", name="bind")

    @staticmethod
    def _callback_references(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Function references passed to array methods that call them with (value, index, array): `parseInt`, or a
            function of the file that takes more than one parameter or an optional one.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the references.
        """
        for node in unit.nodes("call"):
            callee: Any = node.fields.get("callee")
            if not isinstance(callee, TsNode) or callee.kind != "member_access" or callee.fields.get("member") not in CALLBACK_METHODS:
                continue
            for argument in node.fields.get("arguments", ()) or ():
                if not isinstance(argument, TsNode) or argument.kind != "identifier" or not argument.name:
                    continue
                reference: Reference | None = model.reference_of(argument)
                binding: Binding | None = reference.binding if reference is not None else None
                if (binding is None and argument.name in UNSAFE_GLOBAL_CALLBACKS) or _multi_parameter_function(binding):
                    yield detail_finding(path, argument, f"'{argument.name}' passed as a callback to {callee.fields.get('member')}(): "
                                                         "pass an arrow function that forwards the arguments it needs", name=argument.name)

    @staticmethod
    def _arrow_properties(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Instance properties of classes initialised to an arrow function.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the properties.
        """
        for node in unit.nodes("property_declaration"):
            initializer: Any = unwrap(node.fields.get("initializer"))
            if not node.fields.get("static") and isinstance(initializer, TsNode) and initializer.kind == "arrow_function":
                yield detail_finding(path, node, f"property '{node.name}' holds an arrow function: write a method", name=node.name)

    @staticmethod
    def _method_references(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            References to methods of the enclosing class read without a call (`const f = this.handle;`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the member accesses.
        """
        methods: dict[int, frozenset[str]] = {}
        for node in unit.nodes("member_access"):
            receiver: Any = node.fields.get("object")
            if not isinstance(receiver, TsNode) or receiver.kind != "this":
                continue
            owner: TsNode | None = node
            while owner is not None and owner.kind not in ("class_declaration", "class_expression", "function_declaration", "function_expression"):
                if owner.kind == "property_assignment" and owner.fields.get("method"):
                    owner = None
                    break
                owner = owner.parent
            if owner is None or owner.kind not in ("class_declaration", "class_expression"):
                continue
            names: frozenset[str] | None = methods.get(id(owner))
            if names is None:
                names = methods[id(owner)] = _class_methods(owner)
            if node.fields.get("member") not in names:
                continue
            outer: TsNode = node
            while outer.parent is not None and outer.parent.kind in VALUE_WRAPPERS:
                outer = outer.parent
            parent: TsNode | None = outer.parent
            if parent is None:
                continue
            if parent.kind in ("call", "new_expression", "tagged_template") and parent.fields.get("callee") is outer:
                continue
            if parent.kind in ("member_access", "element_access") and parent.fields.get("object") is outer:
                continue
            if parent.kind == "assignment" and parent.fields.get("left") is outer:
                continue
            if parent.kind in ("update", "delete", "typeof", "void", "expression_statement"):
                continue
            yield detail_finding(path, node, f"reference to the method '{node.fields.get('member')}': call it from an arrow function",
                                 name=str(node.fields.get("member")))

    @staticmethod
    def _event_handler_bind(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            `bind` calls in the arguments of `addEventListener` and `removeEventListener`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the bind calls.
        """
        for node in unit.nodes("call"):
            callee: Any = node.fields.get("callee")
            if not isinstance(callee, TsNode) or callee.kind != "member_access" or callee.fields.get("member") not in EVENT_INSTALLERS:
                continue
            for argument in node.fields.get("arguments", ()) or ():
                value: Any = unwrap(argument)
                if not isinstance(value, TsNode) or value.kind != "call":
                    continue
                bound: Any = value.fields.get("callee")
                if isinstance(bound, TsNode) and bound.kind == "member_access" and bound.fields.get("member") == "bind":
                    yield detail_finding(path, value, f"bind() in the handler given to {callee.fields.get('member')}(): "
                                                      "keep the handler in a property so that it can be removed", name="bind")

    @staticmethod
    def _parameter_initializer_effects(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Parameter initializers that call a function, assign, increment, delete, await or yield (outside nested
            functions).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the initializers.
        """
        for node in unit.nodes("parameter"):
            initializer: Any = node.fields.get("initializer")
            if not isinstance(initializer, TsNode):
                continue
            effect: TsNode | None = _effect(initializer)
            if effect is not None:
                yield detail_finding(path, initializer, f"the initializer of parameter '{node.name}' has a side effect ({effect.kind})",
                                     name=node.name or "parameter")

    @staticmethod
    def _arguments_object(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Uses of the `arguments` object (an unbound `arguments` inside a function).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the uses.
        """
        for reference in model.unresolved:
            if reference.name == "arguments" and not reference.in_type and reference.owner.kind != "file":
                yield detail_finding(path, reference.node, "the arguments object: use a rest parameter", name="arguments")

    @staticmethod
    def _apply_calls(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            Calls `f.apply(thisArg, args)`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Unused.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the calls.
        """
        for node in unit.nodes("call"):
            callee: Any = node.fields.get("callee")
            if (isinstance(callee, TsNode) and callee.kind == "member_access" and callee.fields.get("member") == "apply"
                    and len(node.fields.get("arguments", ()) or ()) == 2):
                yield detail_finding(path, node, "apply(): use the spread syntax", name="apply")

    @staticmethod
    def _this_usage(path: str, unit: TypeScriptUnit, model: ScopeModel, skip: frozenset[str], anonymous_only: bool) -> Iterator[Finding]:
        """
            `this` in a function declaration or expression without a `this` parameter (a function expression that is
            the object of `bind`, `call` or `apply` exists to rebind it), and `this` at the top level of the file.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            skip : frozenset[str]
                Unused.
            anonymous_only : bool
                Unused.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the `this` expressions, in source order.
        """
        found: list[TsNode] = [node for node in model.this_uses(unit.tree) if node.kind == "this"]
        for function in unit.nodes(*NON_ARROW_FUNCTIONS):
            if function.fields.get("body") is None or _has_this_parameter(function):
                continue
            if function.kind == "function_expression" and _rebinding_target(function):
                continue
            found.extend(node for node in model.this_uses(function) if node.kind == "this")
        for node in sorted(found, key=lambda item: item.start_offset):
            yield detail_finding(path, node, "this outside a class member and without a declared this type", name="this")


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (Functions(),)
