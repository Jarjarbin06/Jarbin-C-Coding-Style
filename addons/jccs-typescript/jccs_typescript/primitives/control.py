"""
    Control-flow primitives (plan 27, section 7.5): `typescript:control_flow`, the braces, blocks, conditions, loops,
    `switch` and `catch` forms of the Google guide and the TypeScript team guidance. Each parameter turns one check on;
    the defaults follow the plan (`require_braces` on, every other check off).
"""
from collections.abc import Iterator
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.functions import DETAIL, DETAIL_MESSAGE, detail_finding, global_root, typescript_units, unwrap
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit


__all__ = [
    "BODY_FIELDS",
    "CONTROL_BLOCK_PARENTS",
    "ControlFlow",
    "PRIMITIVES",
    "control_bodies",
    "first_statement",
    "redundant_parentheses",
]


# Choices of `allow_single_line_if`: `if` (Google: an `if` statement that fits on one line), `header_line` (core: a
# body that starts on the line where its header ends), `none` (no exemption).
SINGLE_LINE_CHOICES: tuple[str, ...] = ("if", "header_line", "none")

# Choices of `for_in`.
FOR_IN_CHOICES: tuple[str, ...] = ("ignore", "forbid", "filtered", "not_arrays")

# Choices of `switch_default`: `required` (presence), `last` (position), `required_last` (both).
SWITCH_DEFAULT_CHOICES: tuple[str, ...] = ("ignore", "required_last", "required", "last")

# Choices of `fallthrough`.
FALLTHROUGH_CHOICES: tuple[str, ...] = ("ignore", "forbid_non_empty")

# Choices of `empty_catch`.
EMPTY_CATCH_CHOICES: tuple[str, ...] = ("ignore", "comment")

# Choices of `assignment_in_condition`.
ASSIGNMENT_CHOICES: tuple[str, ...] = ("ignore", "double_parens")

# Choices of `unnecessary_parens`.
PARENS_CHOICES: tuple[str, ...] = ("ignore", "forbid")

# Fields that hold the body statement of each control statement.
BODY_FIELDS: dict[str, tuple[str, ...]] = {
    "if": ("consequent",), "else": ("body",), "for_statement": ("body",), "for_in_statement": ("body",), "for_of_statement": ("body",),
    "while_statement": ("body",), "do_statement": ("body",),
}

# Kinds of the statements whose blocks are control-statement blocks (Google `#control-flow-statements-and-blocks`).
CONTROL_BLOCK_PARENTS: frozenset[str] = frozenset({
    "if", "else", "for_statement", "for_in_statement", "for_of_statement", "while_statement", "do_statement", "try", "catch", "finally",
})

# Statements whose `condition` an assignment may be written in.
CONDITION_HOLDERS: frozenset[str] = frozenset({"if", "while_statement", "do_statement", "for_statement"})

# Comment-like nodes placed in the tree.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Token kinds of comments.
COMMENT_TOKENS: frozenset[str] = frozenset({"comment", "jsdoc", "directive"})

# Statements that end a case without falling through.
JUMP_KINDS: frozenset[str] = frozenset({"break", "continue", "return", "throw"})

# Expression kinds that may stand without parentheses as the operand of `delete`, `typeof` and `void` (unary level).
UNARY_OPERANDS: frozenset[str] = frozenset({
    "identifier", "this", "super", "member_access", "element_access", "call", "new_expression", "string", "number", "bigint", "regex", "null",
    "boolean", "template_literal", "tagged_template", "array_literal", "object_literal", "function_expression", "class_expression",
    "parenthesized", "unary", "typeof", "void", "delete", "await", "non_null", "update", "type_assertion",
})

# Statements and expressions whose whole operand needs no parentheses (Google `#grouping-parentheses`): the field of
# the operand, and whether a comma expression may stand there unparenthesised.
PAREN_OPERANDS: dict[str, tuple[str, bool]] = {
    "return": ("argument", True), "throw": ("argument", True), "case": ("test", True), "for_in_statement": ("right", True),
    "for_of_statement": ("right", False), "yield": ("argument", False), "delete": ("argument", False), "typeof": ("argument", False),
    "void": ("argument", False),
}

# Operands after which a line break inside the parentheses would change the program (no line break is allowed after
# them, or automatic semicolon insertion would apply).
NO_LINE_BREAK_AFTER: frozenset[str] = frozenset({"return", "throw", "yield"})

