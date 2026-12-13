"""
    Class and enumeration fixers of the C++ addon (plan 28, section 8.2, M4). All are unsafe: they drop the values
    of consecutive enumerators (`cpp:drop_enum_values`), put the member initialisers in declaration order
    (`cpp:order_initializers`), give an uninitialised member a default member initialiser
    (`cpp:default_member_initializer`), and write a struct with non-public members as a class (`cpp:struct_to_class`).
    Each one is a `ProvenFixer`: its proof runs on the fix alone before JCCS proposes it, and every case it cannot
    change without guessing (a macro, a directive or a comment in the construct) gets no fix.
"""
import re
from collections import Counter
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, innermost, is_header, token_delta
from jccs_cpp.fixers.declarations import clean_range
from jccs_cpp.fixers.renames import named_elsewhere
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.classes import (
    base_name, class_of, data_members, integer_value, is_literal_constant, is_static, member_nodes, parameters_of, uninitialised_type,
)
from jccs_cpp.primitives.layout import leading, syntax_after, syntax_before
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import same_tree_except, token_changes


__all__ = [
    "DefaultMemberInitializer", "DefaultMemberInitializers", "DropEnumValues", "MemberInitializerList", "OrderInitializers", "StructToClass",
    "VirtualDestructor", "enumerator_values",
]


# Member name in the detail of a `cpp:member_init` `all_members_initialized` diagnostic.
UNINITIALISED_MEMBER: re.Pattern[str] = re.compile(r"leaves member (?P<name>\S+) uninitialized")

# Lowest C++ standard with default member initialisers on bit-fields.
BITFIELD_INITIALIZER_STANDARD: int = 20

# Class keys whose members are public by default.
PUBLIC_KEYS: frozenset[str] = frozenset({"struct"})

# Access specifier written before the first members of a struct that becomes a class.
PUBLIC_LABEL: str = "public:"

# Fields of a member function that make its class polymorphic.
VIRTUAL_FIELDS: tuple[str, ...] = ("virtual", "override", "final", "pure")

# Function node kinds of class members.
FUNCTION_KINDS: tuple[str, ...] = ("function_definition", "function_declaration")

# Expression node kinds the right side of an assignment `cpp:member_initializer_list` moves may hold.
MOVABLE_EXPRESSION_KINDS: frozenset[str] = frozenset({"identifier", "number", "string", "char", "binary", "unary", "conditional"})

# Unary operators the right side of a moved assignment may not use (they write or reach other objects).
UNMOVABLE_UNARY: frozenset[str] = frozenset({"++", "--", "&", "*"})

# Binary operators the right side of a moved assignment may not use (they reach other objects or sequence effects).
UNMOVABLE_BINARY: frozenset[str] = frozenset({"->", "->*", ".*", "[]", ","})

# Member access operators: the identifier after them names a member of the left operand, not a parameter.
MEMBER_ACCESS: frozenset[str] = frozenset({"."})


def enumerator_values(unit: CppUnit) -> list[list[int | None]]:
    """
        Value of every enumerator of every enumeration of a unit, explicit or implicit (the previous value plus one, 0
        for the first): None for a value that is not an integer literal, and after it.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[list[int | None]]
            One list per enumeration, in source order.
    """
    result: list[list[int | None]] = []
    for enumeration in unit.nodes("enum_definition"):
        values: list[int | None] = []
        previous: int | None = -1
        for enumerator in (child for child in enumeration.children if child.kind == "enumerator"):
            value: Any = enumerator.fields.get("value")
            current: int | None = integer_value(value) if isinstance(value, CppNode) else (previous + 1 if previous is not None else None)
            values.append(current)
            previous = current
        result.append(values)
    return result


