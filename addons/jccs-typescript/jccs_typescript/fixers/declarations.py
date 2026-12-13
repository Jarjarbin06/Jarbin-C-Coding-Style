"""
    Declaration, module and class fixers (plan 27, section 8): the safe `new_parens` (proven by the normalised-tree
    proof: `new X` equals `new X()`) and `namespace_keyword` (plan 28 T-08: `module Foo` equals `namespace Foo`), and
    the unsafe `split_declarations`, `var_to_let`, `let_to_const`,
    `remove_public`, `export_type`, `add_readonly` and `remove_constructor`, which `jccs check --fix` only lists. A `FixContext` carries no unit for the
    files of an addon language: each fixer analyses `context.source` again (never cached at module level, plan 27
    section 5.10) and finds its node at the position of the diagnostic.

    `var_to_let` refuses, as ESLint `no-var` does, every `var` whose names a block-scoped declaration would bind
    differently (`_var_refusal`), and both `var_to_let` and `let_to_const` run `TypeScriptVerifier.bindings_proof` on
    the fixed text and propose nothing when it fails (JCCS only checks the health of an unsafe fix). `add_readonly`
    (plan 28, T-47) proves that it only inserted the `readonly` keyword, and `remove_constructor` (T-48) that nothing
    outside the removed lines changed (`TypeScriptVerifier.span_proof`). `property_keys` (T-09, T-34, T-35) writes
    property keys as identifiers: safe on class members (tree proof, keys compared by value), unsafe elsewhere.
"""
import re
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES, PROOF_TREE
from jccs_typescript.fixers.proofs import fixed_unit, span_proven
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import ALIASES, FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.classes import CLASS_KINDS, class_members
from jccs_typescript.primitives.declarations import NAMED_MEMBER_KINDS, OBJECT_MEMBER_KINDS, Declarations, key_node
from jccs_typescript.primitives.functions import dotted_name, unwrap
from jccs_typescript.scopes import VALUE, Binding, Scope, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier, module_keyword


__all__ = ["FIXERS", "AddReadonly", "ExportType", "LetToConst", "NamespaceKeyword", "NewParens", "PropertyKeys", "RemoveConstructor", "RemovePublic", "SplitDeclarations", "VarToLet"]


# Token kinds that a fixer never moves (comments would be lost or misplaced).
COMMENT_TOKEN_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Loop statements: a `let` declared inside gets a new binding at each iteration.
LOOP_KINDS: frozenset[str] = ALIASES["loop"]

# Parents where a `let` may stand alone (a statement list); a `var` elsewhere (`if (a) var b = 1;`) stays.
STATEMENT_LIST_PARENTS: frozenset[str] = frozenset({"file", "block"})

# Clauses of a `switch`: their statements share the scope of the whole `switch`.
SWITCH_CLAUSE_KINDS: frozenset[str] = frozenset({"case", "default"})

# Calls through which a class may write its own members without a `this.x` target (plan 28, T-47).
SELF_WRITERS: frozenset[str] = frozenset({"Object.assign", "Object.defineProperty", "Object.defineProperties", "Reflect.set"})

# Loops whose head declares the loop variable (`for (var x of xs)`): it is assigned at each iteration.
HEAD_LOOP_KINDS: frozenset[str] = frozenset({"for_in_statement", "for_of_statement"})

# Nodes where the search for an enclosing loop stops: a loop outside a function does not repeat its body.
LOOP_BOUNDARY_KINDS: frozenset[str] = FUNCTION_LIKE_KINDS | {"static_block", "class_declaration", "class_expression", "file"}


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


def _unit(context: FixContext) -> TypeScriptUnit:
    """
        Unit of the file of a fix context (analysed again; the frontend never raises).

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


def _node_at(unit: TypeScriptUnit, kinds: tuple[str, ...], line: int, column: int) -> TsNode | None:
    """
        The node of some kinds that starts at a position.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        kinds : tuple[str, ...]
            Node kinds.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        TsNode | None
            The node, or None.
    """
    for node in unit.nodes(*kinds):
        if node.first is not None and node.line == line and node.column == column:
            return node
    return None


def _token_at(unit: TypeScriptUnit, line: int, column: int) -> TsToken | None:
    """
        The token that starts at a position.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    for token in unit.tokens:
        if token.line == line and token.column == column:
            return token
        if token.line > line:
            break
    return None


def _significant_after(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The first significant token after a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The next significant token, or None.
    """
    for item in unit.tokens[token.index + 1:]:
        if item.kind not in ("whitespace", "newline"):
            return item
    return None


def _proven(context: FixContext, unit: TypeScriptUnit, edits: tuple[Edit, ...]) -> tuple[Edit, ...]:
    """
        The edits of a declaration fixer when the bindings proof holds on the fixed text, else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : tuple[Edit, ...]
            The edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    original: Any = context.source
    fixed: str = original.text
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        fixed = fixed[:edit.start] + edit.replacement + fixed[edit.end:]
    if fixed == original.text:
        return ()
    raw: bytes = (("\ufeff" if original.has_bom else "") + fixed).encode("utf-8", "surrogateescape")
    after: TypeScriptUnit = analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))
    return edits if TypeScriptVerifier().bindings_proof(unit, after) is None else ()


