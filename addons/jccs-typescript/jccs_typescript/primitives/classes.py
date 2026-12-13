"""
    Class and decorator primitives (plan 27, sections 7.4 and 7.5): `typescript:classes`, one parameterised primitive
    for the class checks of the Google guide, and `typescript:decorators`. Cross-file facts (project classes, their
    bases and static members) come from the module index (`project_view(run).index("typescript")`), linked from the
    facts of every file before the checks run.
"""
import fnmatch
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, node_finding, project_view, token_finding
from jccs_typescript.constants import LANGUAGE, LANGUAGES
from jccs_typescript.globals import is_builtin
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.declarations import COMMENT_KINDS, key_node, name_node, statements_of, ts_units, unwrap
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, project_memo, unit_memo


__all__ = ["PRIMITIVES", "Classes", "Decorators", "class_members", "is_exported_class", "member_writes"]


# Values of the `check` parameter of `typescript:classes`, in the order of the plan.
CLASS_CHECKS: tuple[str, ...] = (
    "static_only", "constructor_only_members", "static_dispatch", "static_this", "new_without_arguments", "useless_constructor",
    "readonly_candidates", "parameter_property_candidates", "optional_parameter_property_undefined", "field_initializer_candidates",
    "initializer_reads_parameter_property", "deleted_properties", "bracket_visibility_bypass", "pure_getters", "trivial_accessors",
    "define_property_accessors", "public_modifier", "prototype_manipulation",
)

# Checks of `typescript:classes` that read the module index (the others need the syntax tree only).
PROJECT_CHECKS: frozenset[str] = frozenset({"static_dispatch", "bracket_visibility_bypass"})

# Node kinds of classes.
CLASS_KINDS: tuple[str, ...] = ("class_declaration", "class_expression")

# Member kinds of a class body.
MEMBER_KINDS: frozenset[str] = frozenset({
    "property_declaration", "method_declaration", "constructor", "accessor", "index_signature", "static_block",
})

# Literal kinds a field initialiser may hold without depending on the constructor.
CONSTANT_KINDS: frozenset[str] = frozenset({"string", "number", "bigint", "boolean", "null", "regex"})

# Calls that define properties with a descriptor: callee name -> position of the descriptor (-1: a map of descriptors).
DEFINE_PROPERTY_CALLS: Mapping[str, int] = {"Object.defineProperty": 2, "Object.defineProperties": -1, "Reflect.defineProperty": 2}

# Calls that manipulate prototypes directly.
PROTOTYPE_CALLS: frozenset[str] = frozenset({"Object.setPrototypeOf", "Reflect.setPrototypeOf", "Object.assign"})

# Memo key of the member writes of a unit (`member_writes`).
WRITES_KEY: str = "typescript:member_writes"

# Project memo key of the private and protected member names of the project classes.
HIDDEN_KEY: str = "typescript:hidden_members"

# Default packages whose decorators may be used (`typescript:decorators`).
DEFAULT_DECORATOR_PACKAGES: tuple[str, ...] = ("@angular/*", "@polymer/*")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def class_members(node: TsNode) -> list[TsNode]:
    """
        Members of a class, in source order.

        Parameters
        ----------
        node : TsNode
            A class declaration or expression.

        Returns
        ----------
        list[TsNode]
            The members.
    """
    return [child for child in node.children if child.kind in MEMBER_KINDS]


def is_exported_class(node: TsNode) -> bool:
    """
        Whether a class is exported (`export class`, `export default class`).

        Parameters
        ----------
        node : TsNode
            The class.

        Returns
        ----------
        bool
            True when exported.
    """
    return bool(node.fields.get("exported")) or (node.parent is not None and node.parent.kind == "export_declaration")


def _constructor(node: TsNode) -> TsNode | None:
    """
        The constructor of a class that has a body.

        Parameters
        ----------
        node : TsNode
            The class.

        Returns
        ----------
        TsNode | None
            The constructor, or None.
    """
    for member in node.children:
        if member.kind == "constructor" and isinstance(member.fields.get("body"), TsNode):
            return member
    return None


def _parameters(function: TsNode) -> list[TsNode]:
    """
        Parameters of a function-like node.

        Parameters
        ----------
        function : TsNode
            The function.

        Returns
        ----------
        list[TsNode]
            Its `parameter` nodes.
    """
    return [item for item in function.fields.get("parameters", ()) if isinstance(item, TsNode)]


def _inside(node: TsNode, owner: TsNode) -> bool:
    """
        Whether a node lies in the span of another one.

        Parameters
        ----------
        node : TsNode
            The node.
        owner : TsNode
            The possible owner.

        Returns
        ----------
        bool
            True when inside.
    """
    return owner.start_offset <= node.start_offset < owner.end_offset


