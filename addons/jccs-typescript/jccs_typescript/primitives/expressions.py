"""
    Expression primitives (plan 27, section 7.5): built-ins (`typescript:builtins`), coercion (`typescript:coercion`),
    thrown errors (`typescript:errors_thrown`) and equality (`typescript:equality`). Every check of a built-in name goes
    through the scope model: a name bound in the file (a parameter `Array`, `import {Error}`, a local `parseInt`) is never
    reported; ambient declarations (`declare const window`) describe the global and do not shadow it.
"""
from collections.abc import Iterator, Mapping
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, ProjectView, project_view
from jccs_typescript.constants import LANGUAGE, LANGUAGES
from jccs_typescript.globals import BUILTIN_GLOBALS, BUILTIN_OBJECTS, ERROR_CLASSES
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.functions import DETAIL, DETAIL_MESSAGE, detail_finding, dotted_name, global_root, is_global_name, typescript_units, unwrap
from jccs_typescript.scopes import Binding, Reference, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, project_memo


__all__ = [
    "Builtins",
    "Coercion",
    "Equality",
    "ErrorsThrown",
    "PRIMITIVES",
    "error_class_call",
    "non_error_value",
]


# Choices of `parse_int_radix` of `typescript:builtins`.
RADIX_CHOICES: tuple[str, ...] = ("ignore", "required")

# Choices of `modify` of `typescript:builtins`.
MODIFY_CHOICES: tuple[str, ...] = ("ignore", "forbid")

# Global names of `parseInt` (Google `#coercing-to-numbers`).
PARSE_INT_NAMES: frozenset[str] = frozenset({"parseInt", "Number.parseInt"})

# The radix `parseInt` must not be called with: base 10 is what `Number()` parses.
DECIMAL_RADIX: int = 10

# Global objects whose properties are the global scope (assigning them is `TSGOOGLE-X15`, not a built-in change).
GLOBAL_SCOPE_OBJECTS: frozenset[str] = frozenset({"globalThis", "window", "self", "global"})

# `Object` functions that change the object given as their first argument.
OBJECT_MUTATORS: frozenset[str] = frozenset({"Object.defineProperty", "Object.defineProperties", "Object.assign", "Object.setPrototypeOf"})

# Assignment targets that may be wrapped around the modified object.
TARGET_KINDS: frozenset[str] = frozenset({"member_access", "element_access"})

# What `typescript:coercion` can check, in the order of the plan.
COERCION_CHECKS: tuple[str, ...] = ("concatenation_cast", "unary_plus", "condition_double_negation", "enum_to_boolean", "template_preference")

# Statements whose `condition` is implicitly coerced to a boolean (Google `#implicit-coercion`).
CONDITION_STATEMENTS: frozenset[str] = frozenset({"if", "while_statement", "do_statement", "for_statement"})

# Logical operators whose operands are coerced to booleans.
BOOLEAN_LOGICAL: frozenset[str] = frozenset({"&&", "||"})

# Literal kinds of string operands.
STRING_KINDS: frozenset[str] = frozenset({"string", "template_literal"})

# Texts of an empty string literal.
EMPTY_STRINGS: frozenset[str] = frozenset({"''", '""', "``"})

# What `typescript:errors_thrown` can check, in the order of the plan.
ERROR_CHECKS: tuple[str, ...] = ("throw_non_error", "reject_non_error", "cause_non_error", "error_as_options")

# Expression kinds that are never an Error object (Google `#only-throw-errors`).
NON_ERROR_KINDS: frozenset[str] = frozenset({
    "string", "number", "bigint", "boolean", "regex", "template_literal", "object_literal", "array_literal", "null",
})

# Position of the `options` argument of the built-in error constructors (1 when absent).
OPTIONS_INDEX: Mapping[str, int] = {"AggregateError": 2}

# Built-in error classes whose constructor takes no `ErrorOptions`.
NO_OPTIONS: frozenset[str] = frozenset({"DOMException", "SuppressedError"})

