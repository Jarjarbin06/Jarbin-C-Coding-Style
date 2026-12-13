"""
    Import fixers (plan 28, TS5): `value_import` (T-39) makes a name imported with `import type` (or an inline `type`
    specifier) a value import. The import editor removes the `type` keyword, or moves one specifier out of an
    `import type {...}` declaration into the value import of the same module (a new import line right after it when
    there is none), and keeps the other specifiers type-only. The fixer is unsafe: it proves that the fixed file
    imports the same names from the same modules, with only that name no longer type-only, before it proposes the edit.
"""
import posixpath
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.fixers.proofs import fixed_unit, span_proven
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.scopes import TYPE, Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = [
    "ExportDeclaration", "FIXERS", "HoistImportType", "RelativeSpecifier", "RequireToImport", "ValueImport", "add_import", "import_section_end", "import_table",
    "relative_specifier",
]


# Token kinds of comments: a comment inside an edited import declaration refuses the fix.
COMMENT_TOKEN_KINDS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Binding kinds of the local types `export_declaration` exports (`TSGOOGLE-S14`; plan 28, T-40).
EXPORTABLE_KINDS: frozenset[str] = frozenset({"interface", "type", "class", "enum"})

# Extensions a specifier keeps when the original had one (`relative_specifier`, plan 28 T-45).
SCRIPT_EXTENSIONS: frozenset[str] = frozenset({".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts"})


def import_table(model: ScopeModel) -> dict[str, tuple[str, str, bool]]:
    """
        The names a file imports: local name to (module, declaration form or imported name, type-only).

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.

        Returns
        ----------
        dict[str, tuple[str, str, bool]]
            The table.
    """
    table: dict[str, tuple[str, str, bool]] = {}
    for binding in model.bindings:
        if binding.kind != "import":
            continue
        declaration: TsNode = binding.declaration
        statement: TsNode | None = declaration if declaration.kind == "import_declaration" else declaration.parent
        module: str = str(statement.fields.get("module") or "") if statement is not None else ""
        imported: str = str(declaration.fields.get("name") or declaration.fields.get("form") or "")
        table[binding.name] = (module, imported, binding.type_only)
    return table


def _token_after(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The first token after another one that is not whitespace or a line break.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    return next((item for item in unit.tokens[token.index + 1:] if item.kind not in ("whitespace", "newline")), None)


def _drop_keyword(unit: TypeScriptUnit, keyword: TsToken) -> Edit | None:
    """
        Edit that removes a `type` keyword and the whitespace after it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        keyword : TsToken
            The `type` token.

        Returns
        ----------
        Edit | None
            The edit, or None when a comment follows the keyword.
    """
    following: TsToken | None = _token_after(unit, keyword)
    if following is None or following.kind in COMMENT_TOKEN_KINDS:
        return None
    return Edit(keyword.offset, following.offset, "")


def _specifiers(statement: TsNode) -> list[TsNode]:
    """
        Import specifiers of a declaration, in order.

        Parameters
        ----------
        statement : TsNode
            The `import_declaration`.

        Returns
        ----------
        list[TsNode]
            The specifiers.
    """
    return [child for child in statement.children if child.kind == "import_specifier"]


def _split_edits(unit: TypeScriptUnit, statement: TsNode, specifier: TsNode, eol: str) -> tuple[Edit, ...]:
    """
        Edits that move one specifier of an `import type {...}` declaration to a value import of the same module: added
        to the braces of an existing value import with named specifiers, else written as a new import line right after
        the declaration.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        statement : TsNode
            The `import type` declaration.
        specifier : TsNode
            The specifier to move.
        eol : str
            Line break of the file.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none.
    """
    text: str = unit.source.text
    specifiers: list[TsNode] = _specifiers(statement)
    position: int = specifiers.index(specifier)
    if position + 1 < len(specifiers):
        removal: Edit = Edit(specifier.start_offset, specifiers[position + 1].start_offset, "")
    else:
        removal = Edit(specifiers[position - 1].end_offset, specifier.end_offset, "")
    written: str = text[specifier.start_offset:specifier.end_offset]
    module: Any = statement.fields.get("module")
    for other in unit.nodes("import_declaration"):
        if other is statement or other.fields.get("module") != module or other.fields.get("type_only") or other.fields.get("has_namespace"):
            continue
        named: list[TsNode] = _specifiers(other)
        if not named or other.first is None or other.last is None:
            continue
        closing: TsToken | None = next((token for token in unit.tokens[named[-1].last.index + 1:other.last.index + 1] if token.text == "}"), None) \
            if named[-1].last is not None else None
        if closing is None or any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[other.first.index:other.last.index + 1]):
            return ()
        return removal, Edit(named[-1].end_offset, named[-1].end_offset, ", " + written)
    source: Any = next((child for child in statement.children if child.kind == "string"), None)
    if not isinstance(source, TsNode):
        return ()
    end: int = statement.end_offset
    line_end: int = end
    while line_end < len(text) and text[line_end] not in "\r\n":
        line_end += 1
    if text[end:line_end].strip(" \t"):
        return ()
    terminator: str = ";" if statement.fields.get("terminator") == "explicit" else ""
    line: str = f"import {{{written}}} from {text[source.start_offset:source.end_offset]}{terminator}"
    return removal, Edit(line_end, line_end, eol + line)


