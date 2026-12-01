from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field

from sources.analysis.directives import Directive, Include, MacroDefinition, collect_directives, collect_includes, collect_macros
from sources.analysis.lexer import tokenize
from sources.analysis.parser import parse_tokens
from sources.analysis.source import SourceFile
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.enums import CodeContext, NodeKind, TokenKind


# Node kinds whose header is a parenthesised controlling expression.
CONTROL_STATEMENTS: frozenset[NodeKind] = frozenset({
    NodeKind.IF_STATEMENT, NodeKind.WHILE_STATEMENT, NodeKind.DO_STATEMENT, NodeKind.SWITCH_STATEMENT, NodeKind.FOR_STATEMENT,
})


@dataclass(frozen=True, slots=True)
class ParameterInfo:
    """
        One parameter of a function.
        (dataclass)

        Attributes
        ----------
        name : str | None
            Parameter name (None in prototypes without names).
        type_text : str
            Declared type, as written (tokens separated by spaces).
        pointer_depth : int
            Number of `*` in the declarator.
        record_kind : str | None
            "struct" or "union" when the parameter type is a struct/union written directly, else None.
        node : Node
            The PARAMETER node.
    """

    name: str | None
    type_text: str
    pointer_depth: int
    record_kind: str | None
    node: Node


@dataclass(frozen=True, slots=True)
class FunctionInfo:
    """
        A function definition or prototype.
        (dataclass)

        Attributes
        ----------
        name : str
            Function name.
        path : str
            File of the function.
        node : Node
            FUNCTION_DEFINITION node, or the DECLARATION node of a prototype.
        declarator : Node
            The function declarator.
        storage : frozenset[str]
            Storage class and function specifiers (`static`, `inline`...).
        parameters : tuple[ParameterInfo, ...]
            Parameters (empty for `(void)` and `()`).
        variadic : bool
            Whether the parameter list ends with `...`.
        empty_parameter_list : bool
            Whether the parameter list is `()` (neither parameters nor `void`).
        is_definition : bool
            True for a definition (with body), False for a prototype.
    """

    name: str
    path: str
    node: Node
    declarator: Node
    storage: frozenset[str]
    parameters: tuple[ParameterInfo, ...]
    variadic: bool
    empty_parameter_list: bool
    is_definition: bool

    @property
    def is_static(self) -> bool:
        """
            Whether the function has internal linkage.

            Returns
            ----------
            bool
                True for `static` functions.
        """
        return "static" in self.storage

    @property
    def body(self) -> Node | None:
        """
            Body of a definition.

            Returns
            ----------
            Node | None
                The COMPOUND_STATEMENT node, or None for a prototype.
        """
        return self.node.fields.get("body") if self.is_definition else None


@dataclass(frozen=True, slots=True)
class VariableInfo:
    """
        A variable declared at file scope, or a `static` local variable.
        (dataclass)

        Attributes
        ----------
        name : str
            Variable name.
        path : str
            File of the declaration.
        node : Node
            The declarator (or INIT_DECLARATOR) node.
        declaration : Node
            The enclosing DECLARATION node.
        storage : frozenset[str]
            Storage class specifiers.
        is_definition : bool
            False for `extern` declarations without initialiser.
        is_constant : bool
            Whether the variable itself is constant (its own top-level declarator level is `const`).
        local : bool
            True for a `static` variable declared inside a function.
    """

    name: str
    path: str
    node: Node
    declaration: Node
    storage: frozenset[str]
    is_definition: bool
    is_constant: bool
    local: bool


@dataclass(frozen=True, slots=True)
class TypedefInfo:
    """
        A name declared by `typedef`.
        (dataclass)

        Attributes
        ----------
        name : str
            Type name.
        path : str
            File of the declaration.
        node : Node
            The declarator node.
        declaration : Node
            The TYPE_DEFINITION node.
        record_kind : str | None
            "struct", "union" or "enum" when the type is one of them without pointer, else None.
    """

    name: str
    path: str
    node: Node
    declaration: Node
    record_kind: str | None


