"""
    Type fixers (plan 27, section 8): `as_assertion` (safe, proven by the normalised-tree proof: `<T>x` equals
    `x as T`), and the unsafe `array_type`, `primitive_types`, `type_to_interface`, `remove_annotation` and
    `double_assertion`, which change tokens the verifier cannot prove equal and are only listed by `jccs check --fix`;
    plan 28, milestone M4, adds the unsafe `optional_undefined` (T-53), `callback_types` (T-61), `add_annotation`
    (T-58) and `inline_type_parameter` (T-63, proven edit by edit with `TypeScriptVerifier.span_proof`); milestone
    M6 extends `add_annotation` (T-59), `callback_types` (T-62) and `inline_type_parameter` (T-64), and adds
    `inline_nullable` (T-60, proven by `bindings_proof`), `function_type` (T-66) and `merge_overloads` (T-65), proven
    by `health`.
    A `FixContext` carries no unit for an addon language: each fixer analyses the text it receives, then finds the node
    at the position of the diagnostic.
"""
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES, PROOF_TREE
from jccs_typescript.fixers.proofs import apply_edits, fixed_unit
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.type_rules import (OBJECT_TYPE_CHOICES, WRAPPER_PRIMITIVES, _callback_arity, _differences, _has_rest, array_form, array_replacement,
                                                   is_callback, literal_kind, node_text, overload_groups, type_parameter_uses, unwrap)
from jccs_typescript.scopes import ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = ["FIXERS", "AddAnnotation", "ArrayTypeForm", "AsAssertion", "CallbackTypes", "DoubleAssertion", "FunctionType", "InlineNullable", "InlineTypeParameter",
           "MergeOverloads", "OptionalUndefined", "PrimitiveTypes", "RemoveAnnotation", "TypeToInterface", "literal_return_type"]


# Places where `x as T` needs no parentheses: parent kind -> fields that hold the expression there (assignment-level
# operands; `as` binds tighter than `=`, `?:`, `,` and every statement or list position).
LOOSE_FIELDS: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "variable_declarator": ("initializer",), "property_declaration": ("initializer",), "parameter": ("initializer",),
    "return": ("argument",), "throw": ("argument",), "expression_statement": ("expression",), "parenthesized": ("expression",),
    "property_assignment": ("value",), "assignment": ("right",), "arrow_function": ("body",), "conditional": ("consequent", "alternate"),
    "spread": ("argument",), "jsx_expression": ("expression",),
})

# Parent kinds whose every expression child is in a list position (arguments, elements, template substitutions).
LIST_PARENTS: frozenset[str] = frozenset({"array_literal", "template_literal", "comma"})

# Parent kinds whose `arguments` field is a list position.
CALL_KINDS: frozenset[str] = frozenset({"call", "new_expression"})

# Declarations whose inferrable annotation `remove_annotation` removes (class fields: plan 28, T-83).
ANNOTATED_KINDS: frozenset[str] = frozenset({"variable_declarator", "parameter", "property_declaration"})

# Types that a union binds tighter than: `|undefined` after them needs parentheses (plan 28, T-53).
LOOSE_TYPE_KINDS: frozenset[str] = frozenset({"function_type", "constructor_type", "conditional_type"})

# Literal kinds whose type TypeScript infers as the return type of a function that returns them (plan 28, T-58).
INFERRED_RETURN_KINDS: frozenset[str] = frozenset({"string", "number", "boolean"})

# Comment nodes of a block, skipped when its last statement is looked for.
COMMENT_NODE_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Declarations whose unused type parameter `inline_type_parameter` removes (plan 28, T-63); methods are left alone
# (their calls go through objects the file cannot resolve).
TYPE_PARAMETER_OWNERS: frozenset[str] = frozenset({"function_declaration", "class_declaration", "interface_declaration", "type_alias"})

# Node kinds an array type finding can be at.
ARRAY_NODE_KINDS: tuple[str, ...] = ("type_operator", "array_type", "type_reference")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def analysed(context: FixContext) -> TypeScriptUnit:
    """
        Unit of the file of a fix context (analysed again: a fix context holds no unit for an addon language, and no
        module-level cache holds units, plan 27 section 5.10).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    return analyse_source(context.source)


def nodes_at(context: FixContext, unit: TypeScriptUnit, *kinds: str) -> list[TsNode]:
    """
        Nodes of some kinds that start at the position of the diagnostic, outermost first.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Its unit.
        *kinds : str
            Kinds looked for.

        Returns
        ----------
        list[TsNode]
            The nodes.
    """
    location: Any = context.diagnostic.location
    line: int = int(location.line)
    column: int = int(location.column)
    return [node for node in unit.nodes(*kinds) if node.line == line and node.column == column]


def previous_significant(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The significant token before another.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The previous significant token, or None.
    """
    index: int = token.index - 1
    while index >= 0:
        candidate: TsToken = unit.tokens[index]
        if candidate.is_significant:
            return candidate
        index -= 1
    return None


def needs_parentheses(node: TsNode) -> bool:
    """
        Whether an expression written `x as T` in place of a node needs parentheses to keep the tree: everywhere but
        assignment-level positions (initializers, arguments, elements, statements, conditional branches...).

        Parameters
        ----------
        node : TsNode
            The replaced expression.

        Returns
        ----------
        bool
            True when it needs them.
    """
    parent: TsNode | None = node.parent
    if parent is None:
        return True
    if parent.kind in LIST_PARENTS:
        return False
    if parent.kind in CALL_KINDS:
        return not any(item is node for item in parent.fields.get("arguments") or ())
    return not any(parent.fields.get(name) is node for name in LOOSE_FIELDS.get(parent.kind, ()))


# ---------------------------------------------------------------------------
# Safe fixer
# ---------------------------------------------------------------------------