def _inside(scope: Scope, outer: Scope) -> bool:
    """
        Whether a scope is a scope or is nested in it.

        Parameters
        ----------
        scope : Scope
            The scope.
        outer : Scope
            The enclosing candidate.

        Returns
        ----------
        bool
            True when `scope` is `outer` or inside it.
    """
    current: Scope | None = scope
    while current is not None:
        if current is outer:
            return True
        current = current.parent
    return False


def _function_scope(scope: Scope) -> Scope:
    """
        The scope a `var` declared in a scope is hoisted to (the nearest function, module, namespace or static block).

        Parameters
        ----------
        scope : Scope
            The scope.

        Returns
        ----------
        Scope
            The var scope.
    """
    current: Scope = scope
    while not current.is_var_scope and current.parent is not None:
        current = current.parent
    return current


def _in_loop(statement: TsNode) -> bool:
    """
        Whether a statement runs once per iteration of a loop of its own function (a loop head included).

        Parameters
        ----------
        statement : TsNode
            The `variable_statement`.

        Returns
        ----------
        bool
            True inside a loop.
    """
    current: TsNode | None = statement.parent
    while current is not None and current.kind not in LOOP_BOUNDARY_KINDS:
        if current.kind in LOOP_KINDS:
            return True
        current = current.parent
    return False


def _in_function_of(node: TsNode, boundary: TsNode) -> bool:
    """
        Whether a node sits in a function nested inside a boundary node.

        Parameters
        ----------
        node : TsNode
            The node.
        boundary : TsNode
            The enclosing node where the search stops.

        Returns
        ----------
        bool
            True when a function lies between them.
    """
    current: TsNode | None = node.parent
    while current is not None and current is not boundary:
        if current.kind in FUNCTION_LIKE_KINDS:
            return True
        current = current.parent
    return False


def _declared_names(model: ScopeModel, declarator: TsNode) -> list[tuple[TsNode, Binding]]:
    """
        Identifiers a declarator declares, with their bindings, a redeclaration merged into an earlier `var` included
        (`declared_identifiers` keeps only the first declaring identifier of a binding).

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        declarator : TsNode
            The `variable_declarator`.

        Returns
        ----------
        list[tuple[TsNode, Binding]]
            (identifier, binding) pairs, in source order.
    """
    target: Any = declarator.fields.get("binding")
    if not isinstance(target, TsNode):
        return []
    found: list[tuple[TsNode, Binding]] = []
    for node in target.walk():
        if node.kind != "identifier" or model.reference_of(node) is not None:
            continue
        bound: Binding | None = model.binding_of(node)
        if bound is not None and any(item is declarator for item in bound.declarations):
            found.append((node, bound))
    return found


def _var_refusal(model: ScopeModel, statement: TsNode) -> str | None:
    """
        Why a `var` statement cannot become a block-scoped declaration, after ESLint `no-var`: in a `switch` case or
        outside a statement list, at the top level of a script (a global), ambient, a name declared twice in its
        function scope, a name named `let`, a name used outside the block that would declare it, used before its
        declaration (temporal dead zone), or, in a loop, captured by a closure or declared without a value (`let`
        gives each iteration a new binding).

        Parameters
        ----------
        model : ScopeModel
            Scope model of the unit.
        statement : TsNode
            The `variable_statement`.

        Returns
        ----------
        str | None
            The reason, or None when `var` can be replaced.
    """
    parent: TsNode | None = statement.parent
    holder: TsNode | None = parent.parent if parent is not None and parent.kind == "export_declaration" else parent
    loop_head: bool = parent is not None and parent.kind in HEAD_LOOP_KINDS and parent.fields.get("left") is statement
    for_init: bool = parent is not None and parent.kind == "for_statement" and parent.fields.get("initializer") is statement
    if holder is not None and holder.kind in SWITCH_CLAUSE_KINDS:
        return "declared in a switch case"
    if holder is None or not (loop_head or for_init or holder.kind in STATEMENT_LIST_PARENTS):
        return "not in a statement list"
    block: Scope = model.scope_of(statement)
    in_loop: bool = _in_loop(statement)
    declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
    if not declarators:
        return "no declarator"
    for declarator in declarators:
        names: list[tuple[TsNode, Binding]] = _declared_names(model, declarator)
        if not names:
            return "no declared name"
        if in_loop and not loop_head and declarator.fields.get("initializer") is None:
            return "declared without a value in a loop"
        for name, binding in names:
            if binding.kind != "var" or binding.ambient:
                return "ambient or not a var"
            if binding.name == "let":
                return "a variable named let"
            if binding.scope is model.module and not model.is_module:
                return "a global of a script"
            if len(binding.declarations) > 1 or sum(1 for item in binding.scope.bindings.get(binding.name, ()) if item.meaning & VALUE) > 1:
                return "declared twice in its function scope"
            for reference in binding.references:
                if not _inside(reference.scope, block):
                    return "used outside the block that declares it"
                if reference.in_type:
                    continue
                start: int = reference.node.start_offset
                if start < name.start_offset or (start < declarator.end_offset and not _in_function_of(reference.node, declarator)):
                    return "used before its declaration"
                if in_loop and _function_scope(reference.scope) is not binding.scope:
                    return "captured by a closure in a loop"
    return None


