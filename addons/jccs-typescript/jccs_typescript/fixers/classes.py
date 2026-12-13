"""
    Class fixers (plan 28, section 9.3): `parameter_property` (T-49) turns a field copied from a constructor parameter
    into a parameter property, `move_field_initializer` (T-50) moves a constant assigned in the constructor to the
    field declaration, and `static_receiver` (T-54) names the class instead of `this` in a static context. They are
    unsafe and prove their edits change nothing outside the class (or the `this` they replace) with
    `TypeScriptVerifier.span_proof` before they propose them. Plan 28 M6 adds `inline_accessors` (T-56),
    `member_to_local` (T-57), the C17 direction of `move_field_initializer` (T-51) and the C8 one of `static_receiver`
    (T-55).
"""
import re
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.fixers.code import _statement_removal
from jccs_typescript.fixers.declarations import _member_removal
from jccs_typescript.fixers.exports import module_index
from jccs_typescript.fixers.proofs import fixed_unit, indent_step, line_indent, span_proven
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.classes import CLASS_KINDS, _this_member, class_members
from jccs_typescript.primitives.functions import unwrap
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source


__all__ = ["FIXERS", "InlineAccessors", "MemberToLocal", "MoveFieldInitializer", "ParameterProperty", "StaticReceiver"]


# Token kinds of comments: a comment in an edited member or statement refuses the fix.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Expression kinds whose value `move_field_initializer` moves: literals that read nothing (plan 28, T-50).
CONSTANT_KINDS: frozenset[str] = frozenset({"string", "number", "bigint", "boolean", "null", "regex"})


def _position(context: FixContext) -> tuple[int, int]:
    """
        Line and column of the diagnostic of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        tuple[int, int]
            (line, column), 1-based.
    """
    location: Any = context.diagnostic.location
    return int(location.line), int(location.column)


def _text(unit: TypeScriptUnit, node: TsNode) -> str:
    """
        Source text of a node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        str
            The text.
    """
    return unit.source.text[node.start_offset:node.end_offset]


def _has_comment(unit: TypeScriptUnit, node: TsNode) -> bool:
    """
        Whether a comment sits inside a node.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        bool
            True when one does.
    """
    if node.first is None or node.last is None:
        return False
    return any(token.kind in COMMENT_KINDS for token in unit.tokens[node.first.index:node.last.index + 1])


def _has_jsdoc(unit: TypeScriptUnit, node: TsNode) -> bool:
    """
        Whether a JSDoc or a comment sits right above a member.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The member.

        Returns
        ----------
        bool
            True when one does.
    """
    if node.first is None:
        return False
    index: int = node.first.index - 1
    while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
        index -= 1
    return index >= 0 and unit.tokens[index].kind in COMMENT_KINDS


def _body(function: TsNode) -> list[TsNode]:
    """
        Statements of the body of a function (comments left out).

        Parameters
        ----------
        function : TsNode
            The function.

        Returns
        ----------
        list[TsNode]
            The statements.
    """
    body: Any = function.fields.get("body")
    return [child for child in body.children if child.kind not in COMMENT_KINDS] if isinstance(body, TsNode) else []


def _this_assignment(statement: TsNode) -> tuple[str, TsNode] | None:
    """
        The member and the value of a statement `this.x = value;`.

        Parameters
        ----------
        statement : TsNode
            The statement.

        Returns
        ----------
        tuple[str, TsNode] | None
            (member, value), or None.
    """
    expression: Any = statement.fields.get("expression") if statement.kind == "expression_statement" else None
    if not isinstance(expression, TsNode) or expression.kind != "assignment" or expression.fields.get("operator") != "=":
        return None
    left: Any = unwrap(expression.fields.get("left"))
    right: Any = expression.fields.get("right")
    if not isinstance(left, TsNode) or left.kind != "member_access" or left.fields.get("optional") or not isinstance(right, TsNode):
        return None
    head: Any = left.fields.get("object")
    member: Any = left.fields.get("member")
    if not isinstance(head, TsNode) or head.kind != "this" or not isinstance(member, str):
        return None
    return member, right


def _super_call(statement: TsNode) -> bool:
    """
        Whether a statement is a `super(...)` call.

        Parameters
        ----------
        statement : TsNode
            The statement.

        Returns
        ----------
        bool
            True when it is.
    """
    expression: Any = statement.fields.get("expression") if statement.kind == "expression_statement" else None
    callee: Any = expression.fields.get("callee") if isinstance(expression, TsNode) and expression.kind == "call" else None
    return isinstance(callee, TsNode) and callee.kind == "super"


