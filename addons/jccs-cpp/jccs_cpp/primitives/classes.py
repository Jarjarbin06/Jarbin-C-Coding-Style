"""
    Primitives of the C++ addon: classes family (plan 24, section 7.4). They read the syntax tree of the C++ files
    (`class_definition`, `function_definition`, `function_declaration`, `field_declaration`, `enum_definition`...) and,
    for the PROJECT primitives, the cross-file index (`project_view(run).index("cpp")`): classes by name, their bases,
    methods and data members. The small tree helpers at the top are shared with the expressions family.
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, ProjectView, project_view
from jccs_cpp.constants import DETAIL, DETAIL_MESSAGE, FUNCTION_DECLARATION_KINDS, LANGUAGES
from jccs_cpp.facts import CppFacts
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.unit import CppUnit, project_memo


__all__ = [
    "PRIMITIVES",
    "BaseDestructor",
    "ClassLayout",
    "ClassMembers",
    "EnumValues",
    "ExplicitConstructor",
    "MemberInit",
    "MissingOverride",
    "SpecialMembers",
    "VirtualCall",
    "VirtualSpecifiers",
    "base_name",
    "cpp_units",
    "find_class",
    "is_literal_constant",
    "is_header",
    "member_nodes",
    "node_tokens",
    "special_kind",
    "uninitialised_type",
]


# Member node kinds that declare a type (first group of every member order).
TYPE_MEMBER_KINDS: frozenset[str] = frozenset({
    "alias_declaration", "typedef", "enum_definition", "class_definition", "class_declaration",
})

# Words of built-in arithmetic types and of the standard integer aliases (members and locals of these types are not
# initialised by default construction).
BUILTIN_TYPE_WORDS: frozenset[str] = frozenset({
    "bool", "char", "char8_t", "char16_t", "char32_t", "wchar_t", "short", "int", "long", "signed", "unsigned", "float",
    "double", "size_t", "ptrdiff_t", "intptr_t", "uintptr_t", "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t",
    "uint16_t", "uint32_t", "uint64_t", "intmax_t", "uintmax_t",
})

# Qualifier words dropped from a type text before it is compared.
QUALIFIER_WORDS: frozenset[str] = frozenset({"const", "volatile", "constexpr", "static", "mutable", "inline", "std"})

# Special member kinds of C.21 (copy and move operations and the destructor), in the order of the guideline.
SPECIAL_MEMBERS: tuple[str, ...] = ("copy_constructor", "copy_assignment", "move_constructor", "move_assignment", "destructor")

# Readable name of each special member kind.
SPECIAL_LABELS: Mapping[str, str] = MappingProxyType({
    "copy_constructor": "copy constructor", "copy_assignment": "copy assignment operator",
    "move_constructor": "move constructor", "move_assignment": "move assignment operator", "destructor": "destructor",
})

# Member groups of NL.16 (core) in their order.
CORE_GROUPS: tuple[str, ...] = ("type", "constructor, assignment or destructor", "function", "data member")

# Member groups of the Google declaration order in their order.
GOOGLE_GROUPS: tuple[str, ...] = ("type", "static constant", "factory function", "constructor or assignment operator", "destructor",
                                  "function", "data member")

# Specifiers of a virtual function that C.128 and the Google guide count.
VIRTUAL_SPECIFIERS: tuple[str, ...] = ("virtual", "override", "final")

# Literal node kinds that a constant member initialiser holds.
CONSTANT_KINDS: frozenset[str] = frozenset({"number", "string", "char"})

# Keyword identifiers that are constants.
CONSTANT_KEYWORDS: frozenset[str] = frozenset({"nullptr", "true", "false"})

# Integer literal: optional base prefix, digits, optional suffix (separators removed first).
INTEGER_LITERAL: re.Pattern[str] = re.compile(r"(0[xX][0-9A-Fa-f]+|0[bB][01]+|0[0-7]*|[1-9][0-9]*)[uUlLzZ]*")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def cpp_units(run: CheckRun) -> Iterator[tuple[SourceFile, CppUnit]]:
    """
        The files of a check run that have a C++ unit, with their units.

        Parameters
        ----------
        run : CheckRun
            The run.

        Returns
        ----------
        Iterator[tuple[SourceFile, CppUnit]]
            (file, unit) pairs, in the order of the run.
    """
    view: ProjectView = project_view(run)
    for source in run.files:
        unit: Any = view.unit(source.path)
        if isinstance(unit, CppUnit):
            yield source, unit


def is_header(source: SourceFile) -> bool:
    """
        Whether a file is a C++ header (`cpp:header`).

        Parameters
        ----------
        source : SourceFile
            The file.

        Returns
        ----------
        bool
            True for headers.
    """
    return str(source.kind).endswith("header")


def base_name(name: str) -> str:
    """
        Simple name of a possibly qualified or templated name (`std::vector<int>` -> `vector`).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            The last component, template arguments removed.
    """
    return name.split("<")[0].split("::")[-1].strip()


def type_words(text: str) -> list[str]:
    """
        Words of a type text without qualifiers (`const std::string` -> `["string"]`).

        Parameters
        ----------
        text : str
            Type text.

        Returns
        ----------
        list[str]
            The words.
    """
    return [word for word in re.findall(r"[A-Za-z_]\w*", text.split("<")[0]) if word not in QUALIFIER_WORDS]


def node_tokens(unit: CppUnit, node: CppNode) -> tuple[CppToken, ...]:
    """
        Every token of a node (trivia included).

        Parameters
        ----------
        unit : CppUnit
            Unit of the node.
        node : CppNode
            The node.

        Returns
        ----------
        tuple[CppToken, ...]
            Its tokens.
    """
    if node.first is None or node.last is None:
        return ()
    return unit.tokens[node.first.index:node.last.index + 1]


def member_nodes(node: CppNode) -> Iterator[CppNode]:
    """
        Member nodes of a class body, templated members unwrapped.

        Parameters
        ----------
        node : CppNode
            A `class_definition`.

        Returns
        ----------
        Iterator[CppNode]
            The members, in source order.
    """
    for child in node.children:
        if child.kind == "template_declaration":
            declaration: Any = child.fields.get("declaration")
            if isinstance(declaration, CppNode):
                yield declaration
        else:
            yield child


def parameters_of(function: CppNode) -> list[CppNode]:
    """
        Parameter nodes of a function.

        Parameters
        ----------
        function : CppNode
            A function node.

        Returns
        ----------
        list[CppNode]
            Its parameters.
    """
    return [item for item in function.fields.get("parameters", ()) if isinstance(item, CppNode)]


def special_kind(function: CppNode, class_name: str) -> str | None:
    """
        Which special member of C.21 a member function is (copy or move constructor or assignment, destructor).

        Parameters
        ----------
        function : CppNode
            A function node.
        class_name : str
            Simple name of its class.

        Returns
        ----------
        str | None
            One of SPECIAL_MEMBERS, or None.
    """
    role: str = str(function.fields.get("role", ""))
    if role == "destructor":
        return "destructor"
    parameters: list[CppNode] = parameters_of(function)
    if not parameters or base_name(" ".join(type_words(str(parameters[0].fields.get("type", ""))))) != class_name:
        return None
    if any(not item.fields.get("default") for item in parameters[1:]):
        return None
    pointer: str = str(parameters[0].fields.get("pointer", ""))
    if role == "constructor":
        return {"&": "copy_constructor", "&&": "move_constructor"}.get(pointer)
    if role == "operator" and function.fields.get("name") == "operator=" and len(parameters) == 1:
        return {"&": "copy_assignment", "": "copy_assignment", "&&": "move_assignment"}.get(pointer)
    return None


def class_of(function: CppNode) -> CppNode | None:
    """
        Class definition a function is declared in (its body), or None for a function outside a class body.

        Parameters
        ----------
        function : CppNode
            A function node.

        Returns
        ----------
        CppNode | None
            The class.
    """
    holder: CppNode | None = function.parent
    if holder is not None and holder.kind == "template_declaration":
        holder = holder.parent
    return holder if holder is not None and holder.kind == "class_definition" else None


def find_class(view: ProjectView, unit: CppUnit, name: str) -> CppNode | None:
    """
        Definition of a class by its (possibly qualified) name: first in the unit, then through the C++ index and the
        unit of the file that defines it.

        Parameters
        ----------
        view : ProjectView
            The project.
        unit : CppUnit
            Unit where the name is used.
        name : str
            Class name (`D`, `lib::D`, `W<T>`).

        Returns
        ----------
        CppNode | None
            The `class_definition`, or None when the class is not defined in the project (or defined twice).
    """
    simple: str = base_name(name)
    local: list[CppNode] = [node for node in unit.nodes("class_definition") if node.fields.get("name") == simple]
    if len(local) == 1:
        return local[0]
    index: Any = view.index("cpp")
    if index is None:
        return None
    qualified: tuple[str, ...] = tuple(index.data.get("classes_by_name", {}).get(simple, ()))
    paths: tuple[str, ...] = tuple(index.data.get("classes", {}).get(qualified[0], ())) if len(qualified) == 1 else ()
    if len(paths) != 1:
        return None
    other: Any = view.unit(paths[0])
    if not isinstance(other, CppUnit):
        return None
    found: list[CppNode] = [node for node in other.nodes("class_definition") if node.fields.get("name") == simple]
    return found[0] if len(found) == 1 else None


def data_members(class_node: CppNode) -> list[tuple[CppNode, CppNode]]:
    """
        Data members of a class: (field declaration, declarator) pairs in declaration order.

        Parameters
        ----------
        class_node : CppNode
            A `class_definition`.

        Returns
        ----------
        list[tuple[CppNode, CppNode]]
            The members.
    """
    return [(member, declarator) for member in member_nodes(class_node) if member.kind == "field_declaration"
            for declarator in member.children if declarator.kind == "declarator" and declarator.fields.get("name")]


def is_static(field: CppNode) -> bool:
    """
        Whether a field declaration declares static members.

        Parameters
        ----------
        field : CppNode
            A `field_declaration`.

        Returns
        ----------
        bool
            True for `static` members.
    """
    return "static" in field.fields.get("specifiers", frozenset())


def is_constant(field: CppNode) -> bool:
    """
        Whether a field declaration declares constants (`const` or `constexpr`).

        Parameters
        ----------
        field : CppNode
            A `field_declaration`.

        Returns
        ----------
        bool
            True for constants.
    """
    specifiers: frozenset[str] = field.fields.get("specifiers", frozenset())
    return "const" in specifiers or "constexpr" in specifiers


def name_location(node: CppNode) -> tuple[int, int]:
    """
        Line and column of the name of a node (its first token when it has no name token).

        Parameters
        ----------
        node : CppNode
            The node.

        Returns
        ----------
        tuple[int, int]
            (line, column).
    """
    if node.fields.get("role") == "destructor":
        tilde: CppNode | None = next((child for child in node.children if child.kind == "identifier" and str(child.name).startswith("~")), None)
        if tilde is not None:
            return tilde.line, tilde.column
    token: Any = node.fields.get("name_token")
    if isinstance(token, CppToken):
        return token.line, token.column
    return node.line, node.column


def finding_at(path: str, node: CppNode, detail: str, name: str | None = None, **data: Any) -> Finding:
    """
        Finding at the name of a node, with a rendered detail.

        Parameters
        ----------
        path : str
            File of the node.
        node : CppNode
            The node.
        detail : str
            The detail (`{detail}` of the message).
        name : str | None
            `{name}` (default: the name of the node).
        **data : Any
            Other data keys.

        Returns
        ----------
        Finding
            The finding.
    """
    line, column = name_location(node)
    return Finding(path, line, column, name=name if name is not None else node.name, node_key=(node.line, node.column),
                   data=MappingProxyType({DETAIL: detail, **data}))


def integer_value(node: Any) -> int | None:
    """
        Value of an integer literal expression (`3`, `0x10`, `1'000`, `-2`), or None.

        Parameters
        ----------
        node : Any
            An expression node.

        Returns
        ----------
        int | None
            The value.
    """
    if not isinstance(node, CppNode):
        return None
    if node.kind == "unary" and node.fields.get("operator") in ("-", "+") and not node.fields.get("postfix"):
        inner: int | None = integer_value(node.fields.get("operand"))
        return None if inner is None else (-inner if node.fields.get("operator") == "-" else inner)
    if node.kind != "number":
        return None
    text: str = str(node.fields.get("text", "")).replace("'", "")
    match: re.Match[str] | None = INTEGER_LITERAL.fullmatch(text)
    if match is None:
        return None
    digits: str = match.group(1)
    if digits.startswith(("0x", "0X")):
        return int(digits, 16)
    if digits.startswith(("0b", "0B")):
        return int(digits, 2)
    if len(digits) > 1 and digits.startswith("0"):
        return int(digits, 8)
    return int(digits)


# ---------------------------------------------------------------------------
# cpp:class_layout
# ---------------------------------------------------------------------------

def _member_access(member: CppNode, key: str) -> str:
    """
        Access of a class member (the default of the class key when the member has none).

        Parameters
        ----------
        member : CppNode
            The member.
        key : str
            `class`, `struct` or `union`.

        Returns
        ----------
        str
            `public`, `protected` or `private`.
    """
    return str(member.fields.get("access") or ("private" if key == "class" else "public"))


def _core_group(member: CppNode) -> int | None:
    """
        Group of a member in the NL.16 order, or None for members that are not ordered (friends, using-declarations).

        Parameters
        ----------
        member : CppNode
            The member.

        Returns
        ----------
        int | None
            Index in CORE_GROUPS.
    """
    if member.kind in TYPE_MEMBER_KINDS:
        return 0
    if member.kind in FUNCTION_DECLARATION_KINDS:
        role: str = str(member.fields.get("role", ""))
        if role in ("constructor", "destructor") or member.fields.get("name") == "operator=":
            return 1
        return 2
    if member.kind == "field_declaration":
        return 3
    return None


def _google_group(member: CppNode, class_name: str) -> int | None:
    """
        Group of a member in the Google declaration order, or None for members that are not ordered.

        Parameters
        ----------
        member : CppNode
            The member.
        class_name : str
            Simple name of the class (a static function returning it is a factory function).

        Returns
        ----------
        int | None
            Index in GOOGLE_GROUPS.
    """
    if member.kind in TYPE_MEMBER_KINDS:
        return 0
    if member.kind == "field_declaration":
        return 1 if is_static(member) and is_constant(member) else 6
    if member.kind in FUNCTION_DECLARATION_KINDS:
        role: str = str(member.fields.get("role", ""))
        if role == "constructor" or member.fields.get("name") == "operator=":
            return 3
        if role == "destructor":
            return 4
        if member.fields.get("static") and class_name and class_name in type_words(str(member.fields.get("return_type", ""))):
            return 2
        return 5
    return None


class ClassLayout(Primitive):
    """
        Layout of class definitions: structs with non-public members (C.8, Google structs-vs-classes), order of the
        access sections and of the member kinds inside a section (NL.16, Google declaration order), non-public
        inheritance and non-private data members (Google).
        (Primitive)

        Attributes
        ----------
        kind : str
            `class_layout`.
        layer : Layer
            SYNTAX.
    """

    kind = "class_layout"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("struct_all_public", ArgumentType.BOOL, default=False, description="Report a struct with a protected or private member."),
        ArgumentSpec("access_order", ArgumentType.LIST, default=("public", "protected", "private"), item_type=ArgumentType.ENUM,
                     choices=("public", "protected", "private", "none"), description="Order of the access sections; `none`: not checked."),
        ArgumentSpec("kind_order", ArgumentType.ENUM, default="core", choices=("core", "google", "none"),
                     description="Order of the member kinds inside a section: NL.16 (`core`), the Google guide (`google`), or none."),
        ArgumentSpec("base_access", ArgumentType.ENUM, default="any", choices=("any", "public"), description="`public`: report non-public inheritance."),
        ArgumentSpec("data_private", ArgumentType.BOOL, default=False, description="Report a non-private data member of a class."),
        ArgumentSpec("allow_const_data", ArgumentType.BOOL, default=True, description="With data_private: constant data members may be non-private."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the layout problems the parameters ask for, class by class.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: Mapping[str, Any] = run.parameters
        for source, unit in cpp_units(run):
            for node in unit.nodes("class_definition"):
                key: str = str(node.fields.get("key", "class"))
                name: str = str(node.fields.get("name") or "<unnamed>")
                members: list[CppNode] = list(member_nodes(node))
                if parameters.get("struct_all_public") and key == "struct":
                    yield from self._struct(source.path, node, name, members)
                order: tuple[str, ...] = tuple(parameters.get("access_order", ()))
                if order and "none" not in order:
                    yield from self._access_order(source.path, node, name, order)
                kind_order: str = str(parameters.get("kind_order", "core"))
                if kind_order != "none" and key != "union":
                    yield from self._kind_order(source.path, node, members, kind_order)
                if parameters.get("base_access") == "public":
                    for base in node.children:
                        access: str = str(base.fields.get("access") or ("private" if key == "class" else "public")) if base.kind == "base_specifier" else ""
                        if access and access != "public":
                            yield finding_at(source.path, base, f"{name} inherits {base.name} with {access} access: all inheritance is public", name=base.name)
                if parameters.get("data_private") and key == "class":
                    for field, declarator in data_members(node):
                        if _member_access(field, key) == "private" or (parameters.get("allow_const_data", True) and is_constant(field)):
                            continue
                        yield finding_at(source.path, declarator, f"data member {declarator.name} of {name} is {_member_access(field, key)}: make it private")

    @staticmethod
    def _struct(path: str, node: CppNode, name: str, members: list[CppNode]) -> Iterator[Finding]:
        """
            Report the first non-public member of a struct.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The struct.
            name : str
                Its name.
            members : list[CppNode]
                Its members.

            Returns
            ----------
            Iterator[Finding]
                At most one finding.
        """
        for member in members:
            if member.kind == "access_specifier":
                continue
            access: str = _member_access(member, "struct")
            if access != "public":
                yield finding_at(path, member, f"struct {name} has a {access} member: use class", name=name)
                return

    @staticmethod
    def _access_order(path: str, node: CppNode, name: str, order: tuple[str, ...]) -> Iterator[Finding]:
        """
            Report access specifiers that open a section ranked before a section already seen.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The class.
            name : str
                Its name.
            order : tuple[str, ...]
                Access levels in their expected order.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        latest: str = ""
        for member in node.children:
            if member.kind != "access_specifier":
                continue
            access: str = str(member.fields.get("access", ""))
            if access not in order:
                continue
            if latest and order.index(access) < order.index(latest):
                yield finding_at(path, member, f"{access} section of {name} after a {latest} section: order is {', '.join(order)}", name=name)
            elif not latest or order.index(access) > order.index(latest):
                latest = access

    @staticmethod
    def _kind_order(path: str, node: CppNode, members: list[CppNode], kind_order: str) -> Iterator[Finding]:
        """
            Report members placed after a member of a later group of the same access section.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The class.
            members : list[CppNode]
                Its members.
            kind_order : str
                `core` or `google`.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        groups: tuple[str, ...] = CORE_GROUPS if kind_order == "core" else GOOGLE_GROUPS
        class_name: str = str(node.fields.get("name", ""))
        is_struct: bool = node.fields.get("key") == "struct"
        highest: int = -1
        for member in members:
            if member.kind == "access_specifier":
                highest = -1
                continue
            group: int | None = _core_group(member) if kind_order == "core" else _google_group(member, class_name)
            if group is None:
                continue
            if kind_order == "google" and is_struct and group == 6 and highest <= 0 and not is_static(member):
                continue
            if group < highest:
                yield finding_at(path, member, f"{groups[group]} {member.name or ''} after a {groups[highest]}: order is {'; '.join(groups)}".replace("  ", " "))
            else:
                highest = group


# ---------------------------------------------------------------------------
# cpp:class_members
# ---------------------------------------------------------------------------

def _trivial_getter(function: CppNode, members: frozenset[str]) -> str | None:
    """
        Data member a trivial getter returns (`int x() const { return x_; }`), or None.

        Parameters
        ----------
        function : CppNode
            A member function definition.
        members : frozenset[str]
            Names of the data members of its class.

        Returns
        ----------
        str | None
            The member name.
    """
    body: Any = function.fields.get("body")
    if parameters_of(function) or not isinstance(body, CppNode):
        return None
    statements: list[CppNode] = [child for child in body.children if child.kind != "comment"]
    if len(statements) != 1 or statements[0].kind != "return":
        return None
    name: str | None = _member_reference(statements[0].fields.get("value"))
    return name if name in members else None


def _trivial_setter(function: CppNode, members: frozenset[str]) -> str | None:
    """
        Data member a trivial setter assigns its parameter to (`void set_x(int x) { x_ = x; }`), or None.

        Parameters
        ----------
        function : CppNode
            A member function definition.
        members : frozenset[str]
            Names of the data members of its class.

        Returns
        ----------
        str | None
            The member name.
    """
    body: Any = function.fields.get("body")
    parameters: list[CppNode] = parameters_of(function)
    if len(parameters) != 1 or not isinstance(body, CppNode):
        return None
    statements: list[CppNode] = [child for child in body.children if child.kind != "comment"]
    if len(statements) != 1 or statements[0].kind != "expression_statement":
        return None
    expression: Any = statements[0].fields.get("expression")
    if not isinstance(expression, CppNode) or expression.kind != "binary" or expression.fields.get("operator") != "=":
        return None
    right: Any = expression.fields.get("right")
    if not isinstance(right, CppNode) or right.kind != "identifier" or right.name != parameters[0].name:
        return None
    name: str | None = _member_reference(expression.fields.get("left"))
    return name if name in members else None


def _member_reference(node: Any) -> str | None:
    """
        Name of a data member an expression names directly (`x_` or `this->x_`), or None.

        Parameters
        ----------
        node : Any
            An expression node.

        Returns
        ----------
        str | None
            The name.
    """
    if not isinstance(node, CppNode):
        return None
    if node.kind == "identifier" and not node.fields.get("keyword"):
        return node.name
    if node.kind == "binary" and node.fields.get("operator") == "->":
        left: Any = node.fields.get("left")
        right: Any = node.fields.get("right")
        if isinstance(left, CppNode) and left.name == "this" and isinstance(right, CppNode) and right.kind == "identifier":
            return right.name
    return None


def _special_members(class_node: CppNode) -> dict[str, CppNode]:
    """
        Special members a class body declares.

        Parameters
        ----------
        class_node : CppNode
            A `class_definition`.

        Returns
        ----------
        dict[str, CppNode]
            Function node by special member kind.
    """
    name: str = str(class_node.fields.get("name", ""))
    found: dict[str, CppNode] = {}
    for member in member_nodes(class_node):
        if member.kind in FUNCTION_DECLARATION_KINDS:
            special: str | None = special_kind(member, name)
            if special is not None and special not in found:
                found[special] = member
    return found


class ClassMembers(Primitive):
    """
        Data members and accessors of classes: const or reference data members of a copyable type (C.12), trivial
        getter and setter pairs (C.131).
        (Primitive)

        Attributes
        ----------
        kind : str
            `class_members`.
        layer : Layer
            SYNTAX.
    """

    kind = "class_members"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("const_or_reference_data", ArgumentType.ENUM, default="ignore", choices=("ignore", "forbid"),
                     description="`forbid`: report const and reference data members of a class whose copy operations are not deleted."),
        ArgumentSpec("trivial_accessors", ArgumentType.ENUM, default="ignore", choices=("ignore", "forbid"),
                     description="`forbid`: report a data member with both a trivial getter and a trivial setter."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the members the parameters forbid.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for source, unit in cpp_units(run):
            for node in unit.nodes("class_definition"):
                class_name: str = str(node.fields.get("name") or "<unnamed>")
                members: list[tuple[CppNode, CppNode]] = data_members(node)
                if run.parameters.get("const_or_reference_data") == "forbid":
                    specials: dict[str, CppNode] = _special_members(node)
                    copyable: bool = not all(item in specials and specials[item].fields.get("delete") for item in ("copy_constructor", "copy_assignment"))
                    for field, declarator in members if copyable else ():
                        if is_static(field):
                            continue
                        if declarator.fields.get("reference"):
                            yield finding_at(source.path, declarator, f"data member {declarator.name} of the copyable class {class_name} is a reference")
                        elif "const" in field.fields.get("specifiers", frozenset()):
                            yield finding_at(source.path, declarator, f"data member {declarator.name} of the copyable class {class_name} is const")
                if run.parameters.get("trivial_accessors") == "forbid":
                    yield from self._accessors(source.path, node, class_name, frozenset(str(item[1].name) for item in members))

    @staticmethod
    def _accessors(path: str, node: CppNode, class_name: str, names: frozenset[str]) -> Iterator[Finding]:
        """
            Report each data member that has both a trivial getter and a trivial setter, at the getter.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The class.
            class_name : str
                Its name.
            names : frozenset[str]
                Names of its data members.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        getters: dict[str, CppNode] = {}
        setters: set[str] = set()
        for member in member_nodes(node):
            if member.kind != "function_definition" or member.fields.get("role") != "method":
                continue
            got: str | None = _trivial_getter(member, names)
            if got is not None:
                getters.setdefault(got, member)
            put: str | None = _trivial_setter(member, names)
            if put is not None:
                setters.add(put)
        for member_name, getter in getters.items():
            if member_name in setters:
                yield finding_at(path, getter, f"{class_name} has a trivial getter and setter for {member_name}: make it a public member or give the accessors a meaning")