class NewParens(Fixer):
    """
        `new Foo` becomes `new Foo()` (TSGOOGLE-C10). Safe: the normalised-tree proof treats both as equal.
        (Fixer -> NewParens)

        Attributes
        ----------
        kind : str
            "new_parens".
        proof : str
            "tree".
    """

    kind = "new_parens"
    description = "Add the empty argument list of a `new` expression."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `()` after the `new` expression at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        node: TsNode | None = _node_at(_unit(context), ("new_expression",), *_position(context))
        if node is None or node.fields.get("has_arguments", True):
            return ()
        return (Edit(node.end_offset, node.end_offset, "()"),)


class VarToLet(Fixer):
    """
        `var` becomes `let`, or `const` when every name of the statement has a value and is never written again
        (TSGOOGLE-V1). Refused as ESLint `no-var` refuses it (`_var_refusal`) and when the bindings proof fails.
        Unsafe: `let` is block-scoped, `var` is function-scoped, and a write the scope model cannot see (`eval`) breaks
        a `const`.
        (Fixer -> VarToLet)

        Attributes
        ----------
        kind : str
            "var_to_let".
    """

    kind = "var_to_let"
    description = "Replace `var` by `let`, or by `const` when the variable is never reassigned."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `var` keyword at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        token: TsToken | None = _token_at(unit, *_position(context))
        if token is None or token.text != "var":
            return ()
        statement: TsNode | None = next((node for node in unit.nodes("variable_statement") if node.first is token), None)
        if statement is None:
            return ()
        model: ScopeModel = scopes(unit)
        if _var_refusal(model, statement) is not None:
            return ()
        declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
        keyword: str = "const" if all(Declarations._const_candidate(model, statement, item) for item in declarators) else "let"
        return _proven(context, unit, (Edit(token.offset, token.offset + len(token.text), keyword),))


def _exported_statement(unit: TypeScriptUnit, model: ScopeModel, line: int, column: int) -> TsNode | None:
    """
        The variable statement that declares the name of the `export {name}` specifier at a position (TSGOOGLE-S15).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        line : int
            1-based line of the specifier.
        column : int
            1-based column of the specifier.

        Returns
        ----------
        TsNode | None
            The `variable_statement`, or None.
    """
    for specifier in unit.nodes("export_specifier"):
        if (specifier.line, specifier.column) != (line, column) or not specifier.children:
            continue
        export: TsNode | None = specifier.parent
        if export is None or export.fields.get("module") is not None or export.fields.get("type_only") or specifier.fields.get("type_only"):
            return None
        local: TsNode = specifier.children[0]
        reference: Any = model.reference_of(local)
        binding: Binding | None = reference.binding if reference is not None else model.binding_of(local)
        if binding is None or binding.kind != "let" or len(binding.declarations) != 1:
            return None
        declarator: TsNode = binding.declaration
        statement: TsNode | None = declarator.parent
        return statement if statement is not None and statement.kind == "variable_statement" else None
    return None


class LetToConst(Fixer):
    """
        `let` becomes `const` when no declarator of the statement is written after its declaration (TSGOOGLE-V2), and
        the bindings proof holds (a redeclared `let` is refused). Also fixes a mutable export (TSGOOGLE-S15; plan 28,
        T-38): `export let x = 1` and the `let` of a name exported by `export {x}` become `const` under the same
        conditions (an importer cannot assign an imported binding, so the file holds every write). Unsafe: a write the
        scope model cannot see (`eval`, another file through a namespace) would break.
        (Fixer -> LetToConst)

        Attributes
        ----------
        kind : str
            "let_to_const".
    """

    kind = "let_to_const"
    description = "Replace `let` by `const` for variables that are never reassigned."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `let` of the statement of the declarator at the diagnostic, when every declarator qualifies.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        model: ScopeModel = scopes(unit)
        exported: TsNode | None = _exported_statement(unit, model, line, column)
        for statement in unit.nodes("variable_statement"):
            first: TsToken | None = statement.first
            if first is None or first.text != "let":
                continue
            if statement is not exported and not (statement.line, statement.column) <= (line, column) <= (statement.end_line, statement.end_column):
                continue
            declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
            if declarators and all(Declarations._const_candidate(model, statement, item) for item in declarators):
                return _proven(context, unit, (Edit(first.offset, first.offset + len(first.text), "const"),))
        return ()


