"""
    Declaration and destructuring primitives (plan 27, section 7.4): variable declarations, destructuring, object keys,
    declaration order, boolean properties, spread. The small helpers at the top (units of a run, names of nodes,
    statement lists, ambient tests) are shared with the class and module families.
"""
from collections.abc import Iterator, Mapping
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, node_finding, project_view, token_finding
from jccs_typescript.constants import DECLARATION_KIND, LANGUAGES
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit


__all__ = [
    "PRIMITIVES",
    "BooleanProperties",
    "COMMENT_KINDS",
    "DeclarationOrder",
    "Declarations",
    "Destructuring",
    "ObjectKeys",
    "Spread",
    "declared_identifiers",
    "is_ambient",
    "is_symbol_key",
    "key_node",
    "name_node",
    "statement_lists",
    "statements_of",
    "ts_units",
    "unwrap",
]


# Node kinds of comments and directives placed in the tree: never statements.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Wrapper expression kinds whose operand is the value that matters (`(x)`, `x as T`, `x!`, `x satisfies T`).
WRAPPER_KINDS: frozenset[str] = frozenset({"parenthesized", "as_expression", "satisfies_expression", "non_null", "type_assertion"})

# Literal kinds of primitive values (a template literal included).
PRIMITIVE_KINDS: frozenset[str] = frozenset({"string", "number", "bigint", "boolean", "null", "template_literal"})

# Values of the `check` parameter of `typescript:declarations`.
DECLARATION_CHECKS: tuple[str, ...] = ("var", "prefer_const", "use_before_declaration", "one_per_statement")

# Values of the `check` parameter of `typescript:destructuring`.
DESTRUCTURING_CHECKS: tuple[str, ...] = ("array_holes", "export", "array_parameter_default", "object_parameter_default", "parameter_depth",
                                         "parameter_shorthand")

# Values of the `check` parameter of `typescript:object_keys`.
OBJECT_KEY_CHECKS: tuple[str, ...] = ("mixed_quoting", "computed_non_symbol", "class_member_names")

# Categories of spread operands `typescript:spread` forbids in object literals.
SPREAD_CATEGORIES: tuple[str, ...] = ("array_literal", "new_expression", "this", "function", "primitive")

# Binding kinds that `use_before_declaration` checks (variables only: functions and classes are not variables).
VARIABLE_BINDING_KINDS: frozenset[str] = frozenset({"var", "let", "const"})

# Class member kinds that have a name (`typescript:object_keys` class_member_names).
NAMED_MEMBER_KINDS: frozenset[str] = frozenset({"property_declaration", "method_declaration", "accessor"})

# Member kinds of an object literal whose key is checked.
OBJECT_MEMBER_KINDS: frozenset[str] = frozenset({"property_assignment", "accessor"})

# Calls whose result is a symbol (`Symbol()`, `Symbol.for()`).
SYMBOL_CALLS: frozenset[str] = frozenset({"Symbol", "Symbol.for"})


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def ts_units(run: CheckRun) -> Iterator[tuple[SourceFile, TypeScriptUnit]]:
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
    view: Any = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, TypeScriptUnit):
            yield source, unit


def unwrap(node: Any) -> Any:
    """
        The operand under parentheses, `as`, `satisfies` and `!` wrappers.

        Parameters
        ----------
        node : Any
            An expression node (or None).

        Returns
        ----------
        Any
            The innermost operand (the node itself when it is no wrapper).
    """
    current: Any = node
    while isinstance(current, TsNode) and current.kind in WRAPPER_KINDS:
        inner: Any = current.fields.get("expression")
        if not isinstance(inner, TsNode):
            inner = next((child for child in current.children if child.kind not in COMMENT_KINDS), None)
        if inner is None:
            break
        current = inner
    return current


def name_node(node: TsNode) -> TsNode:
    """
        The identifier that names a declaration (its first identifier child with the declaration's name), else the
        node itself.

        Parameters
        ----------
        node : TsNode
            A declaration.

        Returns
        ----------
        TsNode
            The node to report at.
    """
    name: str | None = node.name
    for child in node.children:
        if child.kind == "identifier" and (name is None or child.name == name):
            return child
    return node