class AsAssertion(Fixer):
    """
        Write an angle-bracket assertion with `as`: `<T>x` becomes `x as T`, parenthesised where the place of the
        expression needs it (`a * <T>x` becomes `a * (x as T)`). Proven by the normalised-tree proof, which reads both
        forms as one assertion.
        (Fixer)

        Attributes
        ----------
        kind : str
            `as_assertion`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
        proof : str
            `tree`.
    """

    kind = "as_assertion"
    description = "Write an angle-bracket type assertion <T>x as x as T."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the angle-bracket assertion at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits (the prefix removed, ` as T` appended), or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for node in nodes_at(context, unit, "type_assertion"):
            target: Any = node.fields.get("type")
            operand: Any = node.fields.get("expression")
            constant: bool = bool(node.fields.get("const"))
            if node.fields.get("style") != "angle" or not (constant or isinstance(target, TsNode)) or not isinstance(operand, TsNode):
                continue
            text: str = "const" if constant or not isinstance(target, TsNode) else node_text(unit, target)
            if needs_parentheses(node):
                return (Edit(node.start_offset, operand.start_offset, "("), Edit(operand.end_offset, operand.end_offset, f" as {text})"))
            return (Edit(node.start_offset, operand.start_offset, ""), Edit(operand.end_offset, operand.end_offset, f" as {text}"))
        return ()


# ---------------------------------------------------------------------------
# Unsafe fixers
# ---------------------------------------------------------------------------

class ArrayTypeForm(Fixer):
    """
        Write an array type in the other form: `Array<T>` as `T[]` and the reverse, `ReadonlyArray<T>` as
        `readonly T[]` and the reverse. Unsafe: it changes tokens.
        (Fixer)

        Attributes
        ----------
        kind : str
            `array_type`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "array_type"
    description = "Write the array type in the form of the rule (T[] or Array<T>)."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the array type at the diagnostic whose form differs from the one the check expects.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        model: ScopeModel = scopes(unit)
        parameters: Mapping[str, Any] = context.parameters or {}
        for node in nodes_at(context, unit, *ARRAY_NODE_KINDS):
            form: tuple[str, bool, TsNode, bool] | None = array_form(model, node)
            if form is None:
                continue
            expected: str = str(parameters.get("simple", "brackets") if form[3] else parameters.get("complex", "generic"))
            if expected in (form[0], "ignore"):
                continue
            return (Edit(node.start_offset, node.end_offset, array_replacement(unit, node, form)),)
        return ()


class PrimitiveTypes(Fixer):
    """
        Write a wrapper type as its primitive type: `String` becomes `string`, `Number` `number`, `Boolean` `boolean`,
        `Symbol` `symbol`. `Object` becomes `object` only when the check sets `object_type = object` (`TSCORE-D1`,
        plan 28 T-79); the Google set leaves it alone (`object` refuses primitives). Unsafe: it changes the type.
        (Fixer)

        Attributes
        ----------
        kind : str
            `primitive_types`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "primitive_types"
    description = "Write the primitive type instead of its wrapper type (String becomes string; Object only with object_type = object)."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the wrapper type name at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters (`object_type`).

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        object_type: str = str(context.parameters.get("object_type") or OBJECT_TYPE_CHOICES[0])
        for node in nodes_at(context, unit, "type_reference"):
            name: Any = node.fields.get("name")
            if name not in WRAPPER_PRIMITIVES or node.fields.get("type_arguments") or node.first is None:
                continue
            if name == "Object" and object_type != WRAPPER_PRIMITIVES[name]:
                continue
            return (Edit(node.first.offset, node.first.end_offset, WRAPPER_PRIMITIVES[name]),)
        return ()