class SplitDeclarations(Fixer):
    """
        One declarator per statement (TSGOOGLE-V4, TSCORE-S7): `let a = 1, b = 2;` becomes two statements, the keyword
        and `export` repeated. A comment stays with the declarator it follows (plan 28, T-85): `let a = 1, // first`
        becomes `let a = 1; // first`. Left alone: a `for` initialiser, a comment before the first declarator (it
        would be repeated), and a `//` comment between the last declarator and the end of the statement. The edit is
        proven by `TypeScriptVerifier.span_proof` and the comments keep their texts in order. Unsafe: the edit moves
        tokens.
        (Fixer -> SplitDeclarations)

        Attributes
        ----------
        kind : str
            "split_declarations".
    """

    kind = "split_declarations"
    description = "Declare one variable per statement."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Split the statement at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        statement: TsNode | None = _node_at(unit, ("variable_statement",), *_position(context))
        if statement is None or statement.parent is None or statement.parent.kind in ("for_statement", "for_in_statement", "for_of_statement"):
            return ()
        declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
        if len(declarators) < 2:
            return ()
        outer: TsNode = statement.parent if statement.parent.kind == "export_declaration" else statement
        text: str = context.source.text
        start: int = outer.start_offset
        end: int = max(outer.end_offset, statement.end_offset)
        last: Any = statement.last if statement.last is not None else outer.last
        if outer.first is None or last is None or declarators[0].first is None:
            return ()
        tokens: Any = unit.tokens
        if any(token.kind in COMMENT_TOKEN_KINDS for token in tokens[outer.first.index:declarators[0].first.index]):
            return ()
        prefix: str = text[start:declarators[0].start_offset]
        line_start: int = text.rfind("\n", 0, start) + 1
        indent: str = text[line_start:start] if not text[line_start:start].strip() else ""
        eol: str = context.eol
        parts: list[str] = []
        for number, item in enumerate(declarators):
            following: Any = declarators[number + 1].first if number + 1 < len(declarators) else None
            stop: int = following.index if following is not None else last.index + 1
            after: list[Any] = [token for token in tokens[item.last.index + 1:stop] if token.kind in COMMENT_TOKEN_KINDS] if item.last is not None else []
            if following is None and any(not token.block for token in after):
                return ()
            parts.append(" ".join([prefix + text[item.start_offset:item.end_offset] + ";", *(token.text for token in after)]))
        edits: tuple[Edit, ...] = (Edit(start, end, (eol + indent).join(parts)),)
        return span_proven(context, unit, edits, outer) if _same_comments(unit, fixed_unit(context, edits)) else ()


def _same_comments(before: TypeScriptUnit, after: TypeScriptUnit) -> bool:
    """
        Whether two units hold the same comments, by text, in the same order (plan 28, T-85).

        Parameters
        ----------
        before : TypeScriptUnit
            Unit before the fix.
        after : TypeScriptUnit
            Unit after the fix.

        Returns
        ----------
        bool
            True when no comment was lost, added, changed or reordered.
    """
    return [token.text for token in before.tokens if token.kind in COMMENT_TOKEN_KINDS] == [token.text for token in after.tokens if token.kind in COMMENT_TOKEN_KINDS]


class RemovePublic(Fixer):
    """
        Removes a `public` modifier and the whitespace after it (TSGOOGLE-C26). Unsafe: the edit changes tokens.
        (Fixer -> RemovePublic)

        Attributes
        ----------
        kind : str
            "remove_public".
    """

    kind = "remove_public"
    description = "Remove the `public` modifier."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the `public` token at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        token: TsToken | None = _token_at(unit, *_position(context))
        if token is None or token.text != "public":
            return ()
        following: TsToken | None = _significant_after(unit, token)
        if following is None or following.line != token.line:
            return ()
        return (Edit(token.offset, following.offset, ""),)


class NamespaceKeyword(Fixer):
    """
        `module Foo {` becomes `namespace Foo {` (TSGOOGLE-S22, plan 28 T-08), `declare module Foo` too. Never a string
        name (`declare module 'x'`, an ambient module) or `declare global`. Safe: the normalised-tree proof equals
        `module Name` and `namespace Name` (TS3).
        (Fixer -> NamespaceKeyword)

        Attributes
        ----------
        kind : str
            "namespace_keyword".
    """

    kind = "namespace_keyword"
    description = "Declare the namespace with `namespace` instead of `module`."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `module` keyword of the namespace at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for node in unit.nodes("namespace_declaration"):
            if node.first is None or node.line != line or node.column != column or not module_keyword(node):
                continue
            first_child: int = min((child.first.index for child in node.children if child.first is not None), default=node.last.index)
            for token in unit.tokens[node.first.index:first_child]:
                if token.is_significant and token.text == "module":
                    return (Edit(token.offset, token.offset + len(token.text), "namespace"),)
        return ()


class ExportType(Fixer):
    """
        `export {X} from './y'` becomes `export type {X} from './y'` (TSGOOGLE-S18); with several specifiers, the one
        at the diagnostic gets an inline `type`. Unsafe: whether `X` is only a type comes from another file.
        (Fixer -> ExportType)

        Attributes
        ----------
        kind : str
            "export_type".
    """

    kind = "export_type"
    description = "Re-export a type with `export type`."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Add `type` to the re-export at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        specifier: TsNode | None = _node_at(unit, ("export_specifier",), *_position(context))
        statement: TsNode | None = specifier.parent if specifier is not None else None
        if specifier is None or statement is None or statement.kind != "export_declaration" or statement.first is None:
            return ()
        if statement.fields.get("type_only") or specifier.fields.get("type_only"):
            return ()
        specifiers: list[Any] = list(statement.fields.get("specifiers", ()))
        if len(specifiers) == 1:
            keyword: TsToken = statement.first
            return (Edit(keyword.end_offset, keyword.end_offset, " type"),)
        return (Edit(specifier.start_offset, specifier.start_offset, "type "),)


