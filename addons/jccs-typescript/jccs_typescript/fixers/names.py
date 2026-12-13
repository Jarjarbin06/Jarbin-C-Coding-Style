"""
    Naming fixers (plan 28, section 9.2 and T-52): the unsafe `rename`, which renames the binding, the enum member or
    the class member a `typescript:naming` check reports to the name the check computed (diagnostic data `rename`,
    TS9), inside the file, and for an exported name or a type in every importer too (T-11, `exports.project_rename`,
    a multi-file fix); and the unsafe `private_modifier`, which turns a `#x` member into `private x`
    (TSGOOGLE-C12). Both build their edits with the rename helper (TS1) and propose nothing unless
    `TypeScriptVerifier.bindings_proof` holds with the `renames` mapping (TS2).
"""
from collections.abc import Mapping
from typing import Any

from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import LANGUAGES
from jccs_typescript.fixers.exports import project_rename
from jccs_typescript.fixers.rename import (BINDING_KINDS, MEMBER_NODE_KINDS, binding_rename, class_of, enum_member_rename, file_refusal, member_rename, member_token,
                                           name_refusal, proven_rename, subclass_refusal)
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.classes import CLASS_KINDS, class_members, is_exported_class
from jccs_typescript.primitives.naming import _Overrides
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source


__all__ = ["FIXERS", "PrivateModifier", "Rename"]


# Text of the modifier `private_modifier` inserts.
PRIVATE: str = "private"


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


def _index(context: FixContext) -> Any:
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
    except Exception:  # noqa: BLE001 - a missing index only makes the fixer refuse exported classes
        return None


def _identifier_at(unit: TypeScriptUnit, line: int, column: int) -> TsNode | None:
    """
        The identifier node that starts at a position.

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
        TsNode | None
            The identifier, or None.
    """
    for node in unit.nodes("identifier"):
        if node.first is not None and node.line == line and node.column == column:
            return node
    return None


class Rename(Fixer):
    """
        Rename a declared name to the name its naming check computed (plan 28, T-10 to T-13): a variable,
        parameter, function, type parameter or namespace import with every reference of the file; an exported name, a
        class, an interface, a type alias or an enum with its uses in the file and in every importer (T-11, a
        multi-file fix); an enum member with its `Enum.x`, `Enum['x']` and `Enum.x` type uses; a `private` member, or a
        static member of a class that is not exported, with its `this.x` and `Class.x` accesses. Refused: the refusals
        of the rename helper and of `project_rename` (public entry points, dynamic imports, merged declarations),
        files with `eval` or `with`, and a rename the bindings proof or the module index re-run does not accept.
        Unsafe: code outside the project, strings and reflection may still use the old name.
        (Fixer -> Rename)

        Attributes
        ----------
        kind : str
            "rename".
    """

    kind = "rename"
    description = "Rename the declaration and every use of it in the file to the expected name."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rename the name at the diagnostic to the diagnostic's `rename` data.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        data: Mapping[str, Any] = getattr(context.diagnostic, "data", None) or {}
        new: Any = data.get("rename")
        if not isinstance(new, str) or not new or name_refusal(new, member=True) is not None:
            return ()
        unit: TypeScriptUnit = analyse_source(context.source)
        model: ScopeModel = scopes(unit)
        if file_refusal(unit, model) is not None:
            return ()
        node: TsNode | None = _identifier_at(unit, *_position(context))
        if node is None or node.parent is None or not isinstance(node.name, str):
            return ()
        old: str = node.name
        parent: TsNode = node.parent
        edits: tuple[Edit, ...] | str
        members: bool = False
        if parent.kind in MEMBER_NODE_KINDS or (parent.kind == "parameter" and parent.fields.get("property_modifiers")):
            owner: TsNode | None = class_of(parent)
            if owner is None:
                return ()
            inherited: frozenset[str] | None = _Overrides(unit, _index(context)).members(owner)
            edits = member_rename(unit, model, parent, new, inherited, _index(context), context.source.path)
            members = True
        else:
            binding: Binding | None = model.binding_of(parent) if parent.kind == "enum_member" else model.binding_of(node)
            if binding is None or binding.node is not (parent if parent.kind == "enum_member" else node):
                return ()
            if binding.kind == "enum_member":
                edits = enum_member_rename(unit, model, binding, new)
                members = True
            elif binding.exported or binding.kind not in BINDING_KINDS:
                return project_rename(context, unit, model, binding, new)
            else:
                edits = binding_rename(unit, model, binding, new)
        if isinstance(edits, str):
            return ()
        return proven_rename(context, unit, edits, {old: new}, members=members)


def _brand_check(owner: TsNode, name: str) -> bool:
    """
        Whether a class body uses a private name in a brand check (`#x in obj`).

        Parameters
        ----------
        owner : TsNode
            The class.
        name : str
            The private name (`#x`).

        Returns
        ----------
        bool
            True when it does.
    """
    for node in owner.walk():
        if node.kind == "binary" and node.fields.get("operator") == "in":
            left: Any = node.fields.get("left")
            if isinstance(left, TsNode) and left.kind == "identifier" and left.name == name:
                return True
    return False