def key_node(member: TsNode) -> TsNode | None:
    """
        The key of a class member or of an object literal member: its first child that is not a decorator.

        Parameters
        ----------
        member : TsNode
            The member.

        Returns
        ----------
        TsNode | None
            The key node (identifier, string, number, computed expression), or None.
    """
    for child in member.children:
        if child.kind not in ("decorator", *COMMENT_KINDS):
            return child
    return None


def is_ambient(unit: TypeScriptUnit, node: TsNode) -> bool:
    """
        Whether a declaration is ambient: in a declaration file, marked `ambient`, or inside an ambient namespace.

        Parameters
        ----------
        unit : TypeScriptUnit
            Unit of the node.
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True for an ambient declaration.
    """
    if unit.kind == DECLARATION_KIND:
        return True
    current: TsNode | None = node
    while current is not None:
        if current.fields.get("ambient") or current.fields.get("declare"):
            return True
        current = current.parent
    return False


def statements_of(container: TsNode) -> Iterator[TsNode]:
    """
        Statements of a statement list (the `file` node or a block), comments skipped.

        Parameters
        ----------
        container : TsNode
            The list owner.

        Returns
        ----------
        Iterator[TsNode]
            The statements, in source order.
    """
    for child in container.children:
        if child.kind not in COMMENT_KINDS:
            yield child


def statement_lists(unit: TypeScriptUnit) -> list[TsNode]:
    """
        Module-level statement lists of a unit: the file and the bodies of its namespaces and ambient modules.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[TsNode]
            The list owners, the file first.
    """
    lists: list[TsNode] = [unit.tree]
    for namespace in unit.nodes("namespace_declaration"):
        body: Any = namespace.fields.get("body")
        if isinstance(body, TsNode):
            lists.append(body)
    return lists


def declared_identifiers(model: ScopeModel, binding: Any) -> list[tuple[TsNode, Binding]]:
    """
        Identifiers a binding target declares (a name, or every name of a destructuring pattern), with their bindings.
        Keys, defaults and computed names of the pattern are skipped: only identifiers that name their binding count.

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        binding : Any
            The `binding` field of a declarator or a parameter (identifier or binding pattern).

        Returns
        ----------
        list[tuple[TsNode, Binding]]
            (identifier, binding) pairs, in source order.
    """
    if not isinstance(binding, TsNode):
        return []
    found: list[tuple[TsNode, Binding]] = []
    for node in binding.walk():
        if node.kind != "identifier":
            continue
        bound: Binding | None = model.binding_of(node)
        if bound is not None and bound.node is node:
            found.append((node, bound))
    return found


def is_symbol_key(model: ScopeModel, key: Any) -> bool:
    """
        Whether a computed key is a symbol: `Symbol.x` with an unshadowed `Symbol`, or a name bound to `Symbol()` or
        `Symbol.for()` in the file.

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        key : Any
            The computed key expression.

        Returns
        ----------
        bool
            True for a known symbol.
    """
    key = unwrap(key)
    if not isinstance(key, TsNode):
        return False
    if key.kind == "member_access":
        head: Any = key.fields.get("object")
        return isinstance(head, TsNode) and head.kind == "identifier" and head.name == "Symbol" and not model.is_shadowed("Symbol", head)
    if key.kind == "identifier":
        bound: Binding | None = model.binding_of(key)
        if bound is None or bound.declaration.kind != "variable_declarator":
            return False
        value: Any = unwrap(bound.declaration.fields.get("initializer"))
        return isinstance(value, TsNode) and value.kind == "call" and value.fields.get("name") in SYMBOL_CALLS
    return False


def _check(run: CheckRun, default: str) -> str:
    """
        The `check` parameter of a run.

        Parameters
        ----------
        run : CheckRun
            The run.
        default : str
            Value when unset.

        Returns
        ----------
        str
            The check.
    """
    return str(run.parameters.get("check", default))


# ---------------------------------------------------------------------------
# typescript:declarations
# ---------------------------------------------------------------------------