def _writes_through_alias(node: TsNode) -> bool:
    """
        Whether a class may write its members where `member_writes` cannot see it: `this` stored in a variable or
        assigned to something (`const self = this`), given to `Object.assign` and similar, or written with a computed
        key (`this[key] = v`).

        Parameters
        ----------
        node : TsNode
            The class.

        Returns
        ----------
        bool
            True when it may.
    """
    for item in node.walk():
        if item.kind == "variable_declarator":
            value: Any = unwrap(item.fields.get("initializer"))
            if isinstance(value, TsNode) and value.kind == "this":
                return True
        elif item.kind == "assignment":
            value = unwrap(item.fields.get("right"))
            left: Any = unwrap(item.fields.get("left"))
            if isinstance(value, TsNode) and value.kind == "this":
                return True
            if isinstance(left, TsNode) and left.kind == "element_access" and isinstance(unwrap(left.fields.get("object")), TsNode) \
                    and unwrap(left.fields.get("object")).kind == "this":
                return True
        elif item.kind == "call":
            arguments: list[Any] = list(item.fields.get("arguments", ()) or ())
            first: Any = unwrap(arguments[0]) if arguments else None
            if dotted_name(item.fields.get("callee"))[1] in SELF_WRITERS and isinstance(first, TsNode) and first.kind == "this":
                return True
    return False


class AddReadonly(Fixer):
    """
        Mark a property `readonly` (TSGOOGLE-C13, a heuristic review item; plan 28, T-47): `private x = 1;` becomes
        `private readonly x = 1;`, and a parameter property `private x: T` becomes `private readonly x: T`. The keyword
        goes right before the name, after `static` and `override`. Refused for a decorated property, and in a class
        that may write its members where the check cannot see it (`this` stored in a variable, given to
        `Object.assign`, written with a computed key). Unsafe: a write from outside the file (a subclass, a cast)
        stops compiling; it proves that it only inserted the keyword and that the file parses as before.
        (Fixer -> AddReadonly)

        Attributes
        ----------
        kind : str
            "add_readonly".
    """

    kind = "add_readonly"
    description = "Mark the property readonly."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `readonly` before the name of the property at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        for owner in unit.nodes(*CLASS_KINDS):
            members: list[TsNode] = [member for member in class_members(owner) if member.kind == "property_declaration"]
            members.extend(parameter for member in class_members(owner) if member.kind == "constructor"
                           for parameter in member.fields.get("parameters", ()) or () if isinstance(parameter, TsNode) and parameter.fields.get("property_modifiers"))
            for member in members:
                name: TsNode | None = next((child for child in member.children if child.kind in ("identifier", "private_identifier") and child.first is not None
                                            and (child.line, child.column) == (line, column)), None)
                if name is None or name.first is None:
                    continue
                if member.fields.get("readonly") or "readonly" in (member.fields.get("property_modifiers") or ()) or member.fields.get("decorators") \
                        or any(child.kind == "decorator" for child in member.children) or _writes_through_alias(owner):
                    return ()
                edits: tuple[Edit, ...] = (Edit(name.first.offset, name.first.offset, "readonly "),)
                return edits if self._only_keyword(context, unit, name.first, edits) and span_proven(context, unit, edits, member) else ()
        return ()

    @staticmethod
    def _only_keyword(context: FixContext, unit: TypeScriptUnit, name: TsToken, edits: tuple[Edit, ...]) -> bool:
        """
            Whether the fixed text has the same significant tokens with one `readonly` keyword before the name.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                Unit of the original text.
            name : TsToken
                The name token.
            edits : tuple[Edit, ...]
                The edits.

            Returns
            ----------
            bool
                True when only the keyword was added.
        """
        before: list[tuple[str, str]] = [(token.kind, token.text) for token in unit.tokens if token.is_significant]
        position: int = sum(1 for token in unit.tokens[:name.index] if token.is_significant)
        after: list[tuple[str, str]] = [(token.kind, token.text) for token in fixed_unit(context, edits).tokens if token.is_significant]
        return len(after) == len(before) + 1 and after[position][1] == "readonly" and after[:position] + after[position + 1:] == before


def _class_constructors(node: TsNode) -> list[TsNode]:
    """
        Constructor members of a class, overload signatures included.

        Parameters
        ----------
        node : TsNode
            The class.

        Returns
        ----------
        list[TsNode]
            The constructors.
    """
    return [member for member in class_members(node) if member.kind == "constructor"]


def _parameter_types(unit: TypeScriptUnit, function: TsNode) -> list[str] | None:
    """
        Texts of the parameter types of a function (significant tokens joined), None when one has no type.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        function : TsNode
            The function.

        Returns
        ----------
        list[str] | None
            The types, or None.
    """
    found: list[str] = []
    for parameter in function.fields.get("parameters", ()) or ():
        kind: Any = parameter.fields.get("type") if isinstance(parameter, TsNode) else None
        if not isinstance(kind, TsNode) or kind.first is None or kind.last is None:
            return None
        found.append(" ".join(token.text for token in unit.tokens[kind.first.index:kind.last.index + 1] if token.is_significant))
    return found