def _redeclared_inside(owner: TsNode, name: str) -> bool:
    """
        Whether a class nested in a class body declares the same private name (it shadows the outer one).

        Parameters
        ----------
        owner : TsNode
            The class.
        name : str
            The private name.

        Returns
        ----------
        bool
            True when it does.
    """
    for node in owner.walk():
        if node is not owner and node.kind in CLASS_KINDS and any(member.fields.get("name") == name for member in class_members(node)):
            return True
    return False


class PrivateModifier(Fixer):
    """
        Replace a private name by the `private` modifier (TSGOOGLE-C12; plan 28, T-52): `#x` becomes `private x` on
        every declaration of the name (a get and set pair together) and `this.#x`, `other.#x` become `.x` in the
        class body. Refused: a static private member, a brand check `#x in obj`, a class that already has a member
        `x` or whose bases may declare it, a subclass that declares `x` (in the file, or in the project for an
        exported class), a nested class that declares `#x` too, a decorated member. Unsafe: the privacy is no longer
        enforced at run time (intended by the rule).
        (Fixer -> PrivateModifier)

        Attributes
        ----------
        kind : str
            "private_modifier".
    """

    kind = "private_modifier"
    description = "Replace the private name #x by the private modifier."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the private member at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        line, column = _position(context)
        target: TsNode | None = None
        for node in unit.nodes(*MEMBER_NODE_KINDS):
            if node.fields.get("private_name") and node.first is not None and (node.line, node.column) == (line, column):
                target = node
                break
            names: list[TsNode] = [child for child in node.children if child.kind == "identifier"]
            if node.fields.get("private_name") and names and (names[0].line, names[0].column) == (line, column):
                target = node
                break
        owner: TsNode | None = class_of(target) if target is not None else None
        if target is None or owner is None:
            return ()
        name: Any = target.fields.get("name")
        if not isinstance(name, str) or not name.startswith("#"):
            return ()
        plain: str = name[1:]
        if name_refusal(plain, member=True) is not None:
            return ()
        declarations: list[TsNode] = [member for member in class_members(owner) if member.kind in MEMBER_NODE_KINDS and member.fields.get("name") == name]
        if any(member.fields.get("static") or member.fields.get("decorators") or any(child.kind == "decorator" for child in member.children) for member in declarations):
            return ()
        if plain in {member.fields.get("name") for member in class_members(owner)} or _brand_check(owner, name) \
                or _redeclared_inside(owner, name) or owner.fields.get("ambient"):
            return ()
        index: Any = _index(context)
        inherited: frozenset[str] | None = _Overrides(unit, index).members(owner)
        if inherited is None or plain in inherited:
            return ()
        model: ScopeModel = scopes(unit)
        class_name: TsNode | None = next((child for child in owner.children if child.kind == "identifier"), None)
        binding: Binding | None = model.binding_of(class_name) if class_name is not None else None
        exported: bool = is_exported_class(owner) or (binding is not None and binding.exported)
        if subclass_refusal(unit, owner, frozenset({plain}), index, context.source.path, exported) is not None:
            return ()
        edits: list[Edit] = []
        for member in declarations:
            identifier: TsNode | None = next((child for child in member.children if child.kind == "identifier" and child.name == name), None)
            start: int | None = self._modifier_start(unit, member)
            if identifier is None or identifier.first is None or start is None:
                return ()
            if start == identifier.first.offset:
                edits.append(Edit(start, identifier.first.end_offset, f"{PRIVATE} {plain}"))
            else:
                edits.append(Edit(start, start, f"{PRIVATE} "))
                edits.append(Edit(identifier.first.offset, identifier.first.end_offset, plain))
        for node in owner.walk():
            if node.kind == "member_access" and node.fields.get("member") == name:
                token: Any = member_token(node)
                if token is None:
                    return ()
                edits.append(Edit(token.offset, token.end_offset, plain))
            elif node.kind == "identifier" and node.name == name and not any(node is child for member in declarations for child in member.children) \
                    and (node.parent is None or node.parent.kind != "member_access"):
                return ()
        return proven_rename(context, unit, tuple(sorted(edits, key=lambda item: (item.start, item.end))), {name: plain}, frozenset({PRIVATE}), members=True)

    @staticmethod
    def _modifier_start(unit: TypeScriptUnit, member: TsNode) -> int | None:
        """
            Offset where the `private` modifier goes: the first token of the member after its decorators.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            member : TsNode
                The member.

            Returns
            ----------
            int | None
                The offset, or None.
        """
        if member.first is None:
            return None
        decorators: list[TsNode] = [child for child in member.children if child.kind == "decorator"]
        if not decorators:
            return member.first.offset
        last: Any = decorators[-1].last
        if last is None:
            return None
        for token in unit.tokens[last.index + 1:]:
            if token.is_significant:
                return token.offset
        return None


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (Rename(), PrivateModifier())