# Memo key of the enum names of the project (`project_memo`).
ENUM_NAMES_KEY: str = "typescript:enum_names"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def non_error_value(model: ScopeModel, node: Any) -> TsNode | None:
    """
        The expression, when it is a value that is never an Error: a literal, a template, an object or array literal,
        `null` or an unshadowed `undefined`.

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        node : Any
            The expression.

        Returns
        ----------
        TsNode | None
            The unwrapped expression, or None for anything else (an identifier is never reported).
    """
    value: Any = unwrap(node)
    if not isinstance(value, TsNode):
        return None
    if value.kind in NON_ERROR_KINDS:
        return value
    if value.kind == "identifier" and value.name == "undefined" and is_global_name(model, value):
        return value
    return None


def _module_index(view: ProjectView | None) -> Any:
    """
        The module index of the project, if any.

        Parameters
        ----------
        view : ProjectView | None
            The project.

        Returns
        ----------
        Any
            The `ModuleIndex`, or None.
    """
    if view is None:
        return None
    try:
        return view.index(LANGUAGE)
    except Exception:
        return None


def _extends_error(name: str, unit: TypeScriptUnit, index: Any) -> bool:
    """
        Whether a class of the project named `name` extends a built-in error class, directly or through other project
        classes (the module index, else the classes of the file).

        Parameters
        ----------
        name : str
            The class name.
        unit : TypeScriptUnit
            The file of the call.
        index : Any
            The module index (None when unavailable).

        Returns
        ----------
        bool
            True for an error class.
    """
    if index is not None and hasattr(index, "base_chain"):
        for item in index.base_chain(name):
            if any(str(base).split("<", 1)[0].rsplit(".", 1)[-1].strip() in ERROR_CLASSES for base in item.get("bases", ())):
                return True
    seen: set[str] = set()
    pending: list[str] = [name]
    while pending:
        current: str = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        for node in unit.nodes("class_declaration"):
            if node.name != current:
                continue
            for clause in node.fields.get("heritage", ()) or ():
                if not isinstance(clause, TsNode) or clause.fields.get("token") != "extends":
                    continue
                for base in clause.children:
                    _, written = dotted_name(base.fields.get("expression", base) if base.kind != "identifier" else base)
                    simple: str = written.rsplit(".", 1)[-1] if written else str(base.name or "")
                    if simple in ERROR_CLASSES:
                        return True
                    if simple:
                        pending.append(simple)
    return False


def error_class_call(model: ScopeModel, node: TsNode, unit: TypeScriptUnit, index: Any, project_classes: bool) -> str:
    """
        Name of the error class a `call` or `new_expression` invokes: an unshadowed built-in error class, or (when
        `project_classes`) a class of the project that extends one, named directly or through a namespace import
        (`errors.MyError`, plan 28 T-81).

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        node : TsNode
            The call or `new` expression.
        unit : TypeScriptUnit
            The file.
        index : Any
            The module index (None when unavailable).
        project_classes : bool
            Whether project subclasses count.

        Returns
        ----------
        str
            The class name, or "".
    """
    callee: Any = unwrap(node.fields.get("callee"))
    if isinstance(callee, TsNode) and callee.kind == "member_access" and project_classes:
        return _namespace_error_class(model, callee, unit, index)
    if not isinstance(callee, TsNode) or callee.kind != "identifier" or not callee.name:
        return ""
    name: str = str(callee.name)
    reference: Reference | None = model.reference_of(callee)
    binding: Binding | None = reference.binding if reference is not None else None
    if binding is None or binding.ambient:
        return name if name in ERROR_CLASSES else ""
    if project_classes and binding.kind in ("class", "import") and _extends_error(name, unit, index):
        return name
    return ""