def _same_base_signature(unit: TypeScriptUnit, owner: TsNode, constructor: TsNode) -> bool:
    """
        Whether removing a constructor keeps the parameter types of the class: it has none, the class extends nothing,
        or its parameters carry no type, or the base class is declared in the file with one constructor whose
        parameter types are the same (a narrower type than the base's would be widened).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        owner : TsNode
            The class.
        constructor : TsNode
            Its constructor.

        Returns
        ----------
        bool
            True when the types are kept.
    """
    parameters: list[Any] = [item for item in constructor.fields.get("parameters", ()) or () if isinstance(item, TsNode)]
    if not parameters or all(item.fields.get("type") is None for item in parameters):
        return True
    clause: TsNode | None = next((child for child in owner.children if child.kind == "heritage_clause" and child.fields.get("token") == "extends"), None)
    base: Any = clause.children[0] if clause is not None and clause.children else None
    if not isinstance(base, TsNode) or base.kind != "identifier":
        return False
    declared: list[TsNode] = [node for node in unit.nodes(*CLASS_KINDS) if node.fields.get("name") == base.name and node is not owner]
    if len(declared) != 1:
        return False
    constructors: list[TsNode] = _class_constructors(declared[0])
    if len(constructors) != 1:
        return False
    ours: list[str] | None = _parameter_types(unit, constructor)
    return ours is not None and ours == _parameter_types(unit, constructors[0])


def _member_removal(unit: TypeScriptUnit, text: str, member: TsNode) -> Edit | None:
    """
        Edit that removes a class member with the JSDoc right above it: its whole lines when it stands alone on them
        (and one blank line, so that no two blank lines meet and no blank line follows the `{` or precedes the `}` of
        the class), else the member and the spaces before it. None when a comment sits inside it or between it and its
        JSDoc.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        text : str
            Text of the file.
        member : TsNode
            The member.

        Returns
        ----------
        Edit | None
            The edit, or None.
    """
    if member.first is None or member.last is None:
        return None
    if any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[member.first.index:member.last.index + 1]):
        return None
    first: TsToken = member.first
    index: int = first.index - 1
    while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
        index -= 1
    if index >= 0 and unit.tokens[index].kind == "jsdoc":
        first = unit.tokens[index]
        index -= 1
        while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline"):
            index -= 1
    if index >= 0 and unit.tokens[index].kind in COMMENT_TOKEN_KINDS and unit.tokens[index].end_line == first.line:
        return None
    start: int = text.rfind("\n", 0, first.offset) + 1
    end: int = member.end_offset
    line_end: int = end
    while line_end < len(text) and text[line_end] not in "\r\n":
        line_end += 1
    if text[start:first.offset].strip(" \t") or text[end:line_end].strip(" \t"):
        cut: int = first.offset
        while cut > 0 and text[cut - 1] in " \t":
            cut -= 1
        return Edit(cut, end, "")
    lines: list[str] = text.splitlines(keepends=True)
    first_line: int = text.count("\n", 0, start)
    last_line: int = text.count("\n", 0, line_end)
    previous: str = lines[first_line - 1].strip() if first_line > 0 else ""
    following: str = lines[last_line + 1].strip() if last_line + 1 < len(lines) else "}"
    stop: int = sum(len(item) for item in lines[:last_line + 1])
    if not following and (not previous or previous.endswith("{")):
        stop += len(lines[last_line + 1])
    elif not previous and following.startswith("}") and first_line > 0:
        start -= len(lines[first_line - 1])
    return Edit(start, stop, "")


class RemoveConstructor(Fixer):
    """
        Remove a constructor that does what the default one does (TSGOOGLE-C11; plan 28, T-48): an empty constructor,
        or one that only passes its parameters to `super`, with the JSDoc above it and a blank line around it when two
        would meet; a class left without members becomes `{}`. Refused for constructor overloads, a constructor with an accessibility modifier, parameter
        properties, decorators or comments inside, and a constructor whose parameter types may be narrower than the
        base class's (the base is not a class of the file with the same parameter types). Unsafe: the class accepts
        what its base accepts; proven by `TypeScriptVerifier.span_proof` (the rest of the file parses as before).
        (Fixer -> RemoveConstructor)

        Attributes
        ----------
        kind : str
            "remove_constructor".
    """

    kind = "remove_constructor"
    description = "Remove the constructor that only does what the default constructor does."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the constructor at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = _unit(context)
        constructor: TsNode | None = _node_at(unit, ("constructor",), *_position(context))
        owner: TsNode | None = constructor.parent if constructor is not None else None
        if constructor is None or owner is None or owner.kind not in CLASS_KINDS or len(_class_constructors(owner)) != 1:
            return ()
        if constructor.fields.get("visibility", "none") != "none" or constructor.fields.get("decorators") or any(child.kind == "decorator" for child in constructor.children):
            return ()
        for parameter in constructor.fields.get("parameters", ()) or ():
            if isinstance(parameter, TsNode) and (parameter.fields.get("property_modifiers") or any(child.kind == "decorator" for child in parameter.children)):
                return ()
        if not _same_base_signature(unit, owner, constructor):
            return ()
        edit: Edit | None = _member_removal(unit, context.source.text, constructor)
        opening: Any = owner.fields.get("open")
        closing: Any = owner.fields.get("close")
        if edit is not None and isinstance(opening, TsToken) and isinstance(closing, TsToken) and constructor.first is not None and constructor.last is not None:
            others: list[TsToken] = [token for token in unit.tokens[opening.index + 1:closing.index]
                                     if not constructor.first.index <= token.index <= constructor.last.index and token.kind not in ("whitespace", "newline")]
            if all(token.kind == "jsdoc" for token in others) and len(others) <= 1:
                edit = Edit(opening.end_offset, closing.offset, "")
        return span_proven(context, unit, (edit,)) if edit is not None else ()