class TypeToInterface(Fixer):
    """
        Declare an interface instead of a type alias of an object type literal: `type X = {...};` becomes
        `interface X {...}`. Unsafe: interfaces merge and type aliases do not.
        (Fixer)

        Attributes
        ----------
        kind : str
            `type_to_interface`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "type_to_interface"
    description = "Declare an interface instead of a type alias of an object type literal."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the type alias at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (keyword, `=`, final `;`), or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for alias in nodes_at(context, unit, "type_alias"):
            literal: Any = alias.fields.get("type")
            keyword: TsToken | None = alias.first
            if not isinstance(literal, TsNode) or literal.kind != "type_literal" or keyword is None or keyword.text != "type" or literal.first is None:
                continue
            equals: TsToken | None = previous_significant(unit, literal.first)
            before: TsToken | None = previous_significant(unit, equals) if equals is not None else None
            if equals is None or equals.text != "=" or before is None:
                continue
            edits: list[Edit] = [Edit(keyword.offset, keyword.end_offset, "interface"), Edit(before.end_offset, literal.start_offset, " ")]
            last: TsToken | None = alias.last
            if last is not None and last.text == ";" and last is not literal.last:
                edits.append(Edit(literal.end_offset, last.end_offset, ""))
            return tuple(edits)
        return ()


class RemoveAnnotation(Fixer):
    """
        Remove a type annotation the initializer gives already (of a variable, a parameter or a class field, plan 28
        T-83), or that repeats the type arguments of a `new` initializer (the type arguments move to the `new` expression when it has none). Unsafe: the inferred type may
        be narrower.
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_annotation`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_annotation"
    description = "Remove the type annotation inferred from the initializer (type arguments move to the new expression)."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the annotation at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for annotation in nodes_at(context, unit, "keyword_type", "type_reference"):
            owner: TsNode | None = annotation.parent
            if owner is None or owner.kind not in ANNOTATED_KINDS or owner.fields.get("type") is not annotation:
                continue
            colon: TsToken | None = previous_significant(unit, annotation.first) if annotation.first is not None else None
            before: TsToken | None = previous_significant(unit, colon) if colon is not None and colon.text == ":" else None
            if before is None:
                continue
            edits: list[Edit] = [Edit(before.end_offset, annotation.end_offset, "")]
            initializer: Any = owner.fields.get("initializer")
            arguments: Sequence[Any] = annotation.fields.get("type_arguments") or ()
            if isinstance(initializer, TsNode) and initializer.kind == "new_expression" and arguments and not initializer.fields.get("type_arguments"):
                callee: Any = initializer.fields.get("callee")
                if not isinstance(callee, TsNode):
                    continue
                text: str = ", ".join(node_text(unit, item) for item in arguments)
                edits.append(Edit(callee.end_offset, callee.end_offset, f"<{text}>"))
            return tuple(edits)
        return ()


class DoubleAssertion(Fixer):
    """
        Assert through `unknown` instead of `any` in a double assertion: `x as any as T` becomes
        `x as unknown as T`. Unsafe: it changes a type.
        (Fixer)

        Attributes
        ----------
        kind : str
            `double_assertion`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "double_assertion"
    description = "Write the intermediate type of a double assertion as unknown instead of any."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `any` at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for node in nodes_at(context, unit, "keyword_type"):
            if node.fields.get("keyword") == "any" and node.first is not None:
                return (Edit(node.first.offset, node.first.end_offset, "unknown"),)
        return ()


# ---------------------------------------------------------------------------
# Plan 28, milestone M4
# ---------------------------------------------------------------------------

class OptionalUndefined(Fixer):
    """
        Spell `undefined` in the type of an optional parameter property of an exported class (`TSGOOGLE-C15`, plan 28
        T-53): `private x?: T` becomes `private x?: T|undefined`; a function, constructor or conditional type is
        parenthesised first (`(() => void)|undefined`). A union that holds `undefined` is not reported. Unsafe: it
        changes a type.
        (Fixer)

        Attributes
        ----------
        kind : str
            `optional_undefined`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "optional_undefined"
    description = "Add |undefined to the type of the optional parameter property."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the parameter whose name is at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        location: Any = context.diagnostic.location
        for parameter in unit.nodes("parameter"):
            binding: Any = parameter.fields.get("binding")
            type_node: Any = parameter.fields.get("type")
            if (not isinstance(binding, TsNode) or binding.line != int(location.line) or binding.column != int(location.column)
                    or not parameter.fields.get("optional") or not isinstance(type_node, TsNode)):
                continue
            items: list[TsNode] = list(type_node.children) if type_node.kind == "union_type" else [type_node]
            if any(item.kind == "keyword_type" and item.fields.get("keyword") == "undefined" for item in items):
                return ()
            separator: str = " | " if type_node.kind == "union_type" and " | " in node_text(unit, type_node) else "|"
            if type_node.kind in LOOSE_TYPE_KINDS:
                return (Edit(type_node.start_offset, type_node.start_offset, "("), Edit(type_node.end_offset, type_node.end_offset, f"){separator}undefined"))
            return (Edit(type_node.end_offset, type_node.end_offset, f"{separator}undefined"),)
        return ()


class CallbackTypes(Fixer):
    """
        Write `void` for the `any` return type of a callback type (`TSCORE-D4`, plan 28 T-61): `(x: T) => any` in the
        type of a parameter or a property becomes `(x: T) => void`; on `TSCORE-D5` (plan 28 T-62) the `?` of an
        optional callback parameter is removed (`_required_parameter`). Unsafe: a caller that uses the result of the
        callback stops compiling, an implementation that relied on the parameter being optional may change (the
        checks are heuristics about intent).
        (Fixer)

        Attributes
        ----------
        kind : str
            `callback_types`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "callback_types"
    description = "Write void for the any return type of the callback type, or make its optional parameter required."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `any` at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for node in nodes_at(context, unit, "keyword_type"):
            parent: TsNode | None = node.parent
            if (node.fields.get("keyword") == "any" and node.first is not None and parent is not None and parent.kind == "function_type"
                    and parent.fields.get("return_type") is node and is_callback(parent)):
                return (Edit(node.first.offset, node.first.end_offset, "void"),)
        for parameter in nodes_at(context, unit, "parameter"):
            return _healthy(context, unit, _required_parameter(unit, parameter))
        return ()


def _required_parameter(unit: TypeScriptUnit, parameter: TsNode) -> tuple[Edit, ...]:
    """
        Edit that removes the `?` of an optional parameter of a callback type (`TSCORE-D5`, plan 28 T-62):
        `(x?: T) => void` becomes `(x: T) => void`. Refused for a parameter of a function type that is not a callback,
        a rest or `this` parameter, and a parameter after another optional one (a required parameter cannot follow
        an optional one; the earlier one is fixed first, in an earlier pass).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameter : TsNode
            The `parameter` at the diagnostic.

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or none.
    """
    owner: TsNode | None = parameter.parent
    binding: Any = parameter.fields.get("binding")
    if (owner is None or owner.kind != "function_type" or not is_callback(owner) or not parameter.fields.get("optional") or parameter.fields.get("rest")
            or parameter.fields.get("this_parameter") or not isinstance(binding, TsNode) or binding.last is None):
        return ()
    listed: Sequence[Any] = owner.fields.get("parameters") or ()
    position: int = next((index for index, item in enumerate(listed) if item is parameter), -1)
    if position < 0 or any(item.fields.get("optional") for item in listed[:position]):
        return ()
    mark: TsToken | None = next((token for token in unit.tokens[binding.last.index + 1:] if token.is_significant), None)
    if mark is None or mark.text != "?":
        return ()
    return (Edit(mark.offset, mark.end_offset, ""),)


def literal_return_type(unit: TypeScriptUnit, function: TsNode) -> str | None:
    """
        Return type of a function that only returns literals of one primitive type (plan 28, T-58): `string`, `number`
        or `boolean` (`Promise<...>` for an `async` function), which is the type TypeScript infers. Refused: a
        generator, a `return` without a value, values of several types, and a body whose last statement is not a
        `return` (a path may end without a value). Returns of nested functions do not count.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        function : TsNode
            A function declaration, function expression or arrow function.

        Returns
        ----------
        str | None
            The type, or None.
    """
    if function.fields.get("generator"):
        return None
    body: Any = function.fields.get("body")
    if not isinstance(body, TsNode):
        return None
    if body.kind != "block":
        kinds: set[str] = {literal_kind(unwrap(body, "parenthesized"))}
    else:
        statements: list[TsNode] = [child for child in body.children if child.kind not in COMMENT_NODE_KINDS]
        if not statements or statements[-1].kind != "return":
            return None
        returns: list[TsNode] = [node for node in unit.nodes("return") if node.nearest(*FUNCTION_LIKE_KINDS) is function]
        kinds = {literal_kind(unwrap(node.fields.get("argument"), "parenthesized")) for node in returns}
    if len(kinds) != 1 or not kinds <= INFERRED_RETURN_KINDS:
        return None
    kind: str = next(iter(kinds))
    return f"Promise<{kind}>" if function.fields.get("async") else kind


class AddAnnotation(Fixer):
    """
        Write the return type of an exported function that returns literals of one primitive type (`TSGOOGLE-T5`,
        plan 28 T-58): `export function f() { return 'a'; }` becomes `export function f(): string {...}`, `async`
        functions get `Promise<string>`, and an arrow function without parentheses around its parameter gets them.
        Refused: generators, overloads (not reported), a `return` without a value, values of several types or that are
        not literals, and a body that may end without a `return`. The check reports only functions that return a
        value, so `: void` is never written. On `TSGOOGLE-T4` (plan 28 T-59) it writes `: C` on an exported variable
        initialised with `new C(...)` (`_new_annotation`). Unsafe: it changes the declared API.
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_annotation`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "add_annotation"
    description = "Write the return type of the exported function when its returned literals give it, or the class of a new initializer."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the function at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        function: TsNode | None = next(iter(nodes_at(context, unit, "function_declaration")), None)
        if function is None:
            declarator: TsNode | None = next(iter(nodes_at(context, unit, "variable_declarator")), None)
            value: Any = unwrap(declarator.fields.get("initializer"), "parenthesized") if declarator is not None else None
            if declarator is not None and isinstance(value, TsNode) and value.kind == "new_expression":
                return _healthy(context, unit, _new_annotation(unit, declarator, value))
            function = value if isinstance(value, TsNode) and value.kind in ("function_expression", "arrow_function") else None
        if function is None or function.fields.get("return_type") is not None:
            return ()
        returned: str | None = literal_return_type(unit, function)
        body: Any = function.fields.get("body")
        if returned is None or not isinstance(body, TsNode) or body.first is None:
            return ()
        anchor: TsToken | None = previous_significant(unit, body.first)
        if function.kind == "arrow_function":
            anchor = previous_significant(unit, anchor) if anchor is not None and anchor.text == "=>" else None
        if anchor is None:
            return ()
        if anchor.text == ")":
            return (Edit(anchor.end_offset, anchor.end_offset, f": {returned}"),)
        parameters: Sequence[Any] = function.fields.get("parameters") or ()
        if function.kind == "arrow_function" and len(parameters) == 1 and parameters[0].last is anchor and parameters[0].first is not None:
            return (Edit(parameters[0].first.offset, parameters[0].first.offset, "("), Edit(anchor.end_offset, anchor.end_offset, f"): {returned}"))
        return ()