def _setup(context: FixContext) -> tuple[TypeScriptUnit, TsNode, TsNode, TsNode, str, TsNode] | None:
    """
        The constructor assignment at the diagnostic: (unit, class, constructor, statement, member, value), when the
        statement is a top-level `this.x = value;` of the constructor body that only `super(...)` and other such
        assignments precede, and the class declares `x` as a plain field.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        tuple[TypeScriptUnit, TsNode, TsNode, TsNode, str, TsNode] | None
            The parts, or None.
    """
    unit: TypeScriptUnit = analyse_source(context.source)
    position: tuple[int, int] = _position(context)
    statement: TsNode | None = next((node for node in unit.nodes("expression_statement") if (node.line, node.column) == position), None)
    assignment: tuple[str, TsNode] | None = _this_assignment(statement) if statement is not None else None
    block: TsNode | None = statement.parent if statement is not None else None
    constructor: TsNode | None = block.parent if block is not None else None
    owner: TsNode | None = constructor.parent if constructor is not None else None
    if statement is None or assignment is None or constructor is None or owner is None or constructor.kind != "constructor" or owner.kind not in CLASS_KINDS:
        return None
    body: list[TsNode] = _body(constructor)
    if statement not in body or any(not (_super_call(item) or _this_assignment(item) is not None) for item in body[:body.index(statement)]):
        return None
    return unit, owner, constructor, statement, assignment[0], assignment[1]


def _field(owner: TsNode, name: str) -> TsNode | None:
    """
        The plain field declaring a member: a property without initializer, decorator, `static`, `declare`,
        `abstract`, `?`, `!`, computed, quoted or private name.

        Parameters
        ----------
        owner : TsNode
            The class.
        name : str
            The member name.

        Returns
        ----------
        TsNode | None
            The `property_declaration`, or None (none, several, or not plain).
    """
    found: list[TsNode] = [member for member in class_members(owner) if member.name == name]
    if len(found) != 1 or found[0].kind != "property_declaration":
        return None
    field: TsNode = found[0]
    fields: Any = field.fields
    if fields.get("initializer") is not None or fields.get("decorators") or fields.get("static") or fields.get("declare") or fields.get("abstract") \
            or fields.get("optional") or fields.get("definite") or fields.get("computed_name") or fields.get("quoted_name") or fields.get("private_name") \
            or fields.get("accessor") or fields.get("override"):
        return None
    return field


def _empty_body_edit(unit: TypeScriptUnit, constructor: TsNode, removed: TsNode) -> Edit | None:
    """
        Edit that writes `{}` for a constructor body whose only statement is removed.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        constructor : TsNode
            The constructor.
        removed : TsNode
            The statement removed.

        Returns
        ----------
        Edit | None
            The edit, or None when another statement or a comment stays in the body.
    """
    body: Any = constructor.fields.get("body")
    if not isinstance(body, TsNode) or _body(constructor) != [removed] or _has_comment(unit, body):
        return None
    return Edit(body.start_offset, body.end_offset, "{}")