def _namespace_error_class(model: ScopeModel, callee: TsNode, unit: TypeScriptUnit, index: Any) -> str:
    """
        Name of the error class a member callee `ns.Name` invokes, `ns` being a namespace import of a project module
        (`import * as errors from './errors'`): the class that module exports under `Name`, when it extends a built-in
        error class through the module index (plan 28, T-81). Needs the module index.

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        callee : TsNode
            The `member_access` callee.
        unit : TypeScriptUnit
            The file.
        index : Any
            The module index (None when unavailable).

        Returns
        ----------
        str
            The written callee (`errors.MyError`), or "".
    """
    owner: Any = callee.fields.get("object")
    member: Any = callee.fields.get("member")
    if index is None or callee.fields.get("optional") or not isinstance(owner, TsNode) or owner.kind != "identifier" or not isinstance(member, str):
        return ""
    reference: Reference | None = model.reference_of(owner)
    binding: Binding | None = reference.binding if reference is not None else None
    declaration: Any = binding.declaration if binding is not None else None
    if binding is None or binding.kind != "import" or not isinstance(declaration, TsNode) or declaration.kind != "import_declaration" \
            or not declaration.fields.get("has_namespace") or binding.type_only:
        return ""
    module: Any = declaration.fields.get("module")
    try:
        target: str | None = index.resolve(unit.source.path, module) if isinstance(module, str) else None
        entry: Any = index.exports_of(target).get(member) if target is not None else None
    except Exception:  # noqa: BLE001 - an index that cannot answer makes the callee unknown
        return ""
    if not entry or entry.get("kind") != "class" or entry.get("type_only") or not entry.get("origin"):
        return ""
    local: str = str(entry.get("local") or member)
    return f"{owner.name}.{member}" if _extends_error(local, unit, index) else ""


def _arguments(node: TsNode) -> list[TsNode]:
    """
        Argument nodes of a call or `new` expression.

        Parameters
        ----------
        node : TsNode
            The call.

        Returns
        ----------
        list[TsNode]
            The arguments.
    """
    return [item for item in node.fields.get("arguments", ()) or () if isinstance(item, TsNode)]


# ---------------------------------------------------------------------------
# typescript:builtins
# ---------------------------------------------------------------------------