def _list_removal(unit: TypeScriptUnit, items: Sequence[TsNode], position: int) -> Edit | None:
    """
        Edit that removes one item of a `<...>` list: the whole list with its brackets when it is the only item, else
        the item with the comma after it (before it for the last item).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        items : Sequence[TsNode]
            The items of the list.
        position : int
            Index of the removed item.

        Returns
        ----------
        Edit | None
            The edit, or None when the brackets are not found.
    """
    first: TsToken | None = items[0].first
    last: TsToken | None = items[-1].last
    if first is None or last is None:
        return None
    opening: TsToken | None = previous_significant(unit, first)
    closing: TsToken | None = next((token for token in unit.tokens[last.index + 1:] if token.is_significant), None)
    if opening is None or closing is None or opening.text != "<" or closing.text != ">":
        return None
    if len(items) == 1:
        return Edit(opening.offset, closing.end_offset, "")
    item: TsNode = items[position]
    if position + 1 < len(items):
        return Edit(item.start_offset, items[position + 1].start_offset, "")
    return Edit(items[position - 1].end_offset, item.end_offset, "")


# Type kinds that stay one operand wherever they are written (no parentheses needed around them).
PRIMARY_TYPE_KINDS: frozenset[str] = frozenset({"type_reference", "keyword_type", "literal_type", "type_literal", "tuple_type", "array_type", "parenthesized_type",
                                                "this_type", "template_literal_type", "type_query"})

# Parent kinds where any type fits without parentheses although they are type nodes (a list item, a type argument).
LIST_TYPE_PARENTS: frozenset[str] = frozenset({"parenthesized_type", "tuple_type", "type_reference"})


def _inlined_use(unit: TypeScriptUnit, parameter: TsNode, owner: TsNode, references: Sequence[TsNode]) -> tuple[Edit, int, int] | None:
    """
        Edit that writes the constraint of a type parameter (`unknown` when it has none) in place of its single use
        (`TSCORE-H1`, plan 28 T-64): `function greet<S extends string>(s: S)` becomes `function greet(s: string)`, the
        constraint parenthesised where the place needs it. Only for a function declaration whose single use is a type
        reference among its parameters: a use in the return type would change what callers get, a use in the body is
        a second use.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        parameter : TsNode
            The `type_parameter`.
        owner : TsNode
            Its declaration.
        references : Sequence[TsNode]
            Its references.

        Returns
        ----------
        tuple[Edit, int, int] | None
            (edit, start, end of the span it rewrites), or None when refused.
    """
    if owner.kind != "function_declaration" or len(references) != 1:
        return None
    node: TsNode = references[0]
    use: TsNode | None = node if node.kind == "type_reference" else node.parent
    returned: Any = owner.fields.get("return_type")
    body: Any = owner.fields.get("body")
    if use is None or use.kind != "type_reference" or use.fields.get("type_arguments") or use.parent is None:
        return None
    for outside in (returned, body):
        if isinstance(outside, TsNode) and outside.start_offset <= use.start_offset and use.end_offset <= outside.end_offset:
            return None
    if not any(item.start_offset <= use.start_offset and use.end_offset <= item.end_offset for item in owner.fields.get("parameters") or ()):
        return None
    constraint: Any = parameter.fields.get("constraint")
    text: str = node_text(unit, constraint) if isinstance(constraint, TsNode) else "unknown"
    parent: TsNode = use.parent
    if (isinstance(constraint, TsNode) and constraint.kind not in PRIMARY_TYPE_KINDS and parent.kind.endswith("_type")
            and parent.kind not in LIST_TYPE_PARENTS):
        text = f"({text})"
    return Edit(use.start_offset, use.end_offset, text), use.start_offset, use.end_offset