class ValueImport(Fixer):
    """
        Import a name as a value when the file uses it as one (TSGOOGLE-S17; plan 28, T-39): `import type {X}` becomes
        `import {X}`, an inline `type X` specifier loses `type`, and in `import type {X, Y}` the specifier `X` moves to
        the value import of the same module (added to its braces, or a new `import {X} from` line after the
        declaration) while `Y` stays type-only. Refused when a comment sits in the declaration. Unsafe: with
        `verbatimModuleSyntax` or `importsNotUsedAsValues` the module now runs at import time; the fixer proves that
        the fixed file imports the same names from the same modules, the name no longer type-only and every other one
        as before, with no new parse error.
        (Fixer)

        Attributes
        ----------
        kind : str
            `value_import`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "value_import"
    description = "Import the name as a value, not with import type."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Make the type-only import of the name used at the diagnostic a value import.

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
        model: ScopeModel = scopes(unit)
        location: Any = context.diagnostic.location
        position: tuple[int, int] = (int(location.line), int(location.column))
        reference: Any = next((item for item in model.all_references if not item.in_type and (item.node.line, item.node.column) == position), None)
        binding: Binding | None = reference.binding if reference is not None else None
        if binding is None or binding.kind != "import" or not binding.type_only:
            return ()
        edits: tuple[Edit, ...] = self._edits(unit, binding, context.eol)
        return edits if edits and self._proven(context, unit, model, binding, edits) else ()

    @staticmethod
    def _edits(unit: TypeScriptUnit, binding: Binding, eol: str) -> tuple[Edit, ...]:
        """
            Edits that make an imported binding a value import.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            binding : Binding
                The type-only import binding.
            eol : str
                Line break of the file.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        declaration: TsNode = binding.declaration
        statement: TsNode | None = declaration if declaration.kind == "import_declaration" else declaration.parent
        if statement is None or statement.kind != "import_declaration" or statement.first is None or statement.last is None:
            return ()
        if any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[statement.first.index:statement.last.index + 1]):
            return ()
        if declaration.kind == "import_specifier" and declaration.fields.get("type_only"):
            keyword: TsToken | None = declaration.first
            edit: Edit | None = _drop_keyword(unit, keyword) if keyword is not None and keyword.text == "type" else None
            return (edit,) if edit is not None else ()
        if not statement.fields.get("type_only"):
            return ()
        keyword = _token_after(unit, statement.first)
        if keyword is None or keyword.text != "type":
            return ()
        if declaration.kind == "import_declaration" or len(_specifiers(statement)) == 1:
            edit = _drop_keyword(unit, keyword)
            return (edit,) if edit is not None else ()
        return _split_edits(unit, statement, declaration, eol)

    @staticmethod
    def _proven(context: FixContext, unit: TypeScriptUnit, model: ScopeModel, binding: Binding, edits: tuple[Edit, ...]) -> bool:
        """
            Whether the fixed file has no new parse error and imports the same names from the same modules, the fixed
            name now as a value and every other name as before.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                Unit of the original text.
            model : ScopeModel
                Its scopes.
            binding : Binding
                The fixed binding.
            edits : tuple[Edit, ...]
                The edits.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        after: TypeScriptUnit = fixed_unit(context, edits)
        verifier: TypeScriptVerifier = TypeScriptVerifier()
        if verifier.health(after).errors > verifier.health(unit).errors:
            return False
        expected: dict[str, tuple[str, str, bool]] = import_table(model)
        module, imported, _ = expected[binding.name]
        expected[binding.name] = (module, imported, False)
        return import_table(scopes(after)) == expected


# ---------------------------------------------------------------------------
# Import editor (plan 28, TS5)
# ---------------------------------------------------------------------------

def _statements(unit: TypeScriptUnit) -> list[TsNode]:
    """
        Top-level statements of a file (comments left out).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[TsNode]
            The statements, in order.
    """
    return [child for child in unit.tree.children if child.kind not in COMMENT_TOKEN_KINDS] if unit.tree is not None else []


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
    return any(token.kind in COMMENT_TOKEN_KINDS for token in unit.tokens[node.first.index:node.last.index + 1])


def _line_end(text: str, offset: int) -> int:
    """
        Offset of the line break that ends the line holding an offset (the end of the text on the last line).

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset.
    """
    while offset < len(text) and text[offset] not in "\r\n":
        offset += 1
    return offset


def _line_start(text: str, offset: int) -> int:
    """
        Offset of the start of the line holding an offset.

        Parameters
        ----------
        text : str
            The text.
        offset : int
            0-based offset.

        Returns
        ----------
        int
            The offset.
    """
    return max(text.rfind("\n", 0, offset), text.rfind("\r", 0, offset)) + 1


def _whole_line_removal(text: str, node: TsNode) -> Edit | None:
    """
        Edit that removes a statement standing alone on its lines, with its line break.

        Parameters
        ----------
        text : str
            The text.
        node : TsNode
            The statement.

        Returns
        ----------
        Edit | None
            The edit, or None when other text shares its lines.
    """
    start: int = _line_start(text, node.start_offset)
    end: int = _line_end(text, node.end_offset)
    if text[start:node.start_offset].strip(" \t") or text[node.end_offset:end].strip(" \t"):
        return None
    following: int = end + (2 if text.startswith("\r\n", end) else 1 if end < len(text) else 0)
    return Edit(start, following, "")


def _terminator(unit: TypeScriptUnit) -> str:
    """
        Terminator of a new import line: none when the imports of the file end without `;`, else `;`.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        str
            `;` or "".
    """
    imports: list[TsNode] = [item for item in _statements(unit) if item.kind == "import_declaration"]
    return "" if imports and all(item.fields.get("terminator") != "explicit" for item in imports) else ";"


def import_section_end(unit: TypeScriptUnit) -> TsNode | None:
    """
        The last statement of the import section of a file: the last top-level import declaration (or `import x =
        require(...)`) that only imports and comments precede.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        TsNode | None
            The statement, or None when the file does not start with imports.
    """
    last: TsNode | None = None
    for statement in _statements(unit):
        if statement.kind in ("import_declaration", "import_equals"):
            last = statement
        elif statement.kind not in ("triple_slash_directive",):
            break
    return last


def add_import(unit: TypeScriptUnit, module: str, specifier: str, type_only: bool, eol: str) -> tuple[Edit, ...]:
    """
        Edits that import one name (TS5): added to the braces of an import of the same module and the same form
        (`import type {...}` for a type-only name, else a value import) when there is one, else written as a new
        `import [type] {name} from 'module';` line after the import section. Without an import section, the new line
        goes before the first statement of the file (and its attached comment) unless that comment is the licence or
        the `@fileoverview`, with a blank line after it (S1 order, S2 blank line).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        module : str
            The module specifier as written, quotes included (`'./a'`).
        specifier : str
            The specifier text (`Foo`, `Foo as Bar`).
        type_only : bool
            Whether the name is imported with `import type`.
        eol : str
            Line break of the file.

        Returns
        ----------
        tuple[Edit, ...]
            The edits, or none when a comment is in the way or no place is found.
    """
    text: str = unit.source.text
    for statement in _statements(unit):
        if statement.kind != "import_declaration" or bool(statement.fields.get("type_only")) != type_only or statement.fields.get("form") != "named":
            continue
        source: Any = next((child for child in statement.children if child.kind == "string"), None)
        if not isinstance(source, TsNode) or text[source.start_offset:source.end_offset][1:-1] != module[1:-1]:
            continue
        named: list[TsNode] = _specifiers(statement)
        if not named or _has_comment(unit, statement) or statement.fields.get("has_default"):
            continue
        return (Edit(named[-1].end_offset, named[-1].end_offset, ", " + specifier),)
    line: str = f"import {'type ' if type_only else ''}{{{specifier}}} from {module}{_terminator(unit)}"
    last: TsNode | None = import_section_end(unit)
    if last is not None:
        end: int = _line_end(text, last.end_offset)
        if text[last.end_offset:end].strip(" \t"):
            return ()
        return (Edit(end, end, eol + line),)
    statements: list[TsNode] = [item for item in _statements(unit) if item.kind != "triple_slash_directive"]
    if not statements or statements[0].first is None:
        return ()
    first: TsNode = statements[0]
    offset: int = first.start_offset
    index: int = first.first.index - 1
    while index >= 0 and unit.tokens[index].kind in ("whitespace", "newline", "comment", "jsdoc"):
        token: TsToken = unit.tokens[index]
        if token.kind in ("comment", "jsdoc"):
            if "@license" in token.text or "@fileoverview" in token.text or "@preserve" in token.text:
                break
            gap: str = text[token.end_offset:offset]
            if gap.count("\n") + gap.count("\r") - gap.count("\r\n") > 1:
                break
            offset = token.offset
        index -= 1
    if _line_start(text, offset) != offset and text[_line_start(text, offset):offset].strip(" \t"):
        return ()
    start: int = _line_start(text, offset)
    return (Edit(start, start, line + eol + eol),)


# ---------------------------------------------------------------------------
# Fixers of M4 (plan 28, T-40, T-43 to T-45)
# ---------------------------------------------------------------------------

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


def _healthy(unit: TypeScriptUnit, after: TypeScriptUnit) -> bool:
    """
        Whether a fixed unit has no more parse errors than the original.

        Parameters
        ----------
        unit : TypeScriptUnit
            The original.
        after : TypeScriptUnit
            The fixed one.

        Returns
        ----------
        bool
            True when it has not.
    """
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    return verifier.health(after).errors <= verifier.health(unit).errors


class ExportDeclaration(Fixer):
    """
        Export a local type that the exported API of the file uses (`TSGOOGLE-S14`; plan 28, T-40): `interface
        Options {...}` becomes `export interface Options {...}` (also a type alias, a class or an enum). Refused for
        an ambient (`declare`) or merged declaration, a decorated class, a type that is not declared at the top level,
        and a name already exported. Unsafe: the new export is reported by the JSDoc rule (J11) and the unused export
        rule (S13) until they are fixed; proven by `TypeScriptVerifier.span_proof`, and the fixed file exports the
        name once. A review item fix: the check is a heuristic.
        (Fixer)

        Attributes
        ----------
        kind : str
            `export_declaration`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "export_declaration"
    description = "Export the type the exported API uses."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Export the declaration of the type named at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        model: ScopeModel = scopes(unit)
        position: tuple[int, int] = _position(context)
        binding: Binding | None = None
        for node in unit.nodes("type_reference", "identifier"):
            if (node.line, node.column) == position:
                found: Binding | None = model.binding_of(node)
                if found is None:
                    reference: Any = model.reference_of(node)
                    found = reference.binding if reference is not None else None
                if found is not None and found.kind in EXPORTABLE_KINDS:
                    binding = found
                    break
        if binding is None or binding.exported or binding.ambient or binding.scope is not model.module or len(binding.declarations) > 1:
            return ()
        declaration: TsNode = binding.declaration
        if declaration.parent is None or declaration.parent.kind != "file" or declaration.fields.get("ambient") \
                or any(child.kind == "decorator" for child in declaration.children):
            return ()
        if any(other is not binding and other.exported for other in model.module.bindings.get(binding.name, ())):
            return ()
        edits: tuple[Edit, ...] = span_proven(context, unit, (Edit(declaration.start_offset, declaration.start_offset, "export "),), declaration)
        if not edits:
            return ()
        after: Any = scopes(fixed_unit(context, edits)).module.bindings.get(binding.name, ())
        return edits if sum(1 for item in after if item.exported) == 1 else ()