# Array-producing expressions of a `for...in` right side (`TSGOOGLE-K6`).
ARRAY_CALLS: frozenset[str] = frozenset({"Array.from", "Array.of", "Object.keys", "Object.values", "Object.entries"})

# Methods that filter the keys of a `for...in` loop (`TSGOOGLE-V11`).
OWN_PROPERTY_TESTS: frozenset[str] = frozenset({"hasOwnProperty", "hasOwn"})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def control_bodies(node: TsNode) -> Iterator[TsNode]:
    """
        Body statements of a control statement (`if` consequent, `else` body, loop body).

        Parameters
        ----------
        node : TsNode
            The control statement.

        Returns
        ----------
        Iterator[TsNode]
            The bodies.
    """
    for name in BODY_FIELDS.get(node.kind, ()):
        body: Any = node.fields.get(name)
        if isinstance(body, TsNode):
            yield body


def first_statement(block: TsNode) -> TsNode | None:
    """
        First statement of a block that is not a comment.

        Parameters
        ----------
        block : TsNode
            The block.

        Returns
        ----------
        TsNode | None
            The statement, or None for an empty block.
    """
    return next((child for child in block.children if child.kind not in COMMENT_KINDS), None)


def _header_end(unit: TypeScriptUnit, body: TsNode) -> TsToken | None:
    """
        Last significant token before a body statement (the `)` of the header, `else` or `do`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        body : TsNode
            The body.

        Returns
        ----------
        TsToken | None
            The token.
    """
    if body.first is None:
        return None
    index: int = body.first.index - 1
    while index >= 0:
        token: TsToken = unit.tokens[index]
        if token.is_significant:
            return token
        index -= 1
    return None


def _terminates(node: Any) -> bool:
    """
        Whether a statement never completes normally: a jump, a block ending with one, an `if` whose branches both
        terminate, a `try` whose block and handler terminate or whose `finally` does.

        Parameters
        ----------
        node : Any
            The statement.

        Returns
        ----------
        bool
            True when it terminates.
    """
    if not isinstance(node, TsNode):
        return False
    kind: str = node.kind
    if kind in JUMP_KINDS:
        return True
    if kind == "block":
        statements: list[TsNode] = [child for child in node.children if child.kind not in COMMENT_KINDS and child.kind != "empty_statement"]
        return bool(statements) and _terminates(statements[-1])
    if kind == "if":
        alternate: Any = node.fields.get("alternate")
        return _terminates(node.fields.get("consequent")) and isinstance(alternate, TsNode) and _terminates(alternate.fields.get("body"))
    if kind == "try":
        handler: Any = node.fields.get("handler")
        finalizer: TsNode | None = next((child for child in node.children if child.kind == "finally"), None)
        if finalizer is not None and _terminates(next((child for child in finalizer.children if child.kind == "block"), None)):
            return True
        return _terminates(node.fields.get("block")) and (not isinstance(handler, TsNode) or _terminates(handler.fields.get("body")))
    if kind == "labeled_statement":
        return _terminates(node.fields.get("body"))
    return False


def _clause_statements(clause: TsNode) -> list[TsNode]:
    """
        Statements of a `case` or `default` clause (without its test and comments).

        Parameters
        ----------
        clause : TsNode
            The clause.

        Returns
        ----------
        list[TsNode]
            The statements.
    """
    test: Any = clause.fields.get("test")
    return [child for child in clause.children if child is not test and child.kind not in COMMENT_KINDS and child.kind != "empty_statement"]


def redundant_parentheses(node: TsNode) -> bool:
    """
        Whether a `parenthesized` node is the whole operand of `delete`, `typeof`, `void`, `return`, `throw`, `case`,
        `yield`, or the right side of `for...in` and `for...of`, and removing it keeps the tree: the inner expression
        binds at least as tightly as the place needs, and no line break follows the `(` after `return`, `throw` and
        `yield`.

        Parameters
        ----------
        node : TsNode
            A `parenthesized` node.

        Returns
        ----------
        bool
            True when the parentheses are unnecessary.
    """
    parent: TsNode | None = node.parent
    inner: Any = node.fields.get("expression")
    if parent is None or not isinstance(inner, TsNode) or node.first is None or inner.first is None:
        return False
    rule: tuple[str, bool] | None = PAREN_OPERANDS.get(parent.kind)
    if rule is None or parent.fields.get(rule[0]) is not node:
        return False
    if parent.kind in ("delete", "typeof", "void"):
        return inner.kind in UNARY_OPERANDS
    if not rule[1] and inner.kind == "comma":
        return False
    return not (parent.kind in NO_LINE_BREAK_AFTER and inner.first.line != node.first.line)