class ParameterProperty(Fixer):
    """
        Declare a field copied from a constructor parameter as a parameter property (`TSGOOGLE-C14`; plan 28, T-49):
        `private readonly x: T;` plus `constructor(x: T) { this.x = x; }` becomes `constructor(private readonly x: T)
        {}`, keeping the visibility and `readonly` of the field (`public` for a field without modifier). Refused for a
        field with an initializer, a decorator, a JSDoc or a comment, `?`, `!`, `static` or `declare`; a parameter
        with a different name or type, no type, a decorator, a default, a rest or a pattern, or that is written; an
        assignment that is not a top-level statement only `super(...)` and other field assignments precede; and an
        overloaded constructor. Unsafe: the field is now assigned before the code of the constructor body runs;
        proven by `TypeScriptVerifier.span_proof` on the class. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `parameter_property`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "parameter_property"
    description = "Declare the field as a parameter property of the constructor."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Turn the field assigned at the diagnostic into a parameter property.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        parts: tuple[TypeScriptUnit, TsNode, TsNode, TsNode, str, TsNode] | None = _setup(context)
        if parts is None:
            return ()
        unit, owner, constructor, statement, name, value = parts
        field: TsNode | None = _field(owner, name)
        value = unwrap(value)
        if field is None or not isinstance(value, TsNode) or value.kind != "identifier" or value.name != name or _has_jsdoc(unit, field) or _has_comment(unit, field):
            return ()
        if sum(1 for member in class_members(owner) if member.kind == "constructor") != 1:
            return ()
        model: ScopeModel = scopes(unit)
        reference: Any = model.reference_of(value)
        binding: Binding | None = reference.binding if reference is not None else None
        parameter: Any = binding.declaration if binding is not None else None
        if binding is None or binding.kind != "parameter" or model.is_reassigned(binding) or not isinstance(parameter, TsNode) or parameter.kind != "parameter" \
                or parameter.parent is not constructor:
            return ()
        own: Any = parameter.fields
        if own.get("property_modifiers") or own.get("rest") or own.get("has_initializer") or own.get("optional") or own.get("decorators") \
                or any(child.kind == "decorator" for child in parameter.children):
            return ()
        field_type: Any = field.fields.get("type")
        parameter_type: Any = own.get("type")
        if not isinstance(field_type, TsNode) or not isinstance(parameter_type, TsNode) or _text(unit, field_type) != _text(unit, parameter_type):
            return ()
        visibility: str = str(field.fields.get("visibility") or "none")
        modifiers: list[str] = [visibility] if visibility in ("private", "protected", "public") else []
        if field.fields.get("readonly"):
            modifiers.append("readonly")
        if not modifiers:
            modifiers.append("public")
        removal: Edit | None = _member_removal(unit, unit.source.text, field)
        statement_edit: Edit | None = _empty_body_edit(unit, constructor, statement) or _statement_removal(unit, unit.source.text, statement)
        if removal is None or statement_edit is None:
            return ()
        insertion: Edit = Edit(parameter.start_offset, parameter.start_offset, " ".join(modifiers) + " ")
        return span_proven(context, unit, (removal, insertion, statement_edit), owner)


class MoveFieldInitializer(Fixer):
    """
        Initialise a field where it is declared (`TSGOOGLE-C16`; plan 28, T-50): `this.x = 5;` in the constructor
        becomes `x = 5;` at the field (`x: number;` becomes `x: number = 5;`). Only a literal that reads nothing
        (string, number, boolean, `null`, regular expression) moves; the assignment is a top-level statement that only
        `super(...)` and other field assignments precede. Refused for a value that reads `this`, a parameter or
        anything computed (`[]`, `{}`, `new X()` allocate: kept for a later fix), a field that is not plain (`static`,
        `declare`, decorated, `?`, `!`), a field read by another field initializer, and a comment in the statement.
        A constructor left with no statement and no parameter is removed with it; one with parameters gets `{}`.
        Unsafe: the field is now set before the constructor body runs; proven by `TypeScriptVerifier.span_proof` on
        the class. A review item fix: the check is a heuristic. For `TSGOOGLE-C17` (plan 28, T-51) it moves the other
        way: a field initializer that reads a parameter property becomes `this.x = value;` in the constructor
        (`_initializer_to_constructor`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `move_field_initializer`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "move_field_initializer"
    description = "Move the constant from the constructor to the field declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the value assigned at the diagnostic to its field, or (`TSGOOGLE-C17`) the field initializer at the
            diagnostic into the constructor.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if context.parameters.get("check") == INITIALIZER_CHECK:
            return _initializer_to_constructor(context)
        parts: tuple[TypeScriptUnit, TsNode, TsNode, TsNode, str, TsNode] | None = _setup(context)
        if parts is None:
            return ()
        unit, owner, constructor, statement, name, value = parts
        field: TsNode | None = _field(owner, name)
        bare: Any = unwrap(value)
        if field is None or not isinstance(bare, TsNode) or bare.kind not in CONSTANT_KINDS or _has_comment(unit, statement) or _has_comment(unit, field):
            return ()
        for member in class_members(owner):
            initializer: Any = member.fields.get("initializer") if member.kind == "property_declaration" else None
            if isinstance(initializer, TsNode) and any(node.kind == "this" for node in initializer.walk()):
                return ()
        text: str = unit.source.text
        last: TsToken | None = field.last
        if last is None:
            return ()
        end: int = last.offset if last.text == ";" else field.end_offset
        insertion: Edit = Edit(end, end, " = " + _text(unit, value))
        if _body(constructor) == [statement] and not constructor.fields.get("parameters") and sum(1 for member in class_members(owner) if member.kind == "constructor") == 1 \
                and constructor.fields.get("visibility") not in ("private", "protected") and not _has_comment(unit, constructor) and not _has_jsdoc(unit, constructor):
            removal: Edit | None = _member_removal(unit, text, constructor)
        else:
            removal = _empty_body_edit(unit, constructor, statement) or _statement_removal(unit, text, statement)
        if removal is None:
            return ()
        return span_proven(context, unit, (insertion, removal), owner)


def _static_owner(model: ScopeModel, node: TsNode) -> TsNode | None:
    """
        The class whose static method, accessor, block or property initializer holds a `this`.

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        node : TsNode
            The `this` node.

        Returns
        ----------
        TsNode | None
            The class, or None when the `this` is not in a static context of a class.
    """
    reference: Any = model.reference_of(node)
    owner: Any = reference.owner if reference is not None else None
    current: TsNode | None = node.parent
    while current is not None:
        if current.kind in ("method_declaration", "accessor", "static_block", "property_declaration"):
            parent: TsNode | None = current.parent
            if parent is not None and parent.kind in CLASS_KINDS and (current.kind == "static_block" or current.fields.get("static")):
                if owner is not None and owner is not current and owner is not parent:
                    return None
                return parent
            return None
        if current.kind in ("function_expression", "function_declaration", "class_declaration", "class_expression"):
            return None
        current = current.parent
    return None


class StaticReceiver(Fixer):
    """
        Name the class instead of `this` in a static context (`TSGOOGLE-C9`; plan 28, T-54): in a static method,
        accessor, block or property initializer, `this.x` becomes `Foo.x` and `new this()` becomes `new Foo()`.
        Refused for an anonymous class expression and when the class name is hidden by another declaration where the
        `this` stands. Unsafe: a subclass that shadows the static member now reaches the base one; proven by
        `TypeScriptVerifier.span_proof`. For `TSGOOGLE-C8` (plan 28, T-55) it names the declaring class instead of the
        subclass in `Sub.method()` (`_declaring_class`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `static_receiver`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "static_receiver"
    description = "Name the class instead of this in the static context."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `this` at the diagnostic by the class name.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        if context.parameters.get("check") == DISPATCH_CHECK:
            return _declaring_class(context)
        unit: TypeScriptUnit = analyse_source(context.source)
        position: tuple[int, int] = _position(context)
        node: TsNode | None = next((item for item in unit.nodes("this") if (item.line, item.column) == position), None)
        if node is None:
            return ()
        model: ScopeModel = scopes(unit)
        owner: TsNode | None = _static_owner(model, node)
        name: Any = owner.children[0] if owner is not None and owner.children and owner.children[0].kind == "identifier" else None
        if owner is None or not isinstance(name, TsNode) or not owner.name:
            return ()
        declared: Binding | None = model.binding_of(name)
        found: Binding | None = model.lookup(str(owner.name), node)
        if declared is None or found is not declared:
            return ()
        return span_proven(context, unit, (Edit(node.start_offset, node.end_offset, str(owner.name)),), node)


# ---------------------------------------------------------------------------
# Initializers, static dispatch, accessors and constructor-only members (plan 28, M6)
# ---------------------------------------------------------------------------

def _inside(node: TsNode, outer: TsNode) -> bool:
    """
        Whether a node is an outer node or one of its descendants.

        Parameters
        ----------
        node : TsNode
            The node.
        outer : TsNode
            The outer node.

        Returns
        ----------
        bool
            True when it is.
    """
    current: TsNode | None = node
    while current is not None:
        if current is outer:
            return True
        current = current.parent
    return False


def _single_constructor(owner: TsNode) -> TsNode | None:
    """
        The only constructor of a class, when it has a body (no overloads).

        Parameters
        ----------
        owner : TsNode
            The class.

        Returns
        ----------
        TsNode | None
            The constructor, or None.
    """
    found: list[TsNode] = [member for member in class_members(owner) if member.kind == "constructor"]
    if len(found) != 1 or not isinstance(found[0].fields.get("body"), TsNode):
        return None
    return found[0]


def _statement_insertion(unit: TypeScriptUnit, constructor: TsNode, statement: str, eol: str) -> Edit | None:
    """
        Edit that adds a statement to a constructor body after its leading `super(...)` and `this.x = value;`
        statements (moved fields keep their order), on its own line; a body written on one line is laid out on
        several.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        constructor : TsNode
            The constructor.
        statement : str
            The statement (one line).
        eol : str
            Line ending of the file.

        Returns
        ----------
        Edit | None
            The edit, or None when a comment sits in the body or a statement shares its line with another.
    """
    body: Any = constructor.fields.get("body")
    if not isinstance(body, TsNode) or body.first is None or body.last is None or _has_comment(unit, body):
        return None
    text: str = unit.source.text
    statements: list[TsNode] = _body(constructor)
    indent: str = line_indent(text, constructor.start_offset)
    inner: str = indent + indent_step(text)
    anchor: TsNode | None = None
    for item in statements:
        if not (_super_call(item) or _this_assignment(item) is not None):
            break
        anchor = item
    if body.first.line == body.last.line:
        lines: list[str] = [_text(unit, item) for item in statements]
        position: int = statements.index(anchor) + 1 if anchor is not None else 0
        lines.insert(position, statement)
        return Edit(body.start_offset, body.end_offset, "{" + eol + "".join(inner + line + eol for line in lines) + indent + "}")
    if any(not _starts_line(text, item.start_offset) or item.last is None or _line_of(text, item.end_offset) != item.last.line for item in statements):
        return None
    if anchor is not None:
        return Edit(anchor.end_offset, anchor.end_offset, eol + line_indent(text, anchor.start_offset) + statement)
    if statements:
        start: int = statements[0].start_offset - len(line_indent(text, statements[0].start_offset))
        return Edit(start, start, line_indent(text, statements[0].start_offset) + statement + eol)
    return None


def _starts_line(text: str, offset: int) -> bool:
    """
        Whether only spaces and tabs come before an offset on its line.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        bool
            True when it does.
    """
    start: int = max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1
    return not text[start:offset].strip(" \t")


def _line_of(text: str, offset: int) -> int:
    """
        1-based line of the character before an offset (the line a node ending there ends on).

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based end offset.

        Returns
        ----------
        int
            The line.
    """
    return text.count("\n", 0, max(offset - 1, 0)) + 1


def _captured(model: ScopeModel, value: TsNode, constructor: TsNode) -> bool:
    """
        Whether a name an expression reads is declared inside a constructor too (it would bind there once moved).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        value : TsNode
            The expression.
        constructor : TsNode
            The constructor.

        Returns
        ----------
        bool
            True when one is.
    """
    for node in value.walk():
        reference: Any = model.reference_of(node) if node.kind in ("identifier", "property_assignment") else None
        if reference is None:
            continue
        if any(_inside(binding.scope.node, constructor) for binding in model.bindings_named(reference.name)):
            return True
    return False


def _initializer_to_constructor(context: FixContext) -> tuple[Edit, ...]:
    """
        Move a field initializer that reads a parameter property into the constructor (`TSGOOGLE-C17`; plan 28,
        T-51): `y: number = this.p * 2;` becomes `y: number;` and `this.y = this.p * 2;` follows the leading
        `super(...)` and field assignments of the constructor body. Refused (the T-50 skips the other way round) for a
        field without a type annotation (its type would be lost), a `static`, `declare`, `abstract`, decorated,
        `accessor`, quoted, computed or private-named field, a value over several lines or with a comment, another
        field initializer that reads the field, a name the value reads that the constructor declares too, an
        overloaded constructor or one without a body, a comment in the constructor body and a statement that shares
        its line with another. Unsafe: the field is now set after the other field initializers ran; proven by
        `TypeScriptVerifier.span_proof` on the class.

        Parameters
        ----------
        context : FixContext
            File and diagnostic.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    unit: TypeScriptUnit = analyse_source(context.source)
    position: tuple[int, int] = _position(context)
    access: TsNode | None = next((node for node in unit.nodes("member_access") if (node.line, node.column) == position and _this_member(node) is not None), None)
    field: TsNode | None = access.parent if access is not None else None
    while field is not None and field.kind != "property_declaration" and field.kind not in CLASS_KINDS:
        field = field.parent
    owner: TsNode | None = field.parent if field is not None else None
    if field is None or field.kind != "property_declaration" or owner is None or owner.kind not in CLASS_KINDS or not field.name:
        return ()
    fields: Any = field.fields
    value: Any = fields.get("initializer")
    annotation: Any = fields.get("type")
    if not isinstance(value, TsNode) or not isinstance(annotation, TsNode) or _has_comment(unit, field) or "\n" in _text(unit, value):
        return ()
    if fields.get("static") or fields.get("declare") or fields.get("abstract") or fields.get("decorators") or fields.get("accessor") \
            or fields.get("computed_name") or fields.get("quoted_name") or fields.get("private_name"):
        return ()
    constructor: TsNode | None = _single_constructor(owner)
    name: str = str(field.name)
    if constructor is None or _captured(scopes(unit), value, constructor):
        return ()
    for member in class_members(owner):
        initializer: Any = member.fields.get("initializer") if member.kind == "property_declaration" and member is not field else None
        if isinstance(initializer, TsNode) and any(_this_member(node, name) is not None for node in initializer.walk()):
            return ()
    insertion: Edit | None = _statement_insertion(unit, constructor, "this." + name + " = " + _text(unit, value) + ";", context.eol)
    if insertion is None:
        return ()
    return span_proven(context, unit, (Edit(annotation.end_offset, value.end_offset, ""), insertion), owner)


# `check` of `typescript:classes` whose findings `move_field_initializer` moves into the constructor (plan 28, T-51).
INITIALIZER_CHECK: str = "initializer_reads_parameter_property"

# `check` of `typescript:classes` whose findings `static_receiver` fixes by naming the declaring class (T-55).
DISPATCH_CHECK: str = "static_dispatch"

# Declaring class in the detail of a `static_dispatch` finding, read when its data has no `owner`.
OWNER_PATTERN: re.Pattern[str] = re.compile(r"declared by '([A-Za-z_$][\w$]*)'")


def _declaring_class(context: FixContext) -> tuple[Edit, ...]:
    """
        Call a static method on the class that declares it (`TSGOOGLE-C8`; plan 28, T-55): `Sub.method()` becomes
        `Base.method()`, the declaring class coming from the diagnostic `data` (`owner`, TS9) and the module index.
        Only when `Base` is the only project class of its name and is declared in the file or imported under its own
        name (not type-only) from its module. Refused otherwise (no import is added). Unsafe: a static member of
        `Sub` added later would no longer be reached; proven by `TypeScriptVerifier.span_proof`.

        Parameters
        ----------
        context : FixContext
            File and diagnostic.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or none.
    """
    data: Any = context.diagnostic.data or {}
    owner: Any = data.get("owner")
    if not isinstance(owner, str) or not owner:
        match: re.Match[str] | None = OWNER_PATTERN.search(str(data.get("detail", "")))
        owner = match.group(1) if match is not None else ""
    index: Any = module_index(context)
    path: str = context.source.path
    infos: tuple[Any, ...] = index.class_info(owner) if index is not None and owner else ()
    if len(infos) != 1:
        return ()
    unit: TypeScriptUnit = analyse_source(context.source)
    position: tuple[int, int] = _position(context)
    callee: TsNode | None = next((node for node in unit.nodes("member_access") if (node.line, node.column) == position), None)
    head: Any = callee.fields.get("object") if callee is not None else None
    if not isinstance(head, TsNode) or head.kind != "identifier":
        return ()
    binding: Binding | None = scopes(unit).lookup(owner, head)
    if binding is None or binding.name != owner:
        return ()
    if binding.kind == "class":
        if infos[0].get("path") != path:
            return ()
    elif binding.kind == "import":
        specifier: Any = binding.declaration
        statement: Any = specifier.parent if isinstance(specifier, TsNode) else None
        if not isinstance(statement, TsNode) or specifier.kind != "import_specifier" or specifier.fields.get("name") != owner or binding.type_only \
                or statement.kind != "import_declaration" or not isinstance(statement.fields.get("module"), str) \
                or index.resolve(path, statement.fields["module"]) != infos[0].get("path"):
            return ()
    else:
        return ()
    return span_proven(context, unit, (Edit(head.start_offset, head.end_offset, owner),), head)


# Heritage keyword of a class that implements interfaces.
IMPLEMENTS_KEYWORD: str = "implements"


def _accessor_pair(owner: TsNode, name: str) -> tuple[TsNode, TsNode] | None:
    """
        The getter and the setter of an instance accessor pair of a class.

        Parameters
        ----------
        owner : TsNode
            The class.
        name : str
            The accessor name.

        Returns
        ----------
        tuple[TsNode, TsNode] | None
            (getter, setter), or None when there is not exactly one of each.
    """
    members: list[TsNode] = [member for member in class_members(owner) if member.name == name]
    getters: list[TsNode] = [member for member in members if member.kind == "accessor" and member.fields.get("kind") == "get"]
    setters: list[TsNode] = [member for member in members if member.kind == "accessor" and member.fields.get("kind") == "set"]
    if len(getters) != 1 or len(setters) != 1 or len(members) != 2:
        return None
    return getters[0], setters[0]


def _subclassed(context: FixContext, unit: TypeScriptUnit, name: str) -> bool:
    """
        Whether a class of the file or of the project index extends a class of a name.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            The unit.
        name : str
            The class name.

        Returns
        ----------
        bool
            True when one does.
    """
    for node in unit.nodes("heritage_clause"):
        if node.fields.get("token") == "extends" and any(child.kind == "identifier" and child.name == name for child in node.walk()):
            return True
    index: Any = module_index(context)
    classes: Any = index.data.get("classes", {}) if index is not None else {}
    return any(name in item.get("bases", ()) for items in classes.values() for item in items)


def _nested_this(access: TsNode, member: TsNode) -> bool:
    """
        Whether the `this` of an access sits in a function nested in a class member (it is another `this`).

        Parameters
        ----------
        access : TsNode
            The `this.x` access.
        member : TsNode
            The class member holding it.

        Returns
        ----------
        bool
            True when a non-arrow function stands between them.
    """
    current: TsNode | None = access.parent
    while current is not None and current is not member:
        if current.kind in ("function_expression", "function_declaration", "class_declaration", "class_expression"):
            return True
        current = current.parent
    return False


def _member_of(owner: TsNode, node: TsNode) -> TsNode | None:
    """
        The class member that holds a node.

        Parameters
        ----------
        owner : TsNode
            The class.
        node : TsNode
            The node.

        Returns
        ----------
        TsNode | None
            The member, or None outside the members.
    """
    current: TsNode | None = node
    while current is not None and current.parent is not owner:
        current = current.parent
    return current


class InlineAccessors(Fixer):
    """
        Replace trivial accessors by a public field (`TSGOOGLE-C21`; plan 28, T-56): `private _x: T` with
        `get x() { return this._x; }` and `set x(v) { this._x = v; }` becomes the field `x: T` (`private` dropped,
        the accessors removed, every `this._x` written `this.x`); a JSDoc of the getter moves to a field without one.
        Refused for a static pair, decorated or commented accessors, a backing field that is not a plain `private`
        field (`#x`, `readonly`, `static`, decorated, `declare`, optional, quoted, computed, a comment), another member
        named like the accessors, a class that extends or implements anything or that a class of the file or of the
        project extends, a use of the backing field other than `this._x` in a member of the class, and a `this._x` in
        a function nested in a member. Unsafe: code that bypasses the accessors' types sees the field; proven by
        `TypeScriptVerifier.span_proof` on the class and by no `_x` being left in it.
        (Fixer)

        Attributes
        ----------
        kind : str
            `inline_accessors`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "inline_accessors"
    description = "Replace the trivial accessors by a public field."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Inline the accessor pair whose getter is named at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        position: tuple[int, int] = _position(context)
        getter: TsNode | None = next((node for node in unit.nodes("accessor") if node.fields.get("kind") == "get" and any(
            child.kind == "identifier" and (child.line, child.column) == position for child in node.children)), None)
        owner: TsNode | None = getter.parent if getter is not None else None
        if getter is None or owner is None or owner.kind not in CLASS_KINDS or not owner.name or not getter.name or owner.first is None or owner.last is None:
            return ()
        pair: tuple[TsNode, TsNode] | None = _accessor_pair(owner, str(getter.name))
        statements: list[TsNode] = _body(getter)
        backing: str | None = _this_member(statements[0].fields.get("argument")) if len(statements) == 1 and statements[0].kind == "return" else None
        if pair is None or backing is None or any(child.kind == "heritage_clause" for child in owner.children) or _subclassed(context, unit, str(owner.name)):
            return ()
        name: str = str(getter.name)
        for accessor in pair:
            if accessor.fields.get("static") or accessor.fields.get("decorators") or _has_comment(unit, accessor):
                return ()
        field: TsNode | None = next((member for member in class_members(owner) if member.name == backing), None)
        if field is None or field.kind != "property_declaration" or field.fields.get("visibility") != "private" or _has_comment(unit, field) \
                or sum(1 for member in class_members(owner) if member.name == backing) != 1:
            return ()
        flags: Any = field.fields
        if flags.get("private_name") or flags.get("readonly") or flags.get("static") or flags.get("decorators") or flags.get("declare") or flags.get("optional") \
                or flags.get("quoted_name") or flags.get("computed_name") or flags.get("accessor") or flags.get("override"):
            return ()
        name_token: TsNode | None = next((child for child in field.children if child.kind == "identifier" and child.name == backing), None)
        keyword: TsToken | None = next((token for token in unit.tokens[field.first.index:field.last.index + 1] if token.text == "private"), None) \
            if field.first is not None and field.last is not None else None
        following: TsToken | None = next((token for token in unit.tokens[keyword.index + 1:] if token.is_significant), None) if keyword is not None else None
        if name_token is None or keyword is None or following is None:
            return ()
        edits: list[Edit] = [Edit(keyword.offset, following.offset, ""), Edit(name_token.start_offset, name_token.end_offset, name)]
        for token in unit.tokens[owner.first.index:owner.last.index + 1]:
            if token.is_significant and token.text == backing and token.offset != name_token.start_offset:
                access: TsNode | None = next((node for node in unit.nodes("member_access") if node.last is token), None)
                member: TsNode | None = _member_of(owner, access) if access is not None else None
                if access is None or _this_member(access, backing) is None or member is None or _nested_this(access, member):
                    return ()
                if member not in pair:
                    edits.append(Edit(token.offset, token.offset + len(token.text), name))
        text: str = unit.source.text
        removals: list[Edit | None] = [_member_removal(unit, text, accessor) for accessor in pair]
        if any(edit is None for edit in removals):
            return ()
        edits.extend(edit for edit in removals if edit is not None)
        documentation: TsToken | None = _jsdoc_above(unit, getter)
        if documentation is not None and _jsdoc_above(unit, field) is None and _starts_line(text, field.start_offset):
            indent: str = line_indent(text, field.start_offset)
            start: int = field.start_offset - len(indent)
            edits.append(Edit(start, start, indent + documentation.text + context.eol))
        ordered: list[Edit] = sorted(edits, key=lambda item: (item.start, item.end))
        if any(first.end > second.start for first, second in zip(ordered, ordered[1:])):
            return ()
        proven: tuple[Edit, ...] = span_proven(context, unit, tuple(edits), owner)
        if not proven:
            return ()
        after: TypeScriptUnit = fixed_unit(context, proven)
        if any(token.text == backing for token in after.tokens if token.is_significant and owner.start_offset <= token.offset):
            return ()
        return proven


def _jsdoc_above(unit: TypeScriptUnit, member: TsNode) -> TsToken | None:
    """
        The JSDoc right above a member (only whitespace between).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        member : TsNode
            The member.

        Returns
        ----------
        TsToken | None
            The JSDoc token, or None.
    """
    index: int = member.first.index - 1 if member.first is not None else -1
    while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
        index -= 1
    return unit.tokens[index] if index >= 0 and unit.tokens[index].kind == "jsdoc" else None


def _plain_read(access: TsNode) -> bool:
    """
        Whether a `this.x` access is read as a value: not written (assignment target, `++`, `--`, `delete`) and not
        called (a method call would lose its `this`).

        Parameters
        ----------
        access : TsNode
            The access.

        Returns
        ----------
        bool
            True when it is.
    """
    parent: TsNode | None = access.parent
    if parent is None:
        return True
    if parent.kind in ("update", "delete") or (parent.kind == "assignment" and parent.fields.get("left") is access):
        return False
    if parent.kind == "call" and parent.fields.get("callee") is access:
        return False
    return not (parent.kind in ("tagged_template", "new_expression") and parent.fields.get("callee") in (access, None))


class MemberToLocal(Fixer):
    """
        Keep a member used only in the constructor local to it (`TSGOOGLE-C3`; plan 28, T-57): a parameter property
        loses its modifiers (`private x: T` becomes `x: T`) and a field `private x: T;` assigned first by a top-level
        `this.x = value;` of the constructor is removed and the statement becomes `const x: T = value;`; every other
        `this.x` of the constructor becomes `x`. Refused for a member read outside the constructor, through
        `this[...]` or in a function nested in it, a field with an initializer, a decorator, a JSDoc or a comment, a
        `static`, quoted, computed or `#` name, a field written again or read before its assignment, a `this.x` that
        is called, written (parameter properties excepted), deleted or tagged, a decorated parameter, an overloaded
        constructor, a name the constructor already declares or reads, and a comment in the edited code. Unsafe and a
        review item: subclasses, decorators and serialisation may read the member; proven by
        `TypeScriptVerifier.span_proof` on the class and by every `x` of the constructor resolving to its parameter
        or new local.
        (Fixer)

        Attributes
        ----------
        kind : str
            `member_to_local`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "member_to_local"
    description = "Make the member used only in the constructor a local of the constructor."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Turn the member named at the diagnostic into a local of the constructor.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        position: tuple[int, int] = _position(context)
        name_node: TsNode | None = next((node for node in unit.nodes("identifier") if (node.line, node.column) == position), None)
        member: TsNode | None = name_node.parent if name_node is not None else None
        if name_node is None or member is None or member.kind not in ("property_declaration", "parameter") or not name_node.name:
            return ()
        constructor: TsNode | None = member.parent if member.kind == "parameter" else None
        owner: TsNode | None = constructor.parent if constructor is not None else member.parent
        if owner is None or owner.kind not in CLASS_KINDS or owner.first is None or owner.last is None:
            return ()
        constructor = _single_constructor(owner)
        if constructor is None or (member.kind == "parameter" and member.parent is not constructor):
            return ()
        name: str = str(name_node.name)
        model: ScopeModel = scopes(unit)
        owned: list[TsNode] = model.this_uses(constructor)
        uses: list[TsNode] = [node for node in owner.walk() if node.kind == "member_access" and _this_member(node, name) is not None]
        if any(node.kind == "element_access" and isinstance(node.fields.get("object"), TsNode) and node.fields["object"].kind == "this" for node in owner.walk()):
            return ()
        if not uses or any(not _inside(use, constructor) or use.fields.get("object") not in owned for use in uses):
            return ()
        if member.kind == "parameter":
            edits: tuple[Edit, ...] | None = self._parameter_edits(unit, model, member, name_node, uses)
        else:
            edits = self._field_edits(unit, model, member, constructor, name, uses)
        if not edits:
            return ()
        proven: tuple[Edit, ...] = span_proven(context, unit, edits, owner)
        if not proven:
            return ()
        after: TypeScriptUnit = fixed_unit(context, proven)
        after_model: ScopeModel = scopes(after)
        start: int = constructor.start_offset
        new_constructor: TsNode | None = next((node for node in after.nodes("constructor") if node.start_offset == start
                                               or (member.kind != "parameter" and node.parent is not None and node.parent.start_offset == owner.start_offset)), None)
        if new_constructor is None:
            return ()
        for node in new_constructor.walk():
            if node.kind == "identifier" and node.name == name:
                reference: Any = after_model.reference_of(node)
                binding: Any = reference.binding if reference is not None else after_model.binding_of(node)
                if binding is None or not _inside(binding.declaration, new_constructor):
                    return ()
        return proven

    @staticmethod
    def _parameter_edits(unit: TypeScriptUnit, model: ScopeModel, parameter: TsNode, name_node: TsNode, uses: list[TsNode]) -> tuple[Edit, ...] | None:
        """
            Edits that make a parameter property a plain parameter read directly.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            model : ScopeModel
                Scopes of the file.
            parameter : TsNode
                The parameter.
            name_node : TsNode
                Its name.
            uses : list[TsNode]
                The `this.x` accesses.

            Returns
            ----------
            tuple[Edit, ...] | None
                The edits, or None.
        """
        if not parameter.fields.get("property_modifiers") or parameter.fields.get("decorators") or any(child.kind == "decorator" for child in parameter.children):
            return None
        if parameter.first is None or any(token.kind in COMMENT_KINDS for token in unit.tokens[parameter.first.index:name_node.first.index]):
            return None
        binding: Binding | None = model.binding_of(name_node)
        edits: list[Edit] = [Edit(parameter.start_offset, name_node.start_offset, "")]
        for use in uses:
            parent: TsNode | None = use.parent
            if binding is None or model.lookup(str(name_node.name), use) is not binding or _has_comment(unit, use) \
                    or (parent is not None and (parent.kind == "delete" or (parent.kind == "call" and parent.fields.get("callee") is use))):
                return None
            edits.append(Edit(use.start_offset, use.end_offset, str(name_node.name)))
        return tuple(edits)

    @staticmethod
    def _field_edits(unit: TypeScriptUnit, model: ScopeModel, field: TsNode, constructor: TsNode, name: str, uses: list[TsNode]) -> tuple[Edit, ...] | None:
        """
            Edits that remove a field and declare it as a `const` of the constructor at its first assignment.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            model : ScopeModel
                Scopes of the file.
            field : TsNode
                The field.
            constructor : TsNode
                The constructor.
            name : str
                The field name.
            uses : list[TsNode]
                The `this.x` accesses, in source order.

            Returns
            ----------
            tuple[Edit, ...] | None
                The edits, or None.
        """
        flags: Any = field.fields
        if flags.get("initializer") is not None or flags.get("decorators") or flags.get("static") or flags.get("private_name") or flags.get("quoted_name") \
                or flags.get("computed_name") or flags.get("declare") or flags.get("abstract") or flags.get("accessor") or _has_comment(unit, field) \
                or _has_jsdoc(unit, field) or flags.get("visibility") != "private":
            return None
        statements: list[TsNode] = _body(constructor)
        first: TsNode = uses[0]
        statement: TsNode | None = first.parent.parent if first.parent is not None else None
        if statement is None or statement not in statements or _this_assignment(statement) is None or unwrap(statement.fields["expression"].fields.get("left")) is not first:
            return None
        if any(not _plain_read(use) or _has_comment(unit, use) for use in uses[1:]):
            return None
        if any(_inside(binding.scope.node, constructor) for binding in model.bindings_named(name)):
            return None
        if any(node.kind == "identifier" and node.name == name and not (node.parent is not None and node.parent.kind == "member_access" and node.parent in uses)
               for node in constructor.walk()):
            return None
        removal: Edit | None = _member_removal(unit, unit.source.text, field)
        annotation: Any = flags.get("type")
        declared: str = "const " + name + (": " + _text(unit, annotation) if isinstance(annotation, TsNode) else "")
        if removal is None:
            return None
        edits: list[Edit] = [removal, Edit(first.start_offset, first.end_offset, declared)]
        edits.extend(Edit(use.start_offset, use.end_offset, name) for use in uses[1:])
        return tuple(edits)


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (ParameterProperty(), MoveFieldInitializer(), StaticReceiver(), InlineAccessors(), MemberToLocal())