@dataclass(frozen=True, slots=True)
class CallInfo:
    """
        A call to a named function.
        (dataclass)

        Attributes
        ----------
        name : str
            Called name.
        path : str
            File of the call.
        node : Node
            The CALL_EXPRESSION node.
        caller : str | None
            Name of the function containing the call (None outside functions).
    """

    name: str
    path: str
    node: Node
    caller: str | None


@dataclass(frozen=True, slots=True)
class ReferenceInfo:
    """
        A use of a name in an expression (calls included).
        (dataclass)

        Attributes
        ----------
        name : str
            Used name.
        path : str
            File of the use.
        node : Node
            The IDENTIFIER node.
        function : str | None
            Name of the function containing the use (None outside functions).
    """

    name: str
    path: str
    node: Node
    function: str | None


def _record_kind(specifiers_type_node: Node | None, pointer_depth: int) -> str | None:
    """
        "struct"/"union"/"enum" when a type is written as one of them without pointer.

        Parameters
        ----------
        specifiers_type_node : Node | None
            Type node from the declaration specifiers.
        pointer_depth : int
            Number of `*` in the declarator.

        Returns
        ----------
        str | None
            The record kind, or None.
    """
    if specifiers_type_node is None or pointer_depth:
        return None
    return {
        NodeKind.STRUCT_SPECIFIER: "struct",
        NodeKind.UNION_SPECIFIER: "union",
        NodeKind.ENUM_SPECIFIER: "enum",
    }.get(specifiers_type_node.kind)


def _declarator_of(node: Node) -> Node:
    """
        The declarator inside an INIT_DECLARATOR (or the node itself).

        Parameters
        ----------
        node : Node
            A declarator or INIT_DECLARATOR node.

        Returns
        ----------
        Node
            The declarator.
    """
    return node.fields["declarator"] if node.kind is NodeKind.INIT_DECLARATOR else node


def _parameters_of(declarator: Node) -> tuple[tuple[ParameterInfo, ...], bool, bool]:
    """
        Parameters of a function declarator.

        Parameters
        ----------
        declarator : Node
            A declarator whose `declares_function` field is True.

        Returns
        ----------
        tuple[tuple[ParameterInfo, ...], bool, bool]
            The parameters, whether the list is variadic, and whether it is empty (`()`).
    """
    parameter_list: Node | None = declarator.fields.get("parameters")
    if parameter_list is None:
        return (), False, True
    parameters: list[ParameterInfo] = []
    for parameter in parameter_list.fields["parameters"]:
        specifiers = parameter.fields["specifiers"]
        parameters.append(ParameterInfo(
            name=parameter.name,
            type_text=parameter.fields["type_text"],
            pointer_depth=parameter.fields["pointer_depth"],
            record_kind=_record_kind(specifiers.type_node, parameter.fields["pointer_depth"]),
            node=parameter,
        ))
    return tuple(parameters), parameter_list.fields["variadic"], parameter_list.fields["empty"]


def _is_constant(declarator: Node, qualifiers: frozenset[str]) -> bool:
    """
        Whether the declared object itself is constant: `const int x` and `char *const p` are,
        `const char *p` is not.

        Parameters
        ----------
        declarator : Node
            The declarator.
        qualifiers : frozenset[str]
            Qualifiers of the declaration specifiers.

        Returns
        ----------
        bool
            True when the object cannot be modified.
    """
    pointers: tuple[tuple[str, ...], ...] = declarator.fields.get("pointers", ())
    nested: Node | None = declarator.fields.get("nested")
    if nested is not None and nested.fields.get("pointers"):
        return "const" in nested.fields["pointers"][-1]
    if pointers:
        return "const" in pointers[-1]
    return "const" in qualifiers


