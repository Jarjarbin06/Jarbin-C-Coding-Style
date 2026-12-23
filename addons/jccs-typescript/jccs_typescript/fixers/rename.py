"""
    Rename helper of the TypeScript fixers (plan 28, TS1): the edits that rename one binding, one enum member or one
    class member inside one file, with every reference form rewritten, and the refusals that keep the rename in-file
    (FIXES-08: exported names, names a script shares with other files, `declare` names) and free of collisions (the
    new name declared in any scope a reference sits in, a member of the class, of its bases or of a subclass, and any
    other identifier of the file that shares its collision key, `key_collision`, plan 37 HARDEN-01).

    Reference forms: plain identifiers, type references (the head of `A.B`), `typeof` queries, shorthand properties and
    destructuring shorthands (`{x}` becomes `{x: y}`), JSX tags (opening and closing), decorators, JSDoc `@param x` of
    a renamed parameter and `{@link x}`. Export specifiers are never rewritten: an exported name is refused.

    The helpers only build edits; the fixers prove them with `TypeScriptVerifier.bindings_proof` and the `renames`
    mapping (`proven_rename`) and propose nothing when the proof fails.
"""
import re
from collections.abc import Mapping
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_typescript.constants import (
    ANY, BINDING_KINDS, CLASS_KINDS, CONTEXTUAL_KEYWORDS, JSX_ELEMENT_KINDS, NAMED_MEMBER_KINDS, PLAIN_COMMENT_KINDS, PROJECT_KINDS, RESERVED_WORDS,
)
from jccs_typescript.facts import heritage_names
from jccs_typescript.fixers.proofs import fixed_unit
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.classes import class_members, is_exported_class
from jccs_typescript.scopes import Binding, Scope, ScopeModel
from jccs_typescript.unit import TypeScriptUnit
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = ["binding_rename", "class_of", "collision_key", "enum_member_rename", "file_refusal", "key_collision", "member_rename", "member_token",
           "name_refusal", "proven_rename", "subclass_refusal"]


# Strict-mode reserved words and names a binding cannot take, on top of the reserved and contextual keywords.
STRICT_RESERVED: frozenset[str] = frozenset({"implements", "interface", "package", "private", "protected", "public", "static", "let", "yield", "await", "eval",
                                             "arguments", "enum", "constructor", "prototype", "undefined", "NaN", "Infinity"})

# Names a class or enum member cannot take.
MEMBER_RESERVED: frozenset[str] = frozenset({"constructor", "prototype"})

# An identifier a rename writes (ASCII; `$` allowed).
IDENTIFIER_NAME: re.Pattern[str] = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

# Node kinds whose `this` is not the one of the enclosing class member (arrows keep it).
THIS_OWNER_KINDS: frozenset[str] = frozenset({"function_declaration", "function_expression", "method_declaration", "constructor", "accessor", "property_declaration",
                                              "static_block", "class_declaration", "class_expression", "file"})

# JSDoc tags that name a parameter: `@param x`, `@param {T} x`, `@param [x]`, `@param [x=1]`.
PARAM_TAG: str = r"(@param\s+(?:\{{[^}}]*\}}\s*)?\[?){name}(?![\w$])"

# JSDoc links to a name: `{@link x}`, `{@linkcode x}`, `{@linkplain x}`, `{@link x.y}`.
LINK_TAG: str = r"(\{{@link(?:code|plain)?\s+){name}(?![\w$])"

# A mention of a name in backticks in a comment (`` `x` `` exactly), as the documentation templates write it.
MENTION: str = r"`{name}`"

# Scope kinds that bound the comments a rename of a local rewrites: the enclosing function, or the file.
MENTION_SCOPE_KINDS: frozenset[str] = frozenset({"function", "module", "static_block"})