class DropEnumValues(ProvenFixer):
    """
        `{ kA = 0, kB = 1, kC = 2 }` becomes `{ kA = 0, kB, kC }` (`CPPCORE-ENUM8`): the values after the first go, as
        each one is the previous plus one. Values that are not integer literals (another enumerator, an expression, a
        macro) and a comment, a directive or a macro body inside the enumeration are left alone. The proof: the same
        tree outside the enumerators (`same_tree_except`), and every enumerator keeps its value.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `drop_enum_values`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_enumerator_values`.
    """

    kind = "drop_enum_values"
    description = "Drop the enumerator values after the first."
    proofs = ("same_enumerator_values",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove ` = value` from every enumerator but the first of the enumeration at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        enumeration: CppNode | None = innermost(unit, ("enum_definition",), line, column)
        if enumeration is None or enumeration.first is None or enumeration.last is None or not clean_range(unit, enumeration.first, enumeration.last):
            return ()
        enumerators: list[CppNode] = [child for child in enumeration.children if child.kind == "enumerator"]
        values: list[int | None] = [integer_value(item.fields.get("value")) for item in enumerators]
        if len(enumerators) < 2 or any(value is None for value in values):
            return ()
        if any(second != first + 1 for first, second in zip(values, values[1:])):  # type: ignore[operator]
            return ()
        edits: list[Edit] = []
        for enumerator in enumerators[1:]:
            name: Any = enumerator.fields.get("name_token")
            value: Any = enumerator.fields.get("value")
            if not isinstance(name, CppToken) or not isinstance(value, CppNode) or value.last is None:
                return ()
            edits.append(Edit(name.end_offset, value.last.end_offset, ""))
        return tuple(edits)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same tree outside the enumerators, every enumerator with the same value.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        reason: str | None = same_tree_except(before, after, ("enumerator",))
        if reason is not None:
            return reason
        old: list[list[int | None]] = enumerator_values(before)
        new: list[list[int | None]] = enumerator_values(after)
        enumerations: list[tuple[CppNode, CppNode]] = list(zip(before.nodes("enum_definition"), after.nodes("enum_definition")))
        for position, (first, second) in enumerate(enumerations):
            if _texts(before, first) != _texts(after, second) and (old[position] != new[position] or None in old[position]):
                return "an enumerator changed its value"
        return None


def _texts(unit: CppUnit, node: CppNode) -> tuple[str, ...]:
    """
        Texts of the tokens of a node, layout aside.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The node.

        Returns
        ----------
        tuple[str, ...]
            The texts.
    """
    if node.first is None or node.last is None:
        return ()
    return tuple(token.text for token in unit.tokens[node.first.index:node.last.index + 1] if not token.is_trivia)


def _constructor_class(unit: CppUnit, constructor: CppNode) -> CppNode | None:
    """
        Class of a constructor: the class whose body declares it, or the class of the same file its out-of-class
        definition names.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        constructor : CppNode
            The constructor.

        Returns
        ----------
        CppNode | None
            The `class_definition`, or None.
    """
    owner: CppNode | None = class_of(constructor)
    if owner is not None:
        return owner
    member_of: str = str(constructor.fields.get("member_of") or "")
    candidates: list[CppNode] = [node for node in unit.nodes("class_definition") if member_of and node.fields.get("name") == base_name(member_of)]
    return candidates[0] if len(candidates) == 1 else None


class OrderInitializers(ProvenFixer):
    """
        The member initialisers of a constructor in the order the members are initialised (`CPPCORE-C47`): the bases
        first, in the order of the base list, then the data members in declaration order. Members are always
        initialised in that order, whatever the list says, so the meaning is kept. A delegating constructor, a pack
        expansion, an initialiser of a name that is neither a base nor a data member, and a comment, a directive or a
        macro body between the items are left alone; the separators between the items keep their layout. The proof:
        the same tree outside the member initialisers (`same_tree_except`), the same initialisers in another order.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `order_initializers`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `initializer_permutation`.
    """

    kind = "order_initializers"
    description = "Write the member initializers in declaration order."
    proofs = ("initializer_permutation",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the member initialiser list that holds the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        initializer: CppNode | None = innermost(unit, ("member_initializer",), line, column)
        constructor: CppNode | None = initializer.parent if initializer is not None else None
        if constructor is None or constructor.fields.get("role") != "constructor":
            return ()
        owner: CppNode | None = _constructor_class(unit, constructor)
        items: list[CppNode] = [child for child in constructor.children if child.kind == "member_initializer"]
        if owner is None or len(items) < 2 or any(item.first is None or item.last is None for item in items):
            return ()
        first: CppToken = items[0].first  # type: ignore[assignment]
        last: CppToken = items[-1].last  # type: ignore[assignment]
        if not clean_range(unit, first, last) or any(token.value == "..." for token in unit.tokens[first.index:last.index + 1]):
            return ()
        ranks: list[int] = []
        bases: list[str] = [str(child.fields.get("simple_name") or "") for child in owner.children if child.kind == "base_specifier"]
        members: list[str] = [str(declarator.name) for _, declarator in data_members(owner)]
        class_name: str = str(owner.fields.get("name") or "")
        for item in items:
            name: str = base_name(str(item.fields.get("name") or ""))
            if name == class_name or (name in bases) == (name in members) or bases.count(name) > 1 or members.count(name) > 1:
                return ()
            ranks.append(bases.index(name) if name in bases else len(bases) + members.index(name))
        if len(set(ranks)) != len(ranks) or ranks == sorted(ranks):
            return ()
        text: str = context.source.text
        texts: list[str] = [text[item.first.offset:item.last.end_offset] for item in items]  # type: ignore[union-attr]
        separators: list[str] = [text[left.last.end_offset:right.first.offset] for left, right in zip(items, items[1:])]  # type: ignore[union-attr]
        ordered: list[str] = [entry for _, entry in sorted(zip(ranks, texts))]
        rewritten: str = "".join(piece for pair in zip(ordered, [*separators, ""]) for piece in pair)
        return (Edit(first.offset, last.end_offset, rewritten),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The same tree outside the member initialisers, the same initialisers in another order.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        reason: str | None = same_tree_except(before, after, ("member_initializer",))
        if reason is not None:
            return reason
        old: Counter[str] = Counter(_initializer_text(before, node) for node in before.nodes("member_initializer"))
        if old != Counter(_initializer_text(after, node) for node in after.nodes("member_initializer")):
            return "the member initialisers changed"
        return None


def _initializer_text(unit: CppUnit, node: CppNode) -> str:
    """
        Tokens of a member initialiser, joined by spaces (layout aside).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The `member_initializer`.

        Returns
        ----------
        str
            The text.
    """
    return " ".join(_texts(unit, node))


class DefaultMemberInitializer(ProvenFixer):
    """
        `{}` after the declarator of a data member a constructor leaves uninitialised (`CPPCORE-C48`): `int count_;`
        becomes `int count_{};`, value-initialised (zero) when no constructor sets it. References, `const` and `static`
        members, members of a union, bit-fields before C++20, members whose type is not a built-in or a pointer (it may
        have no default constructor), and declarations with a comment, a directive or a macro body inside are left
        alone. The proof: `{` and `}` are the only tokens inserted, none is removed.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `default_member_initializer`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_braces_only`.
    """

    kind = "default_member_initializer"
    description = "Give the member a default member initializer."
    proofs = ("inserted_braces_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `{}` after the declarator of the member the diagnostic names.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        unit: CppUnit = analysed(context)
        match: re.Match[str] | None = UNINITIALISED_MEMBER.search(str(context.diagnostic.data.get("detail") or ""))
        line, column = diagnostic_position(context)
        constructor: CppNode | None = innermost(unit, ("function_definition", "function_declaration"), line, column)
        owner: CppNode | None = _constructor_class(unit, constructor) if constructor is not None else None
        if match is None or owner is None or owner.fields.get("key") == "union":
            return ()
        found: list[tuple[CppNode, CppNode]] = [(field, declarator) for field, declarator in data_members(owner) if declarator.name == match.group("name")]
        if len(found) != 1:
            return ()
        field, declarator = found[0]
        if (field.first is None or field.last is None or declarator.last is None or not clean_range(unit, field.first, field.last)
                or is_static(field) or declarator.fields.get("reference") or declarator.fields.get("initializer") is not None
                or not uninitialised_type(field, declarator) or "const" in str(field.fields.get("type") or "").split()
                or "const" in field.fields.get("specifiers", frozenset())
                or (declarator.fields.get("bitfield") and unit.standard < BITFIELD_INITIALIZER_STANDARD)):
            return ()
        following: CppToken | None = syntax_after(unit, declarator.last)
        if following is None or following.value not in (",", ";"):
            return ()
        return (Edit(declarator.last.end_offset, declarator.last.end_offset, "{}"),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `{` and `}` inserted, nothing removed, no parse error added.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or changes[0] or sorted(changes[1]) != ["{", "}"]:
            return "the fix changes more than an inserted {}"
        return None


def _members_access(unit: CppUnit) -> list[tuple[str, str, str]]:
    """
        Member and access of every member and base of every class of a unit (the proof of `cpp:struct_to_class`); a
        base written without an access gets the default of its class key.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[tuple[str, str, str]]
            (class name, member kind and name, access), in source order.
    """
    result: list[tuple[str, str, str]] = []
    for owner in unit.nodes("class_definition"):
        name: str = str(owner.fields.get("name") or "")
        default: str = "public" if owner.fields.get("key") in PUBLIC_KEYS else "private"
        for child in owner.children:
            if child.kind == "base_specifier":
                result.append((name, f"base {child.name or ''}", str(child.fields.get("access") or default)))
            elif "access" in child.fields and child.kind != "access_specifier":
                result.append((name, f"{child.kind} {child.name or ''}", str(child.fields.get("access"))))
    return result


class StructToClass(ProvenFixer):
    """
        A struct with non-public members becomes a class (`CPPCORE-C8`, `CPPGOOGLE-C2`): `struct` becomes `class`,
        `public:` is inserted after the `{` when members come before the first access specifier (at the indentation of
        the access specifiers of the struct, else of the struct), `public ` is added to the bases written without an
        access, and the forward declarations of the file follow. A struct inside `extern "C"`, an anonymous struct, a
        template specialisation, a struct with a comment, a directive or a macro body in its head, and a struct another
        file of the project names (its declarations there would no longer match, plan 28 CPP3) are left alone. The
        proof: every member keeps its access, and the only tokens changed are the class keys, `public` and `:`.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `struct_to_class`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_members_and_access`.
    """

    kind = "struct_to_class"
    description = "Write the struct as a class."
    proofs = ("same_members_and_access",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the struct that holds the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        owner: CppNode | None = innermost(unit, ("class_definition",), line, column)
        name: str = str(owner.fields.get("name") or "") if owner is not None else ""
        if owner is None or owner.first is None or owner.fields.get("key") not in PUBLIC_KEYS or not name or owner.fields.get("specialisation"):
            return ()
        if owner.nearest("linkage_specification") is not None or not self._may_rename(context, name):
            return ()
        key: CppToken | None = next((token for token in unit.tokens[owner.first.index:] if token.text == "struct"), None)
        opening: CppToken | None = next((token for token in unit.tokens[owner.first.index:] if token.value == "{" and not token.in_directive), None)
        if key is None or opening is None or not clean_range(unit, owner.first, opening):
            return ()
        edits: list[Edit] = [Edit(key.offset, key.end_offset, "class")]
        for base in (child for child in owner.children if child.kind == "base_specifier"):
            if not base.fields.get("access") and base.first is not None:
                edits.append(Edit(base.first.offset, base.first.offset, "public "))
        members: list[CppNode] = [child for child in owner.children if child.kind not in ("base_specifier", "identifier", "template_id", "qualified_name", "comment")]
        if members and members[0].kind != "access_specifier":
            label: str | None = self._label(context, unit, owner, opening, members[0])
            if label is None:
                return ()
            edits.append(Edit(opening.end_offset, opening.end_offset, label))
        for declaration in unit.nodes("class_declaration"):
            first: CppToken | None = declaration.first
            if declaration.fields.get("key") == "struct" and declaration.name == name and first is not None and first.text == "struct" and not first.in_macro_body:
                if declaration.parent is owner.parent:
                    edits.append(Edit(first.offset, first.end_offset, "class"))
        return tuple(edits)

    @staticmethod
    def _may_rename(context: FixContext, name: str) -> bool:
        """
            Whether the class key of a struct may change in this file only: no other file of the project names it (a
            header without a project view is refused).

            Parameters
            ----------
            context : FixContext
                The context.
            name : str
                The struct name.

            Returns
            ----------
            bool
                True when allowed.
        """
        project: Any = getattr(context, "project", None)
        if project is None or not project.available:
            return not is_header(context)
        return not named_elsewhere(context, (name,))

    @staticmethod
    def _label(context: FixContext, unit: CppUnit, owner: CppNode, opening: CppToken, member: CppNode) -> str | None:
        """
            `public:` line inserted after the `{` of a struct: at the indentation of its first access specifier, or of
            the struct when it has none, on a line of its own.

            Parameters
            ----------
            context : FixContext
                The context.
            unit : CppUnit
                The unit.
            owner : CppNode
                The struct.
            opening : CppToken
                Its `{`.
            member : CppNode
                Its first member.

            Returns
            ----------
            str | None
                The inserted text, or None when the first member shares the line of the `{`.
        """
        if member.line == opening.line:
            return None
        specifier: CppNode | None = next((child for child in owner.children if child.kind == "access_specifier"), None)
        indentation: str = leading(unit, specifier.line) if specifier is not None else leading(unit, owner.line)
        return f"{context.eol}{indentation}{PUBLIC_LABEL}"

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Every member keeps its access; only class keys, `public` and `:` changed.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None:
            return "the fix adds a parse error"
        removed, inserted = changes
        if not set(removed) <= {"struct"} or not set(inserted) <= {"class", "public", ":"} or removed.count("struct") != inserted.count("class"):
            return f"the fix removes {removed} and inserts {inserted}"
        if _members_access(before) != _members_access(after):
            return "a member changed its access"
        return None


class VirtualDestructor(ProvenFixer):
    """
        `virtual ` before the public non-virtual destructor of a class with virtual functions (`CPPCORE-C35`): deleting
        a derived object through a pointer to the class then runs the derived destructor. The class layout changes (a
        new vtable entry, an ABI change). A missing destructor is never declared, a class without virtual functions
        (a base only by derivation: making its destructor protected is the other answer) and a destructor that is
        deleted, starts with an attribute, or holds a directive or a macro body are left alone. The proof: `virtual`
        is the only token inserted.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `virtual_destructor`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `inserted_virtual_only`.
    """

    kind = "virtual_destructor"
    description = "Declare the destructor virtual."
    proofs = ("inserted_virtual_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Insert `virtual ` before the destructor at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One insertion, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        node: CppNode | None = innermost(unit, FUNCTION_KINDS, line, column)
        owner: CppNode | None = class_of(node) if node is not None else None
        if node is None or owner is None or node.first is None or node.last is None or node.fields.get("role") != "destructor":
            return ()
        if any(node.fields.get(item) for item in ("virtual", "override", "final", "delete")):
            return ()
        access: str = str(node.fields.get("access") or ("private" if owner.fields.get("key") == "class" else "public"))
        members: list[CppNode] = [member for member in member_nodes(owner) if member.kind in FUNCTION_KINDS]
        if access != "public" or not any(member.fields.get(item) for member in members for item in VIRTUAL_FIELDS):
            return ()
        if node.first.value == "[" or not clean_range(unit, node.first, node.last, comments=True):
            return ()
        return (Edit(node.first.offset, node.first.offset, "virtual "),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `virtual` inserted, nothing removed.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        return token_delta(before, after, (), ("virtual",))


def _initializer_ranks(owner: CppNode, items: list[CppNode]) -> list[int] | None:
    """
        Rank of each member initialiser in initialisation order (bases in base order, then data members in declaration
        order), or None for a delegating constructor, a pack expansion or a name that is neither a base nor a member.

        Parameters
        ----------
        owner : CppNode
            The class.
        items : list[CppNode]
            The member initialisers.

        Returns
        ----------
        list[int] | None
            The ranks, or None.
    """
    bases: list[str] = [str(child.fields.get("simple_name") or "") for child in owner.children if child.kind == "base_specifier"]
    members: list[str] = [str(declarator.name) for _, declarator in data_members(owner)]
    class_name: str = str(owner.fields.get("name") or "")
    ranks: list[int] = []
    for item in items:
        name: str = base_name(str(item.fields.get("name") or ""))
        if name == class_name or (name in bases) == (name in members) or bases.count(name) > 1 or members.count(name) > 1:
            return None
        ranks.append(bases.index(name) if name in bases else len(bases) + members.index(name))
    return ranks


def _code(unit: CppUnit, first: CppToken, last: CppToken) -> list[str]:
    """
        Texts of the code tokens of a range (comments, whitespace and newlines aside).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        first : CppToken
            First token.
        last : CppToken
            Last token (inclusive).

        Returns
        ----------
        list[str]
            The texts.
    """
    return [token.text for token in unit.tokens[first.index:last.index + 1] if token.is_significant]


class MemberInitializerList(ProvenFixer):
    """
        A leading `member = expression;` of a constructor body moved into its member initialiser list as
        `member(expression)` (`CPPCORE-C49`), at its place in declaration order (after the bases). Only an assignment
        that every statement before it in the body is also such an assignment (nothing runs before it), to a data member
        no parameter hides and the list does not initialise yet, whose right side uses only parameters, literals and
        operators (no call, no `this`, no other member, no braced list) moves. `this->member = ...`, a delegating
        constructor, a function-try-block, a list out of declaration order, an assignment that does not stand alone on
        its line, and a comment, a directive or a macro body in the constructor are left alone. The member is
        initialised from the expression instead of being default-constructed and assigned (an `explicit` constructor of
        its type can now be chosen). The proof: `=` and `;` removed, `(`, `)` and the separator inserted, and the list
        in declaration order (no new `CPPCORE-C47` finding).
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `member_initializer_list`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `assignment_moved_to_initializer`.
    """

    kind = "member_initializer_list"
    description = "Initialize the member in the member initializer list."
    proofs = ("assignment_moved_to_initializer",)

    @staticmethod
    def _assigned(statement: CppNode, members: frozenset[str], parameters: frozenset[str]) -> str | None:
        """
            Member a statement assigns from parameters and literals only, or None.

            Parameters
            ----------
            statement : CppNode
                A statement of the constructor body.
            members : frozenset[str]
                Names of the non-static data members.
            parameters : frozenset[str]
                Names of the constructor parameters.

            Returns
            ----------
            str | None
                The member name, or None.
        """
        expression: Any = statement.fields.get("expression") if statement.kind == "expression_statement" else None
        if not isinstance(expression, CppNode) or expression.kind != "binary" or expression.fields.get("operator") != "=":
            return None
        left: Any = expression.fields.get("left")
        right: Any = expression.fields.get("right")
        if not isinstance(left, CppNode) or left.kind != "identifier" or left.name not in members or left.name in parameters or not isinstance(right, CppNode):
            return None
        for item in right.walk():
            operator: Any = item.fields.get("operator")
            if item.kind not in MOVABLE_EXPRESSION_KINDS or item.fields.get("assignment") or operator in (UNMOVABLE_UNARY if item.kind == "unary" else UNMOVABLE_BINARY):
                return None
            if item.kind != "identifier":
                continue
            parent: CppNode | None = item.parent
            if parent is not None and parent.kind == "binary" and parent.fields.get("operator") in MEMBER_ACCESS and parent.fields.get("right") is item:
                continue
            if item.name not in parameters and not (item.fields.get("keyword") and item.name in ("true", "false", "nullptr")):
                return None
        return str(left.name)

    def _plan(self, context: FixContext, unit: CppUnit) -> tuple[list[Edit], CppNode, str] | None:
        """
            Edits that move the assignment at the diagnostic, with the constructor and the member.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            tuple[list[Edit], CppNode, str] | None
                (edits, constructor, separator inserted before the new initialiser), or None.
        """
        line, column = diagnostic_position(context)
        statement: CppNode | None = innermost(unit, ("expression_statement",), line, column)
        body: CppNode | None = statement.parent if statement is not None else None
        constructor: CppNode | None = body.parent if body is not None else None
        if statement is None or body is None or constructor is None or constructor.kind != "function_definition" or constructor.fields.get("body") is not body:
            return None
        if constructor.fields.get("role") != "constructor" or constructor.fields.get("catches") or constructor.first is None or constructor.last is None:
            return None
        owner: CppNode | None = _constructor_class(unit, constructor)
        if owner is None or not clean_range(unit, constructor.first, constructor.last):
            return None
        members: frozenset[str] = frozenset(str(declarator.name) for field, declarator in data_members(owner) if not is_static(field))
        parameters: frozenset[str] = frozenset(str(item.name) for item in parameters_of(constructor) if item.name)
        statements: list[CppNode] = list(body.children)
        position: int = next(index for index, child in enumerate(statements) if child is statement)
        moved: list[str | None] = [self._assigned(item, members, parameters) for item in statements[:position + 1]]
        name: str | None = moved[-1]
        if name is None or None in moved or moved.count(name) > 1 or statement.first is None or statement.last is None:
            return None
        items: list[CppNode] = [child for child in constructor.children if child.kind == "member_initializer"]
        ranks: list[int] | None = _initializer_ranks(owner, items)
        if ranks is None or ranks != sorted(ranks) or any(base_name(str(item.fields.get("name") or "")) == name for item in items):
            return None
        if statement.line != statement.end_line or not _alone_on_line(context, unit, statement.first, statement.last):
            return None
        expression: CppNode = statement.fields["expression"]
        operator: CppToken | None = syntax_after(unit, expression.fields["left"].last)
        end: CppToken | None = syntax_before(unit, statement.last)
        if operator is None or end is None or operator.value != "=":
            return None
        text: str = context.source.text
        initializer: str = f"{name}({text[syntax_after(unit, operator).offset:end.end_offset]})"  # type: ignore[union-attr]
        rank: int = _initializer_ranks(owner, [*items, CppNode("member_initializer", None, None, name=name)])[-1]  # type: ignore[index]
        following: CppNode | None = next((item for item, other in zip(items, ranks) if other > rank), None)
        edits: list[Edit] = []
        separator: str = ","
        if following is not None and following.first is not None:
            edits.append(Edit(following.first.offset, following.first.offset, f"{initializer}, "))
        elif items and items[-1].last is not None:
            edits.append(Edit(items[-1].last.end_offset, items[-1].last.end_offset, f", {initializer}"))
        else:
            opening: Any = body.fields.get("open")
            previous: CppToken | None = syntax_before(unit, opening) if isinstance(opening, CppToken) else None
            if previous is None:
                return None
            edits.append(Edit(previous.end_offset, previous.end_offset, f" : {initializer}"))
            separator = ":"
        row: Any = context.source.lines[statement.line - 1]
        edits.append(Edit(row.start, row.start + len(row.text) + len(row.eol), ""))
        return edits, constructor, separator

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the assignment at the diagnostic into the member initialiser list.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        plan: tuple[list[Edit], CppNode, str] | None = self._plan(context, analysed(context))
        return tuple(plan[0]) if plan is not None else ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            `=` and `;` removed, `(`, `)` and the separator inserted; the list of the constructor in declaration order.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        plan: tuple[list[Edit], CppNode, str] | None = self._plan(context, before)
        if plan is None:
            return "no assignment to move"
        reason: str | None = token_delta(before, after, ("=", ";"), ("(", ")", plan[2]))
        if reason is not None:
            return reason
        constructor: CppNode | None = next((node for node in after.nodes("function_definition")
                                            if node.fields.get("role") == "constructor" and node.line == plan[1].line and node.column == plan[1].column), None)
        owner: CppNode | None = _constructor_class(after, constructor) if constructor is not None else None
        if constructor is None or owner is None:
            return "the constructor is lost"
        ranks: list[int] | None = _initializer_ranks(owner, [child for child in constructor.children if child.kind == "member_initializer"])
        return None if ranks is not None and ranks == sorted(ranks) else "the member initialisers are not in declaration order"


def _alone_on_line(context: FixContext, unit: CppUnit, first: CppToken, last: CppToken) -> bool:
    """
        Whether a token range is the only content of its line (whitespace aside).

        Parameters
        ----------
        context : FixContext
            The context.
        unit : CppUnit
            The unit.
        first : CppToken
            First token.
        last : CppToken
            Last token.

        Returns
        ----------
        bool
            True when nothing else is on the line.
    """
    row: Any = context.source.lines[first.line - 1]
    text: str = context.source.text
    return not text[row.start:first.offset].strip() and not text[last.end_offset:row.start + len(row.text)].strip()


class DefaultMemberInitializers(ProvenFixer):
    """
        The constant initialisers of an in-class default constructor moved to the member declarations, the constructor
        made `= default` (`CPPCORE-C45`): `Counter() : count_(0) {}` becomes `Counter() = default;` and
        `int count_ = 0;` (`count_{0}` keeps its braces, `count_()` becomes `count_{}`). The constructor stays declared,
        so the class keeps its default constructor whatever other constructors it has; it may become trivial or
        `noexcept` where it was not. An `explicit` or `constexpr` constructor, an out-of-class one, a member that already
        has a default member initialiser, an array or a bit-field member, a `;` after the body, and a
        comment, a directive or a macro body in the constructor are left alone. The proof: the tokens of the
        initialiser list and of the empty body replaced by `= default;`, each value moved to its member with `=` (or
        its braces).
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `default_member_initializers`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `initializers_moved_to_members`.
    """

    kind = "default_member_initializers"
    description = "Move the constants to default member initializers."
    proofs = ("initializers_moved_to_members",)

    def _plan(self, context: FixContext, unit: CppUnit) -> tuple[list[Edit], list[str], list[str]] | None:
        """
            Edits of the constructor at the diagnostic, with the code tokens they remove and insert.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.
            unit : CppUnit
                Its unit.

            Returns
            ----------
            tuple[list[Edit], list[str], list[str]] | None
                (edits, removed token texts, inserted token texts), or None.
        """
        line, column = diagnostic_position(context)
        constructor: CppNode | None = innermost(unit, ("function_definition",), line, column)
        owner: CppNode | None = class_of(constructor) if constructor is not None else None
        body: Any = constructor.fields.get("body") if constructor is not None else None
        if constructor is None or owner is None or not isinstance(body, CppNode) or body.children or constructor.first is None or constructor.last is None:
            return None
        if constructor.fields.get("role") != "constructor" or parameters_of(constructor) or constructor.fields.get("catches"):
            return None
        if constructor.fields.get("explicit") or constructor.fields.get("constexpr") or not clean_range(unit, constructor.first, constructor.last):
            return None
        after: CppToken | None = syntax_after(unit, constructor.last)
        if after is not None and after.value == ";":
            return None
        items: list[CppNode] = [child for child in constructor.children if child.kind == "member_initializer"]
        if not items or items[0].first is None:
            return None
        colon: CppToken | None = syntax_before(unit, items[0].first)
        previous: CppToken | None = syntax_before(unit, colon) if colon is not None else None
        if colon is None or previous is None or colon.value != ":":
            return None
        declarators: dict[str, tuple[CppNode, CppNode]] = {}
        for field, declarator in data_members(owner):
            declarators.setdefault(str(declarator.name), (field, declarator))
        edits: list[Edit] = [Edit(previous.end_offset, constructor.last.end_offset, " = default;")]
        removed: list[str] = _code(unit, colon, constructor.last)
        inserted: list[str] = ["=", "default", ";"]
        seen: set[str] = set()
        for item in items:
            name: str = str(item.fields.get("simple_name") or item.fields.get("name") or "")
            member: tuple[CppNode, CppNode] | None = declarators.get(name)
            arguments: tuple[Any, ...] = tuple(item.fields.get("arguments", ()))
            if (member is None or name in seen or item.first is None or item.last is None or len(arguments) > 1
                    or not all(is_literal_constant(value) for value in arguments)):
                return None
            seen.add(name)
            field, declarator = member
            if (is_static(field) or declarator.fields.get("initializer") is not None or declarator.fields.get("array") or declarator.fields.get("bitfield")
                    or declarator.last is None):
                return None
            tokens: list[str] = _code(unit, item.first, item.last)
            value: str = context.source.text[item.first.end_offset:item.last.end_offset].strip()
            if item.fields.get("style") == "{}":
                inserted.extend(tokens[1:])
                text: str = value
            elif arguments:
                inserted.extend(["=", *tokens[2:-1]])
                text = f" = {value[1:-1].strip()}"
            else:
                inserted.extend(["{", "}"])
                text = "{}"
            anchor: CppToken = declarator.last
            edits.append(Edit(anchor.end_offset, anchor.end_offset, text))
        return edits, removed, inserted

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the constants to their members and default the constructor.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        plan: tuple[list[Edit], list[str], list[str]] | None = self._plan(context, analysed(context))
        return tuple(plan[0]) if plan is not None else ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The list and the body replaced by `= default;`, each value moved to its member.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        plan: tuple[list[Edit], list[str], list[str]] | None = self._plan(context, before)
        if plan is None:
            return "no constructor to default"
        return token_delta(before, after, plan[1], plan[2])