def _this_member(node: Any, name: str | None = None) -> str | None:
    """
        Member name of `this.<name>` (optionally only a given name).

        Parameters
        ----------
        node : Any
            An expression.
        name : str | None
            The member wanted (None: any).

        Returns
        ----------
        str | None
            The member name, or None when the node is not `this.<member>`.
    """
    node = unwrap(node)
    if not isinstance(node, TsNode) or node.kind != "member_access":
        return None
    head: Any = node.fields.get("object")
    member: Any = node.fields.get("member")
    if isinstance(head, TsNode) and head.kind == "this" and isinstance(member, str) and (name is None or member == name):
        return member
    return None


def _body_statements(function: TsNode) -> list[TsNode]:
    """
        Statements of the body block of a function.

        Parameters
        ----------
        function : TsNode
            The function.

        Returns
        ----------
        list[TsNode]
            The statements (empty without a body).
    """
    body: Any = function.fields.get("body")
    return list(statements_of(body)) if isinstance(body, TsNode) and body.kind == "block" else []


def _assignment_of(statement: TsNode) -> TsNode | None:
    """
        The plain assignment an expression statement holds.

        Parameters
        ----------
        statement : TsNode
            A statement.

        Returns
        ----------
        TsNode | None
            The `assignment` with operator `=`, or None.
    """
    if statement.kind != "expression_statement":
        return None
    expression: Any = statement.fields.get("expression")
    if isinstance(expression, TsNode) and expression.kind == "assignment" and expression.fields.get("operator") == "=":
        return expression
    return None


def _is_target(node: TsNode) -> bool:
    """
        Whether a member access is written: the target of an assignment (also inside a destructuring target), of `++`
        or `--`, or of `delete`; never the object of a longer access (`this.x.y = 1` writes `y`, not `x`).

        Parameters
        ----------
        node : TsNode
            A `member_access`.

        Returns
        ----------
        bool
            True when written.
    """
    child: TsNode = node
    parent: TsNode | None = node.parent
    while parent is not None and parent.kind in ("parenthesized", "non_null", "as_expression", "satisfies_expression", "type_assertion",
                                                    "array_literal", "object_literal", "property_assignment", "spread"):
        child = parent
        parent = parent.parent
    if parent is None:
        return False
    if parent.kind == "assignment":
        return parent.fields.get("left") is child
    if parent.kind in ("update", "delete"):
        return parent.fields.get("argument") is child
    if parent.kind in ("for_in_statement", "for_of_statement"):
        return parent.fields.get("left") is child
    return False


def member_writes(unit: TypeScriptUnit) -> Mapping[str, tuple[TsNode, ...]]:
    """
        Written member accesses of a unit by member name (memoised): `x.name = ...`, `x.name++`, `delete x.name`,
        destructuring targets.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        Mapping[str, tuple[TsNode, ...]]
            The `member_access` nodes, in source order.
    """
    def build() -> Mapping[str, tuple[TsNode, ...]]:
        found: dict[str, list[TsNode]] = {}
        for node in unit.nodes("member_access"):
            member: Any = node.fields.get("member")
            if isinstance(member, str) and _is_target(node):
                found.setdefault(member, []).append(node)
        return {name: tuple(nodes) for name, nodes in found.items()}
    return unit_memo(unit, WRITES_KEY, build)


def _modifier_token(unit: TypeScriptUnit, node: TsNode, word: str) -> Any:
    """
        The keyword token of a modifier at the start of a member or a parameter (`public`, `readonly`...).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The member or parameter.
        word : str
            The modifier.

        Returns
        ----------
        Any
            The token, or None.
    """
    if node.first is None:
        return None
    name: TsNode = name_node(node)
    stop: int = name.first.index if name is not node and name.first is not None else node.first.index + 12
    for token in unit.tokens[node.first.index:stop]:
        if token.text == word and token.kind in ("keyword", "identifier"):
            return token
    return None


def _hidden_members(view: Any) -> Mapping[str, frozenset[str]]:
    """
        Private and protected member names of the project classes, with the classes that declare them (project memo).

        Parameters
        ----------
        view : Any
            The project view.

        Returns
        ----------
        Mapping[str, frozenset[str]]
            Class names by member name.
    """
    def build() -> Mapping[str, frozenset[str]]:
        index: Any = view.index(LANGUAGE)
        found: dict[str, set[str]] = {}
        classes: Any = index.data.get("classes", {}) if index is not None else {}
        for name, entries in classes.items():
            for entry in entries:
                for member in entry.get("members", ()):
                    if member.get("visibility") in ("private", "protected") and member.get("name"):
                        found.setdefault(member["name"], set()).add(name)
        return {name: frozenset(owners) for name, owners in found.items()}
    return project_memo(view, HIDDEN_KEY, build)