class Declarations(Primitive):
    """
        Variable declarations (TSGOOGLE-V1 to V4, TSCORE-S7). `check`:
        - `var`: a `var` declaration (for headers included; ambient `declare var` excluded);
        - `prefer_const`: a `let` declarator whose names all have a value and are never written later;
        - `use_before_declaration`: a variable read or written before its declaration, in the same function;
        - `one_per_statement`: a declaration statement with several declarators (`exempt_for_initializer` skips the
          initialiser of a `for` loop).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "declarations".
    """

    kind = "declarations"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="var", choices=DECLARATION_CHECKS, description="What to report."),
        ArgumentSpec("exempt_for_initializer", ArgumentType.BOOL, default=False,
                     description="one_per_statement: allow several declarators in the initialiser of a for loop."),
    )
    data_keys = frozenset({"keyword"})
    default_message = "{code}: declaration '{name}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the declarations the `check` parameter asks for.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "var")
        exempt: bool = bool(run.parameters.get("exempt_for_initializer", False))
        for source, unit in ts_units(run):
            if check == "use_before_declaration":
                yield from self._before_declaration(source.path, unit)
                continue
            model: ScopeModel | None = scopes(unit) if check == "prefer_const" else None
            for statement in unit.nodes("variable_statement"):
                keyword: Any = statement.fields.get("keyword")
                declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
                if check == "var":
                    if keyword == "var" and statement.first is not None and not is_ambient(unit, statement):
                        yield token_finding(source.path, statement.first, name="var", node_key=id(statement), data={"keyword": "var"})
                elif check == "one_per_statement":
                    if len(declarators) > 1 and not (exempt and statement.parent is not None and statement.parent.kind == "for_statement"):
                        yield node_finding(source.path, statement, name=str(keyword), value=len(declarators), data={"keyword": str(keyword)})
                elif keyword == "let" and model is not None and not is_ambient(unit, statement):
                    for declarator in declarators:
                        if self._const_candidate(model, statement, declarator):
                            target: TsNode = name_node(declarator) if declarator.name else declarator
                            yield node_finding(source.path, target, name=declarator.name or "pattern", data={"keyword": "let"})

    @staticmethod
    def _const_candidate(model: ScopeModel, statement: TsNode, declarator: TsNode) -> bool:
        """
            Whether a `let` declarator could be `const`: every name it declares has a value (an initialiser, or the head
            of a `for...in` / `for...of` loop) and is never written afterwards. Names a namespace exports are skipped:
            other code may write them through the namespace (`NS.x = 1`).

            Parameters
            ----------
            model : ScopeModel
                Scope model of the unit.
            statement : TsNode
                The `variable_statement`.
            declarator : TsNode
                The declarator.

            Returns
            ----------
            bool
                True for a candidate.
        """
        head: bool = statement.parent is not None and statement.parent.kind in ("for_in_statement", "for_of_statement") \
            and statement.parent.fields.get("left") is statement
        if declarator.fields.get("initializer") is None and not head:
            return False
        names: list[tuple[TsNode, Binding]] = declared_identifiers(model, declarator.fields.get("binding"))
        if any(binding.exported and binding.scope.kind == "namespace" for _, binding in names):
            return False
        return bool(names) and not any(model.is_reassigned(binding) for _, binding in names)

    @staticmethod
    def _before_declaration(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Variables used before their declaration in the same function (a use inside a nested function may run
            later and is not reported; type positions are not uses).

            Parameters
            ----------
            path : str
                File of the unit.
            unit : TypeScriptUnit
                The unit.

            Returns
            ----------
            Iterator[Finding]
                One finding per early use.
        """
        model: ScopeModel = scopes(unit)
        for binding in model.bindings:
            if binding.kind not in VARIABLE_BINDING_KINDS or binding.ambient:
                continue
            start: int = binding.node.start_offset
            boundary: TsNode = binding.scope.node
            for reference in binding.references:
                if reference.in_type or reference.node.start_offset >= start:
                    continue
                current: TsNode | None = reference.node.parent
                nested: bool = False
                while current is not None and current is not boundary:
                    if current.kind in FUNCTION_LIKE_KINDS or current.kind in ("class_declaration", "class_expression"):
                        nested = True
                        break
                    current = current.parent
                if not nested:
                    yield node_finding(path, reference.node, name=binding.name, data={"keyword": binding.kind})


# ---------------------------------------------------------------------------
# typescript:destructuring
# ---------------------------------------------------------------------------

def _empty_literal(node: Any, kind: str) -> bool:
    """
        Whether a node is exactly `[]` (`array_literal`) or `{}` (`object_literal`).

        Parameters
        ----------
        node : Any
            The node.
        kind : str
            `array_literal` or `object_literal`.

        Returns
        ----------
        bool
            True for the empty literal.
    """
    return isinstance(node, TsNode) and node.kind == kind and not any(child.kind not in COMMENT_KINDS for child in node.children)


class Destructuring(Primitive):
    """
        Destructuring (TSGOOGLE-V6 to V8, V15 to V17). `check`:
        - `array_holes`: an element of an array pattern whose name is never used (omit it, leaving a hole);
        - `export`: an exported declaration that destructures;
        - `array_parameter_default` / `object_parameter_default`: a destructured parameter whose default is not
          exactly `[]` / `{}`;
        - `parameter_depth`: a pattern nested in a destructured object parameter;
        - `parameter_shorthand`: a property of a destructured object parameter that is renamed, quoted or computed.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "destructuring".
    """

    kind = "destructuring"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="array_holes", choices=DESTRUCTURING_CHECKS, description="What to report."),
    )
    default_message = "{code}: destructuring '{name}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the destructuring problems the `check` parameter asks for.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "array_holes")
        for source, unit in ts_units(run):
            path: str = source.path
            if check == "array_holes":
                model: ScopeModel = scopes(unit)
                for pattern in unit.nodes("binding_pattern"):
                    if pattern.fields.get("shape") != "array":
                        continue
                    for element in pattern.children:
                        target: Any = element.fields.get("target") if element.kind == "binding_element" else None
                        if not isinstance(target, TsNode) or target.kind != "identifier":
                            continue
                        bound: Binding | None = model.binding_of(target)
                        if bound is not None and bound.node is target and model.is_unused(bound):
                            yield node_finding(path, element, name=target.name)
            elif check == "export":
                for statement in unit.nodes("export_declaration"):
                    declaration: Any = statement.fields.get("declaration")
                    if isinstance(declaration, TsNode) and declaration.kind == "variable_statement":
                        for declarator in declaration.children:
                            binding: Any = declarator.fields.get("binding") if declarator.kind == "variable_declarator" else None
                            if isinstance(binding, TsNode) and binding.kind == "binding_pattern":
                                yield node_finding(path, binding, name=str(binding.fields.get("shape")))
            else:
                yield from self._parameters(path, unit, check)

    @staticmethod
    def _parameters(path: str, unit: TypeScriptUnit, check: str) -> Iterator[Finding]:
        """
            The parameter checks of `Destructuring`.

            Parameters
            ----------
            path : str
                File of the unit.
            unit : TypeScriptUnit
                The unit.
            check : str
                The check.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for parameter in unit.nodes("parameter"):
            pattern: Any = parameter.fields.get("binding")
            if not isinstance(pattern, TsNode) or pattern.kind != "binding_pattern":
                continue
            shape: Any = pattern.fields.get("shape")
            initializer: Any = parameter.fields.get("initializer")
            if check == "array_parameter_default" and shape == "array" and initializer is not None \
                    and not _empty_literal(initializer, "array_literal"):
                yield node_finding(path, initializer, name=parameter.name or "array")
            elif check == "object_parameter_default" and shape == "object" and initializer is not None \
                    and not _empty_literal(initializer, "object_literal"):
                yield node_finding(path, initializer, name=parameter.name or "object")
            elif check == "parameter_depth" and shape == "object":
                for element in pattern.children:
                    for nested in element.children:
                        if nested.kind == "binding_pattern":
                            yield node_finding(path, nested, name=_key_label(element))
            elif check == "parameter_shorthand" and shape == "object":
                for element in pattern.children:
                    if element.kind != "binding_element" or element.fields.get("rest"):
                        continue
                    target: Any = element.fields.get("target")
                    if isinstance(target, TsNode) and target.kind == "binding_pattern":
                        continue
                    if element.fields.get("quoted") or element.fields.get("computed") or not element.fields.get("shorthand", True):
                        yield node_finding(path, element, name=_key_label(element))


def _key_label(element: TsNode) -> str:
    """
        Readable key of a binding element or a member: the identifier, the value of a quoted key, or the text of a
        computed one.

        Parameters
        ----------
        element : TsNode
            The element.

        Returns
        ----------
        str
            The label.
    """
    key: TsNode | None = key_node(element)
    if key is None:
        return element.name or "element"
    if key.kind == "string" and key.first is not None and isinstance(key.first.value, str):
        return key.first.value
    return key.name or _text(key) or element.name or "element"


# ---------------------------------------------------------------------------
# typescript:object_keys
# ---------------------------------------------------------------------------

def _key_style(model: ScopeModel, member: TsNode) -> str | None:
    """
        Style of the key of an object literal member: `quoted`, `unquoted`, `computed` (not a symbol), `symbol`, or
        None for numeric keys and spreads.

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        member : TsNode
            The member.

        Returns
        ----------
        str | None
            The style.
    """
    if member.kind not in OBJECT_MEMBER_KINDS:
        return None
    if member.fields.get("computed"):
        return "symbol" if is_symbol_key(model, key_node(member)) else "computed"
    if member.fields.get("quoted"):
        return "quoted"
    key: TsNode | None = key_node(member)
    if key is not None and key.kind in ("number", "bigint"):
        return None
    return "unquoted"


class ObjectKeys(Primitive):
    """
        Keys of object literals and class members (TSGOOGLE-V13, V14, C23). `check`:
        - `mixed_quoting`: an object literal with quoted and unquoted keys (the keys that differ from the first one
          are reported; computed keys and numbers are not counted);
        - `computed_non_symbol`: a computed key that is not a known symbol in an object literal with unquoted keys
          (computed keys are dict-style);
        - `class_member_names`: a class member named by a quoted or a computed non-symbol key.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "object_keys".
    """

    kind = "object_keys"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="mixed_quoting", choices=OBJECT_KEY_CHECKS, description="What to report."),
    )
    data_keys = frozenset({"style"})
    default_message = "{code}: key '{name}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the keys the `check` parameter asks for.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "mixed_quoting")
        for source, unit in ts_units(run):
            model: ScopeModel = scopes(unit)
            if check == "class_member_names":
                for member in unit.nodes(*NAMED_MEMBER_KINDS):
                    if member.parent is None or member.parent.kind not in ("class_declaration", "class_expression"):
                        continue
                    key: TsNode | None = key_node(member)
                    if member.fields.get("quoted_name") or (member.fields.get("computed_name") and not is_symbol_key(model, key)):
                        style: str = "quoted" if member.fields.get("quoted_name") else "computed"
                        yield node_finding(source.path, key or member, name=member.name or _text(key), data={"style": style})
                continue
            for literal in unit.nodes("object_literal"):
                styles: list[tuple[TsNode, str]] = []
                for member in literal.children:
                    member_style: str | None = _key_style(model, member)
                    if member_style is not None:
                        styles.append((member, member_style))
                kinds: set[str] = {style for _, style in styles}
                if check == "mixed_quoting" and {"quoted", "unquoted"} <= kinds:
                    first: str = next(style for _, style in styles if style in ("quoted", "unquoted"))
                    for member, style in styles:
                        if style in ("quoted", "unquoted") and style != first:
                            key = key_node(member)
                            yield node_finding(source.path, key or member, name=member.name or _text(key), data={"style": style})
                elif check == "computed_non_symbol" and "unquoted" in kinds:
                    for member, style in styles:
                        if style == "computed":
                            key = key_node(member)
                            yield node_finding(source.path, key or member, name=_text(key), data={"style": style})