def _called(model: ScopeModel, binding: Binding) -> bool:
    """
        Whether a binding is called or constructed (`x()`, `new x()`, `x\\`...\\``), which a namespace object cannot be.

        Parameters
        ----------
        model : ScopeModel
            Scopes of the file.
        binding : Binding
            The binding.

        Returns
        ----------
        bool
            True when it is.
    """
    for reference in binding.references:
        node: TsNode = reference.node
        parent: TsNode | None = node.parent
        while parent is not None and parent.kind in ("parenthesized", "non_null", "as_expression", "satisfies_expression", "type_assertion"):
            node, parent = parent, parent.parent
        if parent is not None and parent.kind in ("call", "new_expression") and parent.fields.get("callee") is node:
            return True
        if parent is not None and parent.kind == "tagged_template":
            return True
    return False


def _require_parts(unit: TypeScriptUnit, model: ScopeModel, node: TsNode) -> tuple[TsNode, str] | None:
    """
        The statement a `require` of the diagnostic belongs to and the import clause it becomes: `import x =
        require('m')` and `const x = require('m')` give `* as x`, `const {a, b: c} = require('m')` gives `{a, b as c}`.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        node : TsNode
            The `import_equals` or the `require` call.

        Returns
        ----------
        tuple[TsNode, str] | None
            (statement, clause), or None when the form is refused.
    """
    text: str = unit.source.text
    if node.kind == "import_equals":
        if node.fields.get("exported") or node.fields.get("type_only") or not node.fields.get("external") or node.parent is None or node.parent.kind != "file":
            return None
        name: Any = node.children[0] if node.children and node.children[0].kind == "identifier" else None
        binding: Binding | None = model.binding_of(name) if isinstance(name, TsNode) else None
        if binding is None or _called(model, binding):
            return None
        return node, f"* as {name.name}"
    arguments: tuple[Any, ...] = tuple(node.fields.get("arguments", ()) or ())
    declarator: TsNode | None = node.parent
    statement: TsNode | None = declarator.parent if declarator is not None else None
    if len(arguments) != 1 or not isinstance(arguments[0], TsNode) or arguments[0].kind != "string" or declarator is None or statement is None:
        return None
    if declarator.kind != "variable_declarator" or declarator.fields.get("initializer") is not node or declarator.fields.get("type") is not None:
        return None
    if statement.kind != "variable_statement" or statement.fields.get("keyword") != "const" or statement.parent is None or statement.parent.kind != "file":
        return None
    if [child for child in statement.children if child.kind == "variable_declarator"] != [declarator]:
        return None
    target: Any = declarator.fields.get("binding")
    if isinstance(target, TsNode) and target.kind == "identifier":
        binding = model.binding_of(target)
        if binding is None or _called(model, binding):
            return None
        return statement, f"* as {target.name}"
    if not isinstance(target, TsNode) or target.kind != "binding_pattern" or target.fields.get("shape") != "object":
        return None
    parts: list[str] = []
    for element in target.children:
        if element.kind != "binding_element" or element.fields.get("rest") or element.fields.get("initializer") is not None or element.fields.get("computed") \
                or element.fields.get("quoted"):
            return None
        local: Any = element.fields.get("target")
        key: Any = element.fields.get("property")
        if element.fields.get("shorthand") and isinstance(key, TsNode) and key.kind == "identifier":
            parts.append(str(key.name))
        elif isinstance(local, TsNode) and local.kind == "identifier" and isinstance(key, TsNode) and key.kind == "identifier":
            parts.append(f"{key.name} as {local.name}" if key.name != local.name else str(local.name))
        else:
            return None
    return (statement, "{" + ", ".join(parts) + "}") if parts else None