def _array_expression(model: ScopeModel, node: Any) -> bool:
    """
        Whether an expression is known to be an array: an array literal, `new Array`, `Array.from` and the like, or a
        variable or parameter whose annotation is an array type or whose `const` initializer is one of those.

        Parameters
        ----------
        model : ScopeModel
            The scope model of the file.
        node : Any
            The expression.

        Returns
        ----------
        bool
            True for an array.
    """
    value: Any = unwrap(node)
    if not isinstance(value, TsNode):
        return False
    if value.kind == "array_literal":
        return True
    if value.kind in ("call", "new_expression"):
        name: str = global_root(model, value.fields.get("callee"))
        return name in ARRAY_CALLS or name == "Array"
    if value.kind != "identifier":
        return False
    binding: Binding | None = model.binding_of(value)
    if binding is None or binding.kind not in ("const", "let", "var", "parameter"):
        return False
    annotation: Any = binding.declaration.fields.get("type")
    if isinstance(annotation, TsNode):
        if annotation.kind == "array_type":
            return True
        if annotation.kind == "type_operator" and any(child.kind == "array_type" for child in annotation.children):
            return True
        return annotation.kind == "type_reference" and annotation.name in ("Array", "ReadonlyArray")
    if binding.kind == "const":
        initializer: Any = unwrap(binding.declaration.fields.get("initializer"))
        return isinstance(initializer, TsNode) and initializer is not value and _array_expression(model, initializer)
    return False


def _filtered(body: Any) -> bool:
    """
        Whether the body of a `for...in` loop starts by filtering the keys with `hasOwnProperty` or `Object.hasOwn`.

        Parameters
        ----------
        body : Any
            The loop body.

        Returns
        ----------
        bool
            True when it does.
    """
    statement: Any = body
    if isinstance(body, TsNode) and body.kind == "block":
        statement = first_statement(body)
    if not isinstance(statement, TsNode) or statement.kind != "if":
        return False
    condition: Any = statement.fields.get("condition")
    if not isinstance(condition, TsNode):
        return False
    for node in condition.walk():
        if node.kind == "call":
            callee: Any = unwrap(node.fields.get("callee"))
            while isinstance(callee, TsNode) and callee.kind == "member_access" and callee.fields.get("member") in ("call", "apply"):
                callee = unwrap(callee.fields.get("object"))
            if isinstance(callee, TsNode) and callee.kind == "member_access" and callee.fields.get("member") in OWN_PROPERTY_TESTS:
                return True
    return False


# ---------------------------------------------------------------------------
# typescript:control_flow
# ---------------------------------------------------------------------------