# ---------------------------------------------------------------------------
# cpp:special_members
# ---------------------------------------------------------------------------

class SpecialMembers(Primitive):
    """
        Copy, move and destructor declarations of a class: all or none of them (C.21), or the copy and move operations
        a class declares explicitly with each assignment matched by its constructor (Google copyable and movable types).
        (Primitive)

        Attributes
        ----------
        kind : str
            `special_members`.
        layer : Layer
            SYNTAX.
    """

    kind = "special_members"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("mode", ArgumentType.ENUM, default="all_or_none", choices=("all_or_none", "declared"),
                     description="`all_or_none`: some but not all of `members` declared; `declared`: a class with data declares no copy or move operation, or an assignment without its constructor."),
        ArgumentSpec("members", ArgumentType.LIST, default=SPECIAL_MEMBERS, item_type=ArgumentType.ENUM, choices=SPECIAL_MEMBERS,
                     description="Special members counted by `all_or_none`."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the classes whose special members break the mode.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                One finding per class at most per problem.
        """
        mode: str = str(run.parameters.get("mode", "all_or_none"))
        wanted: tuple[str, ...] = tuple(run.parameters.get("members", SPECIAL_MEMBERS))
        for source, unit in cpp_units(run):
            for node in unit.nodes("class_definition"):
                name: str = str(node.fields.get("name") or "<unnamed>")
                found: dict[str, CppNode] = _special_members(node)
                if mode == "all_or_none":
                    declared: list[str] = [item for item in wanted if item in found]
                    if declared and len(declared) < len(wanted):
                        missing: str = ", ".join(SPECIAL_LABELS[item] for item in wanted if item not in found)
                        yield finding_at(source.path, node, f"{name} declares its {SPECIAL_LABELS[declared[0]]} but not its {missing}: declare all or none", name=name)
                    continue
                if node.fields.get("key") != "class" or not any(not is_static(field) for field, _ in data_members(node)):
                    continue
                if not any(item in found for item in SPECIAL_MEMBERS[:4]):
                    yield finding_at(source.path, node, f"{name} does not declare which copy and move operations it supports", name=name)
                for assignment, constructor in (("copy_assignment", "copy_constructor"), ("move_assignment", "move_constructor")):
                    if assignment in found and constructor not in found:
                        yield finding_at(source.path, found[assignment], f"{name} declares a {SPECIAL_LABELS[assignment]} without its {SPECIAL_LABELS[constructor]}",
                                         name=name)


# ---------------------------------------------------------------------------
# cpp:base_destructor
# ---------------------------------------------------------------------------

def _project_classes(view: ProjectView) -> dict[str, list[dict[str, Any]]]:
    """
        Class facts of the project by simple name, built once per run (`project_memo`).

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        dict[str, list[dict[str, Any]]]
            Facts of each class, by simple name (shared: read only).
    """
    return project_memo(view, "classes", lambda: _class_table(view))


def _class_table(view: ProjectView) -> dict[str, list[dict[str, Any]]]:
    """
        Class facts of the project by simple name, read from the C++ index.

        Parameters
        ----------
        view : ProjectView
            The project.

        Returns
        ----------
        dict[str, list[dict[str, Any]]]
            Facts of each class, by simple name.
    """
    index: Any = view.index("cpp")
    table: dict[str, list[dict[str, Any]]] = {}
    if index is None:
        return table
    for facts in index.data.get("facts", {}).values():
        classes: list[dict[str, Any]] = facts.classes if isinstance(facts, CppFacts) else list(facts.get("classes", ()))
        for entry in classes:
            table.setdefault(str(entry.get("name", "")), []).append(entry)
    return table


def _virtual_destructor(name: str, classes: Mapping[str, list[dict[str, Any]]], seen: set[str]) -> bool | None:
    """
        Whether the destructor of a project class is virtual (declared so, or inherited from a base); None when a base
        is not a project class.

        Parameters
        ----------
        name : str
            Simple class name.
        classes : Mapping[str, list[dict[str, Any]]]
            Class facts by simple name.
        seen : set[str]
            Names already visited (cycles).

        Returns
        ----------
        bool | None
            The answer, or None when unknown.
    """
    entries: list[dict[str, Any]] = classes.get(name, [])
    if len(entries) != 1 or name in seen:
        return None
    seen.add(name)
    entry: dict[str, Any] = entries[0]
    for method in entry.get("methods", ()):
        if method.get("role") == "destructor" and (method.get("virtual") or method.get("override") or method.get("final")):
            return True
    unknown: bool = False
    for base in entry.get("bases", ()):
        inherited: bool | None = _virtual_destructor(base_name(str(base.get("name", ""))), classes, seen)
        if inherited:
            return True
        unknown = unknown or inherited is None
    return None if unknown else False


class BaseDestructor(Primitive):
    """
        Destructor of a base class public and virtual, or protected and non-virtual (C.35): checked for classes with
        virtual functions and classes that a class of the project derives from.
        (Primitive)

        Attributes
        ----------
        kind : str
            `base_destructor`.
        layer : Layer
            PROJECT.
    """

    kind = "base_destructor"
    layer = Layer.PROJECT
    languages = LANGUAGES
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report base classes whose destructor is public and non-virtual, private, or protected and virtual.

            Parameters
            ----------
            run : CheckRun
                Project and files.

            Returns
            ----------
            Iterator[Finding]
                One finding per class.
        """
        view: ProjectView = project_view(run)
        classes: dict[str, list[dict[str, Any]]] = _project_classes(view)
        bases: frozenset[str] = project_memo(view, "base_names", lambda: frozenset(base_name(str(base.get("name", ""))) for entries in classes.values()
                                                                                for entry in entries for base in entry.get("bases", ())))
        for source, unit in cpp_units(run):
            for node in unit.nodes("class_definition"):
                name: str = str(node.fields.get("name", ""))
                if not name or node.fields.get("final"):
                    continue
                members: list[CppNode] = [member for member in member_nodes(node) if member.kind in FUNCTION_DECLARATION_KINDS]
                polymorphic: bool = any(member.fields.get(item) for member in members for item in ("virtual", "override", "final", "pure"))
                if not polymorphic and name not in bases:
                    continue
                key: str = str(node.fields.get("key", "class"))
                destructor: CppNode | None = next((member for member in members if member.fields.get("role") == "destructor"), None)
                has_bases: bool = any(child.kind == "base_specifier" for child in node.children)
                inherited: bool | None = _virtual_destructor(name, classes, set()) if has_bases else False
                if destructor is None:
                    if inherited is False:
                        yield finding_at(source.path, node, f"base class {name} has an implicit public non-virtual destructor: declare it public and virtual, or protected and non-virtual", name=name)
                    continue
                access: str = _member_access(destructor, key)
                virtual: bool = bool(destructor.fields.get("virtual") or destructor.fields.get("override") or destructor.fields.get("final")) or inherited is True
                if access == "public" and not virtual and inherited is not None:
                    yield finding_at(source.path, destructor, f"destructor of base class {name} is public and non-virtual", name=name)
                elif access == "protected" and virtual:
                    yield finding_at(source.path, destructor, f"destructor of base class {name} is protected and virtual", name=name)
                elif access == "private":
                    yield finding_at(source.path, destructor, f"destructor of base class {name} is private", name=name)


# ---------------------------------------------------------------------------
# cpp:explicit_constructor
# ---------------------------------------------------------------------------

class ExplicitConstructor(Primitive):
    """
        Constructors callable with one argument declared `explicit` (C.46, Google implicit conversions), copy and move
        constructors and `std::initializer_list` constructors excepted; optionally conversion operators too.
        (Primitive)

        Attributes
        ----------
        kind : str
            `explicit_constructor`.
        layer : Layer
            SYNTAX.
    """

    kind = "explicit_constructor"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("conversion_operators", ArgumentType.BOOL, default=False, description="Also report conversion operators without explicit."),
        ArgumentSpec("skip", ArgumentType.LIST, default=("copy", "move", "initializer_list"), item_type=ArgumentType.ENUM,
                     choices=("copy", "move", "initializer_list"), description="Constructors never reported."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the non-explicit single-argument constructors (and conversion operators) of class bodies.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        skip: frozenset[str] = frozenset(run.parameters.get("skip", ()))
        conversions: bool = bool(run.parameters.get("conversion_operators"))
        for source, unit in cpp_units(run):
            for node in unit.tree.walk():
                if node.kind not in FUNCTION_DECLARATION_KINDS or node.fields.get("explicit") or node.fields.get("delete") or node.fields.get("friend"):
                    continue
                owner: CppNode | None = class_of(node)
                if owner is None:
                    continue
                role: str = str(node.fields.get("role", ""))
                class_name: str = str(owner.fields.get("name", ""))
                if role == "conversion" and conversions:
                    yield finding_at(source.path, node, f"conversion {node.name} of {class_name} is not explicit")
                if role != "constructor":
                    continue
                parameters: list[CppNode] = parameters_of(node)
                if not parameters or parameters[0].fields.get("pack") or any(not item.fields.get("default") for item in parameters[1:]):
                    continue
                special: str | None = special_kind(node, class_name)
                if (special == "copy_constructor" and "copy" in skip) or (special == "move_constructor" and "move" in skip):
                    continue
                if "initializer_list" in skip and "initializer_list" in str(parameters[0].fields.get("type", "")):
                    continue
                yield finding_at(source.path, node, f"constructor {class_name}({parameters[0].fields.get('type', '')}) can convert implicitly: declare it explicit",
                                 name=class_name)


# ---------------------------------------------------------------------------
# cpp:member_init
# ---------------------------------------------------------------------------

def uninitialised_type(field: CppNode, declarator: CppNode) -> bool:
    """
        Whether a data member is left uninitialised by default construction: built-in arithmetic types and pointers.

        Parameters
        ----------
        field : CppNode
            Its field declaration.
        declarator : CppNode
            Its declarator.

        Returns
        ----------
        bool
            True for built-in and pointer members.
    """
    if declarator.fields.get("reference") or declarator.fields.get("array"):
        return False
    if "*" in str(declarator.fields.get("pointer", "")):
        return True
    words: list[str] = type_words(str(field.fields.get("type", "")))
    return bool(words) and all(word in BUILTIN_TYPE_WORDS for word in words)


def is_literal_constant(node: Any) -> bool:
    """
        Whether an expression is a literal constant (number, string, character, `nullptr`, `true`, `false`, or an empty
        braced list).

        Parameters
        ----------
        node : Any
            The expression.

        Returns
        ----------
        bool
            True for constants.
    """
    if not isinstance(node, CppNode):
        return False
    if node.kind in CONSTANT_KINDS:
        return True
    if node.kind == "identifier":
        return node.name in CONSTANT_KEYWORDS
    if node.kind == "unary" and node.fields.get("operator") in ("-", "+"):
        return is_literal_constant(node.fields.get("operand"))
    if node.kind == "braced_init":
        return all(is_literal_constant(child) for child in node.children)
    return False


class MemberInit(Primitive):
    """
        Member initialisation in constructors: initialiser order (C.47), default constructors that only set constants
        (C.45), members left uninitialised (C.48), assignments in the constructor body (C.49). Out-of-class
        constructors find their class through the C++ index.
        (Primitive)

        Attributes
        ----------
        kind : str
            `member_init`.
        layer : Layer
            PROJECT.
    """

    kind = "member_init"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="order", choices=("order", "constant_in_default_constructor", "all_members_initialized", "assignment_in_body"),
                     description="What is checked."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the constructors that break the check.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        view: ProjectView = project_view(run)
        check: str = str(run.parameters.get("check", "order"))
        for source, unit in cpp_units(run):
            for node in unit.tree.walk():
                if node.kind not in FUNCTION_DECLARATION_KINDS or node.fields.get("role") != "constructor" or node.fields.get("delete"):
                    continue
                owner: CppNode | None = class_of(node)
                if owner is None:
                    if node.kind != "function_definition" or not node.fields.get("member_of"):
                        continue
                    owner = find_class(view, unit, str(node.fields["member_of"]))
                    if owner is None:
                        continue
                class_name: str = str(owner.fields.get("name", ""))
                initializers: list[CppNode] = [child for child in node.children if child.kind == "member_initializer"]
                members: list[tuple[CppNode, CppNode]] = data_members(owner)
                if check == "order":
                    yield from self._order(source.path, initializers, members)
                elif check == "constant_in_default_constructor":
                    body: Any = node.fields.get("body")
                    empty: bool = isinstance(body, CppNode) and all(child.kind == "comment" for child in body.children)
                    names: frozenset[str] = frozenset(str(item[1].name) for item in members)
                    if (not parameters_of(node) and empty and initializers and all(item.fields.get("simple_name") in names for item in initializers)
                            and all(all(is_literal_constant(argument) for argument in item.fields.get("arguments", ())) for item in initializers)):
                        yield finding_at(source.path, node, f"default constructor of {class_name} only sets members to constants: use default member initializers",
                                         name=class_name)
                elif check == "all_members_initialized":
                    yield from self._uninitialised(source.path, node, class_name, initializers, members)
                else:
                    yield from self._assignments(source.path, node, members)

    @staticmethod
    def _order(path: str, initializers: list[CppNode], members: list[tuple[CppNode, CppNode]]) -> Iterator[Finding]:
        """
            Report initialisers that come before the initialiser of a member declared earlier.

            Parameters
            ----------
            path : str
                File.
            initializers : list[CppNode]
                Member initialisers of the constructor.
            members : list[tuple[CppNode, CppNode]]
                Data members of the class.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        order: dict[str, int] = {}
        for position, (_, declarator) in enumerate(members):
            order.setdefault(str(declarator.name), position)
        latest: CppNode | None = None
        for initializer in initializers:
            name: str = str(initializer.fields.get("simple_name", ""))
            if name not in order:
                continue
            if latest is not None and order[name] < order[str(latest.fields.get("simple_name"))]:
                yield finding_at(path, initializer, f"member {name} is initialized after {latest.fields.get('simple_name')} but declared before it", name=name)
            else:
                latest = initializer

    @staticmethod
    def _uninitialised(path: str, node: CppNode, class_name: str, initializers: list[CppNode], members: list[tuple[CppNode, CppNode]]) -> Iterator[Finding]:
        """
            Report the built-in and pointer members a constructor leaves uninitialised.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The constructor.
            class_name : str
                Name of its class.
            initializers : list[CppNode]
                Its member initialisers.
            members : list[tuple[CppNode, CppNode]]
                Data members of the class.

            Returns
            ----------
            Iterator[Finding]
                One finding per member.
        """
        initialised: set[str] = {str(item.fields.get("simple_name", "")) for item in initializers}
        if class_name in initialised:
            return
        if node.kind == "function_declaration" and not node.fields.get("default"):
            return
        for field, declarator in members:
            name: str = str(declarator.name)
            if is_static(field) or declarator.fields.get("initializer") is not None or name in initialised or not uninitialised_type(field, declarator):
                continue
            yield finding_at(path, node, f"constructor of {class_name} leaves member {name} uninitialized", name=name)

    @staticmethod
    def _assignments(path: str, node: CppNode, members: list[tuple[CppNode, CppNode]]) -> Iterator[Finding]:
        """
            Report assignments to data members in the top-level statements of a constructor body.

            Parameters
            ----------
            path : str
                File.
            node : CppNode
                The constructor.
            members : list[tuple[CppNode, CppNode]]
                Data members of the class.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        body: Any = node.fields.get("body")
        if not isinstance(body, CppNode):
            return
        names: frozenset[str] = frozenset(str(item[1].name) for item in members if not is_static(item[0]))
        for statement in body.children:
            expression: Any = statement.fields.get("expression") if statement.kind == "expression_statement" else None
            if isinstance(expression, CppNode) and expression.kind == "binary" and expression.fields.get("operator") == "=":
                name: str | None = _member_reference(expression.fields.get("left"))
                if name in names:
                    yield Finding(path, statement.line, statement.column, name=name, node_key=(statement.line, statement.column),
                                  data=MappingProxyType({DETAIL: f"member {name} is assigned in the constructor body: initialize it in the member initializer list"}))


# ---------------------------------------------------------------------------
# cpp:virtual_specifiers and cpp:missing_override
# ---------------------------------------------------------------------------

class VirtualSpecifiers(Primitive):
    """
        `virtual`, `override` and `final` on member functions: exactly one of them (C.128, Google), no `virtual` with
        `override`, no default arguments on virtual functions (Google default arguments).
        (Primitive)

        Attributes
        ----------
        kind : str
            `virtual_specifiers`.
        layer : Layer
            SYNTAX.
    """

    kind = "virtual_specifiers"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("exactly_one", ArgumentType.BOOL, default=True, description="Report a function with two or more of virtual, override, final."),
        ArgumentSpec("forbid_virtual_with_override", ArgumentType.BOOL, default=True, description="Report virtual together with override."),
        ArgumentSpec("forbid_default_arguments", ArgumentType.BOOL, default=False, description="Report default arguments of virtual functions."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report member functions whose virtual specifiers break the parameters.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        parameters: Mapping[str, Any] = run.parameters
        for source, unit in cpp_units(run):
            for node in unit.tree.walk():
                if node.kind not in FUNCTION_DECLARATION_KINDS or class_of(node) is None:
                    continue
                present: list[str] = [item for item in VIRTUAL_SPECIFIERS if node.fields.get(item)]
                if parameters.get("exactly_one", True) and len(present) > 1:
                    yield finding_at(source.path, node, f"{node.name} has {' and '.join(present)}: write exactly one of virtual, override, final")
                elif parameters.get("forbid_virtual_with_override", True) and "virtual" in present and "override" in present:
                    yield finding_at(source.path, node, f"{node.name} has virtual and override: drop virtual")
                if parameters.get("forbid_default_arguments") and (present or node.fields.get("pure")):
                    for parameter in parameters_of(node):
                        if parameter.fields.get("default"):
                            yield finding_at(source.path, parameter, f"virtual function {node.name} has a default argument for {parameter.name or 'a parameter'}",
                                             name=parameter.name or node.name)


def _base_virtuals(name: str, classes: Mapping[str, list[dict[str, Any]]], seen: set[str]) -> set[tuple[str, int]]:
    """
        (name, parameter count) of the virtual member functions of a project class and of its project bases; `~` stands
        for a virtual destructor.

        Parameters
        ----------
        name : str
            Simple class name.
        classes : Mapping[str, list[dict[str, Any]]]
            Class facts by simple name.
        seen : set[str]
            Names already visited.

        Returns
        ----------
        set[tuple[str, int]]
            The virtual functions.
    """
    entries: list[dict[str, Any]] = classes.get(name, [])
    if len(entries) != 1 or name in seen:
        return set()
    seen.add(name)
    found: set[tuple[str, int]] = set()
    for method in entries[0].get("methods", ()):
        if method.get("virtual") or method.get("override") or method.get("final") or method.get("pure"):
            found.add(("~", 0) if method.get("role") == "destructor" else (str(method.get("name", "")), int(method.get("parameters", 0))))
    for base in entries[0].get("bases", ()):
        found |= _base_virtuals(base_name(str(base.get("name", ""))), classes, seen)
    return found


class MissingOverride(Primitive):
    """
        Member functions that override a virtual function of a project base class (same name and parameter count)
        without `override` or `final` (C.128, Google). Bases outside the project are not checked.
        (Primitive)

        Attributes
        ----------
        kind : str
            `missing_override`.
        layer : Layer
            PROJECT.
    """

    kind = "missing_override"
    layer = Layer.PROJECT
    languages = LANGUAGES
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the overrides without `override` or `final`.

            Parameters
            ----------
            run : CheckRun
                Project and files.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        classes: dict[str, list[dict[str, Any]]] = _project_classes(project_view(run))
        for source, unit in cpp_units(run):
            for node in unit.nodes("class_definition"):
                inherited: set[tuple[str, int]] = set()
                for base in node.children:
                    if base.kind == "base_specifier":
                        inherited |= _base_virtuals(base_name(str(base.name or "")), classes, set())
                if not inherited:
                    continue
                for member in member_nodes(node):
                    if member.kind not in FUNCTION_DECLARATION_KINDS or member.fields.get("override") or member.fields.get("final"):
                        continue
                    role: str = str(member.fields.get("role", ""))
                    key: tuple[str, int] = ("~", 0) if role == "destructor" else (str(member.name or ""), len(parameters_of(member)))
                    if role != "constructor" and key in inherited:
                        yield finding_at(source.path, member, f"{member.name} overrides a virtual function of a base class: mark it override")


# ---------------------------------------------------------------------------
# cpp:virtual_call
# ---------------------------------------------------------------------------

class VirtualCall(Primitive):
    """
        Calls of a virtual member function of the class from its constructors or destructor (Google doing work in
        constructors): unqualified calls and calls through `this`, the virtual functions of the class body only.
        (Primitive)

        Attributes
        ----------
        kind : str
            `virtual_call`.
        layer : Layer
            SYNTAX.
    """

    kind = "virtual_call"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("in", ArgumentType.LIST, default=("constructor", "destructor"), item_type=ArgumentType.ENUM, choices=("constructor", "destructor"),
                     description="Functions whose bodies are checked."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the virtual calls in constructor and destructor bodies.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        roles: frozenset[str] = frozenset(run.parameters.get("in", ("constructor", "destructor")))
        for source, unit in cpp_units(run):
            for node in unit.nodes("function_definition"):
                role: str = str(node.fields.get("role", ""))
                body: Any = node.fields.get("body")
                if role not in roles or not isinstance(body, CppNode):
                    continue
                owner: CppNode | None = class_of(node)
                if owner is None and node.fields.get("member_of"):
                    local: list[CppNode] = [item for item in unit.nodes("class_definition") if item.name == base_name(str(node.fields["member_of"]))]
                    owner = local[0] if len(local) == 1 else None
                if owner is None:
                    continue
                virtuals: frozenset[str] = frozenset(str(member.name) for member in member_nodes(owner) if member.kind in FUNCTION_DECLARATION_KINDS
                                                     and member.fields.get("role") != "destructor"
                                                     and any(member.fields.get(item) for item in ("virtual", "override", "final", "pure")))
                for call in body.descendants("call"):
                    callee: Any = call.fields.get("callee")
                    called: str | None = None
                    if isinstance(callee, CppNode) and callee.kind == "identifier":
                        called = callee.name
                    elif isinstance(callee, CppNode) and callee.kind == "binary" and callee.fields.get("operator") == "->":
                        called = _member_reference(callee)
                    if called in virtuals:
                        yield Finding(source.path, call.line, call.column, name=called, node_key=(call.line, call.column),
                                      data=MappingProxyType({DETAIL: f"virtual function {called} is called in a {role} of {owner.name}"}))


# ---------------------------------------------------------------------------
# cpp:enum_values
# ---------------------------------------------------------------------------

class EnumValues(Primitive):
    """
        Enumerator values (Enum.8): duplicate values, and values all written out although they are consecutive.
        (Primitive)

        Attributes
        ----------
        kind : str
            `enum_values`.
        layer : Layer
            SYNTAX.
    """

    kind = "enum_values"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("forbid_duplicates", ArgumentType.BOOL, default=True, description="Report an enumerator with the value of an earlier one."),
        ArgumentSpec("forbid_all_consecutive", ArgumentType.BOOL, default=True, description="Report an enumeration whose explicit values are all consecutive."),
    )
    data_keys = frozenset({DETAIL})
    default_message = DETAIL_MESSAGE

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report duplicate and needless enumerator values.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The findings.
        """
        for source, unit in cpp_units(run):
            for node in unit.nodes("enum_definition"):
                enumerators: list[CppNode] = [child for child in node.children if child.kind == "enumerator"]
                values: list[int | None] = self._values(enumerators)
                name: str = str(node.name or "<unnamed>")
                if run.parameters.get("forbid_duplicates", True):
                    seen: dict[int, str] = {}
                    for enumerator, value in zip(enumerators, values):
                        if value is None:
                            continue
                        if value in seen:
                            yield finding_at(source.path, enumerator, f"enumerator {enumerator.name} of {name} has the value of {seen[value]} ({value})")
                        else:
                            seen[value] = str(enumerator.name)
                if (run.parameters.get("forbid_all_consecutive", True) and len(enumerators) > 1
                        and all(item.fields.get("value") is not None for item in enumerators) and None not in values
                        and all(values[position + 1] == values[position] + 1 for position in range(len(values) - 1))):  # type: ignore[operator]
                    yield finding_at(source.path, node, f"every enumerator of {name} has an explicit value, and they are consecutive: drop the values after the first", name=name)

    @staticmethod
    def _values(enumerators: Sequence[CppNode]) -> list[int | None]:
        """
            Value of each enumerator: its literal value, or the previous value plus one; None when unknown.

            Parameters
            ----------
            enumerators : Sequence[CppNode]
                The enumerators.

            Returns
            ----------
            list[int | None]
                The values.
        """
        values: list[int | None] = []
        previous: int | None = -1
        for enumerator in enumerators:
            written: Any = enumerator.fields.get("value")
            current: int | None = integer_value(written) if written is not None else (previous + 1 if previous is not None else None)
            values.append(current)
            previous = current
        return values


# Primitive instances of this family, registered by `jccs_cpp.primitives.PRIMITIVES`.
PRIMITIVES: tuple[Any, ...] = (
    ClassLayout(), ClassMembers(), SpecialMembers(), BaseDestructor(), ExplicitConstructor(), MemberInit(), VirtualSpecifiers(),
    MissingOverride(), VirtualCall(), EnumValues(),
)