class RequireToImport(Fixer):
    """
        Write a `require` as an ES import (`TSGOOGLE-S23`, `TSGOOGLE-S24`; plan 28, T-43): `import x = require('m')`
        and a top-level `const x = require('m')` become `import * as x from 'm'`, and `const {a, b: c} =
        require('m')` becomes `import {a, b as c} from 'm'`. The import replaces the statement when only imports come
        before it; else it moves to the end of the import section. Refused for a module called or constructed (`x()`,
        `new x()`: a namespace object is not callable), `export import x = require(...)`, a `require` that is not the
        whole initializer of a top-level `const` of one declarator (nested, conditional or dynamic), a default or a rest
        in the pattern, a script file (an import would make it a module), a comment in the statement, and a statement
        that shares its line when it moves. Unsafe: interop of CommonJS modules differs (`esModuleInterop`), and the
        module now loads before the code of the file; the fixed file has no new parse error and imports the names from
        the same specifier.
        (Fixer)

        Attributes
        ----------
        kind : str
            `require_to_import`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "require_to_import"
    description = "Write the require() as an import declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the `require` at the diagnostic.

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
        model: ScopeModel = scopes(unit)
        position: tuple[int, int] = _position(context)
        node: TsNode | None = next((item for item in unit.nodes("import_equals", "call") if (item.line, item.column) == position
                                    and (item.kind == "import_equals" or self._require(model, item))), None)
        if node is None or not model.is_module:
            return ()
        parts: tuple[TsNode, str] | None = _require_parts(unit, model, node)
        if parts is None or _has_comment(unit, parts[0]):
            return ()
        statement, clause = parts
        text: str = unit.source.text
        source: Any = next((item for item in statement.walk() if item.kind == "string"), None)
        if not isinstance(source, TsNode):
            return ()
        module: str = text[source.start_offset:source.end_offset]
        line: str = f"import {clause} from {module}{_terminator(unit)}"
        previous: list[TsNode] = _statements(unit)[:_statements(unit).index(statement)]
        if all(item.kind in ("import_declaration", "import_equals", "triple_slash_directive") or self._require_statement(model, item) for item in previous):
            edits: tuple[Edit, ...] = (Edit(statement.start_offset, statement.end_offset, line),)
        else:
            removal: Edit | None = _whole_line_removal(text, statement)
            last: TsNode | None = import_section_end(unit)
            if removal is None or last is None:
                return ()
            end: int = _line_end(text, last.end_offset)
            if text[last.end_offset:end].strip(" \t"):
                return ()
            edits = (Edit(end, end, context.eol + line), removal)
        after: TypeScriptUnit = fixed_unit(context, edits)
        if not _healthy(unit, after):
            return ()
        names: set[str] = {binding.name for binding in model.bindings if binding.declaration is statement or binding.declaration.nearest("variable_statement") is statement}
        table: dict[str, tuple[str, str, bool]] = import_table(scopes(after))
        return edits if names and all(name in table and table[name][0] == module[1:-1] for name in names) else ()

    @staticmethod
    def _require(model: ScopeModel, node: TsNode) -> bool:
        """
            Whether a call is a call of the unshadowed `require`.

            Parameters
            ----------
            model : ScopeModel
                Scopes of the file.
            node : TsNode
                The call.

            Returns
            ----------
            bool
                True when it is.
        """
        callee: Any = node.fields.get("callee")
        return isinstance(callee, TsNode) and callee.kind == "identifier" and callee.name == "require" and model.binding_of(callee) is None \
            and (model.reference_of(callee) is None or model.reference_of(callee).binding is None)

    @classmethod
    def _require_statement(cls, model: ScopeModel, statement: TsNode) -> bool:
        """
            Whether a top-level statement is a `const ... = require(...)`.

            Parameters
            ----------
            model : ScopeModel
                Scopes of the file.
            statement : TsNode
                The statement.

            Returns
            ----------
            bool
                True when it is.
        """
        if statement.kind != "variable_statement":
            return False
        declarators: list[TsNode] = [child for child in statement.children if child.kind == "variable_declarator"]
        initializer: Any = declarators[0].fields.get("initializer") if len(declarators) == 1 else None
        return isinstance(initializer, TsNode) and initializer.kind == "call" and cls._require(model, initializer)


class HoistImportType(Fixer):
    """
        Import a type with an import declaration instead of `import('...')` (`TSGOOGLE-S19`; plan 28, T-44):
        `let x: import('./a').Foo<T>` becomes `let x: Foo<T>` with `import type {Foo} from './a';` added (or `Foo`
        added to the `import type` of that module); an existing import of `Foo` from the same module is reused.
        Refused for `import('./a')` without a member and `typeof import(...)`, a dotted member (`import('./a').ns.X`),
        a name `Foo` that another declaration of the file or of an enclosing scope already takes (no renamed import),
        and a comment in the type. Unsafe: the module is now imported by the file; the fixed file has no new parse
        error, the annotation resolves to the import of that module, and every other import is kept.
        (Fixer)

        Attributes
        ----------
        kind : str
            `hoist_import_type`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "hoist_import_type"
    description = "Import the type with an import type declaration."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the `import('...')` type at the diagnostic by an imported name.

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
        node: TsNode | None = next((item for item in unit.nodes("import_type") if (item.line, item.column) == position), None)
        qualifier: Any = node.fields.get("qualifier") if node is not None else None
        module: Any = node.fields.get("module") if node is not None else None
        if node is None or not isinstance(qualifier, str) or "." in qualifier or not isinstance(module, str) or _has_comment(unit, node):
            return ()
        if node.parent is not None and node.parent.kind == "type_query" or node.first is None or node.last is None:
            return ()
        name: TsToken | None = next((token for token in unit.tokens[node.first.index:node.last.index + 1] if token.text == qualifier and token.is_significant), None)
        source: Any = next((child for child in node.children if child.kind == "string"), None)
        if name is None or not isinstance(source, TsNode):
            return ()
        model: ScopeModel = scopes(unit)
        text: str = unit.source.text
        written: str = text[source.start_offset:source.end_offset]
        existing: Any = model.lookup(qualifier, node, TYPE)
        replace: Edit = Edit(node.start_offset, name.offset, "")
        if existing is not None:
            table: dict[str, tuple[str, str, bool]] = import_table(model)
            if existing.kind != "import" or table.get(qualifier, ("", "", False))[:2] != (module, qualifier) or existing.scope is not model.module:
                return ()
            edits: tuple[Edit, ...] = (replace,)
        elif any(binding.name == qualifier for binding in model.bindings):
            return ()
        else:
            added: tuple[Edit, ...] = add_import(unit, written, qualifier, True, context.eol)
            if not added:
                return ()
            edits = (*added, replace)
        return edits if self._proven(context, unit, model, edits, qualifier, module) else ()

    @staticmethod
    def _proven(context: FixContext, unit: TypeScriptUnit, model: ScopeModel, edits: tuple[Edit, ...], name: str, module: str) -> bool:
        """
            Whether the fixed file has no new parse error, imports `name` from `module`, keeps every other import, and
            names no `import('...')` type of that member at the place any more.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : TypeScriptUnit
                Unit of the original text.
            model : ScopeModel
                Its scopes.
            edits : tuple[Edit, ...]
                The edits.
            name : str
                The imported name.
            module : str
                The module specifier.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        after: TypeScriptUnit = fixed_unit(context, edits)
        if not _healthy(unit, after):
            return False
        expected: dict[str, tuple[str, str, bool]] = import_table(model)
        table: dict[str, tuple[str, str, bool]] = import_table(scopes(after))
        if name not in expected:
            expected[name] = (module, name, True)
        if table != expected:
            return False
        binding: Any = next((item for item in scopes(after).bindings if item.name == name and item.kind == "import"), None)
        return binding is not None and len(binding.references) >= 1 and len(after.nodes("import_type")) == len(unit.nodes("import_type")) - 1


def relative_specifier(from_path: str, target: str, written: str) -> str:
    """
        Relative specifier of a project file from another one, in the extension style of the specifier it replaces:
        no TypeScript extension unless the original had one, `/index` dropped when the original named a folder.

        Parameters
        ----------
        from_path : str
            Importing file (project path).
        target : str
            Imported file (project path).
        written : str
            The original specifier.

        Returns
        ----------
        str
            The relative specifier (`./x`, `../a/x`).
    """
    relative: str = posixpath.relpath(target, posixpath.dirname(from_path) or ".")
    stem, extension = posixpath.splitext(relative)
    if stem.endswith(".d") and extension == ".ts":
        stem, extension = stem[:-2], ".d.ts"
    last: str = posixpath.basename(written.rstrip("/"))
    if posixpath.splitext(last)[1] in SCRIPT_EXTENSIONS:
        result: str = stem + posixpath.splitext(last)[1]
    else:
        result = stem
        if posixpath.basename(stem) == "index" and posixpath.splitext(last)[0] != "index":
            result = posixpath.dirname(stem) or "."
    return result if result.startswith(".") else "./" + result


class RelativeSpecifier(Fixer):
    """
        Import a file of the project with a relative path (`TSGOOGLE-S7`; plan 28, T-45): a path alias or a path from
        the project root (`@app/util`, `src/app/util`) becomes the relative path of the same file (`../util`), read
        from the `target` data of the diagnostic (TS9). The extension style of the original is kept (`.js` stays,
        none stays none, a folder import stays a folder import). Refused without a project index, for a target outside
        the folder of the tsconfig (another project of a monorepo), a package specifier, and a new specifier that does
        not resolve to the same file. Unsafe: bundlers may read the alias; a review item fix (the check is a
        heuristic).
        (Fixer)

        Attributes
        ----------
        kind : str
            `relative_specifier`.
        description : str
            What the fix does.
        languages : tuple[str, ...]
            `typescript`.
    """

    kind = "relative_specifier"
    description = "Import the project file with a relative path."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the specifier at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        data: Any = getattr(context.diagnostic, "data", None) or {}
        target: Any = data.get("target")
        module: Any = data.get("module")
        index: Any = _module_index(context)
        if not isinstance(target, str) or not isinstance(module, str) or index is None:
            return ()
        unit: TypeScriptUnit = analyse_source(context.source)
        position: tuple[int, int] = _position(context)
        node: TsNode | None = next((item for item in unit.nodes("string") if (item.line, item.column) == position), None)
        text: str = unit.source.text
        if node is None or text[node.start_offset + 1:node.end_offset - 1] != module:
            return ()
        path: str = unit.source.path
        config: Any = index.data.get("config")
        root: str = str(getattr(config, "tsconfig_dir", "") or "")
        if root and not (target + "/").startswith(root.rstrip("/") + "/"):
            return ()
        specifier: str = relative_specifier(path, target, module)
        if index.resolve(path, specifier) != target:
            return ()
        quote: str = text[node.start_offset]
        return (Edit(node.start_offset, node.end_offset, quote + specifier + quote),)


def _module_index(context: FixContext) -> Any:
    """
        The module index of the project of a fix context (C5), or None without a project view.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        Any
            The `ModuleIndex`, or None.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not getattr(project, "available", False):
        return None
    try:
        return project.index("typescript")
    except Exception:  # noqa: BLE001 - a missing index only makes the fixer refuse
        return None


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (ValueImport(), ExportDeclaration(), RequireToImport(), HoistImportType(), RelativeSpecifier())