class ControlFlow(Primitive):
    """
        Control-flow forms: `require_braces` (a non-block body of `if`, `else`, a loop; `else if` exempt; the exemption
        set by `allow_single_line_if`), `block_statement_own_line` (the first statement of a control-statement block on
        the line of its `{`), `for_in` (`forbid`; `filtered`: a loop whose body does not start with a `hasOwnProperty`
        test, heuristic; `not_arrays`: a loop over an array literal or an array-typed variable, heuristic),
        `switch_default` (a missing `default`, a `default` that is not last), `fallthrough` (a non-empty clause that
        does not end with a jump, heuristic), `empty_catch` (an empty `catch` block without a comment),
        `assignment_in_condition` (an assignment that is the whole condition, without a second pair of parentheses)
        and `unnecessary_parens` (parentheses around the whole operand of `delete`, `typeof`, `void`, `return`,
        `throw`, `case`, `in`, `of`, `yield`).
        (Primitive)

        Attributes
        ----------
        kind : str
            `control_flow`.
        layer : Layer
            SYNTAX.
    """

    kind = "control_flow"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("require_braces", ArgumentType.BOOL, default=True, description="Report control-statement bodies that are not blocks."),
        ArgumentSpec("allow_single_line_if", ArgumentType.ENUM, default=SINGLE_LINE_CHOICES[0], choices=SINGLE_LINE_CHOICES,
                     description="Bodies without braces that `require_braces` accepts: `if` (an if statement on one line), `header_line` "
                                 "(a body that starts on the line where its header ends), `none`."),
        ArgumentSpec("block_statement_own_line", ArgumentType.BOOL, default=False,
                     description="Report a control-statement block whose first statement is on the line of its opening brace."),
        ArgumentSpec("for_in", ArgumentType.ENUM, default=FOR_IN_CHOICES[0], choices=FOR_IN_CHOICES, description="What is reported about for...in loops."),
        ArgumentSpec("switch_default", ArgumentType.ENUM, default=SWITCH_DEFAULT_CHOICES[0], choices=SWITCH_DEFAULT_CHOICES,
                     description="`required`: a switch without default; `last`: a default that is not the last clause; `required_last`: both."),
        ArgumentSpec("fallthrough", ArgumentType.ENUM, default=FALLTHROUGH_CHOICES[0], choices=FALLTHROUGH_CHOICES,
                     description="`forbid_non_empty`: a non-empty clause that falls through into the next one."),
        ArgumentSpec("empty_catch", ArgumentType.ENUM, default=EMPTY_CATCH_CHOICES[0], choices=EMPTY_CATCH_CHOICES,
                     description="`comment`: an empty catch block must hold a comment."),
        ArgumentSpec("assignment_in_condition", ArgumentType.ENUM, default=ASSIGNMENT_CHOICES[0], choices=ASSIGNMENT_CHOICES,
                     description="`double_parens`: an assignment used as a condition needs a second pair of parentheses."),
        ArgumentSpec("unnecessary_parens", ArgumentType.ENUM, default=PARENS_CHOICES[0], choices=PARENS_CHOICES,
                     description="`forbid`: parentheses around the whole operand of delete, typeof, void, return, throw, case, in, of, yield."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the control-flow forms selected by the parameters.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings, in source order per file.
        """
        parameters: Any = run.parameters
        braces: bool = bool(parameters.get("require_braces", True))
        single_line: str = str(parameters.get("allow_single_line_if", SINGLE_LINE_CHOICES[0]))
        own_line: bool = bool(parameters.get("block_statement_own_line"))
        for_in: str = str(parameters.get("for_in", "ignore"))
        switch_default: str = str(parameters.get("switch_default", "ignore"))
        fallthrough: bool = parameters.get("fallthrough", "ignore") == "forbid_non_empty"
        empty_catch: bool = parameters.get("empty_catch", "ignore") == "comment"
        assignment: bool = parameters.get("assignment_in_condition", "ignore") == "double_parens"
        parens: bool = parameters.get("unnecessary_parens", "ignore") == "forbid"
        for source, unit in typescript_units(run):
            path: str = source.path
            found: list[Finding] = []
            if braces:
                found.extend(self._braces(path, unit, single_line))
            if own_line:
                found.extend(self._own_line(path, unit))
            if for_in != "ignore":
                found.extend(self._for_in(path, unit, for_in))
            if switch_default != "ignore" or fallthrough:
                found.extend(self._switches(path, unit, switch_default, fallthrough))
            if empty_catch:
                found.extend(self._empty_catches(path, unit))
            if assignment:
                for node in unit.nodes(*CONDITION_HOLDERS):
                    condition: Any = node.fields.get("condition")
                    if isinstance(condition, TsNode) and condition.kind == "assignment":
                        found.append(detail_finding(path, condition, "assignment used as a condition: wrap it in a second pair of parentheses",
                                                    name=str(condition.fields.get("operator", "="))))
            if parens:
                found.extend(detail_finding(path, node, f"unnecessary parentheses around the operand of {_operand_owner(node)}", name="(")
                             for node in unit.nodes("parenthesized") if redundant_parentheses(node))
            found.sort(key=lambda item: (item.line, item.column))
            yield from found

    @staticmethod
    def _braces(path: str, unit: TypeScriptUnit, single_line: str) -> Iterator[Finding]:
        """
            Bodies of control statements that are not blocks.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            single_line : str
                The exemption (`if`, `header_line`, `none`).

            Returns
            ----------
            Iterator[Finding]
                The findings, at the bodies.
        """
        for node in unit.nodes(*BODY_FIELDS):
            for body in control_bodies(node):
                if body.kind == "block" or (node.kind == "else" and body.kind == "if") or body.first is None:
                    continue
                if single_line == "if" and _one_line_if(node):
                    continue
                if single_line == "header_line":
                    header: TsToken | None = _header_end(unit, body)
                    if header is not None and header.end_line == body.line:
                        continue
                statement: str = {"if": "if", "else": "else", "do_statement": "do", "while_statement": "while"}.get(node.kind, "for")
                yield detail_finding(path, body, f"the body of this {statement} statement is not in braces", name=statement)

    @staticmethod
    def _own_line(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Control-statement blocks whose first statement starts on the line of the `{`.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the first statements.
        """
        for block in unit.nodes("block"):
            parent: TsNode | None = block.parent
            if parent is None or parent.kind not in CONTROL_BLOCK_PARENTS or block.first is None:
                continue
            statement: TsNode | None = first_statement(block)
            if statement is not None and statement.line == block.first.line:
                yield detail_finding(path, statement, "the first statement of this block is on the line of its opening brace", name=statement.kind)

    @staticmethod
    def _for_in(path: str, unit: TypeScriptUnit, mode: str) -> Iterator[Finding]:
        """
            `for...in` loops: every one (`forbid`), unfiltered ones (`filtered`), or ones over arrays (`not_arrays`).

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            mode : str
                The `for_in` choice.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the loops.
        """
        model: ScopeModel | None = scopes(unit) if mode == "not_arrays" else None
        for node in unit.nodes("for_in_statement"):
            if mode == "forbid":
                yield detail_finding(path, node, "for...in loop", name="for")
            elif mode == "filtered" and not _filtered(node.fields.get("body")):
                yield detail_finding(path, node, "for...in loop without a hasOwnProperty filter: filter the keys or use Object.keys()", name="for")
            elif mode == "not_arrays" and model is not None and _array_expression(model, node.fields.get("right")):
                yield detail_finding(path, node, "for...in loop over an array: use for...of or an indexed loop", name="for")

    @staticmethod
    def _switches(path: str, unit: TypeScriptUnit, default: str, fallthrough: bool) -> Iterator[Finding]:
        """
            `switch` statements: missing or misplaced `default`, and fallthrough from non-empty clauses.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.
            default : str
                The `switch_default` choice.
            fallthrough : bool
                Whether fallthrough is reported.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for node in unit.nodes("switch"):
            clauses: list[TsNode] = [child for child in node.children if child.kind in ("case", "default")]
            defaults: list[TsNode] = [clause for clause in clauses if clause.kind == "default"]
            if default in ("required", "required_last") and not defaults:
                yield detail_finding(path, node, "switch without a default clause", name="switch")
            if default in ("last", "required_last") and defaults and defaults[-1] is not clauses[-1]:
                yield detail_finding(path, defaults[-1], "the default clause is not the last clause", name="default")
            if fallthrough:
                for clause, following in zip(clauses, clauses[1:]):
                    statements: list[TsNode] = _clause_statements(clause)
                    if statements and not _terminates(statements[-1]):
                        yield detail_finding(path, clause, f"this {clause.kind} clause falls through into the next one", name=clause.kind)

    @staticmethod
    def _empty_catches(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
        """
            Empty `catch` blocks without a comment.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Its unit.

            Returns
            ----------
            Iterator[Finding]
                The findings, at the `catch` keywords.
        """
        for node in unit.nodes("catch"):
            body: Any = node.fields.get("body")
            if not isinstance(body, TsNode) or body.kind != "block" or first_statement(body) is not None:
                continue
            opening: Any = body.fields.get("open")
            closing: Any = body.fields.get("close")
            if isinstance(opening, TsToken) and isinstance(closing, TsToken):
                if any(token.kind in COMMENT_TOKENS for token in unit.tokens[opening.index + 1:closing.index]):
                    continue
            elif any(child.kind in COMMENT_KINDS for child in body.children):
                continue
            yield detail_finding(path, node, "empty catch block: explain in a comment why nothing is done", name="catch")


def _one_line_if(node: TsNode) -> bool:
    """
        Whether a body belongs to an `if` statement that fits on one line (with its `else` branches, if any).

        Parameters
        ----------
        node : TsNode
            The `if` or `else` node holding the body.

        Returns
        ----------
        bool
            True for a one-line `if`.
    """
    statement: TsNode = node
    while statement.kind == "else" or (statement.parent is not None and statement.parent.kind == "else"):
        if statement.parent is None:
            break
        statement = statement.parent
    if statement.kind != "if":
        return False
    return statement.line == statement.end_line


def _operand_owner(node: TsNode) -> str:
    """
        The keyword whose operand a `parenthesized` node is.

        Parameters
        ----------
        node : TsNode
            The node.

        Returns
        ----------
        str
            `return`, `typeof`, `in`, `of`...
    """
    kind: str = node.parent.kind if node.parent is not None else ""
    return {"for_in_statement": "in", "for_of_statement": "of"}.get(kind, kind)


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (ControlFlow(),)