def _text(node: TsNode | None) -> str:
    """
        Source text of a short node, joined from its significant tokens (for messages).

        Parameters
        ----------
        node : TsNode | None
            The node.

        Returns
        ----------
        str
            The text ("" for None).
    """
    if node is None or node.first is None or node.last is None:
        return ""
    if node.first is node.last:
        return node.first.text
    return node.name or node.kind


# ---------------------------------------------------------------------------
# typescript:declaration_order
# ---------------------------------------------------------------------------

class DeclarationOrder(Primitive):
    """
        Type declarations first (TSCORE-T2): an `interface` or a `type` alias after a statement that is not an import, a
        re-export, a directive or another type declaration, at module level and in each namespace body. `enums`:
        `ignore` (enums are neither types nor code here) or `types` (enums must come first too).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "declaration_order".
    """

    kind = "declaration_order"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("types_first", ArgumentType.BOOL, default=True, description="Report type declarations after code."),
        ArgumentSpec("enums", ArgumentType.ENUM, default="ignore", choices=("ignore", "types"), description="How enums count."),
    )
    default_message = "{code}: type '{name}' is declared after code"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the type declarations that follow code.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        if not run.parameters.get("types_first", True):
            return
        enums: bool = run.parameters.get("enums", "ignore") == "types"
        for source, unit in ts_units(run):
            for container in statement_lists(unit):
                seen_code: bool = False
                for statement in statements_of(container):
                    role: str = self._role(statement, enums)
                    if role == "type" and seen_code:
                        declaration: TsNode = statement.fields.get("declaration") if statement.kind == "export_declaration" else statement
                        yield node_finding(source.path, name_node(declaration), name=declaration.name)
                    elif role == "code":
                        seen_code = True

    @staticmethod
    def _role(statement: TsNode, enums: bool) -> str:
        """
            Role of a module-level statement: `type`, `neutral` (imports, re-exports, directives) or `code`.

            Parameters
            ----------
            statement : TsNode
                The statement.
            enums : bool
                Whether enums are types.

            Returns
            ----------
            str
                The role.
        """
        node: TsNode = statement
        if statement.kind == "export_declaration":
            declaration: Any = statement.fields.get("declaration")
            if not isinstance(declaration, TsNode):
                return "code" if statement.fields.get("form") in ("assignment", "default") else "neutral"
            node = declaration
        kind: str = node.kind
        if kind in ("interface_declaration", "type_alias"):
            return "type"
        if kind == "enum_declaration":
            return "type" if enums else "neutral"
        if kind in ("import_declaration", "import_equals", "empty_statement", "error"):
            return "neutral"
        if kind == "expression_statement":
            expression: Any = node.fields.get("expression")
            if isinstance(expression, TsNode) and expression.kind == "string":
                return "neutral"
        return "code"