def _stepwise_proven(context: FixContext, unit: TypeScriptUnit, edits: Sequence[tuple[Edit, int, int]]) -> tuple[Edit, ...]:
    """
        The edits when each one, applied alone from the last to the first, passes `TypeScriptVerifier.span_proof` on
        its own span (outside every span the file and its parse are unchanged), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : Sequence[tuple[Edit, int, int]]
            Non-overlapping edits, each with the span that holds it (the node it rewrites).

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    current: TypeScriptUnit = unit
    applied: list[Edit] = []
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    for edit, start, end in sorted(edits, key=lambda item: item[0].start, reverse=True):
        applied.append(edit)
        after: TypeScriptUnit = fixed_unit(context, applied)
        if verifier.span_proof(current, after, min(start, edit.start), max(end, edit.end)) is not None:
            return ()
        current = after
    return tuple(edit for edit, _, _ in edits)


class InlineTypeParameter(Fixer):
    """
        Remove a type parameter that is never used (`TSCORE-D2`, plan 28 T-63), and the type argument at its position
        in every explicit type argument list of the file (`f<A>()`, `new C<A>()`, `Box<A>`). Only a function, class,
        interface or type alias declared once in the file and not exported (a use in another file needs a multi-file
        fix, plan 28 C6); refused when the declaration may merge (`respect_merging`), and when the name is used
        anywhere else than as a callee, a `new` target or a type reference (a value alias could carry type arguments).
        On `TSCORE-H1` (plan 28 T-64) a parameter used once is removed the same way and its single use becomes its
        constraint (`_inlined_use`). Each edit proves that nothing outside the node it rewrites changed
        (`TypeScriptVerifier.span_proof`, applied one by one). Unsafe:
        a caller in another project would break.
        (Fixer)

        Attributes
        ----------
        kind : str
            `inline_type_parameter`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "inline_type_parameter"
    description = "Remove the unused type parameter (or write its constraint at its single use) and its type arguments in the file."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the type parameter at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        parameter: TsNode | None = next(iter(nodes_at(context, unit, "type_parameter")), None)
        owner: TsNode | None = parameter.parent if parameter is not None else None
        if parameter is None or owner is None or owner.kind not in TYPE_PARAMETER_OWNERS:
            return ()
        use: Any = next((item for item in type_parameter_uses(unit) if item.node is parameter), None)
        if use is None or use.merged:
            return ()
        inlined: tuple[Edit, int, int] | None = None
        if use.references:
            inlined = _inlined_use(unit, parameter, owner, use.references)
            if inlined is None:
                return ()
        model: ScopeModel = scopes(unit)
        name_node: TsNode | None = next((child for child in owner.children if child.kind == "identifier"), None)
        binding: Any = model.binding_of(name_node) if name_node is not None else None
        if binding is None or binding.exported or owner.fields.get("exported") or len(binding.declarations) != 1 or owner.nearest("export_declaration") is not None:
            return ()
        listed: Sequence[TsNode] = owner.fields.get("type_parameters") or ()
        position: int = next((index for index, item in enumerate(listed) if item is parameter), -1)
        removal: Edit | None = _list_removal(unit, listed, position) if position >= 0 else None
        if removal is None:
            return ()
        edits: list[tuple[Edit, int, int]] = [(removal, removal.start, removal.end)] + ([inlined] if inlined is not None else [])
        for reference in binding.references:
            node: TsNode = reference.node
            holder: TsNode | None = node if node.kind == "type_reference" else node.parent
            if holder is None or (holder is not node and (holder.kind not in CALL_KINDS or holder.fields.get("callee") is not node)):
                return ()
            arguments: Sequence[Any] = holder.fields.get("type_arguments") or ()
            if position < len(arguments):
                edit: Edit | None = _list_removal(unit, arguments, position)
                if edit is None:
                    return ()
                edits.append((edit, holder.start_offset, holder.end_offset))
        return _stepwise_proven(context, unit, edits)


# ---------------------------------------------------------------------------
# Plan 28, milestone M6
# ---------------------------------------------------------------------------