@dataclass(slots=True)
class CUnit:
    """
        Everything known about one C or H file: tokens, directives, syntax tree and the facts extracted
        from it. Built once when the project is loaded and shared by every rule.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[Token, ...]
            Every token (lossless).
        directives : tuple[Directive, ...]
            Preprocessor directives.
        macros : tuple[MacroDefinition, ...]
            `#define` directives.
        includes : tuple[Include, ...]
            `#include` directives.
        comments : tuple[Token, ...]
            Comment tokens.
        tree : Node
            TRANSLATION_UNIT node.
        errors : tuple[Node, ...]
            ERROR nodes (regions the parser could not understand).
        functions : tuple[FunctionInfo, ...]
            Function definitions.
        prototypes : tuple[FunctionInfo, ...]
            Function prototypes (declarations without body).
        variables : tuple[VariableInfo, ...]
            File-scope variables and `static` locals.
        typedefs : tuple[TypedefInfo, ...]
            Typedef names.
        calls : tuple[CallInfo, ...]
            Calls to named functions.
        references : tuple[ReferenceInfo, ...]
            Names used in expressions.
    """

    source: SourceFile
    tokens: tuple[Token, ...]
    directives: tuple[Directive, ...]
    macros: tuple[MacroDefinition, ...]
    includes: tuple[Include, ...]
    comments: tuple[Token, ...]
    tree: Node
    errors: tuple[Node, ...]
    functions: tuple[FunctionInfo, ...] = ()
    prototypes: tuple[FunctionInfo, ...] = ()
    variables: tuple[VariableInfo, ...] = ()
    typedefs: tuple[TypedefInfo, ...] = ()
    calls: tuple[CallInfo, ...] = ()
    references: tuple[ReferenceInfo, ...] = ()
    _nodes_by_kind: dict[NodeKind, list[Node]] = field(default_factory=dict, repr=False)
    _body_spans: list[tuple[int, int]] = field(default_factory=list, repr=False)
    _header_spans: list[tuple[int, int]] = field(default_factory=list, repr=False)
    _control_spans: list[tuple[int, int]] = field(default_factory=list, repr=False)
    _for_spans: list[tuple[int, int]] = field(default_factory=list, repr=False)
    _condition_spans: list[tuple[int, int]] = field(default_factory=list, repr=False)
    _function_starts: list[int] = field(default_factory=list, repr=False)
    _line_tokens: dict[int, list[Token]] = field(default_factory=dict, repr=False)

    @property
    def path(self) -> str:
        """
            Path of the file relative to the project root.

            Returns
            ----------
            str
                The path.
        """
        return self.source.path

    @property
    def confidence(self) -> str:
        """
            "full" when the whole file was understood, "partial" when it has error regions.

            Returns
            ----------
            str
                The confidence.
        """
        return "partial" if self.errors else "full"

    def nodes(self, *kinds: NodeKind) -> list[Node]:
        """
            Every node of the given kinds, in source order (index built once).

            Parameters
            ----------
            *kinds : NodeKind
                Accepted kinds.

            Returns
            ----------
            list[Node]
                The nodes.
        """
        if len(kinds) == 1:
            return list(self._nodes_by_kind.get(kinds[0], ()))
        found: list[Node] = [node for kind in kinds for node in self._nodes_by_kind.get(kind, ())]
        found.sort(key=lambda node: node.start_offset)
        return found

    def tokens_on_line(self, line: int) -> list[Token]:
        """
            Tokens that start on a line, in order (index built on first use).

            Parameters
            ----------
            line : int
                1-based line.

            Returns
            ----------
            list[Token]
                The tokens.
        """
        if not self._line_tokens and self.tokens:
            for token in self.tokens:
                self._line_tokens.setdefault(token.line, []).append(token)
        return self._line_tokens.get(line, [])

    def in_error(self, offset: int) -> bool:
        """
            Whether an offset lies in an error region.

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            bool
                True inside an ERROR node.
        """
        return any(error.contains_offset(offset) for error in self.errors)

    def function_at(self, offset: int) -> FunctionInfo | None:
        """
            Function definition containing an offset.

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            FunctionInfo | None
                The function, or None outside any definition.
        """
        index: int = bisect_right(self._function_starts, offset) - 1
        if index >= 0 and self.functions[index].node.contains_offset(offset):
            return self.functions[index]
        return None

    def token_contexts(self, token: Token) -> frozenset[CodeContext]:
        """
            Contexts a token is in (comment, string, preprocessor, function body...).

            Parameters
            ----------
            token : Token
                A token of this file.

            Returns
            ----------
            frozenset[CodeContext]
                The contexts.
        """
        contexts: set[CodeContext] = set()
        if token.kind is TokenKind.COMMENT:
            contexts.add(CodeContext.COMMENT)
        if token.kind in (TokenKind.STRING, TokenKind.CHAR, TokenKind.HEADER_NAME):
            contexts.add(CodeContext.STRING)
        if token.in_directive:
            contexts.add(CodeContext.PREPROCESSOR)
        if token.in_macro_body:
            contexts.add(CodeContext.MACRO_BODY)
        contexts.update(self.offset_contexts(token.offset))
        return frozenset(contexts)

    def offset_contexts(self, offset: int) -> frozenset[CodeContext]:
        """
            Structural contexts of an offset (function body or header, control headers, conditions, file scope).

            Parameters
            ----------
            offset : int
                0-based character offset.

            Returns
            ----------
            frozenset[CodeContext]
                The contexts.
        """
        contexts: set[CodeContext] = set()
        if any(start <= offset < end for start, end in self._body_spans):
            contexts.add(CodeContext.FUNCTION_BODY)
        elif any(start <= offset < end for start, end in self._header_spans):
            contexts.add(CodeContext.FUNCTION_HEADER)
        else:
            contexts.add(CodeContext.FILE_SCOPE)
        if any(start <= offset < end for start, end in self._control_spans):
            contexts.add(CodeContext.CONTROL_HEADER)
        if any(start <= offset < end for start, end in self._for_spans):
            contexts.add(CodeContext.FOR_HEADER)
        if any(start <= offset < end for start, end in self._condition_spans):
            contexts.add(CodeContext.CONDITION)
        return frozenset(contexts)

    def node_contexts(self, node: Node) -> frozenset[CodeContext]:
        """
            Structural contexts of a node (taken at its first token).

            Parameters
            ----------
            node : Node
                A node of this file.

            Returns
            ----------
            frozenset[CodeContext]
                The contexts.
        """
        return self.offset_contexts(node.start_offset)