def name_refusal(name: str, member: bool = False) -> str | None:
    """
        Why a name cannot be written by a rename: not an identifier, a reserved word or keyword (a member name may be a
        keyword, but not `constructor`).

        Parameters
        ----------
        name : str
            The new name.
        member : bool
            Whether it names a class or enum member.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    if not name or IDENTIFIER_NAME.fullmatch(name) is None:
        return f"'{name}' is not an identifier"
    if member:
        return f"'{name}' is the constructor" if name in MEMBER_RESERVED else None
    if name in RESERVED_WORDS or name in CONTEXTUAL_KEYWORDS or name in STRICT_RESERVED:
        return f"'{name}' is a reserved word"
    return None


def collision_key(name: str) -> str:
    """
        Key two names share when a case conversion can give them the same new name: the name in lower case, without
        underscores (`fooBar`, `FooBar` and `foo_bar` share `foobar`; plan 37, HARDEN-01).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            The key.
    """
    return name.lower().replace("_", "")


def key_collision(unit: TypeScriptUnit, old: str, new: str) -> str | None:
    """
        Why a new name may collide with another name of a file (plan 37, HARDEN-01): an identifier other than the
        renamed one shares its collision key, so that a rename of it in the same pass could give the same name
        (`fooBar` and `FooBar` both becoming `foo_bar`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The file.
        old : str
            The renamed name.
        new : str
            Its new form.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    key: str = collision_key(new)
    other: str | None = next((token.text for token in unit.tokens if token.kind == "identifier" and token.text != old and collision_key(token.text) == key), None)
    return f"'{other}' would collide with '{new}' (name collision)" if other is not None else None


def file_refusal(unit: TypeScriptUnit, model: ScopeModel) -> str | None:
    """
        Why no rename is made in a file: a `with` statement or a direct `eval` makes names dynamic.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    if any(True for _ in unit.nodes("with_statement")):
        return "the file has a with statement"
    if any(reference.name == "eval" for reference in model.unresolved):
        return "the file calls eval"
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
            The token, or None.
    """
    for item in unit.tokens[token.index + 1:]:
        if item.is_significant:
            return item
    return None


def _significant_before(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The last significant token before a token.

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
    for item in reversed(unit.tokens[:token.index]):
        if item.is_significant:
            return item
    return None


def _name_tokens(unit: TypeScriptUnit, node: TsNode, name: str) -> list[TsToken]:
    """
        Name tokens of a given text inside a node, in order.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.
        name : str
            The text.

        Returns
        ----------
        list[TsToken]
            The tokens.
    """
    if node.first is None or node.last is None:
        return []
    return [token for token in unit.tokens[node.first.index:node.last.index + 1] if token.kind == "identifier" and token.text == name]


def _is_shorthand(node: TsNode) -> bool:
    """
        Whether an identifier is the name of a shorthand property (`{x}`) or of a shorthand destructuring element.

        Parameters
        ----------
        node : TsNode
            The identifier.

        Returns
        ----------
        bool
            True for a shorthand.
    """
    parent: TsNode | None = node.parent
    return parent is not None and parent.kind in ("property_assignment", "binding_element") and bool(parent.fields.get("shorthand"))


def _rewrite(token: TsToken, old: str, new: str, shorthand: bool) -> Edit:
    """
        The edit of one name token: the new name, or `old: new` for a shorthand.

        Parameters
        ----------
        token : TsToken
            The token.
        old : str
            The old name.
        new : str
            The new name.
        shorthand : bool
            Whether it is a shorthand.

        Returns
        ----------
        Edit
            The edit.
    """
    return Edit(token.offset, token.end_offset, f"{old}: {new}" if shorthand else new)


def _reference_edits(unit: TypeScriptUnit, node: TsNode, old: str, new: str) -> list[Edit] | None:
    """
        The edits of one reference node, by its form.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The reference node.
        old : str
            The old name.
        new : str
            The new name.

        Returns
        ----------
        list[Edit] | None
            The edits, or None for a form the helper does not know.
    """
    if node.kind == "identifier":
        token: TsToken | None = node.first
        if token is None or token.text != old:
            return None
        return [_rewrite(token, old, new, _is_shorthand(node))]
    if node.kind == "property_assignment" and node.fields.get("shorthand") and node.first is not None and node.first.text == old:
        return [_rewrite(node.first, old, new, True)]
    if node.kind in ("type_reference", "type_query"):
        tokens: list[TsToken] = _name_tokens(unit, node, old)
        return [Edit(tokens[0].offset, tokens[0].end_offset, new)] if tokens else None
    if node.kind in JSX_ELEMENT_KINDS and node.first is not None:
        edits: list[Edit] = []
        opening: TsToken | None = _significant_after(unit, node.first)
        if opening is None or opening.text != old:
            return None
        edits.append(Edit(opening.offset, opening.end_offset, new))
        if node.kind == "jsx_element" and node.fields.get("closing_name") is not None:
            closing: TsToken | None = _significant_before(unit, node.last) if node.last is not None else None
            if closing is None or closing.text != old:
                return None
            edits.append(Edit(closing.offset, closing.end_offset, new))
        return edits
    return None


def _scope_region(unit: TypeScriptUnit, scope: Scope) -> tuple[int, int]:
    """
        The offsets of the text a binding's JSDoc links may sit in: its scope node, from the JSDoc that leads it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        scope : Scope
            The scope.

        Returns
        ----------
        tuple[int, int]
            (start, end) offsets.
    """
    node: TsNode = scope.node
    if node.kind == "file" or node.first is None:
        return 0, len(unit.source.text)
    start: int = node.start_offset
    lead: TsToken | None = _leading_jsdoc(unit, node)
    return (lead.offset if lead is not None else start), node.end_offset


def _leading_jsdoc(unit: TypeScriptUnit, node: TsNode) -> TsToken | None:
    """
        The JSDoc comment right before a node (or before the statement that declares it: `export`, `const f = ...`).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        node : TsNode
            The node.

        Returns
        ----------
        TsToken | None
            The JSDoc token, or None.
    """
    current: TsNode = node
    while current.parent is not None and current.parent.kind in ("variable_declarator", "variable_statement", "export_declaration", "parenthesized") \
            and current.parent.first is not None and current.first is not None and (current.parent.first is current.first or current.parent.kind != "variable_declarator"):
        current = current.parent
    if current.first is None:
        return None
    for token in reversed(unit.tokens[:current.first.index]):
        if token.kind in ("whitespace", "newline"):
            continue
        return token if token.kind == "jsdoc" else None
    return None


def _mention_region(unit: TypeScriptUnit, scope: Scope) -> tuple[int, int]:
    """
        The offsets of the comments whose backticked mentions of a renamed binding follow the rename: the whole file
        for a binding of the module scope, else the enclosing function (with its leading JSDoc).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        scope : Scope
            The scope of the binding.

        Returns
        ----------
        tuple[int, int]
            (start, end) offsets.
    """
    current: Scope | None = scope
    while current is not None and current.kind not in MENTION_SCOPE_KINDS:
        current = current.parent
    return _scope_region(unit, current if current is not None else scope)


def _jsdoc_edits(unit: TypeScriptUnit, model: ScopeModel, binding: Binding, new: str) -> list[Edit] | None:
    """
        The comment edits of a binding rename: `@param old` in the JSDoc of the function of a parameter,
        `{@link old}` in the JSDoc comments of the binding's scope, and the backticked mentions `` `old` `` in the
        comments of the file (module scope) or of the enclosing function, when no other binding of the file has the
        name (a mention could name the other one: mentions then stay, links refuse).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        binding : Binding
            The binding.
        new : str
            The new name.

        Returns
        ----------
        list[Edit] | None
            The edits, or None when a link is ambiguous (another binding of the same name).
    """
    old: str = binding.name
    edits: list[Edit] = []
    changed: dict[int, str] = {}
    if binding.kind == "parameter":
        function: TsNode | None = binding.declaration.parent
        doc: TsToken | None = _leading_jsdoc(unit, function) if function is not None else None
        if doc is not None:
            changed[doc.index] = re.sub(PARAM_TAG.format(name=re.escape(old)), lambda match: match.group(1) + new, doc.text)
    start, end = _scope_region(unit, binding.scope)
    link: re.Pattern[str] = re.compile(LINK_TAG.format(name=re.escape(old)))
    alone: bool = len(model.bindings_named(old)) == 1
    if alone:
        first, last = _mention_region(unit, binding.scope)
        mention: re.Pattern[str] = re.compile(MENTION.format(name=re.escape(old)))
        for token in unit.tokens:
            if token.kind in PLAIN_COMMENT_KINDS and first <= token.offset < last:
                written: str = changed.get(token.index, token.text)
                changed[token.index] = mention.sub(lambda match: f"`{new}`", written)
    for token in unit.tokens:
        if token.kind != "jsdoc" or not start <= token.offset < end:
            continue
        text: str = changed.get(token.index, token.text)
        if link.search(text) is None:
            continue
        if not alone:
            return None
        changed[token.index] = link.sub(lambda match: match.group(1) + new, text)
    for index, text in changed.items():
        token = unit.tokens[index]
        if text != token.text:
            edits.append(Edit(token.offset, token.end_offset, text))
    return edits


def _collision(model: ScopeModel, binding: Binding, new: str) -> str | None:
    """
        Whether the new name is declared in the scope of a binding or in a scope one of its references sits in, up to
        the binding's scope.

        Parameters
        ----------
        model : ScopeModel
            The scopes.
        binding : Binding
            The binding.
        new : str
            The new name.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    scopes_seen: set[int] = set()
    starts: list[Scope] = [binding.scope, *(reference.scope for reference in binding.references)]
    for start in starts:
        current: Scope | None = start
        while current is not None and id(current) not in scopes_seen:
            scopes_seen.add(id(current))
            for scope in (current, current.values):
                if scope is not None and scope.own(new, ANY) is not None:
                    return f"'{new}' is already declared in a scope the name is used in"
            if current is binding.scope:
                break
            current = current.parent
    return None


def binding_rename(unit: TypeScriptUnit, model: ScopeModel, binding: Binding, new: str, member: bool = False, project: bool = False) -> tuple[Edit, ...] | str:
    """
        The edits that rename a binding and every reference of the file (T-10), or why it is refused: an exported,
        ambient or script-global name, a parameter property (unless `member`), an overload set or a merged
        declaration, an import other than a namespace import, a reserved new name, a collision, or a reference form
        the helper does not know. With `project` (T-11, the caller renames the other files of the project), exported
        names, the types of PROJECT_KINDS and named imports are renamed too; `export {x}` specifiers of the file then
        follow the binding.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        binding : Binding
            The binding.
        new : str
            The new name.
        member : bool
            Whether a parameter property is renamed as a class member (its `this.x` accesses are the caller's).
        project : bool
            Whether the caller renames the uses of the other files (exported names, types and named imports allowed).

        Returns
        ----------
        tuple[Edit, ...] | str
            The edits, or the reason of the refusal.
    """
    old: str = binding.name
    reason: str | None = name_refusal(new)
    if reason is not None or new == old:
        return reason or "the name does not change"
    if binding.kind not in (PROJECT_KINDS if project else BINDING_KINDS):
        return f"a {binding.kind} is a type other files may name"
    if binding.exported and not project:
        return f"'{old}' is exported"
    if binding.ambient:
        return f"'{old}' is declared with declare"
    if binding.parameter_property and not member:
        return f"'{old}' is a parameter property"
    if binding.scope is model.module and not model.is_module:
        return f"'{old}' is a global of a script"
    if binding.kind == "import" and binding.declaration.fields.get("namespace") != old and not (project and binding.declaration.kind == "import_specifier"):
        return "only namespace imports are renamed"
    if len(binding.declarations) > 1 and (binding.kind != "var" or any(item.kind != "variable_declarator" for item in binding.declarations)):
        return f"'{old}' has several declarations (overloads or merged declarations)"
    reason = _collision(model, binding, new) or key_collision(unit, old, new)
    if reason is not None:
        return reason
    edits: list[Edit] = []
    declarations: list[TsNode] = [binding.node]
    for declaration in binding.declarations[1:]:
        target: Any = declaration.fields.get("binding")
        if not isinstance(target, TsNode) or target.kind != "identifier":
            return f"'{old}' is redeclared by a destructuring"
        declarations.append(target)
    for node in declarations:
        token: TsToken | None = node.first
        if token is None or token.text != old:
            return f"the declaration of '{old}' has no plain name"
        edits.append(_rewrite(token, old, new, _is_shorthand(node)))
    for reference in binding.references:
        found: list[Edit] | None = _reference_edits(unit, reference.node, old, new)
        if found is None:
            return f"a reference form of '{old}' at line {reference.node.line} is not handled"
        edits.extend(found)
    documented: list[Edit] | None = _jsdoc_edits(unit, model, binding, new)
    if documented is None:
        return f"a JSDoc link to '{old}' may name another declaration"
    edits.extend(documented)
    unique: dict[tuple[int, int], Edit] = {(edit.start, edit.end): edit for edit in edits}
    return tuple(sorted(unique.values(), key=lambda item: item.start))


def class_of(node: TsNode) -> TsNode | None:
    """
        The class a member belongs to.

        Parameters
        ----------
        node : TsNode
            The member (or a constructor parameter property).

        Returns
        ----------
        TsNode | None
            The class, or None.
    """
    owner: TsNode | None = node.parent
    if node.kind == "parameter" and owner is not None and owner.kind == "constructor":
        owner = owner.parent
    return owner if owner is not None and owner.kind in CLASS_KINDS else None


def member_token(node: TsNode) -> TsToken | None:
    """
        The member-name token of a `member_access` (the identifier after the dot).

        Parameters
        ----------
        node : TsNode
            The access.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    names: list[TsNode] = [child for child in node.children if child.kind == "identifier"]
    member: Any = node.fields.get("member")
    if not names or names[-1].name != member or names[-1].first is None or names[-1] is node.fields.get("object"):
        return None
    return names[-1].first


def _this_class(node: TsNode) -> tuple[TsNode | None, bool]:
    """
        The class whose instance (or constructor, in a static context) a `this` expression is, and whether the context
        is static.

        Parameters
        ----------
        node : TsNode
            The `this` node.

        Returns
        ----------
        tuple[TsNode | None, bool]
            (class or None when `this` is not a class member's, static).
    """
    current: TsNode | None = node.parent
    while current is not None and current.kind not in THIS_OWNER_KINDS:
        current = current.parent
    if current is None or current.kind not in ("method_declaration", "constructor", "accessor", "property_declaration", "static_block"):
        return None, False
    owner: TsNode | None = current.parent
    if owner is None or owner.kind not in CLASS_KINDS:
        return None, False
    return owner, current.kind == "static_block" or bool(current.fields.get("static"))


def _member_names(owner: TsNode) -> set[str]:
    """
        Names of the members of a class, parameter properties included.

        Parameters
        ----------
        owner : TsNode
            The class.

        Returns
        ----------
        set[str]
            The names.
    """
    names: set[str] = set()
    for member in class_members(owner):
        name: Any = member.fields.get("name")
        if isinstance(name, str):
            names.add(name)
        if member.kind == "constructor":
            for parameter in member.fields.get("parameters", ()) or ():
                if isinstance(parameter, TsNode) and parameter.fields.get("property_modifiers") and isinstance(parameter.fields.get("name"), str):
                    names.add(parameter.fields["name"])
    return names


def subclass_refusal(unit: TypeScriptUnit, owner: TsNode, names: frozenset[str], index: Any, path: str, exported: bool) -> str | None:
    """
        Whether a subclass of a class declares one of some names: in the file, and for an exported class in the other
        files of the project (index `classes`); an exported class of a public entry point, or without an index, may have
        subclasses nobody can see.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        owner : TsNode
            The class.
        names : frozenset[str]
            The names.
        index : Any
            The module index, or None.
        path : str
            Project path of the file.
        exported : bool
            Whether the class is exported.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    name: str | None = owner.name
    if not name:
        return None
    for other in unit.nodes(*CLASS_KINDS):
        if other is not owner and name in [item.split("<", 1)[0].rsplit(".", 1)[-1].strip() for item in heritage_names(other, "extends")]:
            if _member_names(other) & names:
                return f"a subclass of '{name}' declares the name"
    if not exported:
        return None
    if index is None or not hasattr(index, "data"):
        return f"'{name}' is exported and the project index is not available"
    if index.is_entry_point(path):
        return f"'{name}' is exported by a public entry point"
    classes: Mapping[str, Any] = index.data.get("classes", {})
    for entries in classes.values():
        for entry in entries:
            bases: list[str] = [str(item).split("<", 1)[0].rsplit(".", 1)[-1].strip() for item in entry.get("bases", ())]
            if entry.get("path") != path and name in bases and {member.get("name") for member in entry.get("members", ())} & names:
                return f"a subclass of '{name}' in {entry.get('path')} declares the name"
    return None


def member_rename(unit: TypeScriptUnit, model: ScopeModel, member: TsNode, new: str, inherited: frozenset[str] | None, index: Any, path: str) -> tuple[Edit, ...] | str:
    """
        The edits that rename a class member (T-13): a `private` member of any class, or a static member of a class
        that is not exported and whose name is used only as `Class.x` and `new Class`, with every `this.x` (and
        `Class.x`) access of the file. Refused: quoted, computed and `#` names, decorated, `override`, `abstract` and
        `declare` members, a member a base declares or a class with a base outside the project, a new name of a
        member of the class or of a subclass, bracket accesses on `this` or the class, a destructuring of the name in
        the class, and a `.x` access in the class body whose receiver is not provably the class.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        member : TsNode
            A member declaration, or a constructor parameter property.
        new : str
            The new name.
        inherited : frozenset[str] | None
            Member names the class inherits (None: a base outside the project).
        index : Any
            The module index, or None.
        path : str
            Project path of the file.

        Returns
        ----------
        tuple[Edit, ...] | str
            The edits, or the reason of the refusal.
    """
    owner: TsNode | None = class_of(member)
    old: Any = member.fields.get("name")
    reason: str | None = name_refusal(new, member=True)
    if owner is None or not isinstance(old, str) or reason is not None or new == old:
        return reason or "not a class member"
    fields: Mapping[str, Any] = member.fields
    modifiers: list[str] = [getattr(item, "text", str(item)) for item in fields.get("property_modifiers", ()) or ()]
    private: bool = fields.get("visibility") == "private" or "private" in modifiers
    static: bool = bool(fields.get("static"))
    class_binding: Binding | None = model.binding_of(next((child for child in owner.children if child.kind == "identifier"), owner))
    exported: bool = is_exported_class(owner) or (class_binding is not None and class_binding.exported)
    if fields.get("quoted_name") or fields.get("computed_name") or fields.get("private_name") or owner.fields.get("ambient"):
        return "the member has a quoted, computed or private name, or the class is ambient"
    if not private and not (static and not exported and class_binding is not None):
        return "only private members, and static members of a class that is not exported, are renamed"
    if inherited is None or old in inherited or new in inherited:
        return "a base of the class may declare the name"
    if new in _member_names(owner):
        return f"the class already has a member '{new}'"
    collision: str | None = key_collision(unit, old, new)
    if collision is not None:
        return collision
    declarations: list[TsNode] = [item for item in class_members(owner) if item.kind in NAMED_MEMBER_KINDS and item.fields.get("name") == old]
    if member.kind == "parameter":
        declarations = [member]
    for item in declarations:
        if item.fields.get("override") or item.fields.get("abstract") or item.fields.get("declare") or bool(item.fields.get("static")) != static \
                or item.fields.get("decorators") or any(child.kind == "decorator" for child in item.children):
            return "a declaration of the member is decorated, override, abstract, declare or of another staticness"
    reason = subclass_refusal(unit, owner, frozenset({old, new}), index, path, exported and private)
    if reason is not None:
        return reason
    edits: list[Edit] = []
    for item in declarations:
        names: list[TsNode] = [child for child in item.children if child.kind == "identifier" and child.name == old]
        if member.kind == "parameter":
            binding: Binding | None = model.binding_of(item.fields.get("binding")) if isinstance(item.fields.get("binding"), TsNode) else None
            if binding is None:
                return "the parameter property has no binding"
            renamed: tuple[Edit, ...] | str = binding_rename(unit, model, binding, new, member=True)
            if isinstance(renamed, str):
                return renamed
            edits.extend(renamed)
            continue
        if not names or names[0].first is None:
            return "the member has no plain name"
        edits.append(Edit(names[0].first.offset, names[0].first.end_offset, new))
    if static and not private and class_binding is not None:
        for reference in class_binding.references:
            parent: TsNode | None = reference.node.parent
            if reference.in_type and reference.node.kind == "type_reference":
                continue
            if parent is not None and parent.kind == "member_access" and parent.fields.get("object") is reference.node:
                continue
            if parent is not None and parent.kind == "new_expression" and reference.kind == "call":
                continue
            return f"'{owner.name}' is used other than as {owner.name}.x or new {owner.name}"
    body_start: int = owner.start_offset
    body_end: int = owner.end_offset
    for node in unit.nodes("member_access", "element_access", "property_assignment", "binding_element"):
        inside: bool = body_start <= node.start_offset < body_end
        receiver: Any = node.fields.get("object")
        if node.kind == "element_access":
            if isinstance(receiver, TsNode) and (receiver.kind == "this" and _this_class(receiver)[0] is owner
                                                 or receiver.kind == "identifier" and class_binding is not None and model.binding_of(receiver) is class_binding):
                return "the class uses a bracket access on itself"
            continue
        if node.kind in ("property_assignment", "binding_element"):
            if inside and node.fields.get("name") == old:
                return f"'{old}' is a property or a destructured name in the class"
            continue
        if node.fields.get("member") != old or not isinstance(receiver, TsNode):
            continue
        token: TsToken | None = member_token(node)
        if token is None:
            return "an access to the member has no plain name"
        if receiver.kind == "this":
            this_owner, this_static = _this_class(receiver)
            if this_owner is owner and this_static == static:
                edits.append(Edit(token.offset, token.end_offset, new))
                continue
        elif receiver.kind == "identifier" and static and class_binding is not None and model.binding_of(receiver) is class_binding:
            edits.append(Edit(token.offset, token.end_offset, new))
            continue
        if inside or (static and not private):
            return f"an access to '{old}' at line {node.line} is not provably on the class"
    unique: dict[tuple[int, int], Edit] = {(edit.start, edit.end): edit for edit in edits}
    return tuple(sorted(unique.values(), key=lambda item: item.start))


def enum_member_rename(unit: TypeScriptUnit, model: ScopeModel, binding: Binding, new: str) -> tuple[Edit, ...] | str:
    """
        The edits that rename an enum member (T-12): its key, the references inside the enum, every `Enum.member`
        access, `Enum['member']` access and `Enum.member` type of the file. Refused: an exported, ambient or merged
        enum, a quoted or computed key, a new name of another member, and a use of the enum other than those accesses
        and plain type references (`Object.keys(E)`, `E[key]`, `typeof E` read every key).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        model : ScopeModel
            Its scopes.
        binding : Binding
            The enum member binding.
        new : str
            The new name.

        Returns
        ----------
        tuple[Edit, ...] | str
            The edits, or the reason of the refusal.
    """
    old: str = binding.name
    member: TsNode = binding.declaration
    enum: TsNode | None = member.parent
    reason: str | None = name_refusal(new, member=True)
    if enum is None or enum.kind != "enum_declaration" or reason is not None or new == old:
        return reason or "not an enum member"
    if member.fields.get("quoted_name") or member.fields.get("computed_name"):
        return "the member has a quoted or computed key"
    name_node: TsNode | None = next((child for child in enum.children if child.kind == "identifier"), None)
    enum_binding: Binding | None = model.binding_of(name_node) if name_node is not None else None
    if enum_binding is None or enum_binding.exported or enum_binding.ambient or enum.fields.get("ambient") or len(enum_binding.declarations) > 1:
        return "the enum is exported, ambient or merged"
    if enum_binding.scope is model.module and not model.is_module:
        return "the enum is a global of a script"
    if any(item.kind == "enum_member" and item.fields.get("name") == new for item in enum.children):
        return f"the enum already has a member '{new}'"
    reason = key_collision(unit, old, new)
    if reason is not None:
        return reason
    edits: list[Edit] = []
    if member.first is None or member.first.text != old:
        return "the member has no plain key"
    edits.append(Edit(member.first.offset, member.first.end_offset, new))
    for reference in binding.references:
        found: list[Edit] | None = _reference_edits(unit, reference.node, old, new)
        if found is None:
            return f"a reference form of '{old}' at line {reference.node.line} is not handled"
        edits.extend(found)
    for reference in enum_binding.references:
        node: TsNode = reference.node
        parent: TsNode | None = node.parent
        if node.kind == "type_reference":
            parts: list[str] = str(node.fields.get("name", "")).split(".")
            if len(parts) == 2 and parts[1] == old:
                tokens: list[TsToken] = _name_tokens(unit, node, old)
                if not tokens:
                    return "a qualified enum type has no plain name"
                edits.append(Edit(tokens[-1].offset, tokens[-1].end_offset, new))
            elif len(parts) > 2:
                return "a qualified enum type is not handled"
            continue
        if parent is not None and parent.kind == "member_access" and parent.fields.get("object") is node:
            if parent.fields.get("member") == old:
                token: TsToken | None = member_token(parent)
                if token is None:
                    return "an access to the member has no plain name"
                edits.append(Edit(token.offset, token.end_offset, new))
            continue
        if parent is not None and parent.kind == "element_access" and parent.fields.get("object") is node:
            index: Any = parent.fields.get("index")
            literal: TsToken | None = index.first if isinstance(index, TsNode) and index.kind == "string" else None
            if literal is None or literal.text[:1] not in "'\"" or len(literal.text) < 2:
                return f"'{enum.name}' is indexed by a value that is not a string literal"
            if literal.text[1:-1] == old:
                edits.append(Edit(literal.offset, literal.end_offset, literal.text[0] + new + literal.text[-1]))
            continue
        return f"'{enum.name}' is used other than through its members (its keys may be read)"
    unique: dict[tuple[int, int], Edit] = {(edit.start, edit.end): edit for edit in edits}
    return tuple(sorted(unique.values(), key=lambda item: item.start))


def proven_rename(context: FixContext, unit: TypeScriptUnit, edits: tuple[Edit, ...], renames: Mapping[str, str], inserted: frozenset[str] = frozenset(),
                  members: bool = False) -> tuple[Edit, ...]:
    """
        The edits of a rename when `TypeScriptVerifier.bindings_proof` holds with the `renames` mapping (TS2), else none.

        Parameters
        ----------
        context : FixContext
            The context.
        unit : TypeScriptUnit
            Unit of the original text.
        edits : tuple[Edit, ...]
            The edits.
        renames : Mapping[str, str]
            Old name -> new name.
        inserted : frozenset[str]
            Texts of the tokens the fix adds.
        members : bool
            Whether member names are renamed (their accesses are proven by the fixer).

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
    return edits if TypeScriptVerifier().bindings_proof(unit, after, renames, inserted, members) is None else ()