# ---------------------------------------------------------------------------
# Property keys (plan 28, T-09, T-34, T-35)
# ---------------------------------------------------------------------------

# Key names `property_keys` never quotes or unquotes: `'constructor'` names the constructor of a class, `prototype` is
# special for static members, `__proto__` sets the prototype of an object literal.
KEPT_KEY_NAMES: frozenset[str] = frozenset({"constructor", "prototype", "__proto__"})

# An ASCII IdentifierName, which `property_keys` writes without quotes.
IDENTIFIER_KEY: re.Pattern[str] = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*\Z")

# Characters that glue to a key written without quotes (a modifier keyword before it: `get'x'` would become `getx`).
KEY_WORD_CHARACTERS: frozenset[str] = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$")


def _string_value(node: Any) -> str | None:
    """
        Cooked value of a string literal node of one token.

        Parameters
        ----------
        node : Any
            The node.

        Returns
        ----------
        str | None
            The value, or None for anything else.
    """
    if not isinstance(node, TsNode) or node.kind != "string" or node.first is None or node.first is not node.last or not isinstance(node.first.value, str):
        return None
    return node.first.value


def _unquotable(value: str | None) -> bool:
    """
        Whether a key value can be written as a plain identifier key by `property_keys`.

        Parameters
        ----------
        value : str | None
            The value.

        Returns
        ----------
        bool
            True for an ASCII IdentifierName that is not one of KEPT_KEY_NAMES.
    """
    return value is not None and IDENTIFIER_KEY.match(value) is not None and value not in KEPT_KEY_NAMES


def _unquote_edit(unit: TypeScriptUnit, key: TsNode, value: str, computed: bool) -> Edit | None:
    """
        Edit that writes a string key (`'a'`, or `['a']` when computed) as the identifier `a`, with a space when a
        word comes right before it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        key : TsNode
            The string node.
        value : str
            Its value.
        computed : bool
            Whether brackets surround it.

        Returns
        ----------
        Edit | None
            The edit, or None when the brackets are not right around the string or a comment sits inside them.
    """
    if key.first is None or key.last is None:
        return None
    start: int = key.start_offset
    end: int = key.end_offset
    if computed:
        opening: TsToken | None = next((token for token in reversed(unit.tokens[:key.first.index]) if token.is_significant), None)
        closing: TsToken | None = _significant_after(unit, key.last)
        if opening is None or closing is None or opening.text != "[" or closing.text != "]":
            return None
        if any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[opening.index:closing.index + 1]):
            return None
        start = opening.offset
        end = closing.offset + len(closing.text)
    text: str = unit.source.text
    prefix: str = " " if start > 0 and text[start - 1] in KEY_WORD_CHARACTERS else ""
    return Edit(start, end, prefix + value)


