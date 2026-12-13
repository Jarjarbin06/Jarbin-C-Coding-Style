"""
    Function conversion fixers (plan 28, TS7): `function_to_arrow` (T-14) turns a function expression into an arrow
    function. The conversion helper `arrow_edits` holds the guards every function conversion needs (`this`,
    `arguments`, `new.target`, `super`, own-name recursion, generators, `new` and `.prototype`, a `this` parameter) and
    writes the edits, with the parentheses an arrow needs where a function expression did not (callee, operand) and
    `<T,>` in a `.tsx` file. The fixer is unsafe: it proves its edits change nothing outside the function
    (`TypeScriptVerifier.span_proof`) before it proposes them. `rest_parameter` (T-19) replaces the `arguments` object
    by a rest parameter and `pattern_default` (T-33) moves the default of a destructured parameter into its pattern.
"""
import re
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES, TSX_KIND
from jccs_typescript.fixers.proofs import fixed_unit, indent_step, line_indent, removal_proven, span_proven
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source, kind_of


__all__ = [
    "ArrowToDeclaration", "BlockBody", "FIXERS", "FunctionToArrow", "PatternDefault", "RemoveTrailingParameters", "RestParameter", "arrow_edits", "bound_function", "conversion_refusal",
    "declaration_edits", "declaration_refusal", "trailing_refusal",
]


# Parents where an arrow function stands without parentheses, with the fields that must not hold the function (an
# arrow is an AssignmentExpression: it cannot be a callee, an object or an operand without parentheses).
ARROW_PARENTS: dict[str, frozenset[str]] = {
    "call": frozenset({"callee"}), "new_expression": frozenset({"callee"}), "variable_declarator": frozenset(), "array_literal": frozenset(),
    "property_assignment": frozenset(), "conditional": frozenset({"condition"}), "parameter": frozenset(), "return": frozenset(),
    "throw": frozenset(), "yield": frozenset(), "parenthesized": frozenset(), "template_literal": frozenset(), "spread": frozenset(),
    "comma": frozenset(), "assignment": frozenset({"left"}), "property_declaration": frozenset(), "binding_element": frozenset(),
    "jsx_expression": frozenset(),
}

# Kinds that wrap an expression without changing it (`(f)`, `f!`, `f as T`): a `new` or `.prototype` seen through them
# still reaches the function.
WRAPPER_KINDS: frozenset[str] = frozenset({"parenthesized", "non_null", "as_expression", "type_assertion", "satisfies_expression"})

# Comment token kinds: a comment where the fixer removes or replaces tokens refuses the fix.
COMMENT_TOKEN_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# `@param` tag of a JSDoc line (the braces of a type are allowed): the name is group 1.
PARAM_TAG: re.Pattern[str] = re.compile(r"@param\s+(?:\{[^}]*\}\s*)?\[?([A-Za-z_$][\w$]*)")

# Check of `typescript:functions` that reports `f.bind(this)` (TSGOOGLE-F6): its diagnostic is at the call.
BIND_CHECK: str = "bind_this"


def _outer(node: TsNode) -> TsNode:
    """
        The outermost wrapper of an expression (`((f))` gives the outer parentheses).

        Parameters
        ----------
        node : TsNode
            The expression.

        Returns
        ----------
        TsNode
            The node itself or its outermost wrapper.
    """
    current: TsNode = node
    while current.parent is not None and current.parent.kind in WRAPPER_KINDS:
        current = current.parent
    return current


def _constructed(node: TsNode) -> bool:
    """
        Whether an expression is called with `new` or has its `.prototype` read (through wrappers).

        Parameters
        ----------
        node : TsNode
            The expression (a function, or a reference to it).

        Returns
        ----------
        bool
            True when it is.
    """
    outer: TsNode = _outer(node)
    parent: TsNode | None = outer.parent
    if parent is None:
        return False
    if parent.kind == "new_expression" and parent.fields.get("callee") is outer:
        return True
    return parent.kind == "member_access" and parent.fields.get("object") is outer and parent.fields.get("member") == "prototype"


def _named_binding(model: ScopeModel, node: TsNode) -> Binding | None:
    """
        The binding a function expression is stored in: the variable it initialises, or the identifier it is assigned
        to.

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        node : TsNode
            The function expression.

        Returns
        ----------
        Binding | None
            The binding, or None.
    """
    outer: TsNode = _outer(node)
    parent: TsNode | None = outer.parent
    if parent is None:
        return None
    target: Any = None
    if parent.kind == "variable_declarator" and parent.fields.get("initializer") is outer:
        target = parent.fields.get("binding")
    elif parent.kind == "assignment" and parent.fields.get("right") is outer and parent.fields.get("operator") == "=":
        target = parent.fields.get("left")
    if not isinstance(target, TsNode) or target.kind != "identifier":
        return None
    binding: Binding | None = model.binding_of(target)
    if binding is None:
        reference: Any = model.reference_of(target)
        binding = reference.binding if reference is not None else None
    return binding


def conversion_refusal(unit: TypeScriptUnit, model: ScopeModel, node: TsNode, bound: TsNode | None = None) -> str | None:
    """
        Why a function expression cannot become an arrow function (plan 28, TS7 guards).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        node : TsNode
            The `function_expression`.
        bound : TsNode | None
            The `f.bind(this)` call the function is the object of (plan 28, T-15): `this` is then the `this` around the
            call, as in an arrow function, so a use of `this` is allowed; `new` and `.prototype` are looked for on the
            call. None: a plain function expression.

        Returns
        ----------
        str | None
            The reason, or None when the conversion keeps the meaning the guards can see.
    """
    if node.fields.get("generator"):
        return "a generator has no arrow form"
    if (bound is None and model.uses_this(node)) or model.uses_arguments(node) or model.uses_new_target(node):
        return "the function uses this, arguments or new.target"
    if node.first is None or node.last is None or any(token.text == "super" and token.is_significant for token in unit.tokens[node.first.index:node.last.index + 1]):
        return "the function uses super"
    parameters: tuple[Any, ...] = tuple(node.fields.get("parameters", ()) or ())
    if parameters and isinstance(parameters[0], TsNode) and parameters[0].fields.get("this_parameter"):
        return "the function declares a this parameter"
    name: Any = node.children[0] if node.fields.get("named") and node.children else None
    if isinstance(name, TsNode) and name.kind == "identifier":
        own: Binding | None = model.binding_of(name)
        if own is not None and own.references:
            return "the function refers to its own name"
    if _constructed(node if bound is None else bound):
        return "the function is called with new or its prototype is read"
    binding: Binding | None = _named_binding(model, node if bound is None else bound)
    if binding is not None:
        if binding.exported:
            return "the function is exported: another file may call it with new"
        if any(_constructed(reference.node) for reference in binding.references if not reference.in_type):
            return "the function is called with new or its prototype is read"
    return None