# ---------------------------------------------------------------------------
# typescript:boolean_properties
# ---------------------------------------------------------------------------

def _boolean_member(member: TsNode) -> bool:
    """
        Whether a property is a boolean: typed `boolean`, or a class field initialised with `true` or `false`.

        Parameters
        ----------
        member : TsNode
            A `property_signature`, `property_declaration` or parameter property.

        Returns
        ----------
        bool
            True for a boolean property.
    """
    type_node: Any = member.fields.get("type")
    if isinstance(type_node, TsNode):
        return type_node.kind == "keyword_type" and type_node.fields.get("keyword") == "boolean"
    value: Any = member.fields.get("initializer")
    return isinstance(value, TsNode) and value.kind == "boolean"


class BooleanProperties(Primitive):
    """
        Flags instead of many booleans (TSCORE-F1): an interface, a type literal or a class with more than `max`
        boolean properties (typed `boolean`, or class fields initialised with a boolean literal; parameter properties
        included). Heuristic: whether the booleans are related is not known.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "boolean_properties".
    """

    kind = "boolean_properties"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("max", ArgumentType.INT, default=2, minimum=0, description="Most boolean properties of one type."),
    )
    default_message = "{code}: '{name}' has {value} boolean properties (max {limit})"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the types with too many boolean properties.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        limit: int = int(run.parameters.get("max", 2))
        for source, unit in ts_units(run):
            for container in unit.nodes("interface_declaration", "type_literal", "class_declaration", "class_expression"):
                members: list[TsNode] = [child for child in container.children if child.kind in ("property_signature", "property_declaration")]
                if container.kind in ("class_declaration", "class_expression"):
                    for constructor in container.children:
                        if constructor.kind == "constructor":
                            members.extend(item for item in constructor.fields.get("parameters", ()) if item.fields.get("property_modifiers"))
                count: int = sum(1 for member in members if _boolean_member(member))
                if count > limit:
                    label: str = container.name or ("type literal" if container.kind == "type_literal" else "class")
                    yield node_finding(source.path, name_node(container) if container.name else container, name=label, value=count, limit=limit)