def _index_tree(unit: CUnit) -> None:
    """
        Fill the node index and the context spans of a unit.

        Parameters
        ----------
        unit : CUnit
            The unit to index (modified in place).

        Returns
        ----------
        None
            Nothing.
    """
    for node in unit.tree.walk():
        unit._nodes_by_kind.setdefault(node.kind, []).append(node)
        if node.kind is NodeKind.FUNCTION_DEFINITION:
            body: Node = node.fields["body"]
            unit._body_spans.append((body.start_offset, body.end_offset))
            unit._header_spans.append((node.start_offset, body.start_offset))
        elif node.kind in CONTROL_STATEMENTS:
            opening: Token | None = node.fields.get("open_paren") or (node.fields["condition"].fields.get("open_paren") if node.fields.get("condition") else None)
            closing: Token | None = node.fields.get("close_paren") or (node.fields["condition"].fields.get("close_paren") if node.fields.get("condition") else None)
            if opening is not None and closing is not None:
                unit._control_spans.append((opening.offset, closing.end_offset))
                if node.kind is NodeKind.FOR_STATEMENT:
                    unit._for_spans.append((opening.offset, closing.end_offset))
        elif node.kind is NodeKind.CONDITION:
            unit._condition_spans.append((node.start_offset, node.end_offset))