def _tree_proven(context: FixContext, unit: TypeScriptUnit, edits: tuple[Edit, ...]) -> tuple[Edit, ...]:
    """
        The edits when the normalised-tree proof holds on the fixed text (quoted, computed string and identifier keys
        compare by value: plan 28, TS3), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : tuple[Edit, ...]
            The edits.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    if not edits:
        return ()
    after: TypeScriptUnit = fixed_unit(context, edits)
    if after.source.text == unit.source.text:
        return ()
    return edits if TypeScriptVerifier().prove(unit, after, PROOF_TREE) is None else ()


class PropertyKeys(Fixer):
    """
        Write property keys as identifiers, one fixer for three checks (`check` of the reporting check):
        - `class_member_names` (`TSGOOGLE-C23`; plan 28, T-09, safe): a class member named `'foo'` or `['foo']` is
          named `foo`;
        - `mixed_quoting` (`TSGOOGLE-V13`; T-35, unsafe): every quoted key of the object literal is unquoted when all
          are identifiers, else every identifier key is quoted (with the quote of the first quoted key);
        - `parameter_shorthand` (`TSGOOGLE-V16`; T-34, unsafe): `{'a': a}` and `{a: a}` in a parameter pattern become
          `{a}` (a default stays: `{a: a = 1}` becomes `{a = 1}`).
        Refused: a value that is not an ASCII identifier (`'a-b'`, `'1'`), `constructor`, `prototype` and `__proto__`,
        private names, number keys, computed keys that are not a string literal, a comment inside a computed key, a
        shorthand property to quote, and a renamed pattern element (`{a: b}`, left to `typescript:rename`). The member
        and object fixes are proven by the normalised-tree proof (keys compare by value, plan 28 TS3): the class
        member fix is safe; the object fix stays unsafe because Closure-style property renaming treats the two forms
        differently. The pattern fix is proven by `TypeScriptVerifier.span_proof`.
        (Fixer -> PropertyKeys)

        Attributes
        ----------
        kind : str
            "property_keys".
        proof : str
            `tree`.
    """

    kind = "property_keys"
    description = "Write the property keys as identifiers."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the key (or the keys of the object literal) at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        check: str = str(context.parameters.get("check", "") or "")
        unit: TypeScriptUnit = _unit(context)
        line, column = _position(context)
        if check == "class_member_names":
            return self._member(context, unit, line, column)
        if check == "mixed_quoting":
            return self._mixed(context, unit, line, column)
        if check == "parameter_shorthand":
            return self._shorthand(context, unit, line, column)
        return ()

    @staticmethod
    def _member(context: FixContext, unit: TypeScriptUnit, line: int, column: int) -> tuple[Edit, ...]:
        """
            Unquote the name of the class member whose key is at a position.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                The unit.
            line : int
                1-based line.
            column : int
                1-based column.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        for member in unit.nodes(*NAMED_MEMBER_KINDS):
            if member.parent is None or member.parent.kind not in CLASS_KINDS or member.fields.get("private_name"):
                continue
            key: TsNode | None = key_node(member)
            if key is None or (key.line, key.column) != (line, column):
                continue
            value: str | None = _string_value(key)
            computed: bool = bool(member.fields.get("computed_name"))
            if not _unquotable(value) or not (computed or member.fields.get("quoted_name")):
                return ()
            edit: Edit | None = _unquote_edit(unit, key, str(value), computed)
            return _tree_proven(context, unit, (edit,)) if edit is not None else ()
        return ()

    @staticmethod
    def _mixed(context: FixContext, unit: TypeScriptUnit, line: int, column: int) -> tuple[Edit, ...]:
        """
            Give every key of the object literal whose key is at a position the same quoting.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                The unit.
            line : int
                1-based line.
            column : int
                1-based column.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        literal: TsNode | None = None
        for member in unit.nodes(*OBJECT_MEMBER_KINDS):
            key: TsNode | None = key_node(member)
            if key is not None and (key.line, key.column) == (line, column) and member.parent is not None and member.parent.kind == "object_literal":
                literal = member.parent
                break
        if literal is None:
            return ()
        quoted: list[tuple[TsNode, str]] = []
        plain: list[tuple[TsNode, TsNode]] = []
        for member in literal.children:
            if member.kind not in OBJECT_MEMBER_KINDS or member.fields.get("computed"):
                continue
            key = key_node(member)
            if key is None:
                continue
            if member.fields.get("quoted"):
                value: str | None = _string_value(key)
                if value is None or value in KEPT_KEY_NAMES:
                    return ()
                quoted.append((key, value))
            elif key.kind == "identifier":
                if key.name in KEPT_KEY_NAMES:
                    return ()
                plain.append((member, key))
        if not quoted or not plain:
            return ()
        edits: list[Edit] = []
        if all(_unquotable(value) for _, value in quoted):
            for key, value in quoted:
                edit: Edit | None = _unquote_edit(unit, key, value, False)
                if edit is None:
                    return ()
                edits.append(edit)
        else:
            quote: str = unit.source.text[quoted[0][0].start_offset]
            for member, key in plain:
                if member.fields.get("shorthand") or key.first is None or key.first is not key.last:
                    return ()
                edits.append(Edit(key.start_offset, key.end_offset, quote + key.first.text + quote))
        return _tree_proven(context, unit, tuple(edits))

    @staticmethod
    def _shorthand(context: FixContext, unit: TypeScriptUnit, line: int, column: int) -> tuple[Edit, ...]:
        """
            Write the pattern element at a position with the shorthand form.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                The unit.
            line : int
                1-based line.
            column : int
                1-based column.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        element: TsNode | None = _node_at(unit, ("binding_element",), line, column)
        if element is None or element.fields.get("rest") or element.fields.get("computed") or element.fields.get("shorthand"):
            return ()
        key: Any = element.fields.get("property")
        target: Any = element.fields.get("target")
        if not isinstance(key, TsNode) or not isinstance(target, TsNode) or target.kind != "identifier" or key.first is None or target.first is None:
            return ()
        value: str | None = _string_value(key) if key.kind == "string" else (key.name if key.kind == "identifier" else None)
        if value is None or value != target.name or not _unquotable(value):
            return ()
        if any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[key.first.index:target.first.index]):
            return ()
        return span_proven(context, unit, (Edit(key.start_offset, target.start_offset, ""),), element)


# Fixer instances of this family: safe ones first.
FIXERS: tuple[Fixer, ...] = (NewParens(), SplitDeclarations(), VarToLet(), LetToConst(), RemovePublic(), ExportType(), AddReadonly(), RemoveConstructor(), NamespaceKeyword(),
                             PropertyKeys())