def _healthy(context: FixContext, unit: TypeScriptUnit, edits: Sequence[Edit]) -> tuple[Edit, ...]:
    """
        The edits of an unsafe type fixer when the fixed text parses with no more error nodes than the original (the
        `health` proof of plan 28, section 9.3), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : Sequence[Edit]
            The edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    if not edits:
        return ()
    after: TypeScriptUnit = fixed_unit(context, edits)
    if after.source.text == context.source.text:
        return ()
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    return tuple(edits) if verifier.health(after).errors <= verifier.health(unit).errors else ()


def _new_annotation(unit: TypeScriptUnit, declarator: TsNode, value: TsNode) -> tuple[Edit, ...]:
    """
        Edit that annotates an exported variable initialised with `new C(...)` by `: C` (`TSGOOGLE-T4`, plan 28 T-59).
        Only a class `C` declared once in the file, without type parameters, with a `new` that passes no type
        arguments: an imported or global class may be generic (`C` alone would not compile), and type arguments
        written on the annotation are reported by `TSGOOGLE-T2` (`redundant_type_arguments`), with or without the same
        arguments on the `new`. Refused for a destructuring declarator and a declarator that has a type already.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        declarator : TsNode
            The `variable_declarator`.
        value : TsNode
            Its `new_expression` initializer (parentheses removed).

        Returns
        ----------
        tuple[Edit, ...]
            The edit, or none.
    """
    binding: Any = declarator.fields.get("binding")
    callee: Any = value.fields.get("callee")
    if (not isinstance(binding, TsNode) or binding.kind != "identifier" or declarator.fields.get("type") is not None or value.fields.get("type_arguments")
            or not isinstance(callee, TsNode) or callee.kind != "identifier"):
        return ()
    model: ScopeModel = scopes(unit)
    target: Any = model.binding_of(callee)
    declaration: Any = target.declarations[0] if target is not None and len(target.declarations) == 1 else None
    if not isinstance(declaration, TsNode) or declaration.kind != "class_declaration" or declaration.fields.get("type_parameters") \
            or declaration.fields.get("abstract"):
        return ()
    return (Edit(binding.end_offset, binding.end_offset, f": {callee.name}"),)


# Parent kinds a type can be widened in with `| x` without parentheses (a union, a list item, a type argument, a
# function type return); any other type kind gets parentheses, a declaration slot never needs them.
OPEN_TYPE_PARENTS: frozenset[str] = frozenset({"union_type", "parenthesized_type", "tuple_type", "type_reference", "function_type", "constructor_type"})

# Parent kinds where a type reference cannot become a union (`extends`, `implements`).
CLOSED_TYPE_PARENTS: frozenset[str] = frozenset({"heritage_clause", "type_query", "import_type"})

# Declarations whose `optional` flag already adds `undefined` to their type (`x?: T`).
OPTIONAL_HOLDERS: frozenset[str] = frozenset({"parameter", "property_signature", "property_declaration"})

# Nullish keywords `inline_nullable` moves out of an alias (plan 28, T-60).
NULLISH_KEYWORDS: frozenset[str] = frozenset({"null", "undefined"})

# Tokens `inline_nullable` adds at the uses of an alias, which `bindings_proof` accepts as insertions.
NULLISH_INSERTED: frozenset[str] = frozenset({"|", "(", ")", "null", "undefined"})


def _needs_type_parentheses(node: TsNode) -> bool:
    """
        Whether a type written in place of a node and widened to a union or a function type needs parentheses there:
        inside any type operator (array element, `keyof`, intersection, indexed access, conditional...), not in a
        declaration slot, a union, a tuple, a type argument or a function return type.

        Parameters
        ----------
        node : TsNode
            The replaced type node.

        Returns
        ----------
        bool
            True when it needs them.
    """
    parent: TsNode | None = node.parent
    return parent is not None and parent.kind.endswith("_type") and parent.kind not in OPEN_TYPE_PARENTS


def _union_members(node: TsNode) -> list[TsNode]:
    """
        Members of a union type (its children), or the type itself when it is no union.

        Parameters
        ----------
        node : TsNode
            A type node.

        Returns
        ----------
        list[TsNode]
            The members.
    """
    return list(node.children) if node.kind == "union_type" else [node]


def _has_keyword(members: Sequence[TsNode], keyword: str) -> bool:
    """
        Whether one member of a union is a keyword type (through parentheses).

        Parameters
        ----------
        members : Sequence[TsNode]
            The members.
        keyword : str
            `null` or `undefined`.

        Returns
        ----------
        bool
            True when one is.
    """
    for item in members:
        inner: Any = unwrap(item, "parenthesized_type")
        if inner.kind == "keyword_type" and inner.fields.get("keyword") == keyword:
            return True
    return False


class InlineNullable(Fixer):
    """
        Move `null` or `undefined` out of a type alias to its uses (`TSGOOGLE-T6`, plan 28 T-60): the member is removed
        from the union of the alias and `| null` (or `| undefined`) is added at every use of the alias in the file,
        parenthesised inside a type operator (`(Alias | null)[]`). A use already in a union holding the keyword gets
        nothing, and a use typing an optional parameter or property (`x?: Alias`) gets no `| undefined` (the `?`
        holds it). Refused: an exported alias (its uses in other files), an alias used in its own definition, in an
        `extends` or `implements` clause or a `typeof`, a member nested in an inner union, and an alias left with no
        member. Unsafe: the alias means another type; proven by `TypeScriptVerifier.bindings_proof` (the removal, then
        the insertions keep every reference bound as it was).
        (Fixer)

        Attributes
        ----------
        kind : str
            `inline_nullable`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "inline_nullable"
    description = "Move null or undefined out of the type alias to the places that use it."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the alias member at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        member: TsNode | None = next((node for node in nodes_at(context, unit, "keyword_type") if node.fields.get("keyword") in NULLISH_KEYWORDS), None)
        alias: TsNode | None = member.nearest("type_alias") if member is not None else None
        if member is None or alias is None or alias.fields.get("exported") or alias.nearest("export_declaration") is not None:
            return ()
        keyword: str = str(member.fields.get("keyword"))
        item: TsNode = member
        while item.parent is not None and item.parent.kind == "parenthesized_type":
            item = item.parent
        root: Any = unwrap(alias.fields.get("type"), "parenthesized_type")
        if item.parent is not root or not isinstance(root, TsNode) or root.kind != "union_type":
            return ()
        members: list[TsNode] = list(root.children)
        position: int = next((index for index, child in enumerate(members) if child is item), -1)
        if position < 0 or len(members) < 2:
            return ()
        removal: Edit = (Edit(item.start_offset, members[position + 1].start_offset, "") if position == 0
                         else Edit(members[position - 1].end_offset, item.end_offset, ""))
        model: ScopeModel = scopes(unit)
        name_node: TsNode | None = next((child for child in alias.children if child.kind == "identifier"), None)
        binding: Any = model.binding_of(name_node) if name_node is not None else None
        if binding is None or binding.exported or len(binding.declarations) != 1:
            return ()
        separator: str = " | " if " | " in node_text(unit, root) else "|"
        additions: list[Edit] = []
        for reference in binding.references:
            node: TsNode = reference.node
            use: TsNode = node if node.kind == "type_reference" else node.parent if node.parent is not None and node.parent.kind == "type_reference" else node
            parent: TsNode | None = use.parent
            if use.kind != "type_reference" or parent is None or parent.kind in CLOSED_TYPE_PARENTS or use.nearest("type_alias") is alias:
                return ()
            if parent.kind == "union_type" and _has_keyword(list(parent.children), keyword):
                continue
            if keyword == "undefined" and parent.kind in OPTIONAL_HOLDERS and parent.fields.get("optional") and parent.fields.get("type") is use:
                continue
            if _needs_type_parentheses(use):
                additions += [Edit(use.start_offset, use.start_offset, "("), Edit(use.end_offset, use.end_offset, f"{separator}{keyword})")]
            else:
                additions.append(Edit(use.end_offset, use.end_offset, f"{separator}{keyword}"))
        verifier: TypeScriptVerifier = TypeScriptVerifier()
        middle: TypeScriptUnit = fixed_unit(context, (removal,))
        removed: frozenset[str] = frozenset(token.text for token in unit.tokens[item.first.index:item.last.index + 1] if token.is_significant) | {"|"} \
            if item.first is not None and item.last is not None else frozenset()
        if not removed or verifier.bindings_proof(middle, unit, {}, removed) is not None:
            return ()
        edits: tuple[Edit, ...] = (removal, *additions)
        after: TypeScriptUnit = fixed_unit(context, edits)
        if additions and verifier.bindings_proof(middle, after, {}, NULLISH_INSERTED) is not None:
            return ()
        return edits