class Builtins(Primitive):
    """
        Uses of built-in names the Google guide forbids, each only when the name is unshadowed in the file:
        `forbid_calls` (calls such as `Array()`, `eval()`, `Number.parseFloat()`), `forbid_new` (`new String()`...),
        `parse_int_radix` (`parseInt` without a radix or with the radix 10), `error_new` (error classes called without
        `new`, project subclasses included), `modify` (assignments to, and `Object.defineProperty` on, built-in objects
        and their prototypes), and `non_standard` (`__proto__`, `arguments.callee`, `escape`, `substr`...).
        (Primitive)

        Attributes
        ----------
        kind : str
            `builtins`.
        layer : Layer
            PROJECT (the module index finds the project subclasses of the error classes).
    """

    kind = "builtins"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_calls", ArgumentType.LIST, default=(), description="Global names (dotted for members, `Number.parseFloat`) that must not be called."),
        ArgumentSpec("forbid_new", ArgumentType.LIST, default=(), description="Global constructors that must not be called with new."),
        ArgumentSpec("parse_int_radix", ArgumentType.ENUM, default=RADIX_CHOICES[0], choices=RADIX_CHOICES,
                     description="`required`: report parseInt without a radix or with the literal radix 10."),
        ArgumentSpec("error_new", ArgumentType.BOOL, default=False, description="Report error classes called without new."),
        ArgumentSpec("modify", ArgumentType.ENUM, default=MODIFY_CHOICES[0], choices=MODIFY_CHOICES,
                     description="`forbid`: report changes to built-in objects and their prototypes."),
        ArgumentSpec("non_standard", ArgumentType.LIST, default=(),
                     description="Non-standard features: a global name (`escape`), a dotted global member (`arguments.callee`), or a member name (`__proto__`)."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the forbidden uses of built-ins selected by the parameters.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, in source order per file.
        """
        calls: frozenset[str] = frozenset(str(item) for item in run.parameters.get("forbid_calls", ()) or ())
        news: frozenset[str] = frozenset(str(item) for item in run.parameters.get("forbid_new", ()) or ())
        radix: bool = run.parameters.get("parse_int_radix", "ignore") == "required"
        error_new: bool = bool(run.parameters.get("error_new"))
        modify: bool = run.parameters.get("modify", "ignore") == "forbid"
        features: tuple[str, ...] = tuple(str(item) for item in run.parameters.get("non_standard", ()) or ())
        global_features: frozenset[str] = frozenset(item for item in features if "." not in item and item in BUILTIN_GLOBALS)
        dotted_features: frozenset[str] = frozenset(item for item in features if "." in item)
        member_features: frozenset[str] = frozenset(features) - global_features - dotted_features
        index: Any = _module_index(project_view(run)) if error_new else None
        for source, unit in typescript_units(run):
            model: ScopeModel = scopes(unit)
            found: list[Finding] = []
            if calls or radix or error_new:
                for node in unit.nodes("call"):
                    found.extend(self._call(source.path, unit, model, node, calls, radix, error_new, index))
            if news:
                for node in unit.nodes("new_expression"):
                    name: str = global_root(model, node.fields.get("callee"))
                    if name in news:
                        found.append(detail_finding(source.path, node, f"new {name}()", name=name))
            if modify:
                found.extend(self._modifications(source.path, unit, model))
            if features:
                found.extend(self._features(source.path, unit, model, global_features, dotted_features, member_features))
            found.sort(key=lambda item: (item.line, item.column))
            yield from found

    @staticmethod
    def _call(path: str, unit: TypeScriptUnit, model: ScopeModel, node: TsNode, calls: frozenset[str], radix: bool, error_new: bool,
              index: Any) -> Iterator[Finding]:
        """
            Findings of one call: a forbidden global, `parseInt` without a useful radix, an error class without `new`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            node : TsNode
                The call.
            calls : frozenset[str]
                Forbidden global calls.
            radix : bool
                Whether `parseInt` needs a radix other than 10.
            error_new : bool
                Whether error classes need `new`.
            index : Any
                The module index.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        name: str = global_root(model, node.fields.get("callee"))
        if name and name in calls:
            yield detail_finding(path, node, f"call to {name}()", name=name)
        if radix and name in PARSE_INT_NAMES:
            arguments: list[TsNode] = _arguments(node)
            if len(arguments) == 1:
                yield detail_finding(path, node, f"{name}() without a radix", name=name)
            elif len(arguments) >= 2:
                value: Any = unwrap(arguments[1])
                if isinstance(value, TsNode) and value.kind == "number" and value.first is not None and value.first.value == DECIMAL_RADIX:
                    yield detail_finding(path, node, f"{name}() with the radix 10", name=name)
        if error_new:
            error: str = error_class_call(model, node, unit, index, True)
            if error:
                yield detail_finding(path, node, f"{error}(...) called without new", name=error)

    @staticmethod
    def _modifications(path: str, unit: TypeScriptUnit, model: ScopeModel) -> Iterator[Finding]:
        """
            Changes to built-in objects: assignments, `++`, `--` and `delete` on a member of a built-in object or of its
            prototype, and `Object.defineProperty` and the like on one.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("assignment", "update", "delete", "call"):
            if node.kind == "call":
                if global_root(model, node.fields.get("callee")) not in OBJECT_MUTATORS:
                    continue
                arguments: list[TsNode] = _arguments(node)
                target: Any = unwrap(arguments[0]) if arguments else None
                root, _ = dotted_name(target)
                if root is not None and root.name in BUILTIN_OBJECTS and root.name not in GLOBAL_SCOPE_OBJECTS and is_global_name(model, root):
                    yield detail_finding(path, node, f"modifies the built-in object {root.name}", name=str(root.name))
                continue
            target = unwrap(node.fields.get("left") if node.kind == "assignment" else node.fields.get("argument"))
            if not isinstance(target, TsNode) or target.kind not in TARGET_KINDS:
                continue
            current: Any = target
            while isinstance(current, TsNode) and current.kind in TARGET_KINDS:
                current = unwrap(current.fields.get("object"))
            if (isinstance(current, TsNode) and current.kind == "identifier" and current.name in BUILTIN_OBJECTS
                    and current.name not in GLOBAL_SCOPE_OBJECTS and is_global_name(model, current)):
                yield detail_finding(path, node, f"modifies the built-in object {current.name}", name=str(current.name))

    @staticmethod
    def _features(path: str, unit: TypeScriptUnit, model: ScopeModel, global_features: frozenset[str], dotted_features: frozenset[str],
                  member_features: frozenset[str]) -> Iterator[Finding]:
        """
            Uses of non-standard features.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            global_features : frozenset[str]
                Global names (`escape`).
            dotted_features : frozenset[str]
                Dotted global members (`arguments.callee`).
            member_features : frozenset[str]
                Member names (`__proto__`, `substr`).

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        if global_features:
            for reference in model.unresolved:
                if reference.name in global_features and not reference.in_type and reference.node.kind == "identifier":
                    yield detail_finding(path, reference.node, f"non-standard {reference.name}", name=reference.name)
        if not (dotted_features or member_features):
            return
        for node in unit.nodes("member_access"):
            member: Any = node.fields.get("member")
            if member in member_features:
                yield detail_finding(path, node, f"non-standard {member}", name=str(member))
            elif dotted_features:
                root, name = dotted_name(node)
                if root is not None and name in dotted_features and is_global_name(model, root):
                    yield detail_finding(path, node, f"non-standard {name}", name=name)


# ---------------------------------------------------------------------------
# typescript:coercion
# ---------------------------------------------------------------------------

def _empty_string(node: Any) -> bool:
    """
        Whether an expression is an empty string literal (`''`, `""` or an empty template).

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        bool
            True for an empty string.
    """
    if not isinstance(node, TsNode) or node.kind not in STRING_KINDS or node.first is None:
        return False
    return node.first is node.last and node.first.text in EMPTY_STRINGS


def _project_enums(view: ProjectView) -> frozenset[str]:
    """
        Names of the enums declared at the top level of the TypeScript files of the project (module index facts).

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    index: Any = _module_index(view)
    names: set[str] = set()
    if index is None or not hasattr(index, "facts_of"):
        return frozenset()
    for source in view.files(LANGUAGE):
        facts: Any = index.facts_of(source.path)
        for entry in getattr(facts, "declarations", None) or ():
            if len(entry) >= 2 and entry[1] == "enum":
                names.add(str(entry[0]))
    return frozenset(names)


class Coercion(Primitive):
    """
        Type coercions the Google guide forbids or discourages: `concatenation_cast` (`'' + x`), `unary_plus` (`+x`),
        `condition_double_negation` (`!!x` in a condition that already coerces), `enum_to_boolean` (an enum member or
        a variable typed by an enum of the project in a boolean context, heuristic) and `template_preference` (a `+`
        chain holding several string literals and another operand, heuristic). `String()`, `Boolean()` and `!!` outside
        conditions are allowed by the guide and never reported.
        (Primitive)

        Attributes
        ----------
        kind : str
            `coercion`.
        layer : Layer
            PROJECT (the enums of the project are read from the module index).
    """

    kind = "coercion"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=(COERCION_CHECKS[0],), item_type=ArgumentType.ENUM, choices=COERCION_CHECKS,
                     description="What is checked."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the coercions selected by `check`.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        checks: frozenset[str] = frozenset(run.parameters.get("check", ()) or ())
        enums: frozenset[str] = frozenset()
        if "enum_to_boolean" in checks:
            view: ProjectView = project_view(run)
            enums = project_memo(view, ENUM_NAMES_KEY, lambda: _project_enums(view))
        for source, unit in typescript_units(run):
            found: list[Finding] = []
            if "concatenation_cast" in checks:
                found.extend(self._concatenations(source.path, unit))
            if "unary_plus" in checks:
                found.extend(detail_finding(source.path, node, "unary plus used to coerce to a number: use Number()", name="+")
                             for node in unit.nodes("unary") if node.fields.get("operator") == "+")
            if "condition_double_negation" in checks:
                found.extend(self._double_negations(source.path, unit))
            if "enum_to_boolean" in checks:
                found.extend(self._enums(source.path, unit, enums))
            if "template_preference" in checks:
                found.extend(self._templates(source.path, unit))
            found.sort(key=lambda item: (item.line, item.column))
            yield from found

    @staticmethod
    def _concatenations(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            String casts by concatenation with an empty string (`'' + x`, `x + ''`, `x += ''`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("binary", "assignment"):
            if node.kind == "binary" and node.fields.get("operator") == "+":
                if _empty_string(node.fields.get("left")) or _empty_string(node.fields.get("right")):
                    yield detail_finding(path, node, "concatenation with '' used to coerce to a string: use String() or a template literal", name="+")
            elif node.kind == "assignment" and node.fields.get("operator") == "+=" and _empty_string(node.fields.get("right")):
                yield detail_finding(path, node, "concatenation with '' used to coerce to a string: use String() or a template literal", name="+=")

    @staticmethod
    def _double_negations(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            `!!x` whose value is a condition of `if`, `while`, `do` or `for` (directly, in parentheses, or as an operand
            of `&&` and `||` there).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the outer `!`.
        """
        for node in unit.nodes("unary"):
            if node.fields.get("operator") != "!":
                continue
            inner: Any = unwrap(node.fields.get("argument"))
            if not isinstance(inner, TsNode) or inner.kind != "unary" or inner.fields.get("operator") != "!":
                continue
            parent: TsNode | None = node.parent
            if parent is not None and parent.kind == "unary" and parent.fields.get("operator") == "!":
                continue
            if _in_condition(node):
                yield detail_finding(path, node, "!! in a condition that already coerces to a boolean", name="!!")

    @staticmethod
    def _enums(path: str, unit: TypeScriptUnit, enums: frozenset[str]) -> Iterator[Finding]:
        """
            Enum values coerced to booleans: in a condition, under `!`, as an operand of `&&` or `||`, or given to
            `Boolean()`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            enums : frozenset[str]
                Enum names of the project.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        model: ScopeModel = scopes(unit)
        local: frozenset[str] = frozenset(str(node.name) for node in unit.nodes("enum_declaration") if node.name)
        known: frozenset[str] = enums | local
        if not known:
            return
        candidates: list[Any] = []
        for node in unit.nodes(*CONDITION_STATEMENTS, "conditional", "unary", "logical", "call"):
            kind: str = node.kind
            if kind in CONDITION_STATEMENTS or kind == "conditional":
                candidates.append(node.fields.get("condition"))
            elif kind == "unary" and node.fields.get("operator") == "!":
                candidates.append(node.fields.get("argument"))
            elif kind == "logical" and node.fields.get("operator") in BOOLEAN_LOGICAL:
                candidates.extend((node.fields.get("left"), node.fields.get("right")))
            elif kind == "call" and global_root(model, node.fields.get("callee")) == "Boolean":
                candidates.extend(_arguments(node)[:1])
        for candidate in candidates:
            value: Any = unwrap(candidate)
            name: str = _enum_value(model, value, known)
            if name:
                yield detail_finding(path, value, f"the enum value {name} is coerced to a boolean: compare it explicitly", name=name)

    @staticmethod
    def _templates(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            `+` chains that join several string literals with other operands.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the chains.
        """
        for node in unit.nodes("binary"):
            if node.fields.get("operator") != "+":
                continue
            parent: TsNode | None = node.parent
            if parent is not None and parent.kind == "binary" and parent.fields.get("operator") == "+":
                continue
            literals: int = 0
            others: int = 0
            stack: list[Any] = [node]
            while stack:
                current: Any = stack.pop()
                if isinstance(current, TsNode) and current.kind == "binary" and current.fields.get("operator") == "+":
                    stack.extend((current.fields.get("right"), current.fields.get("left")))
                elif isinstance(current, TsNode) and current.kind in STRING_KINDS:
                    literals += 1
                else:
                    others += 1
            if literals >= 2 and others >= 1:
                yield detail_finding(path, node, f"concatenation of {literals} string literals and {others} other operand(s): use a template literal", name="+")


def _in_condition(node: TsNode) -> bool:
    """
        Whether an expression is the condition of `if`, `while`, `do` or `for`, directly, in parentheses, or as an
        operand of `&&` and `||` there.

        Parameters
        ----------
        node : TsNode
            The expression.

        Returns
        ----------
        bool
            True in a condition.
    """
    current: TsNode = node
    parent: TsNode | None = current.parent
    while parent is not None:
        if parent.kind == "parenthesized" or (parent.kind == "logical" and parent.fields.get("operator") in BOOLEAN_LOGICAL):
            current = parent
            parent = current.parent
            continue
        return parent.kind in CONDITION_STATEMENTS and parent.fields.get("condition") is current
    return False


def _enum_value(model: ScopeModel, value: Any, enums: frozenset[str]) -> str:
    """
        Name of an enum value: a member access on an enum of the project (`Color.RED`), or a variable or parameter
        annotated with an enum type of the project.

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        value : Any
            The expression.
        enums : frozenset[str]
            Enum names of the project and of the file.

        Returns
        ----------
        str
            The written name, or "".
    """
    if not isinstance(value, TsNode):
        return ""
    if value.kind == "member_access":
        receiver: Any = unwrap(value.fields.get("object"))
        if not isinstance(receiver, TsNode) or receiver.kind != "identifier" or receiver.name not in enums:
            return ""
        reference: Reference | None = model.reference_of(receiver)
        binding: Binding | None = reference.binding if reference is not None else None
        if binding is not None and binding.kind in ("enum", "import"):
            return f"{receiver.name}.{value.fields.get('member')}"
        return ""
    if value.kind != "identifier":
        return ""
    reference = model.reference_of(value)
    binding = reference.binding if reference is not None else None
    if binding is None or binding.kind not in ("const", "let", "var", "parameter"):
        return ""
    annotation: Any = binding.declaration.fields.get("type")
    if isinstance(annotation, TsNode) and annotation.kind == "type_reference" and annotation.name in enums:
        return str(value.name)
    return ""


# ---------------------------------------------------------------------------
# typescript:errors_thrown
# ---------------------------------------------------------------------------

class ErrorsThrown(Primitive):
    """
        Values thrown or rejected that are not Error objects (Google `#only-throw-errors`): `throw_non_error` (`throw`
        of a literal, a template, an object or array literal, `null` or `undefined`; an identifier is never reported),
        `reject_non_error` (the same values given to `Promise.reject()` or to the `reject` parameter of a
        `new Promise` executor), `cause_non_error` (the `cause` option of a built-in error that is such a value,
        heuristic) and `error_as_options` (a value other than an object literal where a built-in error constructor
        takes its options, heuristic).
        (Primitive)

        Attributes
        ----------
        kind : str
            `errors_thrown`.
        layer : Layer
            SYNTAX.
    """

    kind = "errors_thrown"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.LIST, default=(ERROR_CHECKS[0],), item_type=ArgumentType.ENUM, choices=ERROR_CHECKS,
                     description="What is checked."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the thrown, rejected and cause values selected by `check`.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        checks: frozenset[str] = frozenset(run.parameters.get("check", ()) or ())
        for source, unit in typescript_units(run):
            model: ScopeModel = scopes(unit)
            found: list[Finding] = []
            if "throw_non_error" in checks:
                for node in unit.nodes("throw"):
                    value: TsNode | None = non_error_value(model, node.fields.get("argument"))
                    if value is not None:
                        found.append(detail_finding(source.path, value, f"throw of {_label(value)}: throw an Error", name="throw"))
            if "reject_non_error" in checks:
                found.extend(self._rejections(source.path, unit, model))
            if "cause_non_error" in checks or "error_as_options" in checks:
                found.extend(self._options(source.path, unit, model, checks))
            found.sort(key=lambda item: (item.line, item.column))
            yield from found

    @staticmethod
    def _rejections(path: str, unit: TypeScriptUnit, model: ScopeModel) -> Iterator[Finding]:
        """
            Promise rejections with a value that is not an Error.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        rejecters: set[int] = set()
        for node in unit.nodes("new_expression"):
            if global_root(model, node.fields.get("callee")) != "Promise":
                continue
            arguments: list[TsNode] = _arguments(node)
            executor: Any = unwrap(arguments[0]) if arguments else None
            if not isinstance(executor, TsNode) or executor.kind not in ("arrow_function", "function_expression"):
                continue
            parameters: list[Any] = [item for item in executor.fields.get("parameters", ()) or () if isinstance(item, TsNode)]
            name_node: Any = parameters[1].fields.get("binding") if len(parameters) >= 2 else None
            if isinstance(name_node, TsNode) and name_node.kind == "identifier":
                binding: Binding | None = model.binding_of(name_node)
                if binding is not None:
                    rejecters.add(id(binding))
        for node in unit.nodes("call"):
            callee: Any = unwrap(node.fields.get("callee"))
            rejecting: bool = global_root(model, callee) == "Promise.reject"
            if not rejecting and isinstance(callee, TsNode) and callee.kind == "identifier":
                binding = model.binding_of(callee)
                rejecting = binding is not None and id(binding) in rejecters
            arguments = _arguments(node)
            if rejecting and arguments:
                value: TsNode | None = non_error_value(model, arguments[0])
                if value is not None:
                    yield detail_finding(path, value, f"promise rejected with {_label(value)}: reject with an Error", name="reject")

    @staticmethod
    def _options(path: str, unit: TypeScriptUnit, model: ScopeModel, checks: frozenset[str]) -> Iterator[Finding]:
        """
            The options argument of the built-in error constructors: a `cause` that is not an Error, and a value given
            where the options object is expected.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            checks : frozenset[str]
                Selected checks.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("new_expression", "call"):
            name: str = error_class_call(model, node, unit, None, False)
            if not name or name in NO_OPTIONS:
                continue
            arguments: list[TsNode] = _arguments(node)
            position: int = OPTIONS_INDEX.get(name, 1)
            if len(arguments) <= position:
                continue
            options: Any = unwrap(arguments[position])
            if not isinstance(options, TsNode) or options.kind == "spread":
                continue
            if options.kind == "object_literal":
                if "cause_non_error" not in checks:
                    continue
                for member in options.children:
                    if member.kind != "property_assignment" or member.name != "cause" or member.fields.get("computed") or member.fields.get("method"):
                        continue
                    value: TsNode | None = non_error_value(model, member.fields.get("value"))
                    if value is not None:
                        yield detail_finding(path, value, f"the cause of {name} is {_label(value)}: give an Error", name="cause")
            elif "error_as_options" in checks and non_error_value(model, options) is None:
                yield detail_finding(path, options, f"a value is given as the options of {name}: write {{cause: value}}", name=name)


def _label(node: TsNode) -> str:
    """
        Readable name of a non-error value, with its article.

        Parameters
        ----------
        node : TsNode
            The value.

        Returns
        ----------
        str
            `a string literal`, `an object literal`, `undefined`, `null`...
    """
    if node.kind == "identifier":
        return str(node.name)
    if node.kind == "null":
        return "null"
    words: str = f"{node.kind} literal" if node.kind in ("string", "number", "bigint", "boolean", "regex") else node.kind.replace("_", " ")
    return f"an {words}" if words[0] in "aeiou" else f"a {words}"


# ---------------------------------------------------------------------------
# typescript:equality
# ---------------------------------------------------------------------------

class Equality(Primitive):
    """
        Loose equality operators (Google `#equality-checks`): `==` and `!=`, except a comparison with the literal
        `null` when `allow_null_loose` (it also catches `undefined`). Reported at the operator.
        (Primitive)

        Attributes
        ----------
        kind : str
            `equality`.
        layer : Layer
            SYNTAX.
    """

    kind = "equality"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("strict", ArgumentType.BOOL, default=True, description="Report == and !=."),
        ArgumentSpec("allow_null_loose", ArgumentType.BOOL, default=True, description="Accept == null and != null."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the loose equality operators.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the operators.
        """
        if not run.parameters.get("strict", True):
            return
        allow_null: bool = bool(run.parameters.get("allow_null_loose", True))
        for source, unit in typescript_units(run):
            for node in unit.nodes("binary"):
                operator: Any = node.fields.get("operator")
                if operator not in ("==", "!="):
                    continue
                left: Any = unwrap(node.fields.get("left"))
                right: Any = unwrap(node.fields.get("right"))
                if allow_null and any(isinstance(side, TsNode) and side.kind == "null" for side in (left, right)):
                    continue
                token: Any = operator_token(unit, node)
                place: Any = token if token is not None else node
                yield detail_finding(source.path, place, f"{operator}: use {operator}=", name=str(operator))


def operator_token(unit: TypeScriptUnit, node: TsNode) -> Any:
    """
        The operator token of a binary expression (between its operands).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The binary expression.

        Returns
        ----------
        Any
            The `TsToken`, or None.
    """
    left: Any = node.fields.get("left")
    right: Any = node.fields.get("right")
    operator: Any = node.fields.get("operator")
    if not isinstance(left, TsNode) or not isinstance(right, TsNode) or left.last is None or right.first is None:
        return None
    for index in range(left.last.index + 1, min(right.first.index, len(unit.tokens))):
        token: Any = unit.tokens[index]
        if token.text == operator:
            return token
    return None


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (Builtins(), Coercion(), ErrorsThrown(), Equality())