def _needs_parentheses(node: TsNode) -> bool:
    """
        Whether an arrow function written where a function expression stands needs parentheses.

        Parameters
        ----------
        node : TsNode
            The function expression.

        Returns
        ----------
        bool
            True outside the parents of `ARROW_PARENTS` (or in one of their forbidden fields).
    """
    parent: TsNode | None = node.parent
    if parent is None:
        return True
    if parent.kind == "arrow_function":
        return parent.fields.get("body") is not node
    forbidden: frozenset[str] | None = ARROW_PARENTS.get(parent.kind)
    if forbidden is None:
        return True
    return any(parent.fields.get(field) is node for field in forbidden)


def _next_significant(unit: TypeScriptUnit, index: int) -> TsToken | None:
    """
        The first significant token at or after a token index.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        index : int
            Token index.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    while index < len(unit.tokens):
        if unit.tokens[index].is_significant:
            return unit.tokens[index]
        index += 1
    return None


def _comment_between(unit: TypeScriptUnit, first: int, last: int) -> bool:
    """
        Whether a comment sits between two token indexes (exclusive).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        first : int
            Index of the token before.
        last : int
            Index of the token after.

        Returns
        ----------
        bool
            True when one does.
    """
    return any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[first + 1:last])


def arrow_edits(unit: TypeScriptUnit, model: ScopeModel, node: TsNode, bound: TsNode | None = None) -> tuple[Edit, ...]:
    """
        Edits that write a function expression as an arrow function: `async`, type parameters, parameters and return
        type kept, `function` and the name removed, `=>` before the body, parentheses around the arrow where it needs
        them, and `<T,>` for a single unconstrained type parameter of a `.tsx` file (`<T>` would open a JSX element).
        With `bound`, the `.bind(this)` of the call is removed too and the arrow takes the place of the call.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        node : TsNode
            The `function_expression`.
        bound : TsNode | None
            The `f.bind(this)` call whose object is the function (plan 28, T-15), or None.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none when a guard refuses the conversion or a comment is in the way.
    """
    if conversion_refusal(unit, model, node, bound) is not None or node.first is None:
        return ()
    body: Any = node.fields.get("body")
    if not isinstance(body, TsNode) or body.first is None:
        return ()
    keyword: TsToken | None = next((token for token in unit.tokens[node.first.index:body.first.index] if token.text == "function" and token.is_significant), None)
    if keyword is None:
        return ()
    signature: TsToken | None = _next_significant(unit, keyword.index + 1)
    if signature is not None and node.fields.get("named"):
        signature = _next_significant(unit, signature.index + 1)
    if signature is None or signature.text not in ("(", "<") or _comment_between(unit, keyword.index, signature.index):
        return ()
    before_body: TsToken | None = next((unit.tokens[index] for index in range(body.first.index - 1, -1, -1) if unit.tokens[index].is_significant), None)
    if before_body is None or _comment_between(unit, before_body.index, body.first.index):
        return ()
    edits: list[Edit] = [Edit(keyword.offset, signature.offset, ""), Edit(before_body.end_offset, body.first.offset, " => ")]
    type_parameters: tuple[Any, ...] = tuple(node.fields.get("type_parameters", ()) or ())
    if kind_of(unit.source) == TSX_KIND and len(type_parameters) == 1 and isinstance(type_parameters[0], TsNode) and type_parameters[0].last is not None:
        following: TsToken | None = _next_significant(unit, type_parameters[0].last.index + 1)
        if not type_parameters[0].fields.get("has_constraint") and following is not None and following.text != ",":
            edits.append(Edit(type_parameters[0].end_offset, type_parameters[0].end_offset, ","))
    if bound is not None:
        return _unbind_edits(unit, node, bound, keyword, signature, edits)
    if _needs_parentheses(node):
        if keyword.offset == node.start_offset:
            edits[0] = Edit(keyword.offset, signature.offset, "(")
        else:
            edits.append(Edit(node.start_offset, node.start_offset, "("))
        edits.append(Edit(node.end_offset, node.end_offset, ")"))
    return tuple(sorted(edits, key=lambda item: (item.start, item.end)))


def _unbind_edits(unit: TypeScriptUnit, node: TsNode, bound: TsNode, keyword: TsToken, signature: TsToken, edits: list[Edit]) -> tuple[Edit, ...]:
    """
        The arrow edits of a function written `function () {...}.bind(this)`, with the `.bind(this)` removed: the arrow
        takes the place of the call, in parentheses where the call stood without them (an operand, a callee); a
        function already in parentheses keeps them.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The `function_expression`.
        bound : TsNode
            The `bind` call.
        keyword : TsToken
            The `function` keyword.
        signature : TsToken
            The token after `function` and the name (`(` or `<`).
        edits : list[Edit]
            The arrow edits of the function alone.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none when a comment sits in `.bind(this)`.
    """
    outer: TsNode = _outer(node)
    if outer.last is None or bound.last is None or _comment_between(unit, outer.last.index, bound.last.index + 1):
        return ()
    wrap: bool = outer is node and _needs_parentheses(bound)
    edits.append(Edit(outer.end_offset, bound.end_offset, ")" if wrap else ""))
    if wrap:
        if keyword.offset == node.start_offset:
            edits[0] = Edit(keyword.offset, signature.offset, "(")
        else:
            edits.append(Edit(node.start_offset, node.start_offset, "("))
    return tuple(sorted(edits, key=lambda item: (item.start, item.end)))


def bound_function(node: TsNode) -> TsNode | None:
    """
        The function expression of a `function () {...}.bind(this)` call (plan 28, T-15): one `this` argument, the
        object a function expression (in parentheses or not). `this.method.bind(this)` and `.bind(this, extra)` have
        none.

        Parameters
        ----------
        node : TsNode
            A `call`.

        Returns
        ----------
        TsNode | None
            The `function_expression`, or None.
    """
    callee: Any = node.fields.get("callee")
    arguments: tuple[Any, ...] = tuple(node.fields.get("arguments", ()) or ())
    if node.fields.get("optional") or not isinstance(callee, TsNode) or callee.kind != "member_access" or callee.fields.get("member") != "bind":
        return None
    if callee.fields.get("optional") or node.fields.get("type_arguments") or len(arguments) != 1 or not isinstance(arguments[0], TsNode) or arguments[0].kind != "this":
        return None
    target: Any = callee.fields.get("object")
    while isinstance(target, TsNode) and target.kind == "parenthesized":
        target = target.fields.get("expression")
    return target if isinstance(target, TsNode) and target.kind == "function_expression" else None


class FunctionToArrow(Fixer):
    """
        Write a function expression as an arrow function (`TSGOOGLE-F3`, `TSCORE-S1`, `TSGOOGLE-F6`; plan 28, T-14):
        `function (a: T): R { ... }` becomes `(a: T): R => { ... }`, keeping `async`, the type parameters and the return
        type. Refused for a generator, a function that uses `this`, `arguments`, `new.target` or `super`, a named
        expression that refers to its own name, a function with a `this` parameter, a function called with `new` or
        whose `.prototype` is read (directly or through the variable it is stored in), an exported variable, and a
        comment where tokens are removed. For `TSGOOGLE-F6` (plan 28, T-15), `function () {...}.bind(this)` becomes
        the arrow in place of the call, `this` allowed (the bound `this` is the arrow's); `this.m.bind(this)` and
        `.bind(this, extra)` are refused. Unsafe: the function loses its own `this` and `.name`; it proposes its edits
        only when `TypeScriptVerifier.span_proof` shows the rest of the file parses as before.
        (Fixer)

        Attributes
        ----------
        kind : str
            `function_to_arrow`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "function_to_arrow"
    description = "Replace the function expression by an arrow function."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Convert the function expression at the diagnostic.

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
        location: Any = context.diagnostic.location
        line: int = int(location.line)
        column: int = int(location.column)
        for call in unit.nodes("call"):
            function: TsNode | None = bound_function(call) if (call.line, call.column) == (line, column) else None
            if function is not None:
                return span_proven(context, unit, arrow_edits(unit, scopes(unit), function, call), call)
        if context.parameters.get("check") == BIND_CHECK:
            return ()
        node: TsNode | None = next((item for item in unit.nodes("function_expression") if item.line == line and item.column == column), None)
        if node is None:
            return ()
        return span_proven(context, unit, arrow_edits(unit, scopes(unit), node), node)


# ---------------------------------------------------------------------------
# Declarations, bodies and parameters (plan 28, T-16, T-17, T-20)
# ---------------------------------------------------------------------------

# Methods of a callback whose result is used: a concise body passed to them keeps its value (plan 28, T-17).
VALUE_CALLBACK_METHODS: frozenset[str] = frozenset({"then", "catch", "finally", "map", "flatMap", "filter", "reduce", "reduceRight", "find", "findIndex",
                                                    "findLast", "findLastIndex", "some", "every", "sort", "toSorted"})

# Function kinds whose trailing parameters `remove_trailing_parameters` may remove (methods and accessors are refused).
TRIMMED_FUNCTION_KINDS: frozenset[str] = frozenset({"function_declaration", "function_expression", "arrow_function"})


def _significant_before(unit: TypeScriptUnit, index: int) -> TsToken | None:
    """
        The last significant token before a token index.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        index : int
            Token index.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    for position in range(index - 1, -1, -1):
        if unit.tokens[position].is_significant:
            return unit.tokens[position]
    return None


def _bare(node: Any) -> Any:
    """
        An expression without its parentheses.

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        Any
            The innermost expression.
    """
    while isinstance(node, TsNode) and node.kind == "parenthesized":
        node = node.fields.get("expression")
    return node


def _module_statement(statement: TsNode) -> bool:
    """
        Whether a statement is at the top level of the file, directly or under a named `export`.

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
        if parent.fields.get("form") != "named":
            return False
        parent = parent.parent
    return parent is not None and parent.kind == "file"


def declaration_refusal(unit: TypeScriptUnit, model: ScopeModel, declarator: TsNode) -> str | None:
    """
        Why a `const f = <function>;` statement cannot become a function declaration (plan 28, T-16).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        declarator : TsNode
            The `variable_declarator`.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    statement: TsNode | None = declarator.parent
    if statement is None or statement.kind != "variable_statement" or statement.fields.get("keyword") != "const" or statement.fields.get("ambient"):
        return "only a const statement becomes a function declaration"
    if [child for child in statement.children if child.kind == "variable_declarator"] != [declarator] or not _module_statement(statement):
        return "only a module-level statement of one declarator is converted"
    if declarator.fields.get("type") is not None or declarator.fields.get("definite"):
        return "a typed variable may hold an arrow function"
    function: Any = declarator.fields.get("initializer")
    name: Any = declarator.fields.get("binding")
    if not isinstance(function, TsNode) or function.kind not in ("arrow_function", "function_expression") or not isinstance(name, TsNode) or name.kind != "identifier":
        return "the initializer is not a function"
    if function.kind == "arrow_function" and (model.uses_this(function) or model.uses_arguments(function) or model.uses_new_target(function)):
        return "the arrow function uses this, arguments or new.target"
    if function.first is None or function.last is None or any(token.text == "super" and token.is_significant for token in unit.tokens[function.first.index:function.last.index + 1]):
        return "the function uses super"
    if function.kind == "function_expression" and function.fields.get("named"):
        return "a named function expression keeps its own name"
    binding: Binding | None = model.binding_of(name)
    if binding is None:
        return "the variable has no binding"
    if any(reference.node.start_offset < statement.start_offset for reference in binding.references):
        return "the function is used before its declaration (hoisting would change)"
    return None


def declaration_edits(unit: TypeScriptUnit, declarator: TsNode, step: str, eol: str) -> tuple[Edit, ...]:
    """
        Edits that write `const f = (a: T): R => expr;` as `function f(a: T): R {` + `return expr;` + `}` (a block body
        is kept as it is), and `const f = function (a) {...};` as `function f(a) {...}`, keeping `async`, `*`, the type
        parameters, the parameters and the return type.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        declarator : TsNode
            The `variable_declarator` (checked by `declaration_refusal`).
        step : str
            One indentation level of the file.
        eol : str
            Line break of the file.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none when a comment is in the way or a concise body spans lines.
    """
    text: str = unit.source.text
    statement: Any = declarator.parent
    function: TsNode = declarator.fields["initializer"]
    body: Any = function.fields.get("body")
    if not isinstance(body, TsNode) or body.first is None or function.first is None or statement.first is None or statement.last is None or body.last is None:
        return ()
    if _comment_between(unit, statement.first.index - 1, body.first.index) or _comment_between(unit, body.last.index, statement.last.index + 1):
        return ()
    name: str = str(declarator.name)
    header: str = "async " if function.fields.get("async") else ""
    header += "function" + ("*" if function.fields.get("generator") else "") + " " + name
    edits: list[Edit] = []
    if function.kind == "function_expression":
        keyword: TsToken | None = next((token for token in unit.tokens[function.first.index:body.first.index] if token.text == "function" and token.is_significant), None)
        signature: TsToken | None = _next_significant(unit, keyword.index + 1) if keyword is not None else None
        if signature is not None and signature.text == "*":
            signature = _next_significant(unit, signature.index + 1)
        if signature is None or signature.text not in ("(", "<"):
            return ()
        edits.append(Edit(statement.start_offset, signature.offset, header))
        edits.append(Edit(function.end_offset, statement.end_offset, ""))
        return tuple(edits)
    arrow: TsToken | None = _significant_before(unit, body.first.index)
    if arrow is None or arrow.text != "=>":
        return ()
    before_arrow: TsToken | None = _significant_before(unit, arrow.index)
    parameters: tuple[Any, ...] = tuple(function.fields.get("parameters", ()) or ())
    if before_arrow is None:
        return ()
    signature_start: int = function.start_offset
    if function.fields.get("async"):
        after_async: TsToken | None = _next_significant(unit, function.first.index + 1)
        if after_async is None:
            return ()
        signature_start = after_async.offset
    parenthesized: bool = bool(function.fields.get("parenthesized_parameters", True))
    if not parenthesized and len(parameters) != 1:
        return ()
    edits.append(Edit(statement.start_offset, signature_start, header + ("" if parenthesized else "(")))
    closing: str = "" if parenthesized else ")"
    if not function.fields.get("concise"):
        edits.append(Edit(before_arrow.end_offset, body.start_offset, closing + " "))
        edits.append(Edit(body.end_offset, statement.end_offset, ""))
        return tuple(edits)
    value: Any = _bare(body)
    if not isinstance(value, TsNode) or "\n" in text[value.start_offset:value.end_offset] or "\r" in text[value.start_offset:value.end_offset]:
        return ()
    indent: str = line_indent(text, statement.start_offset)
    block: str = "{" + eol + indent + step + "return " + text[value.start_offset:value.end_offset] + ";" + eol + indent + "}"
    edits.append(Edit(before_arrow.end_offset, statement.end_offset, closing + " " + block))
    return tuple(edits)


class ArrowToDeclaration(Fixer):
    """
        Write a module-level `const f = <arrow or function expression>;` as a function declaration (`TSGOOGLE-F1`;
        plan 28, T-16): `const f = (a: T): R => expr;` becomes `function f(a: T): R {` + `return expr;` + `}`, and
        `const f = function (a) {...};` becomes `function f(a) {...}`, keeping `export`, `async`, the type parameters
        and the return type. Refused for `let` and `var`, several declarators, a typed variable (the guide allows it),
        a default export, an arrow that uses `this`, `arguments`, `new.target` or `super`, a named function
        expression, a use of `f` before the statement (the declaration would be hoisted), a concise body over several
        lines, and a comment in the removed tokens. Unsafe: a function declaration is hoisted and has its own `this`;
        proven by `TypeScriptVerifier.span_proof`. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `arrow_to_declaration`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "arrow_to_declaration"
    description = "Write the named function as a function declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Convert the declaration of the variable named at the diagnostic.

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
        line, column = _diagnostic_position(context)
        for declarator in unit.nodes("variable_declarator"):
            name: Any = declarator.fields.get("binding")
            if not isinstance(name, TsNode) or (name.line, name.column) != (line, column):
                continue
            model: ScopeModel = scopes(unit)
            if declaration_refusal(unit, model, declarator) is not None:
                return ()
            edits: tuple[Edit, ...] = declaration_edits(unit, declarator, indent_step(unit.source.text), context.eol)
            return span_proven(context, unit, edits, declarator.parent)
        return ()


def _diagnostic_position(context: FixContext) -> tuple[int, int]:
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


def _value_callback(function: TsNode) -> bool:
    """
        Whether a function is passed to a method whose callback result is used (`then`, `map`, `filter`...).

        Parameters
        ----------
        function : TsNode
            The arrow function.

        Returns
        ----------
        bool
            True when it is.
    """
    outer: TsNode = _outer(function)
    call: TsNode | None = outer.parent
    if call is None or call.kind not in ("call", "new_expression") or outer not in tuple(call.fields.get("arguments", ()) or ()):
        return False
    callee: Any = call.fields.get("callee")
    return isinstance(callee, TsNode) and callee.kind == "member_access" and callee.fields.get("member") in VALUE_CALLBACK_METHODS


class BlockBody(Fixer):
    """
        Give a block body to an arrow function whose concise body is written for its effect (`TSGOOGLE-F4`; plan 28,
        T-17): `(x) => last = x` becomes `(x) => {` + `last = x;` + `}`, one level deeper than the line of the arrow.
        Refused for an arrow passed to a method whose callback result is used (`then`, `map`, `filter`, `reduce`,
        `find`, `some`, `every`...), a body over several lines, and a comment in the body. Unsafe: the arrow now
        returns `undefined`; proven by `TypeScriptVerifier.span_proof`. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `block_body`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "block_body"
    description = "Write the concise arrow body as a block body."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the concise body at the diagnostic.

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
        text: str = unit.source.text
        line, column = _diagnostic_position(context)
        for function in unit.nodes("arrow_function"):
            body: Any = function.fields.get("body")
            value: Any = _bare(body)
            if not function.fields.get("concise") or not isinstance(value, TsNode) or (value.line, value.column) != (line, column):
                continue
            if _value_callback(function) or value.kind == "object_literal" or body.first is None or body.last is None:
                return ()
            written: str = text[value.start_offset:value.end_offset]
            if "\n" in written or "\r" in written or _comment_between(unit, body.first.index - 1, body.last.index + 1):
                return ()
            indent: str = line_indent(text, function.start_offset)
            block: str = "{" + context.eol + indent + indent_step(text) + written + ";" + context.eol + indent + "}"
            return span_proven(context, unit, (Edit(body.start_offset, body.end_offset, block),), function)
        return ()


def _parameters_of(function: TsNode) -> list[TsNode]:
    """
        Parameters of a function, without a `this` parameter.

        Parameters
        ----------
        function : TsNode
            The function.

        Returns
        ----------
        list[TsNode]
            The parameters.
    """
    return [child for child in function.children if child.kind == "parameter" and not child.fields.get("this_parameter")]


def _function_binding(model: ScopeModel, function: TsNode) -> Binding | None:
    """
        The binding that names a function: its declared name, or the `const`/`let` variable it initialises.

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        function : TsNode
            The function.

        Returns
        ----------
        Binding | None
            The binding, or None (an anonymous function passed or stored elsewhere).
    """
    if function.kind == "function_declaration":
        name: Any = function.children[0] if function.children and function.children[0].kind == "identifier" else None
        return model.binding_of(name) if isinstance(name, TsNode) else None
    return _named_binding(model, function)


def trailing_refusal(unit: TypeScriptUnit, model: ScopeModel, function: TsNode, removed: list[TsNode]) -> str | None:
    """
        Why trailing parameters cannot be removed from a function (plan 28, T-20).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        function : TsNode
            The function.
        removed : list[TsNode]
            The parameters to remove (the last ones).

        Returns
        ----------
        str | None
            The reason, or None.
    """
    if function.kind not in TRIMMED_FUNCTION_KINDS or not isinstance(function.fields.get("body"), TsNode):
        return "only a function with a body that is not a method"
    if function.fields.get("overload") or function.fields.get("ambient"):
        return "an overload or ambient declaration"
    binding: Binding | None = _function_binding(model, function)
    if binding is None:
        return "the function is passed as a value: its callers may count its parameters"
    if binding.exported or binding.ambient:
        return "the function is exported: other files may pass these arguments"
    if function.kind == "function_declaration" and any(declaration is not function for declaration in binding.declarations):
        return "the function has overload signatures"
    kept: int = len(_parameters_of(function)) - len(removed)
    for reference in binding.references:
        if reference.in_type:
            return "the function type is used"
        outer: TsNode = _outer(reference.node)
        call: TsNode | None = outer.parent
        if call is None or call.kind != "call" or call.fields.get("callee") is not outer:
            return "the function is used as a value: its callers may count its parameters"
        arguments: tuple[Any, ...] = tuple(call.fields.get("arguments", ()) or ())
        if len(arguments) > kept or any(isinstance(argument, TsNode) and argument.kind == "spread" for argument in arguments):
            return "a call passes an argument to a removed parameter"
    for parameter in removed:
        name: Any = parameter.fields.get("binding")
        if not isinstance(name, TsNode) or name.kind != "identifier" or parameter.fields.get("has_initializer") or parameter.fields.get("property_modifiers"):
            return "a removed parameter has a pattern, a default or a modifier"
        if any(child.kind == "decorator" for child in parameter.children):
            return "a removed parameter is decorated"
        own: Binding | None = model.binding_of(name)
        if own is None or own.references:
            return "a removed parameter is used"
    return None


def _param_tag_edits(unit: TypeScriptUnit, function: TsNode, names: frozenset[str]) -> list[Edit] | None:
    """
        Edits that remove the `@param` lines (with their continuation lines) of the removed parameters from the JSDoc
        of a function declaration.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        function : TsNode
            The function.
        names : frozenset[str]
            Names of the removed parameters.

        Returns
        ----------
        list[Edit] | None
            The edits (none without a JSDoc or a tag), or None when a tag cannot be removed alone (one-line JSDoc).
    """
    holder: TsNode = function
    if function.kind != "function_declaration":
        holder = function
        while holder.parent is not None and holder.kind != "variable_statement":
            holder = holder.parent
    if holder.parent is not None and holder.parent.kind == "export_declaration":
        holder = holder.parent
    if holder.first is None:
        return []
    jsdoc: TsToken | None = None
    for position in range(holder.first.index - 1, -1, -1):
        token: TsToken = unit.tokens[position]
        if token.kind == "jsdoc":
            jsdoc = token
            break
        if token.kind not in ("whitespace", "newline"):
            break
    if jsdoc is None:
        return []
    lines: list[str] = jsdoc.text.splitlines(keepends=True)
    edits: list[Edit] = []
    offset: int = jsdoc.offset
    removing: bool = False
    for index, line in enumerate(lines):
        stripped: str = line.strip().lstrip("/*").strip()
        tag: re.Match[str] | None = PARAM_TAG.match(stripped)
        if tag is not None or not stripped or stripped.startswith("@") or line.strip().startswith("*/") or index == 0:
            removing = tag is not None and tag.group(1) in names
            if removing and (index == 0 or len(lines) == 1 or line.rstrip().endswith("*/")):
                return None
        if removing:
            edits.append(Edit(offset, offset + len(line), ""))
        offset += len(line)
    return edits


class RemoveTrailingParameters(Fixer):
    """
        Remove the unused trailing parameters of a function (`TSGOOGLE-N16`; plan 28, T-20): from the reported one
        to the last, with their `@param` tags. Only for a function declaration or a function stored in a variable of
        the file, whose every use is a direct call that passes no argument to them. Refused for methods (they may be
        overridden), overloads, ambient and exported functions (callers in other files are not known until C6), a
        function passed as a value (middleware arity, `Function.length`), a parameter that is read, written, has a
        default (it may have effects), a pattern, a modifier or a decorator, a comment in the removed text, and a
        one-line JSDoc holding the tag. Unsafe: `f.length` changes; proven by `TypeScriptVerifier.bindings_proof`
        (every reference keeps its binding, only the parameter tokens are gone).
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_trailing_parameters`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "remove_trailing_parameters"
    description = "Remove the unused trailing parameters."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the parameter at the diagnostic and the parameters after it.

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
        line, column = _diagnostic_position(context)
        parameter: TsNode | None = next((node for node in unit.nodes("parameter") if (node.line, node.column) == (line, column)), None)
        function: TsNode | None = parameter.parent if parameter is not None else None
        if parameter is None or function is None or parameter.fields.get("this_parameter"):
            return ()
        parameters: list[TsNode] = _parameters_of(function)
        if parameter not in parameters:
            return ()
        removed: list[TsNode] = parameters[parameters.index(parameter):]
        model: ScopeModel = scopes(unit)
        if trailing_refusal(unit, model, function, removed) is not None:
            return ()
        edits: list[Edit] | None = self._edits(unit, parameters, removed)
        tags: list[Edit] | None = _param_tag_edits(unit, function, frozenset(str(item.fields.get("name")) for item in removed))
        if not edits or tags is None:
            return ()
        texts: frozenset[str] = frozenset(token.text for item in removed if item.first is not None and item.last is not None
                                          for token in unit.tokens[item.first.index:item.last.index + 1] if token.is_significant) | {","}
        return removal_proven(context, unit, (*edits, *tags), texts)

    @staticmethod
    def _edits(unit: TypeScriptUnit, parameters: list[TsNode], removed: list[TsNode]) -> list[Edit] | None:
        """
            Edit that removes the trailing parameters: from the end of the last kept parameter, or everything between
            the parentheses when none is kept.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            parameters : list[TsNode]
                Every parameter.
            removed : list[TsNode]
                The removed ones.

            Returns
            ----------
            list[Edit] | None
                The edit, or None when a comment is in the way.
        """
        first: TsNode = removed[0]
        last: TsNode = removed[-1]
        if first.first is None or last.last is None:
            return None
        kept: list[TsNode] = parameters[:len(parameters) - len(removed)]
        if kept:
            anchor: TsToken | None = kept[-1].last
            if anchor is None or _comment_between(unit, anchor.index, last.last.index + 1):
                return None
            end: int = last.end_offset
            comma: TsToken | None = _next_significant(unit, last.last.index + 1)
            closing_paren: TsToken | None = _next_significant(unit, comma.index + 1) if comma is not None and comma.text == "," else None
            if comma is not None and closing_paren is not None and closing_paren.text == ")" and closing_paren.line == anchor.line \
                    and not _comment_between(unit, last.last.index, closing_paren.index):
                end = comma.end_offset
            return [Edit(kept[-1].end_offset, end, "")]
        opening: TsToken | None = _significant_before(unit, first.first.index)
        closing: TsToken | None = _next_significant(unit, last.last.index + 1)
        if closing is not None and closing.text == ",":
            closing = _next_significant(unit, closing.index + 1)
        if opening is None or closing is None or opening.text != "(" or closing.text != ")" or _comment_between(unit, opening.index, closing.index):
            return None
        return [Edit(opening.end_offset, closing.offset, "")]


# ---------------------------------------------------------------------------
# Rest parameters and pattern defaults (plan 28, M6)
# ---------------------------------------------------------------------------

# Name of the rest parameter `rest_parameter` adds for the `arguments` object (plan 28, T-19).
REST_NAME: str = "args"

# Declaration of the rest parameter `rest_parameter` adds.
REST_PARAMETER: str = "..." + REST_NAME + ": unknown[]"

# Function kinds whose `arguments` `rest_parameter` replaces: accessors are left out (a getter takes no parameter, a
# setter exactly one).
REST_FUNCTION_KINDS: frozenset[str] = frozenset({"function_declaration", "function_expression", "method_declaration", "constructor"})

# Operators that write the element they apply to (`arguments[0]++`, `delete arguments[0]`).
WRITING_KINDS: frozenset[str] = frozenset({"update", "delete"})

# Opening and closing brackets that nest a comma in a pattern or a literal.
OPENING_BRACKETS: frozenset[str] = frozenset({"(", "[", "{"})

# Closing brackets.
CLOSING_BRACKETS: frozenset[str] = frozenset({")", "]", "}"})

# Empty literal written for a destructured parameter whose defaults move into its pattern, by pattern shape.
EMPTY_DEFAULTS: dict[str, str] = {"array": "[]", "object": "{}"}

# Literal kind of the default of a destructured parameter, by pattern shape.
DEFAULT_LITERALS: dict[str, str] = {"array": "array_literal", "object": "object_literal"}


def _arguments_use(node: TsNode) -> bool:
    """
        Whether a use of the `arguments` object reads it in a way a rest array reads the same: `arguments.length`,
        `arguments[i]` (not written) and `...arguments`.

        Parameters
        ----------
        node : TsNode
            The `arguments` identifier.

        Returns
        ----------
        bool
            True for such a use.
    """
    parent: TsNode | None = node.parent
    if parent is None:
        return False
    if parent.kind == "spread":
        return True
    if parent.kind == "member_access":
        return parent.fields.get("object") is node and parent.fields.get("member") == "length" and not _written(parent)
    if parent.kind == "element_access":
        return parent.fields.get("object") is node and not _written(parent)
    return False


def _written(node: TsNode) -> bool:
    """
        Whether an access is written: the left side of an assignment, or the operand of `++`, `--` or `delete`.

        Parameters
        ----------
        node : TsNode
            The access.

        Returns
        ----------
        bool
            True when it is written.
    """
    parent: TsNode | None = node.parent
    while parent is not None and parent.kind == "parenthesized":
        node, parent = parent, parent.parent
    if parent is None:
        return False
    if parent.kind in WRITING_KINDS:
        return True
    return parent.kind == "assignment" and parent.fields.get("left") is node


def _parameter_parens(unit: TypeScriptUnit, function: TsNode) -> tuple[TsToken, TsToken] | None:
    """
        The `(` and `)` of the parameter list of a function with a body.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        function : TsNode
            The function.

        Returns
        ----------
        tuple[TsToken, TsToken] | None
            The two tokens, or None.
    """
    body: Any = function.fields.get("body")
    returned: Any = function.fields.get("return_type")
    anchor: Any = returned if isinstance(returned, TsNode) else body
    if not isinstance(anchor, TsNode) or anchor.first is None:
        return None
    closing: TsToken | None = _significant_before(unit, anchor.first.index)
    if closing is not None and isinstance(returned, TsNode) and closing.text == ":":
        closing = _significant_before(unit, closing.index)
    opening: TsToken | None = _significant_before(unit, closing.index) if closing is not None else None
    if closing is None or opening is None or closing.text != ")" or opening.text != "(":
        return None
    return opening, closing


class RestParameter(Fixer):
    """
        Replace the `arguments` object by a rest parameter (`TSGOOGLE-F13`; plan 28, T-19): a function without
        parameters gets `...args: unknown[]` and every `arguments` of it (arrows inside included) becomes `args`.
        Only for `arguments.length`, `arguments[i]` read and `...arguments`. Refused for a function with parameters
        (a `this` parameter included), an accessor, an arrow function (its `arguments` is the enclosing one), overloads,
        a name `args` anywhere in the function, an escaping or written `arguments` (`return arguments`,
        `f(arguments)`, `arguments[0] = x`, `arguments.callee`) and a comment between the parentheses. Unsafe: the
        elements are now typed `unknown` (a compile error where they were used as numbers or strings); proven by
        `TypeScriptVerifier.span_proof` on the function and by every `args` of the function resolving to the new
        parameter.
        (Fixer)

        Attributes
        ----------
        kind : str
            `rest_parameter`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "rest_parameter"
    description = "Replace the arguments object by a rest parameter."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Add the rest parameter to the function of the `arguments` at the diagnostic.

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
        line, column = _diagnostic_position(context)
        model: ScopeModel = scopes(unit)
        node: TsNode | None = next((item for item in unit.nodes("identifier") if item.name == "arguments" and (item.line, item.column) == (line, column)), None)
        reference: Any = model.reference_of(node) if node is not None else None
        function: Any = reference.owner if reference is not None and reference.binding is None else None
        if not isinstance(function, TsNode) or function.kind not in REST_FUNCTION_KINDS or function.first is None or function.last is None:
            return ()
        if any(child.kind == "parameter" for child in function.children):
            return ()
        binding: Binding | None = _function_binding(model, function)
        if binding is not None and len(binding.declarations) > 1:
            return ()
        if any(token.text == REST_NAME for token in unit.tokens[function.first.index:function.last.index + 1] if token.is_significant):
            return ()
        uses: list[TsNode] = [item.node for item in model.unresolved if item.name == "arguments" and not item.in_type and item.owner is function]
        if not uses or not all(_arguments_use(use) for use in uses):
            return ()
        parens: tuple[TsToken, TsToken] | None = _parameter_parens(unit, function)
        if parens is None or _comment_between(unit, parens[0].index, parens[1].index):
            return ()
        edits: list[Edit] = [Edit(parens[0].end_offset, parens[1].offset, REST_PARAMETER)]
        edits.extend(Edit(use.start_offset, use.end_offset, REST_NAME) for use in uses)
        proven: tuple[Edit, ...] = span_proven(context, unit, tuple(edits), function)
        if not proven:
            return ()
        after: TypeScriptUnit = fixed_unit(context, proven)
        after_model: ScopeModel = scopes(after)
        added: list[Binding] = [item for item in after_model.bindings_named(REST_NAME) if item.kind == "parameter"
                                and isinstance(item.declaration, TsNode) and item.declaration.parent is not None
                                and item.declaration.parent.start_offset == function.start_offset]
        if len(added) != 1 or len(after_model.references(added[0])) != len(uses):
            return ()
        return proven


def _top_level_commas(unit: TypeScriptUnit, node: TsNode) -> list[TsToken]:
    """
        The commas that separate the elements of a pattern or a literal (not those nested in its elements).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The pattern or literal (its first token is its opening bracket).

        Returns
        ----------
        list[TsToken]
            The commas.
    """
    found: list[TsToken] = []
    depth: int = 0
    if node.first is None or node.last is None:
        return found
    for token in unit.tokens[node.first.index:node.last.index + 1]:
        if not token.is_significant:
            continue
        if token.text in OPENING_BRACKETS or token.kind == "template_head":
            depth += 1
        elif token.text in CLOSING_BRACKETS or token.kind == "template_tail":
            depth -= 1
        elif token.text == "," and depth == 1:
            found.append(token)
    return found


def _no_holes(unit: TypeScriptUnit, node: TsNode, elements: list[TsNode]) -> bool:
    """
        Whether a pattern or a literal has one element between each pair of commas (no hole, `[a, , b]`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The pattern or literal.
        elements : list[TsNode]
            Its element nodes.

        Returns
        ----------
        bool
            True when it has no hole.
    """
    commas: list[TsToken] = _top_level_commas(unit, node)
    trailing: bool = bool(commas) and bool(elements) and commas[-1].index > (elements[-1].last.index if elements[-1].last is not None else 0)
    return len(commas) - (1 if trailing else 0) == max(len(elements) - 1, 0)


def _reads_parameters(model: ScopeModel, function: TsNode, value: TsNode) -> bool:
    """
        Whether an expression refers to a name of the function scope (another parameter, a pattern name).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        function : TsNode
            The function.
        value : TsNode
            The expression.

        Returns
        ----------
        bool
            True when it does.
    """
    for node in value.walk():
        reference: Any = model.reference_of(node) if node.kind in ("identifier", "property_assignment") else None
        binding: Any = reference.binding if reference is not None else None
        if binding is not None and binding.scope.node is function:
            return True
    return False


def _default_pairs(unit: TypeScriptUnit, pattern: TsNode, literal: TsNode) -> list[tuple[TsNode, TsNode]] | None:
    """
        The pattern elements and the values of the default that move into them: by position for an array, by key for
        an object.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        pattern : TsNode
            The binding pattern.
        literal : TsNode
            The default literal.

        Returns
        ----------
        list[tuple[TsNode, TsNode]] | None
            (target identifier, value) pairs, or None when an element or a value is not plain.
    """
    elements: list[TsNode] = [child for child in pattern.children if child.kind not in COMMENT_TOKEN_KINDS]
    values: list[TsNode] = [child for child in literal.children if child.kind not in COMMENT_TOKEN_KINDS]
    targets: list[Any] = []
    for element in elements:
        target: Any = element.fields.get("target") or (element.fields.get("property") if element.fields.get("shorthand") else None)
        targets.append(target)
        if element.kind != "binding_element" or element.fields.get("rest") or element.fields.get("computed") or element.fields.get("initializer") is not None \
                or not isinstance(target, TsNode) or target.kind != "identifier":
            return None
    if pattern.fields.get("shape") == "array":
        if any(value.kind == "spread" for value in values) or len(values) > len(elements) or not _no_holes(unit, pattern, elements) \
                or not _no_holes(unit, literal, values):
            return None
        return list(zip(targets, values))
    keyed: dict[str, TsNode] = {}
    for element, target in zip(elements, targets):
        key: Any = element.fields.get("property")
        name: Any = key.name if isinstance(key, TsNode) and key.kind == "identifier" else (key.first.value if isinstance(key, TsNode) and key.kind == "string" and key.first is not None else None)
        if not isinstance(name, str) or name in keyed:
            return None
        keyed[name] = target
    pairs: list[tuple[TsNode, TsNode]] = []
    for member in values:
        value: Any = member.fields.get("value")
        if member.kind != "property_assignment" or member.fields.get("computed") or member.fields.get("shorthand") or member.fields.get("method") \
                or not isinstance(member.name, str) or member.name not in keyed or not isinstance(value, TsNode):
            return None
        pairs.append((keyed.pop(member.name), value))
    return pairs


class PatternDefault(Fixer):
    """
        Default a destructured parameter to an empty literal and its elements in the pattern (`TSGOOGLE-V8`,
        `TSGOOGLE-V17`; plan 28, T-33): `([a, b]: T = [1, 2])` becomes `([a = 1, b = 2]: T = [])` and
        `({a, b}: T = {a: 1})` becomes `({a = 1, b}: T = {})`. Refused for computed keys, nested patterns, rest
        elements, holes, spreads, an element that already has a default, a key of the default the pattern does not
        name, shorthand or method members of the default, a default value that refers to a parameter or a pattern
        name, and a comment in the default. Unsafe: a value given for the parameter now gets the defaults of its
        missing elements, and a type that requires the members may refuse `{}` (a compile error); proven by
        `TypeScriptVerifier.span_proof` on the parameter (with the health check).
        (Fixer)

        Attributes
        ----------
        kind : str
            `pattern_default`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "pattern_default"
    description = "Move the default values into the destructuring pattern."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the default of the destructured parameter at the diagnostic into its pattern.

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
        line, column = _diagnostic_position(context)
        model: ScopeModel = scopes(unit)
        for parameter in unit.nodes("parameter"):
            initializer: Any = parameter.fields.get("initializer")
            pattern: Any = parameter.fields.get("binding")
            if not isinstance(initializer, TsNode) or (initializer.line, initializer.column) != (line, column):
                continue
            if not isinstance(pattern, TsNode) or pattern.kind != "binding_pattern" or parameter.parent is None or initializer.first is None or initializer.last is None:
                return ()
            shape: str = str(pattern.fields.get("shape"))
            if initializer.kind != DEFAULT_LITERALS.get(shape) or _comment_between(unit, initializer.first.index, initializer.last.index):
                return ()
            pairs: list[tuple[TsNode, TsNode]] | None = _default_pairs(unit, pattern, initializer)
            if not pairs or any(_reads_parameters(model, parameter.parent, value) for _, value in pairs):
                return ()
            text: str = unit.source.text
            edits: list[Edit] = [Edit(target.end_offset, target.end_offset, " = " + text[value.start_offset:value.end_offset]) for target, value in pairs]
            edits.append(Edit(initializer.start_offset, initializer.end_offset, EMPTY_DEFAULTS[shape]))
            return span_proven(context, unit, tuple(edits), parameter)
        return ()


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (FunctionToArrow(), ArrowToDeclaration(), BlockBody(), RemoveTrailingParameters(), RestParameter(), PatternDefault())