def _function_type_text(node: TsNode) -> str:
    """
        Function type written in place of `Function` (plan 28, T-66): `(...args: unknown[]) => unknown`, parenthesised
        inside a union or another type operator. Never `any` (`TSCORE-D3`).

        Parameters
        ----------
        node : TsNode
            The `Function` type reference.

        Returns
        ----------
        str
            The text.
    """
    text: str = "(...args: unknown[]) => unknown"
    parent: TsNode | None = node.parent
    if parent is not None and (parent.kind == "union_type" or _needs_type_parentheses(node)):
        return f"({text})"
    return text


class FunctionType(Fixer):
    """
        Write a function type instead of the global `Function` type (`TSCORE-H5`, plan 28 T-66): `Function` becomes
        `(...args: unknown[]) => unknown`, parenthesised in a union or a type operator. Refused for a qualified name, a
        name with type arguments, and `Function` in an `extends` or `implements` clause (a local type named `Function`
        is not reported). Unsafe: a call that used the result as a specific type stops compiling.
        (Fixer)

        Attributes
        ----------
        kind : str
            `function_type`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "function_type"
    description = "Write the function type (...args: unknown[]) => unknown instead of Function."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edit of the type reference at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        for node in nodes_at(context, unit, "type_reference"):
            parent: TsNode | None = node.parent
            if node.fields.get("name") != "Function" or node.fields.get("type_arguments") or parent is None or parent.kind in CLOSED_TYPE_PARENTS:
                continue
            return _healthy(context, unit, (Edit(node.start_offset, node.end_offset, _function_type_text(node)),))
        return ()


# Token kinds of comments: an overload group holding one is refused by `merge_overloads` (JSDoc per overload).
COMMENT_TOKEN_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Type kinds that a union member written next to others needs parentheses around (`(() => void) | string`).
LOOSE_MEMBER_KINDS: frozenset[str] = frozenset({"function_type", "constructor_type", "conditional_type"})


def _whole_lines(text: str, node: TsNode) -> tuple[int, int] | None:
    """
        Lines a node fills alone: from the start of its first line to the start of the line after its last one.

        Parameters
        ----------
        text : str
            Text of the file.
        node : TsNode
            The node.

        Returns
        ----------
        tuple[int, int] | None
            (start, end) offsets, or None when other text shares one of its lines.
    """
    start: int = max(text.rfind("\n", 0, node.start_offset), text.rfind("\r", 0, node.start_offset)) + 1
    end: int = node.end_offset
    while end < len(text) and text[end] not in "\r\n":
        end += 1
    if text[start:node.start_offset].strip() or text[node.end_offset:end].strip():
        return None
    if text.startswith("\r\n", end):
        return start, end + 2
    return start, min(end + 1, len(text))


def _outer(node: TsNode) -> TsNode:
    """
        The statement of a signature: its `export` declaration when it is exported, else itself.

        Parameters
        ----------
        node : TsNode
            The signature.

        Returns
        ----------
        TsNode
            The statement.
    """
    return node.parent if node.parent is not None and node.parent.kind == "export_declaration" else node


def _member_text(unit: TypeScriptUnit, node: Any) -> str:
    """
        Text of a type written as one member of a union: parenthesised when it is a function, constructor or
        conditional type.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : Any
            The type node.

        Returns
        ----------
        str
            The text.
    """
    text: str = node_text(unit, node)
    return f"({text})" if node.kind in LOOSE_MEMBER_KINDS else text


class MergeOverloads(Fixer):
    """
        Merge or reorder the overload signatures of one name (plan 28, T-65; overloads without an implementation, in
        a `declare` statement list, an interface or a type literal):

        - `TSCORE-D8` (`trailing_parameters`): overloads that each add trailing parameters to the one before become
          the longest one with those parameters optional; proposed at the longest overload;
        - `TSCORE-D6` (`callback_arity`): of two overloads that differ only by the arity of a callback, the one with
          the longest callback is kept;
        - `TSCORE-D9` (`single_position_union`): two overloads that differ only by the type of one parameter become
          the first one with the union of both types;
        - `TSCORE-D7` (`general_before_specific`): the general overload moves after the last overload of the group
          (calls may now pick another overload: intended).

        Refused: a group with an implementation, different return types (but for D7), a comment or JSDoc between the
        overloads (a JSDoc per overload), an overload that shares a line, rest parameters, and groups of more than two overloads for
        D6 and D9. Unsafe: the declared API changes; proven by `health` (and, for D7, by the same lines being kept).
        (Fixer)

        Attributes
        ----------
        kind : str
            `merge_overloads`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "merge_overloads"
    description = "Merge the overloads into one signature (optional parameters, a union, the longest callback) or move the general overload last."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the overload group of the signature at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters (`check`).

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analysed(context)
        location: Any = context.diagnostic.location
        line: int = int(location.line)
        column: int = int(location.column)
        group: list[Any] | None = next((items for items in overload_groups(unit) if any(item.node.line == line and item.node.column == column for item in items)), None)
        check: str = str((context.parameters or {}).get("check", ""))
        if group is None or any(item.implementation for item in group) or any(_has_rest(item) for item in group):
            return ()
        if check != "general_before_specific" and len({item.returns for item in group}) != 1:
            return ()
        text: str = context.source.text
        spans: list[tuple[int, int] | None] = [_whole_lines(text, _outer(item.node)) for item in group]
        if any(span is None for span in spans):
            return ()
        first: TsNode = _outer(group[0].node)
        last: TsNode = _outer(group[-1].node)
        if first.first is None or last.first is None or any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[first.first.index:last.first.index]):
            return ()
        target: int = next(index for index, item in enumerate(group) if item.node.line == line and item.node.column == column)
        lines: list[tuple[int, int]] = [span for span in spans if span is not None]
        if check == "trailing_parameters":
            return _healthy(context, unit, self._trailing(group, lines, target))
        if check == "callback_arity":
            return _healthy(context, unit, self._arity(unit, group, lines))
        if check == "single_position_union":
            return _healthy(context, unit, self._union(unit, group, lines))
        if check == "general_before_specific":
            return self._reorder(context, unit, group, lines, target)
        return ()

    @staticmethod
    def _trailing(group: list[Any], lines: list[tuple[int, int]], target: int) -> tuple[Edit, ...]:
        """
            D8: keep the last overload, its parameters past the shortest overload made optional, and remove the others;
            every overload must extend the one before it by trailing parameters.

            Parameters
            ----------
            group : list[Any]
                The signatures (`Signature`), in source order.
            lines : list[tuple[int, int]]
                The lines of each one.
            target : int
                Index of the signature at the diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if target != len(group) - 1:
            return ()
        for earlier, later in zip(group, group[1:]):
            if len(earlier.parameters) >= len(later.parameters) or [item[:2] for item in later.parameters[:len(earlier.parameters)]] != \
                    [item[:2] for item in earlier.parameters]:
                return ()
        kept: TsNode = group[-1].node
        edits: list[Edit] = [Edit(start, end, "") for start, end in lines[:-1]]
        for parameter in list(kept.fields.get("parameters") or ())[len(group[0].parameters):]:
            binding: Any = parameter.fields.get("binding")
            if not isinstance(binding, TsNode) or parameter.fields.get("this_parameter"):
                return ()
            if not parameter.fields.get("optional"):
                edits.append(Edit(binding.end_offset, binding.end_offset, "?"))
        return tuple(edits)

    @staticmethod
    def _arity(unit: TypeScriptUnit, group: list[Any], lines: list[tuple[int, int]]) -> tuple[Edit, ...]:
        """
            D6: of two overloads that differ only by the arity of one callback, remove the one with the shorter
            callback.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            group : list[Any]
                The two signatures.
            lines : list[tuple[int, int]]
                Their lines.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        if len(group) != 2 or len(group[0].parameters) != len(group[1].parameters):
            return ()
        positions: list[int] = _differences(group[0], group[1])
        if len(positions) != 1:
            return ()
        position: int = positions[0]
        one: Any = group[0].callbacks[position]
        other: Any = group[1].callbacks[position]
        if not _callback_arity(unit, one, other):
            return ()
        shorter: int = 0 if len(one.fields.get("parameters") or ()) < len(other.fields.get("parameters") or ()) else 1
        start, end = lines[shorter]
        return (Edit(start, end, ""),)

    @staticmethod
    def _union(unit: TypeScriptUnit, group: list[Any], lines: list[tuple[int, int]]) -> tuple[Edit, ...]:
        """
            D9: two overloads that differ only by the type of one parameter (same optionality, not callbacks of
            another arity) become the first one with the union of both types; the second one is removed.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            group : list[Any]
                The two signatures.
            lines : list[tuple[int, int]]
                Their lines.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if len(group) != 2 or len(group[0].parameters) != len(group[1].parameters):
            return ()
        positions: list[int] = _differences(group[0], group[1])
        if len(positions) != 1:
            return ()
        position: int = positions[0]
        if group[0].parameters[position][1] != group[1].parameters[position][1] or _callback_arity(unit, group[0].callbacks[position], group[1].callbacks[position]):
            return ()
        kept: Any = (group[0].node.fields.get("parameters") or ())[position]
        dropped: Any = (group[1].node.fields.get("parameters") or ())[position]
        old: Any = kept.fields.get("type")
        new: Any = dropped.fields.get("type")
        if not isinstance(old, TsNode) or not isinstance(new, TsNode):
            return ()
        separator: str = " | " if " | " in unit.source.text else "|"
        start, end = lines[1]
        return Edit(old.start_offset, old.end_offset, f"{_member_text(unit, old)}{separator}{_member_text(unit, new)}"), Edit(start, end, "")

    @staticmethod
    def _reorder(context: FixContext, unit: TypeScriptUnit, group: list[Any], lines: list[tuple[int, int]], target: int) -> tuple[Edit, ...]:
        """
            D7: move the general overload at the diagnostic after the last overload of the group. Proven by `health`
            and by the lines of the group being the same, in another order.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                The unit.
            group : list[Any]
                The signatures.
            lines : list[tuple[int, int]]
                Their lines.
            target : int
                Index of the general overload.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if target == len(group) - 1:
            return ()
        text: str = context.source.text
        start, end = lines[target]
        block: str = text[start:end]
        anchor: int = lines[-1][1]
        if not block.endswith(("\n", "\r")):
            return ()
        if anchor >= len(text) and not text.endswith(("\n", "\r")):
            return ()
        edits: tuple[Edit, ...] = (Edit(start, end, ""), Edit(anchor, anchor, block))
        region: str = text[lines[0][0]:anchor]
        moved: str = apply_edits(text, edits)[lines[0][0]:anchor]
        if sorted(region.splitlines()) != sorted(moved.splitlines()):
            return ()
        return _healthy(context, unit, edits)


# Fixer instances of this family: safe ones first.
FIXERS: tuple[Fixer, ...] = (AsAssertion(), ArrayTypeForm(), PrimitiveTypes(), TypeToInterface(), RemoveAnnotation(), DoubleAssertion(), OptionalUndefined(),
                             CallbackTypes(), AddAnnotation(), InlineTypeParameter(), InlineNullable(), FunctionType(), MergeOverloads())