# ---------------------------------------------------------------------------
# typescript:spread
# ---------------------------------------------------------------------------

def _spread_category(model: ScopeModel, value: Any) -> str | None:
    """
        Category of a spread operand: `array_literal`, `new_expression`, `this`, `function`, `primitive`,
        `object_literal`, or None for anything else (names, calls, members: unknown values).

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        value : Any
            The operand.

        Returns
        ----------
        str | None
            The category.
    """
    node: Any = unwrap(value)
    if not isinstance(node, TsNode):
        return None
    kind: str = node.kind
    if kind in ("array_literal", "new_expression", "this", "object_literal"):
        return kind
    if kind in ("function_expression", "arrow_function", "class_expression"):
        return "function"
    if kind in PRIMITIVE_KINDS:
        return "primitive"
    if kind == "identifier" and node.name == "undefined" and model.binding_of(node) is None:
        return "primitive"
    return None


class Spread(Primitive):
    """
        Spread operands that do not match what is created (TSGOOGLE-V12): in an object literal, an operand of a
        category of `forbid_non_plain` (array literals, `new` expressions, `this`, functions and classes, primitives);
        in an array literal, an object literal or a primitive that is not a string. Heuristic: the value of a name or a
        call is not known and never reported.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "spread".
    """

    kind = "spread"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_non_plain", ArgumentType.LIST, default=SPREAD_CATEGORIES, item_type=ArgumentType.ENUM, choices=SPREAD_CATEGORIES,
                     description="Operands forbidden in an object literal."),
        ArgumentSpec("arrays", ArgumentType.BOOL, default=True, description="Also report object literals and non-string primitives spread into arrays."),
    )
    data_keys = frozenset({"category", "target"})
    default_message = "{code}: {category} spread into an {target}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the spread operands that do not match their target.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        forbidden: frozenset[str] = frozenset(run.parameters.get("forbid_non_plain", SPREAD_CATEGORIES))
        arrays: bool = bool(run.parameters.get("arrays", True))
        for source, unit in ts_units(run):
            model: ScopeModel = scopes(unit)
            for spread in unit.nodes("spread"):
                parent: TsNode | None = spread.parent
                if parent is None:
                    continue
                category: str | None = _spread_category(model, spread.fields.get("argument"))
                if category is None:
                    continue
                if parent.kind == "object_literal" and category in forbidden:
                    yield node_finding(source.path, spread, name=category, data=_spread_data(category, "object literal"))
                elif parent.kind == "array_literal" and arrays:
                    operand: Any = unwrap(spread.fields.get("argument"))
                    if category == "object_literal" or (category == "primitive" and operand.kind not in ("string", "template_literal")):
                        yield node_finding(source.path, spread, name=category, data=_spread_data(category, "array literal"))


def _spread_data(category: str, target: str) -> Mapping[str, str]:
    """
        Message data of a spread finding.

        Parameters
        ----------
        category : str
            Category of the operand.
        target : str
            What is created.

        Returns
        ----------
        Mapping[str, str]
            The data.
    """
    return {"category": category.replace("_", " "), "target": target}


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (Declarations(), Destructuring(), ObjectKeys(), DeclarationOrder(), BooleanProperties(), Spread())