# ---------------------------------------------------------------------------
# typescript:classes
# ---------------------------------------------------------------------------

class Classes(Primitive):
    """
        Class checks of the Google guide (TSGOOGLE-S16, C3, C8 to C11, C13 to C22, C26, C27), selected by `check`:

        | Check                                   | Reports                                                                            |
        |-----------------------------------------|------------------------------------------------------------------------------------|
        | `static_only`                           | A class whose members are all static (a container class)                          |
        | `constructor_only_members`              | A private field or parameter property used only in the constructor                 |
        | `static_dispatch`                       | `Sub.m()` where `m` is a static method declared by a base of `Sub` only (index)    |
        | `static_this`                           | `this` in a static method, accessor, property initialiser or static block          |
        | `new_without_arguments`                 | `new Foo` without parentheses                                                      |
        | `useless_constructor`                   | An empty constructor, or one that only calls `super` with its own parameters       |
        | `readonly_candidates`                   | A property never written outside its initialisation (private, or of a local class) |
        | `parameter_property_candidates`         | `this.x = param;` in the constructor for a field declared without initialiser      |
        | `optional_parameter_property_undefined` | An optional parameter property of an exported class without `undefined` in type  |
        | `field_initializer_candidates`          | `this.x = <constant>;` in the constructor for a field without initialiser          |
        | `initializer_reads_parameter_property`  | A field initialiser that reads a parameter property                                |
        | `deleted_properties`                    | `delete this.x`, or an optional field without initialiser                          |
        | `bracket_visibility_bypass`             | `x['name']` where `name` is private or protected in a project class (index)        |
        | `pure_getters`                          | A getter that writes a member or a non-local variable                              |
        | `trivial_accessors`                     | A getter `return this.x;` paired with a setter `this.x = v;`                       |
        | `define_property_accessors`             | `Object.defineProperty` with a `get` or `set` descriptor                           |
        | `public_modifier`                       | `public` on a member, or on a parameter property that is also `readonly`           |
        | `prototype_manipulation`                | Assignments to `X.prototype...`, `Object.setPrototypeOf`, mixins into prototypes   |
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "classes".
    """

    kind = "classes"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="static_only", choices=CLASS_CHECKS, description="What to report."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def required_layer(self, check: Any) -> Layer:
        """
            PROJECT for the checks that read the module index, else SYNTAX.

            Parameters
            ----------
            check : Any
                The check definition.

            Returns
            ----------
            Layer
                The layer.
        """
        written: Any = check.parameters.get("check")
        value: Any = getattr(written, "value", None) if written is not None else "static_only"
        if written is not None and getattr(written, "reference", None) is not None:
            return Layer.PROJECT
        return Layer.PROJECT if value in PROJECT_CHECKS else Layer.SYNTAX

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the class check the `check` parameter names, file by file.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = str(run.parameters.get("check", "static_only"))
        handler: Callable[..., Iterator[Finding]] = getattr(self, "_" + check)
        view: Any = project_view(run)
        for source, unit in ts_units(run):
            yield from handler(source.path, unit, view)

    # -- one method per check ------------------------------------------------

    @staticmethod
    def _static_only(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Container classes: every member static, no constructor, no base, no decorator.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            members: list[TsNode] = [member for member in class_members(node) if member.kind != "index_signature"]
            if not members or node.fields.get("heritage") or node.fields.get("decorators") or node.fields.get("abstract"):
                continue
            if all(member.kind == "static_block" or member.fields.get("static") for member in members):
                yield node_finding(path, name_node(node), name=node.name or "class",
                                   data={"detail": f"class '{node.name or 'class'}' only holds static members; export them as functions and constants"})

    @staticmethod
    def _constructor_only_members(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Private fields and parameter properties used only inside the constructor.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None:
                continue
            candidates: list[tuple[str, TsNode, bool]] = []
            for member in class_members(node):
                if member.kind == "property_declaration" and not member.fields.get("static") and member.name \
                        and (member.fields.get("visibility") == "private" or member.fields.get("private_name")):
                    candidates.append((member.name, member, False))
            for parameter in _parameters(constructor):
                if "private" in parameter.fields.get("property_modifiers", ()) and parameter.name:
                    candidates.append((parameter.name, parameter, True))
            if not candidates:
                continue
            uses: dict[str, list[TsNode]] = {}
            for access in node.descendants("member_access"):
                member_name: str | None = _this_member(access)
                if member_name is not None:
                    uses.setdefault(member_name, []).append(access)
            for name, member, is_parameter in candidates:
                found: list[TsNode] = uses.get(name, [])
                if not found and not is_parameter:
                    continue
                if all(_inside(use, constructor) for use in found):
                    yield node_finding(path, name_node(member), name=name,
                                       data={"detail": f"'{name}' is only used in the constructor; make it a local variable or a plain parameter"})

    @staticmethod
    def _static_dispatch(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Static methods called on a class that only inherits them (project classes of the index).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        index: Any = view.index(LANGUAGE)
        if index is None:
            return
        model: ScopeModel = scopes(unit)
        for call in unit.nodes("call"):
            callee: Any = call.fields.get("callee")
            if not isinstance(callee, TsNode) or callee.kind != "member_access":
                continue
            head: Any = callee.fields.get("object")
            member: Any = callee.fields.get("member")
            if not isinstance(head, TsNode) or head.kind != "identifier" or not isinstance(member, str):
                continue
            bound: Binding | None = model.binding_of(head)
            if bound is None or bound.kind not in ("class", "import"):
                continue
            own: tuple[Any, ...] = index.class_info(head.name or "")
            if not own or any(item.get("kind") != "class" for item in own):
                continue
            if any(_declares_static(item, member) for item in own):
                continue
            owners: list[str] = [item.get("name", "") for item in index.base_chain(head.name or "")
                                 if item not in own and _declares_static(item, member)]
            if owners:
                yield node_finding(path, callee, name=f"{head.name}.{member}",
                                   data={"detail": f"static method '{member}' is declared by '{owners[0]}'; call it on '{owners[0]}', not on '{head.name}'",
                                         "owner": owners[0]})

    @staticmethod
    def _static_this(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `this` in a static context.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        model: ScopeModel = scopes(unit)
        detail: str = "'this' in a static context; name the class instead"
        for node in unit.nodes(*CLASS_KINDS):
            statics: list[TsNode] = []
            for member in class_members(node):
                if member.kind == "static_block" or (member.kind in ("method_declaration", "accessor") and member.fields.get("static")):
                    for use in model.this_uses(member):
                        yield node_finding(path, use, name="this", data={"detail": detail})
                elif member.kind == "property_declaration" and member.fields.get("static") and member.fields.get("initializer") is not None:
                    statics.append(member)
            if statics:
                for use in model.this_uses(node):
                    if any(_inside(use, member) for member in statics):
                        yield node_finding(path, use, name="this", data={"detail": detail})

    @staticmethod
    def _new_without_arguments(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `new Foo` without parentheses.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes("new_expression"):
            if not node.fields.get("has_arguments", True):
                name: str = node.name or "class"
                yield node_finding(path, node, name=name, data={"detail": f"write 'new {name}()' with parentheses"})

    @staticmethod
    def _useless_constructor(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Constructors that are empty or only pass their parameters to `super`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None or constructor.fields.get("visibility", "none") != "none" or constructor.fields.get("decorators"):
                continue
            parameters: list[TsNode] = _parameters(constructor)
            if any(item.fields.get("property_modifiers") or any(child.kind == "decorator" for child in item.children) for item in parameters):
                continue
            statements: list[TsNode] = _body_statements(constructor)
            if statements and not (len(statements) == 1 and _passes_to_super(statements[0], parameters)):
                continue
            yield node_finding(path, constructor, name="constructor",
                               data={"detail": "this constructor is not needed: the default constructor does the same"})

    @staticmethod
    def _readonly_candidates(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Properties never written outside their initialisation (constructor, or static blocks for static fields):
            private members of any class, every member of a class that is not exported.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        writes: Mapping[str, tuple[TsNode, ...]] = member_writes(unit)
        for node in unit.nodes(*CLASS_KINDS):
            exported: bool = is_exported_class(node)
            constructor: TsNode | None = _constructor(node)
            static_blocks: list[TsNode] = [member for member in class_members(node) if member.kind == "static_block"]
            candidates: list[tuple[TsNode, bool]] = []
            for member in class_members(node):
                if member.kind != "property_declaration" or not member.name or member.fields.get("computed_name"):
                    continue
                if any(member.fields.get(flag) for flag in ("readonly", "declare", "abstract", "accessor")):
                    continue
                candidates.append((member, bool(member.fields.get("static"))))
            if constructor is not None:
                candidates.extend((parameter, False) for parameter in _parameters(constructor)
                                  if parameter.fields.get("property_modifiers") and "readonly" not in parameter.fields["property_modifiers"])
            for member, static in candidates:
                private: bool = member.fields.get("visibility") == "private" or bool(member.fields.get("private_name")) \
                    or "private" in member.fields.get("property_modifiers", ())
                if exported and not private:
                    continue
                allowed: list[TsNode] = static_blocks if static else ([constructor] if constructor is not None else [])
                name: str = member.name or ""
                if all(any(_inside(write, owner) for owner in allowed) for write in writes.get(name, ())):
                    yield node_finding(path, name_node(member), name=name,
                                       data={"detail": f"'{name}' is never reassigned after initialisation; mark it readonly"})

    @staticmethod
    def _parameter_property_candidates(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `this.x = param;` at the top of a constructor for a field declared without initialiser.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        model: ScopeModel = scopes(unit)
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None:
                continue
            fields: set[str] = {member.name for member in class_members(node) if member.kind == "property_declaration" and member.name
                                and not member.fields.get("static") and member.fields.get("initializer") is None}
            plain: set[str] = {item.name for item in _parameters(constructor) if item.name and not item.fields.get("property_modifiers")}
            for statement in _body_statements(constructor):
                assignment: TsNode | None = _assignment_of(statement)
                if assignment is None:
                    continue
                field: str | None = _this_member(assignment.fields.get("left"))
                value: Any = unwrap(assignment.fields.get("right"))
                if field not in fields or not isinstance(value, TsNode) or value.kind != "identifier" or value.name not in plain:
                    continue
                bound: Binding | None = model.binding_of(value)
                if bound is not None and bound.kind == "parameter" and not model.is_reassigned(bound):
                    yield node_finding(path, statement, name=field,
                                       data={"detail": f"'{field}' only copies the parameter '{value.name}'; use a parameter property"})

    @staticmethod
    def _optional_parameter_property_undefined(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Optional parameter properties of exported classes whose type does not spell `|undefined`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None or not is_exported_class(node):
                continue
            for parameter in _parameters(constructor):
                type_node: Any = parameter.fields.get("type")
                if not parameter.fields.get("property_modifiers") or not parameter.fields.get("optional") or not isinstance(type_node, TsNode):
                    continue
                if not _has_undefined(type_node):
                    yield node_finding(path, name_node(parameter), name=parameter.name or "parameter",
                                       data={"detail": f"optional parameter property '{parameter.name}' of an exported class: add '|undefined' to its type"})

    @staticmethod
    def _field_initializer_candidates(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `this.x = <constant>;` at the top of a constructor for a field declared without initialiser.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None:
                continue
            fields: set[str] = {member.name for member in class_members(node) if member.kind == "property_declaration" and member.name
                                and not member.fields.get("static") and member.fields.get("initializer") is None}
            for statement in _body_statements(constructor):
                assignment: TsNode | None = _assignment_of(statement)
                if assignment is None:
                    continue
                field: str | None = _this_member(assignment.fields.get("left"))
                if field in fields and _constant(assignment.fields.get("right")):
                    yield node_finding(path, statement, name=field,
                                       data={"detail": f"'{field}' gets a constant value; initialise it where it is declared"})

    @staticmethod
    def _initializer_reads_parameter_property(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Field initialisers that read a parameter property.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            constructor: TsNode | None = _constructor(node)
            if constructor is None:
                continue
            properties: set[str] = {item.name for item in _parameters(constructor) if item.name and item.fields.get("property_modifiers")}
            if not properties:
                continue
            for member in class_members(node):
                value: Any = member.fields.get("initializer") if member.kind == "property_declaration" and not member.fields.get("static") else None
                if not isinstance(value, TsNode):
                    continue
                for access in value.walk():
                    name: str | None = _this_member(access) if access.kind == "member_access" else None
                    if name in properties:
                        yield node_finding(path, access, name=name,
                                           data={"detail": f"the initialiser of '{member.name}' reads the parameter property '{name}'; "
                                                           "set it in the constructor"})

    @staticmethod
    def _deleted_properties(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Changes of the shape of instances: `delete this.x`, and optional fields without initialiser (to be
            initialised to `undefined`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        found: list[tuple[int, Finding]] = []
        for node in unit.nodes("delete"):
            argument: Any = unwrap(node.fields.get("argument"))
            if isinstance(argument, TsNode) and argument.kind in ("member_access", "element_access") \
                    and isinstance(argument.fields.get("object"), TsNode) and argument.fields["object"].kind == "this":
                found.append((node.start_offset, node_finding(path, node, name=argument.fields.get("member") or "property",
                                                              data={"detail": "do not delete properties of an instance; keep its shape stable"})))
        for node in unit.nodes(*CLASS_KINDS):
            for member in class_members(node):
                if member.kind == "property_declaration" and member.fields.get("optional") and member.fields.get("initializer") is None \
                        and not any(member.fields.get(flag) for flag in ("declare", "abstract", "static")) and member.name:
                    found.append((member.start_offset, node_finding(path, name_node(member), name=member.name,
                                                                    data={"detail": f"optional field '{member.name}' is added later; "
                                                                                    "initialise it to undefined"})))
        for _, finding in sorted(found, key=lambda item: item[0]):
            yield finding

    @staticmethod
    def _bracket_visibility_bypass(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `x['name']` outside the class where `name` is private or protected in a project class.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        hidden: Mapping[str, frozenset[str]] = _hidden_members(view)
        if not hidden:
            return
        for node in unit.nodes("element_access"):
            key: Any = node.fields.get("index")
            if not isinstance(key, TsNode) or key.kind != "string" or key.first is None:
                continue
            name: Any = key.first.value
            owners: frozenset[str] = hidden.get(name, frozenset()) if isinstance(name, str) else frozenset()
            if not owners:
                continue
            enclosing: TsNode | None = node.nearest(*CLASS_KINDS)
            if enclosing is not None and enclosing.name in owners:
                continue
            yield node_finding(path, node, name=name,
                               data={"detail": f"'{name}' is not public in '{sorted(owners)[0]}'; do not bypass its visibility with brackets"})

    @staticmethod
    def _pure_getters(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Getters that write members or variables declared outside them.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        model: ScopeModel = scopes(unit)
        for getter in unit.nodes("accessor"):
            body: Any = getter.fields.get("body")
            if getter.fields.get("kind") != "get" or not isinstance(body, TsNode):
                continue
            for node in body.walk():
                target: Any = None
                if node.kind == "assignment":
                    target = node.fields.get("left")
                elif node.kind in ("update", "delete"):
                    target = node.fields.get("argument")
                target = unwrap(target)
                if not isinstance(target, TsNode) or _nested_function(node, getter):
                    continue
                if target.kind == "identifier":
                    bound: Binding | None = model.binding_of(target)
                    if bound is not None and _inside(bound.node, getter):
                        continue
                elif target.kind not in ("member_access", "element_access"):
                    continue
                yield node_finding(path, node, name=getter.name or "get",
                                   data={"detail": f"getter '{getter.name}' has a side effect; getters must be pure"})

    @staticmethod
    def _trivial_accessors(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            A getter that only returns `this.x` paired with a setter that only assigns `this.x`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        for node in unit.nodes(*CLASS_KINDS):
            getters: dict[tuple[str, bool], tuple[TsNode, str]] = {}
            setters: dict[tuple[str, bool], str] = {}
            for member in class_members(node):
                if member.kind != "accessor" or not member.name:
                    continue
                key: tuple[str, bool] = (member.name, bool(member.fields.get("static")))
                statements: list[TsNode] = _body_statements(member)
                if len(statements) != 1:
                    continue
                statement: TsNode = statements[0]
                if member.fields.get("kind") == "get" and statement.kind == "return":
                    field: str | None = _this_member(statement.fields.get("argument"))
                    if field is not None:
                        getters[key] = (member, field)
                elif member.fields.get("kind") == "set":
                    assignment: TsNode | None = _assignment_of(statement)
                    parameters: list[TsNode] = _parameters(member)
                    value: Any = unwrap(assignment.fields.get("right")) if assignment is not None else None
                    field = _this_member(assignment.fields.get("left")) if assignment is not None else None
                    if field is not None and len(parameters) == 1 and isinstance(value, TsNode) and value.kind == "identifier" \
                            and value.name == parameters[0].name:
                        setters[key] = field
            for key, (getter, field) in getters.items():
                if setters.get(key) == field and field != key[0]:
                    yield node_finding(path, name_node(getter), name=key[0],
                                       data={"detail": f"accessors '{key[0]}' only pass '{field}' through; make the property public instead"})

    @staticmethod
    def _define_property_accessors(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `Object.defineProperty` (and the like) with a `get` or `set` descriptor.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        model: ScopeModel = scopes(unit)
        for call in unit.nodes("call"):
            name: Any = call.fields.get("name")
            position: int | None = DEFINE_PROPERTY_CALLS.get(name) if isinstance(name, str) else None
            callee: Any = call.fields.get("callee")
            if position is None or not isinstance(callee, TsNode) or callee.kind != "member_access":
                continue
            head: Any = callee.fields.get("object")
            if not isinstance(head, TsNode) or model.is_shadowed(head.name or "", head):
                continue
            arguments: list[Any] = list(call.fields.get("arguments", ()))
            descriptors: list[Any] = []
            if position >= 0 and len(arguments) > position:
                descriptors.append(unwrap(arguments[position]))
            elif position < 0 and len(arguments) > 1 and isinstance(unwrap(arguments[1]), TsNode) and unwrap(arguments[1]).kind == "object_literal":
                descriptors.extend(unwrap(item.fields.get("value")) for item in unwrap(arguments[1]).children if item.kind == "property_assignment")
            if any(_has_accessor_key(item) for item in descriptors):
                yield node_finding(path, call, name=name, data={"detail": f"do not define accessors with {name}; declare a get or set accessor"})

    @staticmethod
    def _public_modifier(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            `public` on members and constructors, and on parameter properties that are also `readonly`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        found: list[tuple[int, Finding]] = []
        for node in unit.nodes(*CLASS_KINDS):
            for member in class_members(node):
                if member.fields.get("visibility") == "public":
                    token: Any = _modifier_token(unit, member, "public")
                    if token is not None:
                        found.append((token.offset, token_finding(path, token, name=member.name or member.kind, node_key=id(member),
                                                                  data={"detail": "members are public by default; remove 'public'"})))
                if member.kind == "constructor":
                    for parameter in _parameters(member):
                        modifiers: Any = parameter.fields.get("property_modifiers", ())
                        if "public" in modifiers and "readonly" in modifiers:
                            token = _modifier_token(unit, parameter, "public")
                            if token is not None:
                                found.append((token.offset, token_finding(path, token, name=parameter.name or "parameter", node_key=id(parameter),
                                                                          data={"detail": "a readonly parameter property needs no 'public'"})))
        for _, finding in sorted(found, key=lambda item: item[0]):
            yield finding

    @staticmethod
    def _prototype_manipulation(path: str, unit: TypeScriptUnit, view: Any) -> Iterator[Finding]:
        """
            Direct prototype manipulation of classes that are not built-in (built-ins are TSGOOGLE-X14).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        model: ScopeModel = scopes(unit)
        detail: str = "do not manipulate prototypes directly; use class syntax"
        for node in unit.nodes("assignment", "call"):
            if node.kind == "assignment":
                left: Any = unwrap(node.fields.get("left"))
                root: str | None = _prototype_root(left)
                if root is not None and not _builtin_root(model, left, root):
                    yield node_finding(path, left, name=left.name or root, data={"detail": detail})
                continue
            name: Any = node.fields.get("name")
            arguments: list[Any] = list(node.fields.get("arguments", ()))
            if name not in PROTOTYPE_CALLS or not arguments:
                continue
            first: Any = unwrap(arguments[0])
            if name == "Object.assign":
                root = _prototype_root(first)
                if root is None or _builtin_root(model, first, root):
                    continue
            elif not isinstance(first, TsNode):
                continue
            yield node_finding(path, node, name=name, data={"detail": detail})


def _passes_to_super(statement: TsNode, parameters: list[TsNode]) -> bool:
    """
        Whether a statement is exactly `super(<the parameters, in order>)`.

        Parameters
        ----------
        statement : TsNode
            The statement.
        parameters : list[TsNode]
            Parameters of the constructor.

        Returns
        ----------
        bool
            True for a pure delegation.
    """
    if statement.kind != "expression_statement":
        return False
    call: Any = statement.fields.get("expression")
    if not isinstance(call, TsNode) or call.kind != "call" or not isinstance(call.fields.get("callee"), TsNode) or call.fields["callee"].kind != "super":
        return False
    arguments: list[Any] = list(call.fields.get("arguments", ()))
    if len(arguments) != len(parameters):
        return False
    for argument, parameter in zip(arguments, parameters):
        if parameter.fields.get("rest"):
            if not isinstance(argument, TsNode) or argument.kind != "spread":
                return False
            argument = argument.fields.get("argument")
        if not isinstance(argument, TsNode) or argument.kind != "identifier" or argument.name != parameter.name or parameter.name is None:
            return False
    return True


def _has_undefined(type_node: TsNode) -> bool:
    """
        Whether a type spells `undefined` at its top level (alone or in a union).

        Parameters
        ----------
        type_node : TsNode
            The type.

        Returns
        ----------
        bool
            True when `undefined` is part of it.
    """
    items: list[TsNode] = list(type_node.children) if type_node.kind == "union_type" else [type_node]
    return any(item.kind == "keyword_type" and item.fields.get("keyword") == "undefined" for item in items)


def _constant(value: Any) -> bool:
    """
        Whether an initial value depends on nothing: a literal, `[]`, `{}`, a template without substitution, or
        `new X()` without arguments.

        Parameters
        ----------
        value : Any
            The expression.

        Returns
        ----------
        bool
            True for a constant.
    """
    node: Any = unwrap(value)
    if not isinstance(node, TsNode):
        return False
    if node.kind in CONSTANT_KINDS:
        return True
    if node.kind in ("array_literal", "object_literal"):
        return not any(child.kind not in COMMENT_KINDS for child in node.children)
    if node.kind == "template_literal":
        return node.first is node.last
    if node.kind == "new_expression":
        callee: Any = node.fields.get("callee")
        return not node.fields.get("arguments") and isinstance(callee, TsNode) and callee.kind == "identifier"
    return False


def _nested_function(node: TsNode, owner: TsNode) -> bool:
    """
        Whether a node is inside a function nested in another one.

        Parameters
        ----------
        node : TsNode
            The node.
        owner : TsNode
            The outer function.

        Returns
        ----------
        bool
            True inside a nested function.
    """
    current: TsNode | None = node.parent
    while current is not None and current is not owner:
        if current.kind in FUNCTION_LIKE_KINDS:
            return True
        current = current.parent
    return False


def _has_accessor_key(descriptor: Any) -> bool:
    """
        Whether an object literal has a `get` or `set` key.

        Parameters
        ----------
        descriptor : Any
            The descriptor expression.

        Returns
        ----------
        bool
            True for an accessor descriptor.
    """
    if not isinstance(descriptor, TsNode) or descriptor.kind != "object_literal":
        return False
    return any(item.kind in ("property_assignment", "accessor") and item.name in ("get", "set") for item in descriptor.children)


def _prototype_root(node: Any) -> str | None:
    """
        Root name of a `X.prototype` or `X.prototype.y` access.

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        str | None
            `X`, or None for anything else.
    """
    if not isinstance(node, TsNode) or node.kind != "member_access":
        return None
    name: Any = node.name
    if not isinstance(name, str):
        return None
    parts: list[str] = name.split(".")
    if "prototype" not in parts[1:]:
        return None
    return parts[0]


def _builtin_root(model: ScopeModel, node: TsNode, root: str) -> bool:
    """
        Whether the root of a member chain is an unshadowed built-in (`Array.prototype.x`).

        Parameters
        ----------
        model : ScopeModel
            Scope model.
        node : TsNode
            The member access.
        root : str
            The root name.

        Returns
        ----------
        bool
            True for a built-in.
    """
    return is_builtin(root) and not model.is_shadowed(root, node)


def _declares_static(entry: Mapping[str, Any], member: str) -> bool:
    """
        Whether a class of the index declares a static member.

        Parameters
        ----------
        entry : Mapping[str, Any]
            Class facts.
        member : str
            The member name.

        Returns
        ----------
        bool
            True when declared static.
    """
    return any(item.get("name") == member and item.get("static") for item in entry.get("members", ()))


# ---------------------------------------------------------------------------
# typescript:decorators
# ---------------------------------------------------------------------------

class Decorators(Primitive):
    """
        Only framework decorators (TSGOOGLE-X5): a decorator whose name is declared in the file, imported from a
        project file or a package outside `allow_packages`, or not imported at all. Heuristic: what a package
        exports is not known.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "decorators".
    """

    kind = "decorators"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("allow_packages", ArgumentType.LIST, default=DEFAULT_DECORATOR_PACKAGES, description="Module globs of the allowed decorators."),
    )
    data_keys = frozenset({"origin"})
    default_message = "{code}: decorator '{name}' ({origin}) is not a framework decorator"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the decorators that do not come from an allowed package.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        allowed: tuple[str, ...] = tuple(run.parameters.get("allow_packages", DEFAULT_DECORATOR_PACKAGES))
        for source, unit in ts_units(run):
            model: ScopeModel = scopes(unit)
            for decorator in unit.nodes("decorator"):
                head: TsNode | None = _decorator_head(decorator)
                if head is None:
                    continue
                origin: str = _decorator_origin(model, head)
                if origin.startswith("module ") and any(fnmatch.fnmatchcase(origin[7:], pattern) for pattern in allowed):
                    continue
                yield node_finding(path=source.path, node=decorator, name=head.name or "decorator", data={"origin": origin})


def _decorator_head(decorator: TsNode) -> TsNode | None:
    """
        The identifier a decorator is named by (`@a.b(...)` -> `a`).

        Parameters
        ----------
        decorator : TsNode
            The decorator.

        Returns
        ----------
        TsNode | None
            The head identifier, or None.
    """
    node: Any = decorator.fields.get("expression")
    while isinstance(node, TsNode):
        if node.kind == "identifier":
            return node
        if node.kind == "call":
            node = node.fields.get("callee")
        elif node.kind == "member_access":
            node = node.fields.get("object")
        elif node.kind == "parenthesized":
            node = unwrap(node)
        else:
            return None
    return None


def _decorator_origin(model: ScopeModel, head: TsNode) -> str:
    """
        Where a decorator name comes from: `module <specifier>` for an import, `declared in this file`, or `global`.

        Parameters
        ----------
        model : ScopeModel
            Scope model.
        head : TsNode
            The head identifier.

        Returns
        ----------
        str
            The origin.
    """
    bound: Binding | None = model.binding_of(head)
    if bound is None:
        return "global"
    if bound.kind == "import":
        node: TsNode | None = bound.declaration
        while node is not None and node.kind not in ("import_declaration", "import_equals"):
            node = node.parent
        module: Any = node.fields.get("module") if node is not None else None
        return f"module {module}" if isinstance(module, str) else "import"
    return "declared in this file"


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (Classes(), Decorators())