def _extract_facts(unit: CUnit) -> None:
    """
        Extract functions, prototypes, variables, typedefs, calls and references from a parsed unit.

        Parameters
        ----------
        unit : CUnit
            The unit (modified in place).

        Returns
        ----------
        None
            Nothing.
    """
    path: str = unit.path
    functions: list[FunctionInfo] = []
    prototypes: list[FunctionInfo] = []
    variables: list[VariableInfo] = []
    typedefs: list[TypedefInfo] = []
    for definition in unit.nodes(NodeKind.FUNCTION_DEFINITION):
        declarator: Node = definition.fields["declarator"]
        parameters, variadic, empty = _parameters_of(declarator)
        functions.append(FunctionInfo(declarator.name or "", path, definition, declarator, definition.fields["storage"], parameters, variadic, empty, True))
    for declaration in unit.nodes(NodeKind.DECLARATION, NodeKind.TYPE_DEFINITION):
        storage: frozenset[str] = declaration.fields["storage"]
        local: bool = declaration.nearest(NodeKind.FUNCTION_DEFINITION) is not None
        for item in declaration.fields["declarators"]:
            declarator = _declarator_of(item)
            if not declarator.name:
                continue
            if declaration.kind is NodeKind.TYPE_DEFINITION:
                type_node: Node | None = declaration.fields["type_node"]
                typedefs.append(TypedefInfo(declarator.name, path, declarator, declaration, _record_kind(type_node, declarator.fields["pointer_depth"])))
            elif declarator.fields["declares_function"]:
                parameters, variadic, empty = _parameters_of(declarator)
                prototypes.append(FunctionInfo(declarator.name, path, declaration, declarator, storage, parameters, variadic, empty, False))
            elif not local or "static" in storage:
                variables.append(VariableInfo(
                    name=declarator.name,
                    path=path,
                    node=item,
                    declaration=declaration,
                    storage=storage,
                    is_definition="extern" not in storage or item.kind is NodeKind.INIT_DECLARATOR,
                    is_constant=_is_constant(declarator, declaration.fields["qualifiers"]),
                    local=local,
                ))
    unit.functions = tuple(functions)
    unit._function_starts = [function.node.start_offset for function in functions]
    calls: list[CallInfo] = []
    references: list[ReferenceInfo] = []
    for call in unit.nodes(NodeKind.CALL_EXPRESSION):
        if call.name:
            owner: FunctionInfo | None = unit.function_at(call.start_offset)
            calls.append(CallInfo(call.name, path, call, owner.name if owner else None))
    for identifier in unit.nodes(NodeKind.IDENTIFIER):
        if identifier.fields.get("constant"):
            continue
        owner = unit.function_at(identifier.start_offset)
        references.append(ReferenceInfo(identifier.name or "", path, identifier, owner.name if owner else None))
    unit.prototypes = tuple(prototypes)
    unit.variables = tuple(variables)
    unit.typedefs = tuple(typedefs)
    unit.calls = tuple(calls)
    unit.references = tuple(references)


def lex_unit(source: SourceFile) -> tuple[Token, ...]:
    """
        Tokenize a C or H file (first step of building a unit, used to collect project typedef names).

        Parameters
        ----------
        source : SourceFile
            The file.

        Returns
        ----------
        tuple[Token, ...]
            Its tokens.
    """
    return tokenize(source.text)


def build_unit(source: SourceFile, type_names: Iterable[str] = (), tokens: tuple[Token, ...] | None = None) -> CUnit:
    """
        Lex, parse and analyse a C or H file.

        Parameters
        ----------
        source : SourceFile
            The file.
        type_names : Iterable[str]
            Typedef names known in the project.
        tokens : tuple[Token, ...] | None
            Tokens already produced by `lex_unit`, to avoid lexing twice.

        Returns
        ----------
        CUnit
            The analysed unit.
    """
    if tokens is None:
        tokens = lex_unit(source)
    directives: tuple[Directive, ...] = collect_directives(tokens)
    tree, errors = parse_tokens(tokens, type_names)
    unit: CUnit = CUnit(
        source=source,
        tokens=tokens,
        directives=directives,
        macros=collect_macros(directives),
        includes=collect_includes(directives),
        comments=tuple(token for token in tokens if token.kind is TokenKind.COMMENT),
        tree=tree,
        errors=errors,
    )
    _index_tree(unit)
    _extract_facts(unit)
    return unit
