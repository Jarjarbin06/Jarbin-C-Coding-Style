"""
    Error-tolerant recursive-descent parser of C++ (plan 24, section 5.4). It reads the significant tokens of a file
    (no trivia, no line splice, no directive line) and builds a `CppNode` tree. A region the grammar cannot parse
    becomes an `error` node that ends at the next `;` of its level, after a balanced `{...}` block, or before the `}`
    that closes the enclosing scope; parsing resumes after it. Nesting deeper than MAX_DEPTH becomes one `error` node.

    Ambiguities are decided as the plan says: a statement is a declaration when its first name is a known type (project
    hints, standard names, template parameters, keywords) or when two names are adjacent; `<` opens a template argument
    list after a known template name or when a balanced `<...>` is followed by `(`, `::`, `{`, a name or `>`; `>>`
    closes two template argument lists; `(T)x` is a cast when `T` is a type keyword or a known type.
"""
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from jccs_cpp.constants import ASSIGNMENT_OPERATORS, BRACKET_PAIRS, CV_QUALIFIERS, STD_TEMPLATES, STD_TYPES
from jccs_cpp.errors import ParseFailure, TooDeep
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode


__all__ = ["MAX_DEPTH", "Parser", "parse"]


# Deepest nesting of blocks, parentheses, template lists and bodies parsed; deeper regions become one error node.
MAX_DEPTH: int = 48

# Keywords that name a fundamental type.
BUILTIN_TYPES: frozenset[str] = frozenset({
    "void", "bool", "char", "char8_t", "char16_t", "char32_t", "wchar_t", "short", "int", "long", "signed", "unsigned",
    "float", "double", "auto", "__int128", "__int64",
})

# Storage class specifiers (the `storage` field read by `where.storage`).
STORAGE_CLASSES: frozenset[str] = frozenset({"static", "extern", "thread_local", "mutable", "register"})

# Storage class and function specifiers of a declaration.
SPECIFIERS: frozenset[str] = frozenset({
    "static", "extern", "mutable", "register", "thread_local", "inline", "virtual", "explicit", "friend", "constexpr",
    "consteval", "constinit", "typedef",
})

# Class keys.
CLASS_KEYS: frozenset[str] = frozenset({"class", "struct", "union"})

# Keywords that start a declaration statement.
DECLARATION_KEYWORDS: frozenset[str] = (BUILTIN_TYPES | CV_QUALIFIERS | SPECIFIERS | CLASS_KEYS
                                        | {"enum", "typename", "decltype", "using", "static_assert", "alignas",
                                           "namespace", "template"})

# Access specifiers.
ACCESS_SPECIFIERS: frozenset[str] = frozenset({"public", "protected", "private"})

# Named casts.
NAMED_CASTS: frozenset[str] = frozenset({"static_cast", "dynamic_cast", "const_cast", "reinterpret_cast"})

# Binary operators and their precedence (higher binds tighter); assignment and `?:` are handled apart.
BINARY_PRECEDENCE: dict[str, int] = {
    "||": 4, "&&": 5, "|": 6, "^": 7, "&": 8, "==": 9, "!=": 9, "<": 10, ">": 10, "<=": 10, ">=": 10, "<=>": 11,
    "<<": 12, ">>": 12, "+": 13, "-": 13, "*": 14, "/": 14, "%": 14, ".*": 15, "->*": 15,
}

# Lowest precedence handled by `_binary` (logical or).
LOWEST_BINARY: int = 4

# Prefix unary operators.
PREFIX_OPERATORS: frozenset[str] = frozenset({"+", "-", "!", "~", "*", "&", "++", "--"})

# Tokens after a `)` that make a parenthesised list a function parameter list (not a variable initialiser).
FUNCTION_TAIL: frozenset[str] = frozenset({
    "{", "->", ":", "const", "volatile", "&", "&&", "noexcept", "override", "final", "throw", "try", "requires",
})

# Tokens after a `<...>` that make it a template argument list (plan 24, section 5.4).
TEMPLATE_FOLLOW: frozenset[str] = frozenset({"(", "::", "{", ">", ">>", ")", ",", ";", "&", "&&", "||", "*", "...", "="})

# Tokens that stop the look-ahead scan of a template argument list.
TEMPLATE_SCAN_STOP: frozenset[str] = frozenset({";", "{", "}", "&&", "||"})

# Keywords that are a primary expression.
LITERAL_KEYWORDS: frozenset[str] = frozenset({"true", "false", "nullptr", "this"})

# Tokens after a `(type)` that start the operand of a C-style cast.
CAST_OPERAND_START: frozenset[str] = frozenset({"(", "!", "~", "::", "*", "&", "-", "+", "++", "--", "{"})

# Keywords that start the operand of a C-style cast.
CAST_OPERAND_KEYWORDS: frozenset[str] = frozenset({
    "this", "true", "false", "nullptr", "sizeof", "alignof", "new", "static_cast", "dynamic_cast", "const_cast",
    "reinterpret_cast", "typeid", "noexcept",
})

# Vendor attribute introducers (identifiers).
VENDOR_ATTRIBUTES: dict[str, str] = {"__attribute__": "gnu", "__declspec": "declspec", "__attribute": "gnu"}

# Punctuators that follow `operator` in an operator function name (`operator==`, `operator<<`).
OPERATOR_FUNCTION_NAMES: frozenset[str] = frozenset({
    "+", "-", "*", "/", "%", "^", "&", "|", "~", "!", "=", "<", ">", "+=", "-=", "*=", "/=", "%=", "^=", "&=", "|=",
    "<<", ">>", ">>=", "<<=", "==", "!=", "<=", ">=", "<=>", "&&", "||", "++", "--", ",", "->*", "->",
})

# Keywords that start a declaration a macro specifier may precede (`FMT_EXPORT template <...> class`, `API namespace`,
# `EXPORT using x = y;`): the macros are read as their own `macro_invocation` nodes (plan 37, HARDEN-26).
MACRO_PREFIXED_KEYWORDS: frozenset[str] = frozenset({"template", "namespace", "using", "static_assert", "extern"})

# Most unknown all-caps macros read in a row before a declaration (`FMT_NORETURN FMT_API void f();`).
MACRO_RUN_LIMIT: int = 4

# Tokens after `NAME(...)` that make it part of a declaration rather than a macro invocation.
MACRO_DECLARATION_FOLLOW: frozenset[str] = frozenset({"=", ",", "[", "(", "::", "<", ".", "->", ":", "?"})

# Closing brackets.
CLOSERS: frozenset[str] = frozenset({")", "]", "}"})


@dataclass(slots=True)
class Specifiers:
    """
        Declaration specifiers read by `Parser._decl_specifiers`.
        (dataclass)

        Attributes
        ----------
        words : set[str]
            Storage, function and cv specifiers seen (`static`, `const`, `constexpr`...).
        type_parts : list[str]
            Texts of the type specifiers, in order.
        has_type : bool
            Whether a type specifier was read.
        known : bool
            Whether the type is a keyword type or a known type name.
        children : list[CppNode]
            Attributes, macro specifiers, class and enum definitions read on the way.
        definition : CppNode | None
            Class or enum definition (or opaque enum) read as the type.
        elaborated : str
            `class`, `struct`, `union` or `enum` of an elaborated type specifier without definition, else "".
        type_node : CppNode | None
            Name node of a named type.
    """

    words: set[str] = field(default_factory=set)
    type_parts: list[str] = field(default_factory=list)
    has_type: bool = False
    known: bool = False
    children: list[CppNode] = field(default_factory=list)
    definition: CppNode | None = None
    elaborated: str = ""
    type_node: CppNode | None = None

    @property
    def type_text(self) -> str:
        """
            Text of the type, specifiers joined by a space.

            Returns
            ----------
            str
                The type.
        """
        return " ".join(self.type_parts)


@dataclass(slots=True)
class Declarator:
    """
        One declarator read by `Parser._declarator`.
        (dataclass)

        Attributes
        ----------
        first : CppToken | None
            First token (None for an empty abstract declarator).
        last : CppToken | None
            Last token.
        name : str
            Unqualified declared name ("" for an abstract declarator).
        qualified : str
            Full declared name (`A::B::f`).
        qualifiers : list[str]
            Components before the name (`A`, `B`).
        name_token : CppToken | None
            Token of the name.
        pointer : str
            Pointer operators before the name (`*`, `&`, `&&`, `*const*`).
        function : bool
            Whether the outermost suffix is a parameter list.
        parameters : list[CppNode]
            Parameter nodes of a function declarator.
        void_parameter : bool
            Whether the parameter list is `(void)`.
        variadic : bool
            Whether the parameter list ends with C varargs `...`.
        function_qualifiers : set[str]
            `const`, `volatile`, `&`, `&&`, `noexcept` of a function declarator.
        trailing_return : str
            Trailing return type text, or "".
        array : bool
            Whether an array suffix was read.
        pack : bool
            Whether the declarator declares a pack (`...`).
        bindings : list[str]
            Names of a structured binding.
        children : list[CppNode]
            Attribute and name nodes read on the way.
        parenthesised : bool
            Whether the name was inside parentheses (`(*fp)(int)`).
    """

    first: CppToken | None = None
    last: CppToken | None = None
    name: str = ""
    qualified: str = ""
    qualifiers: list[str] = field(default_factory=list)
    name_token: CppToken | None = None
    pointer: str = ""
    function: bool = False
    parameters: list[CppNode] = field(default_factory=list)
    void_parameter: bool = False
    variadic: bool = False
    function_qualifiers: set[str] = field(default_factory=set)
    trailing_return: str = ""
    array: bool = False
    pack: bool = False
    bindings: list[str] = field(default_factory=list)
    children: list[CppNode] = field(default_factory=list)
    parenthesised: bool = False


def _all_caps(text: str) -> bool:
    """
        Whether a name looks like a macro: two characters or more, upper-case letters, digits and `_`, one letter at
        least.

        Parameters
        ----------
        text : str
            The name.

        Returns
        ----------
        bool
            True for macro-like names.
    """
    return len(text) >= 2 and text.upper() == text and any(char.isalpha() for char in text) and text.replace("_", "").isalnum()


class Parser:
    """
        Recursive-descent parser of the significant tokens of one C++ file. `parse` never raises ParseFailure: every
        failure becomes an `error` node.

        Attributes
        ----------
        tokens : tuple[CppToken, ...]
            Every token of the file.
        significant : list[CppToken]
            Tokens the parser reads.
        errors : list[CppNode]
            Error nodes created, in source order.
    """

    def __init__(self, tokens: Sequence[CppToken], types: Iterable[str] = (), templates: Iterable[str] = (), standard: int = 20) -> None:
        """
            Prepare the parser.

            Parameters
            ----------
            tokens : Sequence[CppToken]
                Every token of the file (lossless stream).
            types : Iterable[str]
                Type names of the project (hints).
            templates : Iterable[str]
                Template names of the project (hints).
            standard : int
                C++ standard of the project.

            Returns
            ----------
            None
                Nothing.
        """
        self.tokens: tuple[CppToken, ...] = tuple(tokens)
        self.significant: list[CppToken] = [token for token in self.tokens if token.is_significant]
        self.errors: list[CppNode] = []
        self.standard: int = standard
        self._count: int = len(self.significant)
        self._position: int = 0
        self._half: bool = False
        self._depth: int = 0
        self._last: CppToken | None = None
        self._templates: frozenset[str] = frozenset(templates) | STD_TEMPLATES
        self._types: frozenset[str] = frozenset(types) | STD_TYPES | self._templates
        self._local_types: list[set[str]] = []
        self._classes: list[str] = []
        self._access: list[str] = []
        self._match: list[int] = self._bracket_pairs()

    def _bracket_pairs(self) -> list[int]:
        """
            Index of the closing bracket of every opening bracket (any closing bracket closes the latest opening one),
            computed once so that look-ahead stays linear.

            Returns
            ----------
            list[int]
                For each significant token: the index of its closing bracket, or -1.
        """
        pairs: list[int] = [-1] * self._count
        stack: list[int] = []
        for index, token in enumerate(self.significant):
            value: str = token.value
            if value in BRACKET_PAIRS:
                stack.append(index)
            elif value in CLOSERS and stack:
                pairs[stack.pop()] = index
        return pairs

    # -----------------------------------------------------------------
    # Token access
    # -----------------------------------------------------------------

    def _token(self, ahead: int = 0) -> CppToken | None:
        """
            Significant token at the current position plus an offset.

            Parameters
            ----------
            ahead : int
                Offset from the current position.

            Returns
            ----------
            CppToken | None
                The token, or None past the end.
        """
        index: int = self._position + ahead
        return self.significant[index] if 0 <= index < self._count else None

    def _value(self, ahead: int = 0) -> str:
        """
            Value of a token ahead (the operator of an alternative token or a digraph, else the text); "" past the end.
            The current `>>` reads `>` once its first half is consumed.

            Parameters
            ----------
            ahead : int
                Offset from the current position.

            Returns
            ----------
            str
                The value.
        """
        if ahead == 0 and self._half:
            return ">"
        token: CppToken | None = self._token(ahead)
        return token.value if token is not None else ""

    def _kind(self, ahead: int = 0) -> str:
        """
            Kind of a token ahead; "" past the end.

            Parameters
            ----------
            ahead : int
                Offset from the current position.

            Returns
            ----------
            str
                The kind.
        """
        token: CppToken | None = self._token(ahead)
        return token.kind if token is not None else ""

    def _at_end(self) -> bool:
        """
            Whether every significant token is read.

            Returns
            ----------
            bool
                True at the end.
        """
        return self._position >= self._count

    def _advance(self) -> CppToken:
        """
            Consume the current token (the second half of a split `>>` included).

            Returns
            ----------
            CppToken
                The consumed token.

            Raises
            ----------
            ParseFailure
                The end of the file is reached.
        """
        if self._position >= self._count:
            raise ParseFailure("unexpected end of file")
        token: CppToken = self.significant[self._position]
        self._position += 1
        self._half = False
        self._last = token
        return token

    def _accept(self, value: str) -> CppToken | None:
        """
            Consume the current token when it has a value.

            Parameters
            ----------
            value : str
                The value.

            Returns
            ----------
            CppToken | None
                The token, or None when it has another value.
        """
        if self._value() == value:
            return self._advance()
        return None

    def _expect(self, value: str) -> CppToken:
        """
            Consume the current token, which must have a value.

            Parameters
            ----------
            value : str
                The value.

            Returns
            ----------
            CppToken
                The token.

            Raises
            ----------
            ParseFailure
                The token has another value.
        """
        token: CppToken | None = self._accept(value)
        if token is None:
            raise ParseFailure(f"expected '{value}', found '{self._value() or 'end of file'}'")
        return token

    def _close_angle(self) -> CppToken:
        """
            Consume the `>` that closes a template list; `>>` closes two lists, in two calls ([temp.names]).

            Returns
            ----------
            CppToken
                The token (the `>>` token for each half).

            Raises
            ----------
            ParseFailure
                No `>` here.
        """
        token: CppToken | None = self._token()
        if token is None:
            raise ParseFailure("expected '>', found end of file")
        if self._half:
            return self._advance()
        if token.value == ">":
            return self._advance()
        if token.value == ">>":
            self._half = True
            self._last = token
            return token
        raise ParseFailure(f"expected '>', found '{token.value}'")

    def _deeper(self) -> None:
        """
            Enter one nesting level.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            TooDeep
                The nesting is deeper than MAX_DEPTH.
        """
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise TooDeep(f"nesting deeper than {MAX_DEPTH} levels")

    def _mark(self) -> tuple[int, bool, int, CppToken | None]:
        """
            Current parser state, to come back to it.

            Returns
            ----------
            tuple[int, bool, int, CppToken | None]
                Position, half flag, depth and last token.
        """
        return self._position, self._half, self._depth, self._last

    def _reset(self, mark: tuple[int, bool, int, CppToken | None]) -> None:
        """
            Come back to a state taken by `_mark`.

            Parameters
            ----------
            mark : tuple[int, bool, int, CppToken | None]
                The state.

            Returns
            ----------
            None
                Nothing.
        """
        self._position, self._half, self._depth, self._last = mark

    def _matching(self, index: int) -> int:
        """
            Index of the bracket that closes the bracket at an index (counting every bracket kind), or -1.

            Parameters
            ----------
            index : int
                Index of an opening bracket in the significant tokens.

            Returns
            ----------
            int
                Index of the closing bracket, or -1 when the file ends first.
        """
        return self._match[index] if 0 <= index < self._count else -1

    def _skip_balanced(self) -> CppToken:
        """
            Consume the bracket at the current position and everything up to its closing bracket.

            Returns
            ----------
            CppToken
                The closing bracket.

            Raises
            ----------
            ParseFailure
                The bracket is never closed.
        """
        end: int = self._matching(self._position)
        if end < 0:
            raise ParseFailure(f"'{self._value()}' is never closed")
        self._position = end + 1
        self._half = False
        self._last = self.significant[end]
        return self._last

    def _text(self, first: int, end: int) -> str:
        """
            Texts of the significant tokens between two indexes, joined without spaces between punctuators.

            Parameters
            ----------
            first : int
                Index of the first token.
            end : int
                Index after the last token.

            Returns
            ----------
            str
                The text.
        """
        parts: list[str] = []
        previous: CppToken | None = None
        for token in self.significant[first:end]:
            if previous is not None and previous.kind in ("identifier", "keyword", "number") and token.kind in ("identifier", "keyword", "number"):
                parts.append(" ")
            parts.append(token.text)
            if token.value == ",":
                parts.append(" ")
            previous = token
        return "".join(parts)

    # -----------------------------------------------------------------
    # Names and types
    # -----------------------------------------------------------------

    def _is_type_name(self, name: str) -> bool:
        """
            Whether a name is a known type: project hints, standard names, template parameters in scope.

            Parameters
            ----------
            name : str
                Unqualified name.

            Returns
            ----------
            bool
                True for a known type.
        """
        return name in self._types or any(name in scope for scope in self._local_types)

    def _is_template_name(self, name: str) -> bool:
        """
            Whether a name is a known template.

            Parameters
            ----------
            name : str
                Unqualified name.

            Returns
            ----------
            bool
                True for a known template.
        """
        return name in self._templates

    def _template_list_ahead(self, index: int, known: bool) -> bool:
        """
            Whether the `<` at an index opens a template argument list (plan 24, section 5.4).

            Parameters
            ----------
            index : int
                Index of the `<` in the significant tokens.
            known : bool
                Whether the name before it is a known template (or follows `template`).

            Returns
            ----------
            bool
                True for a template argument list.
        """
        if known:
            return True
        depth: int = 0
        position: int = index
        while position < self._count:
            value: str = self.significant[position].value
            if value == "<":
                depth += 1
            elif value == ">":
                depth -= 1
            elif value == ">>":
                depth -= 2
            elif value in ("(", "["):
                end: int = self._matching(position)
                if end < 0:
                    return False
                position = end
            elif value in TEMPLATE_SCAN_STOP or value in CLOSERS:
                return False
            if depth <= 0:
                following: str = self.significant[position + 1].value if position + 1 < self._count else ""
                follow_kind: str = self.significant[position + 1].kind if position + 1 < self._count else ""
                return depth < 0 or following in TEMPLATE_FOLLOW or follow_kind == "identifier"
            position += 1
        return False

    def _template_arguments(self) -> list[CppNode]:
        """
            Read a template argument list, from `<` to its closing `>` (half of a `>>` included).

            Returns
            ----------
            list[CppNode]
                Nodes of the arguments that are expressions or named types.

            Raises
            ----------
            ParseFailure
                The list cannot be parsed.
        """
        self._expect("<")
        self._deeper()
        nodes: list[CppNode] = []
        if self._value() in (">", ">>"):
            self._close_angle()
            self._depth -= 1
            return nodes
        while True:
            node: CppNode | None = self._template_argument()
            if node is not None:
                nodes.append(node)
            self._accept("...")
            if self._accept(","):
                continue
            self._close_angle()
            break
        self._depth -= 1
        return nodes

    def _template_argument(self) -> CppNode | None:
        """
            One template argument: a type-id or an expression (the type is tried first when the argument starts like a
            type).

            Returns
            ----------
            CppNode | None
                The node of an expression or of a named type, else None.

            Raises
            ----------
            ParseFailure
                Neither a type nor an expression.
        """
        mark: tuple[int, bool, int, CppToken | None] = self._mark()
        value: str = self._value()
        token: CppToken | None = self._token()
        typed: bool = token is not None and ((token.kind == "keyword" and value in DECLARATION_KEYWORDS)
                                              or (token.kind == "identifier" and self._is_type_name(value) and self._value(1) not in ("(", "{")))
        attempts: tuple[Callable[[], CppNode | None], ...] = (self._type_argument, self._expression_argument) if typed else (self._expression_argument, self._type_argument)
        failure: ParseFailure | None = None
        for attempt in attempts:
            try:
                node: CppNode | None = attempt()
                if self._value() in (",", ">", ">>", "..."):
                    return node
                failure = ParseFailure(f"unexpected '{self._value()}' in a template argument list")
            except TooDeep:
                raise
            except ParseFailure as error:
                failure = error
            self._reset(mark)
        raise failure if failure is not None else ParseFailure("bad template argument")

    def _type_argument(self) -> CppNode | None:
        """
            A type-id as a template argument.

            Returns
            ----------
            CppNode | None
                The name node of the type, if any.
        """
        specifiers: Specifiers = self._decl_specifiers("type")
        if not specifiers.has_type:
            raise ParseFailure("expected a type")
        self._declarator(specifiers, "type", abstract=True)
        return specifiers.type_node

    def _expression_argument(self) -> CppNode | None:
        """
            An expression as a template argument (`>` ends it).

            Returns
            ----------
            CppNode | None
                The expression.
        """
        return self._assignment(no_gt=True)

    def _name(self, expression: bool = False, template_head: bool = False) -> tuple[CppNode, list[str], CppToken]:
        """
            A possibly qualified name: `::`, components with template arguments, `operator` names, `~X`, `template`,
            `decltype(...)`.

            Parameters
            ----------
            expression : bool
                Whether the name is read in an expression (a failed template list there is a less-than).
            template_head : bool
                Whether a `<` after a component always opens template arguments (class heads, base classes).

            Returns
            ----------
            tuple[CppNode, list[str], CppToken]
                The name node (`identifier`, `qualified_name` or `template_id`), the components, and the token of the
                last component.

            Raises
            ----------
            ParseFailure
                No name here.
        """
        start: int = self._position
        first: CppToken | None = self._token()
        if first is None:
            raise ParseFailure("expected a name, found end of file")
        components: list[str] = []
        arguments: list[CppNode] = []
        templated_last: bool = False
        name_token: CppToken | None = None
        if self._value() == "::":
            self._advance()
        after_template: bool = False
        while True:
            value: str = self._value()
            kind: str = self._kind()
            if value == "template" and kind == "keyword":
                self._advance()
                after_template = True
                continue
            templated_last = False
            if value == "operator" and kind == "keyword":
                name_token = self._token()
                components.append(self._operator_name())
            elif value == "~" and self._kind(1) == "identifier":
                self._advance()
                name_token = self._advance()
                components.append("~" + name_token.text)
            elif kind == "identifier":
                name_token = self._advance()
                components.append(name_token.text)
                if self._value() == "<" and not self._half:
                    known: bool = after_template or template_head or self._is_template_name(name_token.text)
                    if self._template_list_ahead(self._position, known):
                        mark: tuple[int, bool, int, CppToken | None] = self._mark()
                        try:
                            arguments.extend(self._template_arguments())
                            templated_last = True
                        except TooDeep:
                            raise
                        except ParseFailure:
                            if not expression:
                                raise
                            self._reset(mark)
            elif kind == "keyword" and value == "decltype" and not components:
                name_token = self._advance()
                if self._value() == "(":
                    self._skip_balanced()
                components.append("decltype")
            else:
                raise ParseFailure(f"expected a name, found '{value or 'end of file'}'")
            after_template = False
            if self._value() == "::" and (self._kind(1) == "identifier" or self._value(1) in ("template", "operator", "~")):
                self._advance()
                continue
            break
        if name_token is None or self._last is None:
            raise ParseFailure("expected a name")
        text: str = self._text(start, self._position + (1 if self._half else 0))
        if templated_last:
            node: CppNode = CppNode("template_id", first, self._last, arguments, name=text, template=components[-1])
        elif len(components) > 1 or first.value == "::":
            node = CppNode("qualified_name", first, self._last, arguments, name=text)
        else:
            node = CppNode("identifier", first, self._last, arguments, name=text)
        return node, components, name_token

    def _operator_name(self) -> str:
        """
            An operator function name after `operator`: an operator, `()`, `[]`, `new[]`, `""_x`, or a conversion type.

            Returns
            ----------
            str
                The name (`operator()`, `operator==`, `operator bool`).

            Raises
            ----------
            ParseFailure
                Nothing valid after `operator`.
        """
        self._expect("operator")
        value: str = self._value()
        token: CppToken | None = self._token()
        if value in ("(", "["):
            self._advance()
            self._expect(")" if value == "(" else "]")
            return f"operator{value}{')' if value == '(' else ']'}"
        if value in ("new", "delete"):
            self._advance()
            if self._value() == "[" and self._value(1) == "]":
                self._advance()
                self._advance()
                return f"operator {value}[]"
            return f"operator {value}"
        if value == "co_await":
            self._advance()
            return "operator co_await"
        if token is not None and token.kind == "string":
            self._advance()
            suffix: str = self._advance().text if self._kind() == "identifier" else ""
            return f"operator\"\"{suffix}"
        if token is not None and token.value in OPERATOR_FUNCTION_NAMES:
            self._advance()
            return f"operator{value}"
        specifiers: Specifiers = self._decl_specifiers("type")
        if not specifiers.has_type:
            raise ParseFailure("expected an operator after 'operator'")
        pointer: str = ""
        while self._value() in ("*", "&", "&&", "const", "volatile"):
            pointer += self._advance().text
        return f"operator {specifiers.type_text}{pointer}"

    # -----------------------------------------------------------------
    # Attributes and macros
    # -----------------------------------------------------------------

    def _at_attribute(self) -> bool:
        """
            Whether an attribute starts here: `[[`, `alignas`, `__attribute__`, `__declspec`.

            Returns
            ----------
            bool
                True at an attribute.
        """
        value: str = self._value()
        if value == "[":
            return self._value(1) == "["
        return (value == "alignas" and self._kind() == "keyword") or (self._kind() == "identifier" and value in VENDOR_ATTRIBUTES)

    def _attributes(self) -> list[CppNode]:
        """
            Every attribute at the current position.

            Returns
            ----------
            list[CppNode]
                `attribute` nodes (fields `style`: `standard`, `alignas`, `gnu`, `declspec`; `names`).

            Raises
            ----------
            ParseFailure
                An attribute is never closed.
        """
        nodes: list[CppNode] = []
        while self._at_attribute():
            first: CppToken = self.significant[self._position]
            start: int = self._position
            inner: list[CppToken] = []
            if first.value == "[":
                end: int = self._matching(start)
                if end < 0 or self.significant[end - 1].value != "]" or self._matching(start + 1) != end - 1:
                    raise ParseFailure("'[[' is never closed")
                inner = self.significant[start + 2:end - 1]
                style: str = "standard"
                self._position = end + 1
                self._half = False
                self._last = self.significant[end]
            else:
                self._advance()
                style = "alignas" if first.value == "alignas" else VENDOR_ATTRIBUTES[first.text]
                if self._value() == "(":
                    close: int = self._matching(self._position)
                    if close < 0:
                        raise ParseFailure(f"'{first.text}(' is never closed")
                    inner = self.significant[self._position + 1:close]
                    self._position = close + 1
                    self._last = self.significant[close]
                if style == "gnu" and len(inner) >= 2 and inner[0].value == "(" and inner[-1].value == ")":
                    inner = inner[1:-1]
            names: list[str] = []
            if style != "alignas":
                depth: int = 0
                previous: str = ","
                for token in inner:
                    value: str = token.value
                    if value in BRACKET_PAIRS:
                        depth += 1
                    elif value in CLOSERS:
                        depth -= 1
                    elif depth == 0:
                        if token.kind in ("identifier", "keyword"):
                            if previous == "::" and names:
                                names[-1] += token.text
                            elif previous in (",", ":") and token.text != "using":
                                names.append(token.text)
                        elif value == "::" and names:
                            names[-1] += "::"
                    if depth == 0 and value not in CLOSERS:
                        previous = value
            nodes.append(CppNode("attribute", first, self._last, (), style=style, names=tuple(names)))
        return nodes

    # -----------------------------------------------------------------
    # Item sequences and recovery
    # -----------------------------------------------------------------

    def _recover(self, start: int, closer: bool, reason: str) -> CppNode:
        """
            Turn the region from a position into an `error` node: up to the next `;` of its level, after a balanced
            `{...}` block (and a `;` right after it), or before the `}` that closes the enclosing scope.

            Parameters
            ----------
            start : int
                Index of the first token of the region.
            closer : bool
                Whether the enclosing scope ends with a `}`.
            reason : str
                What the parser could not read.

            Returns
            ----------
            CppNode
                The error node (at least one token).
        """
        self._position = start
        self._half = False
        position: int = start
        braces: int = 0
        parens: int = 0
        for_header: bool = self.significant[start].value == "for"
        while position < self._count:
            value: str = self.significant[position].value
            if value == "{":
                braces += 1
            elif value == "}":
                if braces == 0:
                    if closer and position > start:
                        position -= 1
                        break
                    break
                braces -= 1
                if braces == 0:
                    if position + 1 < self._count and self.significant[position + 1].value == ";":
                        position += 1
                    break
            elif value in ("(", "["):
                parens += 1
            elif value in (")", "]"):
                parens = max(parens - 1, 0)
            elif value == ";" and braces == 0 and (parens == 0 or not for_header):
                break
            position += 1
        position = min(position, self._count - 1)
        first: CppToken = self.significant[start]
        last: CppToken = self.significant[position]
        self._position = position + 1
        self._last = last
        return CppNode("error", first, last, (), reason=reason)

    def _sequence(self, item: Callable[[], CppNode | list[CppNode] | None], closer: bool) -> list[CppNode]:
        """
            Read items until the end of the file or the `}` that closes the scope; each unparseable item becomes an
            error node.

            Parameters
            ----------
            item : Callable[[], CppNode | list[CppNode] | None]
                Reads one item.
            closer : bool
                Whether the scope ends with a `}` (left unread).

            Returns
            ----------
            list[CppNode]
                The items.
        """
        nodes: list[CppNode] = []
        while not self._at_end():
            if self._value() == "}" and closer:
                break
            mark: tuple[int, bool, int, CppToken | None] = self._mark()
            try:
                if self._value() == "}":
                    raise ParseFailure("unmatched '}'")
                result: CppNode | list[CppNode] | None = item()
                if self._position == mark[0]:
                    raise ParseFailure(f"unexpected '{self._value()}'")
            except ParseFailure as failure:
                self._reset(mark)
                result = self._recover(mark[0], closer, str(failure))
            if isinstance(result, list):
                nodes.extend(result)
            elif result is not None:
                nodes.append(result)
        return nodes

    def parse(self) -> CppNode:
        """
            Parse the whole file.

            Returns
            ----------
            CppNode
                The `file` node.
        """
        children: list[CppNode] = self._sequence(lambda: self._declaration("file"), closer=False)
        first: CppToken | None = self.tokens[0] if self.tokens else None
        last: CppToken | None = self.tokens[-1] if self.tokens else None
        tree: CppNode = CppNode("file", first, last, children)
        self.errors = [node for node in tree.walk() if node.kind == "error"]
        return tree

    # -----------------------------------------------------------------
    # Declarations
    # -----------------------------------------------------------------

    def _declaration(self, scope: str) -> CppNode | list[CppNode] | None:
        """
            One declaration of a namespace, class or file scope.

            Parameters
            ----------
            scope : str
                `file`, `namespace`, `class` or `block`.

            Returns
            ----------
            CppNode | list[CppNode] | None
                The node(s), or None for an empty declaration.

            Raises
            ----------
            ParseFailure
                The declaration cannot be parsed.
        """
        value: str = self._value()
        kind: str = self._kind()
        if value == ";":
            self._advance()
            return None
        if kind == "keyword":
            if value == "namespace" or (value == "inline" and self._value(1) == "namespace"):
                return self._namespace()
            if value == "extern" and self._kind(1) == "string":
                return self._linkage(scope)
            if value == "template" or (value == "extern" and self._value(1) == "template"):
                return self._template(scope)
            if value == "using":
                return self._using()
            if value == "static_assert":
                return self._static_assert()
            if value == "export":
                return self._export(scope)
            if value in ACCESS_SPECIFIERS and scope == "class" and (self._value(1) == ":" or (self._kind(1) == "identifier" and self._value(2) == ":")):
                return self._access_specifier()
            if value == "friend":
                return self._friend(scope)
            if value == "concept":
                return self._concept()
            if value == "asm":
                return self._asm()
        if kind == "identifier":
            if value in ("module", "import") and scope == "file" and self.standard >= 20 and self._module_line():
                return self._module(value)
            if value in ("_Static_assert",):
                return self._static_assert()
            if scope == "class" and self._value(1) == ":":
                return self._access_specifier()
            if scope != "block" and _all_caps(value) and not self._is_type_name(value):
                prefixed: list[CppNode] | None = self._macro_prefixed(scope)
                if prefixed is not None:
                    return prefixed
                macro: CppNode | None = self._macro_invocation(scope)
                if macro is not None:
                    return macro
        return self._simple_declaration(scope)

    def _macro_run(self, offset: int = 0) -> int:
        """
            Number of unknown all-caps identifiers in a row from an offset (macros used as specifiers), at most
            MACRO_RUN_LIMIT.

            Parameters
            ----------
            offset : int
                Offset from the current token.

            Returns
            ----------
            int
                The number of macro-like identifiers.
        """
        count: int = 0
        while (count < MACRO_RUN_LIMIT and self._kind(offset + count) == "identifier" and _all_caps(self._value(offset + count))
               and not self._is_type_name(self._value(offset + count))):
            count += 1
        return count

    def _macro_prefixed(self, scope: str) -> list[CppNode] | None:
        """
            Unknown all-caps macros in front of a declaration that starts with a keyword no specifier list reads
            (`FMT_EXPORT template <typename T> class c;`, `API namespace n {}`, `EXPORT using x = y;`; plan 37,
            HARDEN-26): each macro becomes a `macro_invocation` node without arguments, followed by the declaration.

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            list[CppNode] | None
                The macro nodes and the declaration, or None when the macros are not followed by such a keyword.

            Raises
            ----------
            ParseFailure
                The declaration after the macros cannot be parsed.
        """
        count: int = self._macro_run()
        if not count or self._kind(count) != "keyword" or self._value(count) not in MACRO_PREFIXED_KEYWORDS:
            return None
        if self._value(count) == "extern" and self._value(count + 1) != "template" and self._kind(count + 1) != "string":
            return None
        nodes: list[CppNode] = []
        for _ in range(count):
            token: CppToken = self._advance()
            nodes.append(CppNode("macro_invocation", token, token, (), name=token.text, body=None, semicolon=False))
        declaration: CppNode | list[CppNode] | None = self._declaration(scope)
        nodes.extend(declaration if isinstance(declaration, list) else [declaration] if declaration is not None else [])
        return nodes

    def _module_line(self) -> bool:
        """
            Whether `module` or `import` here starts a module declaration or an import ([module.unit], [module.import]).

            Returns
            ----------
            bool
                True for a module line.
        """
        following: str = self._value(1)
        return following in (";", ":", "<") or self._kind(1) in ("identifier", "string", "header_name")

    def _module(self, word: str, exported: bool = False, first: CppToken | None = None) -> CppNode:
        """
            A module declaration or an import, kept opaque up to its `;` (plan 24, CPP-16).

            Parameters
            ----------
            word : str
                `module` or `import`.
            exported : bool
                Whether `export` came before.
            first : CppToken | None
                The `export` token, when any.

            Returns
            ----------
            CppNode
                `module_declaration` or `import_declaration`.
        """
        start_token: CppToken = self._advance()
        start: int = self._position
        while not self._at_end() and self._value() != ";":
            self._advance()
        name: str = self._text(start, self._position)
        self._expect(";")
        kind: str = "module_declaration" if word == "module" else "import_declaration"
        return CppNode(kind, first or start_token, self._last, (), name=name, exported=exported)

    def _export(self, scope: str) -> CppNode | list[CppNode] | None:
        """
            `export` before a module declaration, an import, a block or a declaration.

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            CppNode | list[CppNode] | None
                The exported node(s).
        """
        first: CppToken = self._advance()
        if self._value() in ("module", "import") and self._kind() == "identifier":
            return self._module(self._value(), exported=True, first=first)
        if self._value() == "{":
            open_token: CppToken = self._advance()
            self._deeper()
            children: list[CppNode] = self._sequence(lambda: self._declaration(scope), closer=True)
            close_token: CppToken | None = self._close_scope(children, open_token)
            return CppNode("linkage_specification", first, self._last, children, language="export", braced=True, open=open_token, close=close_token)
        node: CppNode | list[CppNode] | None = self._declaration(scope)
        for item in (node if isinstance(node, list) else [node] if node is not None else []):
            item.fields["exported"] = True
        return node

    def _macro_invocation(self, scope: str) -> CppNode | None:
        """
            An unknown all-caps macro at namespace or class scope (plan 24, section 5.4): `NAME(...)` not followed by a
            declaration part (with its `;` when one follows), `NAME(...) {...}` (a test macro with a body), or `NAME`
            alone on its line. None when the name is used otherwise (a type, a declarator).

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            CppNode | None
                The `macro_invocation`, or None.
        """
        first: CppToken = self.significant[self._position]
        following: CppToken | None = self._token(1)
        if following is not None and following.value == "(":
            close: int = self._matching(self._position + 1)
            if close < 0:
                return None
            after: CppToken | None = self.significant[close + 1] if close + 1 < self._count else None
            if after is not None and (after.value in MACRO_DECLARATION_FOLLOW or (after.kind == "keyword" and after.value in FUNCTION_TAIL)):
                return None
            self._position = close + 1
            self._half = False
            self._last = self.significant[close]
            if after is not None and after.value == "{":
                body: CppNode = self._block()
                return CppNode("macro_invocation", first, self._last, (body,), name=first.text, body=body, semicolon=False)
            semicolon: bool = self._accept(";") is not None
            return CppNode("macro_invocation", first, self._last, (), name=first.text, body=None, semicolon=semicolon)
        if following is None or following.value == "}" or (following.line > first.end_line and following.value not in MACRO_DECLARATION_FOLLOW
                                                           and following.value not in (";", "*", "&", "&&", "{")):
            self._advance()
            return CppNode("macro_invocation", first, first, (), name=first.text, body=None, semicolon=False)
        if following.value == ";" and scope == "class":
            self._advance()
            self._advance()
            return CppNode("macro_invocation", first, self._last, (), name=first.text, body=None, semicolon=True)
        return None

    def _asm(self) -> CppNode:
        """
            An `asm(...)` declaration, opaque.

            Returns
            ----------
            CppNode
                An `expression_statement` with the field `asm`.
        """
        first: CppToken = self._advance()
        while self._kind() in ("keyword", "identifier") and self._value() in ("volatile", "inline", "goto", "__volatile__"):
            self._advance()
        if self._value() == "(":
            self._skip_balanced()
        self._expect(";")
        return CppNode("expression_statement", first, self._last, (), asm=True)

    def _namespace(self) -> CppNode:
        """
            A namespace definition (named, nested `a::b`, `inline`, unnamed) or a namespace alias.

            Returns
            ----------
            CppNode
                `namespace_definition`, or `alias_declaration` for `namespace a = b;`.
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        inline: bool = self._accept("inline") is not None
        self._expect("namespace")
        attributes: list[CppNode] = self._attributes()
        parts: list[str] = []
        while self._kind() == "identifier" or (self._value() == "inline" and parts):
            if self._accept("inline"):
                continue
            parts.append(self._advance().text)
            attributes.extend(self._attributes())
            if not self._accept("::"):
                break
        if self._value() == "=" and parts:
            self._advance()
            start: int = self._position
            self._name()
            target: str = self._text(start, self._position)
            self._expect(";")
            return CppNode("alias_declaration", first, self._last, attributes, name=parts[0], type=target, namespace_alias=True)
        open_token: CppToken = self._expect("{")
        self._deeper()
        children: list[CppNode] = self._sequence(lambda: self._declaration("namespace"), closer=True)
        close_token: CppToken | None = self._close_scope(children, open_token)
        return CppNode("namespace_definition", first, self._last, [*attributes, *children], name="::".join(parts),
                       inline=inline, unnamed=not parts, open=open_token, close=close_token)

    def _linkage(self, scope: str) -> CppNode:
        """
            `extern "C"` (or another language) before a block or one declaration.

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            CppNode
                `linkage_specification`.
        """
        first: CppToken = self._advance()
        language: str = self._advance().text.strip('"')
        if self._value() == "{":
            open_token: CppToken = self._advance()
            self._deeper()
            children: list[CppNode] = self._sequence(lambda: self._declaration(scope), closer=True)
            close_token: CppToken | None = self._close_scope(children, open_token)
            return CppNode("linkage_specification", first, self._last, children, language=language, braced=True, open=open_token, close=close_token)
        node: CppNode | list[CppNode] | None = self._declaration(scope)
        items: list[CppNode] = node if isinstance(node, list) else [node] if node is not None else []
        return CppNode("linkage_specification", first, self._last, items, language=language, braced=False)

    def _using(self) -> CppNode:
        """
            A using-directive, a using-declaration (`using enum` included) or an alias declaration.

            Returns
            ----------
            CppNode
                `using_directive`, `using_declaration` or `alias_declaration`.
        """
        first: CppToken = self._advance()
        if self._accept("namespace"):
            start: int = self._position
            self._name()
            name: str = self._text(start, self._position)
            attributes: list[CppNode] = self._attributes()
            self._expect(";")
            return CppNode("using_directive", first, self._last, attributes, name=name)
        if self._kind() == "identifier" and (self._value(1) == "=" or (self._value(1) == "[" and self._value(2) == "[")):
            name_token: CppToken = self._advance()
            attributes = self._attributes()
            self._expect("=")
            start = self._position
            specifiers: Specifiers = self._decl_specifiers("type")
            if not specifiers.has_type:
                raise ParseFailure("expected a type after '='")
            self._declarator(specifiers, "type", abstract=True)
            type_text: str = self._text(start, self._position)
            self._expect(";")
            return CppNode("alias_declaration", first, self._last, [*attributes, *specifiers.children], name=name_token.text, type=type_text,
                           name_token=name_token)
        enum: bool = self._accept("enum") is not None
        names: list[str] = []
        while True:
            self._accept("typename")
            start = self._position
            self._name()
            names.append(self._text(start, self._position))
            self._accept("...")
            if not self._accept(","):
                break
        self._expect(";")
        return CppNode("using_declaration", first, self._last, (), name=names[0], names=tuple(names), enum=enum)

    def _static_assert(self) -> CppNode:
        """
            `static_assert(condition[, message]);`.

            Returns
            ----------
            CppNode
                `static_assert`.
        """
        first: CppToken = self._advance()
        self._expect("(")
        self._deeper()
        condition: CppNode = self._assignment()
        children: list[CppNode] = [condition]
        if self._accept(","):
            children.append(self._assignment())
        self._expect(")")
        self._depth -= 1
        self._expect(";")
        return CppNode("static_assert", first, self._last, children, condition=condition)

    def _access_specifier(self) -> CppNode:
        """
            `public:`, `protected:` or `private:` in a class body.

            Returns
            ----------
            CppNode
                `access_specifier`.
        """
        first: CppToken = self._advance()
        section: str = self._advance().text if self._kind() == "identifier" else ""
        self._expect(":")
        if self._access and first.text in ACCESS_SPECIFIERS:
            self._access[-1] = first.text
        return CppNode("access_specifier", first, self._last, (), access=first.text if first.text in ACCESS_SPECIFIERS else "",
                       section=section or (first.text if first.text not in ACCESS_SPECIFIERS else ""))

    def _friend(self, scope: str) -> CppNode:
        """
            A friend declaration: `friend class X;`, `friend void f();`, a friend function definition.

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            CppNode
                `friend_declaration`.
        """
        first: CppToken = self._advance()
        if self._kind() == "identifier" and self._value(1) == ";":
            name_token: CppToken = self._advance()
            self._advance()
            return CppNode("friend_declaration", first, self._last, (), name=name_token.text)
        if self._value() in CLASS_KEYS and self._value(2) == ";":
            self._advance()
            name_token = self._advance()
            self._expect(";")
            return CppNode("friend_declaration", first, self._last, (), name=name_token.text)
        inner: CppNode | list[CppNode] | None = self._simple_declaration(scope, friend=True)
        items: list[CppNode] = inner if isinstance(inner, list) else [inner] if inner is not None else []
        name: str = items[0].name or "" if items else ""
        return CppNode("friend_declaration", first, self._last, items, name=name)

    def _concept(self) -> CppNode:
        """
            `concept Name = constraint;` (after its template header).

            Returns
            ----------
            CppNode
                `concept_definition`.
        """
        first: CppToken = self._advance()
        name_token: CppToken = self._advance()
        if name_token.kind != "identifier":
            raise ParseFailure("expected a concept name")
        attributes: list[CppNode] = self._attributes()
        self._expect("=")
        constraint: CppNode = self._assignment()
        self._expect(";")
        return CppNode("concept_definition", first, self._last, [*attributes, constraint], name=name_token.text, name_token=name_token)

    # -----------------------------------------------------------------
    # Templates
    # -----------------------------------------------------------------

    def _template(self, scope: str) -> CppNode:
        """
            A template declaration, an explicit specialisation, or an explicit instantiation (`template class X<int>;`,
            `extern template ...`).

            Parameters
            ----------
            scope : str
                The scope.

            Returns
            ----------
            CppNode
                `template_declaration` or `explicit_instantiation`.
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        extern: bool = self._accept("extern") is not None
        self._expect("template")
        if self._value() != "<":
            inner: CppNode | list[CppNode] | None = self._declaration(scope)
            items: list[CppNode] = inner if isinstance(inner, list) else [inner] if inner is not None else []
            return CppNode("explicit_instantiation", first, self._last, items, extern=extern)
        self._deeper()
        names: set[str] = set()
        self._local_types.append(names)
        try:
            parameters: list[CppNode] = self._template_parameters(names)
            header_end: CppToken = self._last  # type: ignore[assignment]
            children: list[CppNode] = list(parameters)
            if self._value() == "requires":
                children.append(self._requires_clause())
            declaration: CppNode | list[CppNode] | None = self._declaration(scope)
        finally:
            self._local_types.pop()
        self._depth -= 1
        items = declaration if isinstance(declaration, list) else [declaration] if declaration is not None else []
        for item in items:
            item.fields["template"] = True
            item.fields["specialisation"] = not parameters
        children.extend(items)
        return CppNode("template_declaration", first, self._last, children, parameters=tuple(parameters),
                       declaration=items[0] if items else None, specialisation=not parameters, header_end=header_end)

    def _template_parameters(self, names: set[str]) -> list[CppNode]:
        """
            A template parameter list, from `<` to its `>`.

            Parameters
            ----------
            names : set[str]
                Receives the names of the parameters (known types inside the template).

            Returns
            ----------
            list[CppNode]
                `template_parameter` nodes.
        """
        self._expect("<")
        nodes: list[CppNode] = []
        if self._value() in (">", ">>"):
            self._close_angle()
            return nodes
        while True:
            nodes.append(self._template_parameter(names))
            if self._accept(","):
                continue
            self._close_angle()
            return nodes

    def _template_parameter(self, names: set[str]) -> CppNode:
        """
            One template parameter: type (`typename T`), template (`template<class> class C`), constrained
            (`std::integral T`) or non-type (`int N`), with packs and default arguments.

            Parameters
            ----------
            names : set[str]
                Receives the parameter name.

            Returns
            ----------
            CppNode
                `template_parameter` (fields `name`, `kind`, `constraint`, `pack`, `default`).
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        children: list[CppNode] = []
        value: str = self._value()
        kind: str = "type"
        constraint: str = ""
        if value == "template":
            self._advance()
            inner: set[str] = set()
            self._local_types.append(inner)
            try:
                self._template_parameters(inner)
            finally:
                self._local_types.pop()
            if self._value() == "requires":
                children.append(self._requires_clause())
            if self._value() not in ("class", "typename"):
                raise ParseFailure("expected 'class' or 'typename' in a template template parameter")
            self._advance()
            kind = "template"
        elif value in ("typename", "class") and (self._kind(1) == "identifier" or self._value(1) in ("...", ",", ">", ">>", "=")):
            self._advance()
        elif self._kind() == "identifier" and not self._is_type_name(value) and (self._kind(1) == "identifier" or self._value(1) in ("::", "<", "...")) and self._constrained_ahead():
            start: int = self._position
            node, _, _ = self._name()
            children.append(node)
            constraint = self._text(start, self._position)
            kind = "constrained"
        else:
            specifiers: Specifiers = self._decl_specifiers("parameter")
            if not specifiers.has_type:
                raise ParseFailure("expected a template parameter")
            declarator: Declarator = self._declarator(specifiers, "parameter", abstract=True)
            children.extend(specifiers.children)
            default: bool = False
            if self._accept("="):
                children.append(self._assignment(no_gt=True))
                default = True
            if declarator.name:
                names.add(declarator.name)
            return CppNode("template_parameter", first, self._last, children, name=declarator.name, parameter_kind="non_type",
                           constraint="", pack=declarator.pack, default=default, type=specifiers.type_text)
        pack: bool = self._accept("...") is not None
        name: str = ""
        if self._kind() == "identifier":
            name = self._advance().text
            names.add(name)
        default = False
        if self._accept("="):
            default = True
            mark: tuple[int, bool, int, CppToken | None] = self._mark()
            try:
                argument: CppNode | None = self._type_argument()
                if self._value() not in (",", ">", ">>"):
                    raise ParseFailure("bad default template argument")
            except TooDeep:
                raise
            except ParseFailure:
                self._reset(mark)
                argument = self._assignment(no_gt=True)
            if argument is not None:
                children.append(argument)
        return CppNode("template_parameter", first, self._last, children, name=name, parameter_kind=kind, constraint=constraint, pack=pack, default=default)

    def _constrained_ahead(self) -> bool:
        """
            Whether a type constraint (`Concept T`, `ns::Concept<U> T`, `Concept... Ts`) starts here.

            Returns
            ----------
            bool
                True for a constrained parameter.
        """
        mark: tuple[int, bool, int, CppToken | None] = self._mark()
        try:
            self._name()
            self._accept("...")
            return self._kind() == "identifier" or self._value() in (",", ">", ">>", "=")
        except ParseFailure:
            return False
        finally:
            self._reset(mark)

    def _requires_clause(self) -> CppNode:
        """
            `requires` and its constraint expression.

            Returns
            ----------
            CppNode
                `requires_clause`.
        """
        first: CppToken = self._expect("requires")
        constraint: CppNode = self._binary(LOWEST_BINARY, no_gt=False, constraint=True)
        return CppNode("requires_clause", first, self._last, (constraint,), expression=False)

    # -----------------------------------------------------------------
    # Simple declarations
    # -----------------------------------------------------------------

    def _decl_specifiers(self, scope: str) -> Specifiers:
        """
            Declaration specifiers: storage and function specifiers, cv-qualifiers, type specifiers (keywords, names,
            `decltype`, elaborated and defined classes and enums), attributes and macro specifiers.

            Parameters
            ----------
            scope : str
                `file`, `namespace`, `class`, `block`, `parameter` or `type`.

            Returns
            ----------
            Specifiers
                What was read.
        """
        result: Specifiers = Specifiers()
        while True:
            value: str = self._value()
            kind: str = self._kind()
            if self._at_attribute():
                result.children.extend(self._attributes())
                continue
            if kind == "keyword":
                if value in SPECIFIERS:
                    result.words.add(self._advance().text)
                    if value == "explicit" and self._value() == "(":
                        self._skip_balanced()
                    continue
                if value in CV_QUALIFIERS:
                    result.words.add(value)
                    result.type_parts.append(self._advance().text)
                    continue
                if value == "auto" and result.has_type and not result.known:
                    result.type_parts.append(self._advance().text)
                    result.known = True
                    continue
                if value in BUILTIN_TYPES and not (result.has_type and not result.known):
                    result.type_parts.append(self._advance().text)
                    result.has_type = True
                    result.known = True
                    continue
                if value == "decltype" and not result.has_type:
                    start: int = self._position
                    node, _, _ = self._name()
                    if node.kind != "identifier":
                        result.type_node = node
                    result.type_parts.append(self._text(start, self._position))
                    result.has_type = True
                    result.known = True
                    continue
                if value == "typename" and not result.has_type:
                    self._advance()
                    start = self._position
                    node, _, _ = self._name()
                    result.type_node = node
                    result.children.append(node)
                    result.type_parts.append(self._text(start, self._position))
                    result.has_type = True
                    result.known = True
                    continue
                if value in CLASS_KEYS and not result.has_type:
                    self._class_specifier(result, scope)
                    continue
                if value == "enum" and not result.has_type:
                    self._enum_specifier(result)
                    continue
                break
            if kind == "identifier":
                if scope != "type" and self._macro_specifier_ahead(result.has_type):
                    token: CppToken = self._advance()
                    result.children.append(CppNode("macro_specifier", token, token, (), name=token.text))
                    continue
                if result.has_type:
                    break
                if scope == "class" and self._classes and value == self._classes[-1] and self._value(1) == "(":
                    break
                mark: tuple[int, bool, int, CppToken | None] = self._mark()
                start = self._position
                node, components, _ = self._name()
                following: str = self._value()
                if components[-1].startswith("~") or components[-1].startswith("operator"):
                    self._reset(mark)
                    break
                if len(components) >= 2 and components[-1] == components[-2] and following == "(":
                    self._reset(mark)
                    break
                if (following == "(" and scope in ("file", "namespace", "class") and not self._is_type_name(components[-1])
                        and node.kind != "template_id"):
                    self._reset(mark)
                    break
                result.type_node = node
                result.children.append(node)
                result.type_parts.append(self._text(start, self._position + (1 if self._half else 0)))
                result.has_type = True
                result.known = self._is_type_name(components[-1]) or node.kind == "template_id"
                continue
            if value == "::" and not result.has_type:
                start = self._position
                node, components, _ = self._name()
                if components and (components[-1].startswith("~") or components[-1].startswith("operator")) or (self._value() == "(" and scope in ("file", "namespace", "class")):
                    self._reset((start, False, self._depth, self._last))
                    break
                result.type_node = node
                result.children.append(node)
                result.type_parts.append(self._text(start, self._position))
                result.has_type = True
                result.known = True
                continue
            break
        return result

    def _macro_specifier_ahead(self, has_type: bool) -> bool:
        """
            Whether the identifier here is an unknown all-caps macro used as a specifier (`API void f();`,
            `int WINAPI main(...)`, `EXPORT Foo* make();`, `NORETURN API void f();`): what follows it, or what follows
            the run of macros it starts, still forms a declaration.

            Parameters
            ----------
            has_type : bool
                Whether a type was read before it (`int WINAPI f(...)`).

            Returns
            ----------
            bool
                True for a macro specifier.
        """
        value: str = self._value()
        if not _all_caps(value) or self._is_type_name(value):
            return False
        if self._specifier_follows(1, has_type):
            return True
        count: int = self._macro_run()
        return count > 1 and self._specifier_follows(count, has_type)

    def _specifier_follows(self, offset: int, has_type: bool) -> bool:
        """
            Whether the tokens from an offset continue a declaration after a macro specifier: a type keyword, a class
            key, a specifier, or a name followed by a declarator. `_macro_specifier_ahead` also tries it after a run of
            macros (`FMT_NORETURN FMT_API void f();`, plan 37 HARDEN-26).

            Parameters
            ----------
            offset : int
                Offset of the token after the macro(s).
            has_type : bool
                Whether a type was read before the macro.

            Returns
            ----------
            bool
                True when a declaration follows.
        """
        following: CppToken | None = self._token(offset)
        if following is None:
            return False
        if following.kind == "keyword":
            return following.value in BUILTIN_TYPES or following.value in CLASS_KEYS or following.value in SPECIFIERS or following.value in ("enum", "typename")
        if following.kind != "identifier":
            return False
        after: str = self._value(offset + 1)
        return after in ("*", "&", "&&", "::", "<") or self._kind(offset + 1) == "identifier" or (has_type and after == "(")

    def _class_specifier(self, result: Specifiers, scope: str) -> None:
        """
            A class key and what follows: a class definition, or an elaborated type specifier.

            Parameters
            ----------
            result : Specifiers
                Specifiers being read (receives the type and the definition).
            scope : str
                The scope.

            Returns
            ----------
            None
                Nothing.
        """
        first: CppToken = self._advance()
        key: str = first.text
        children: list[CppNode] = self._attributes()
        while self._kind() == "identifier" and _all_caps(self._value()) and not self._is_type_name(self._value()) and self._kind(1) == "identifier":
            token = self._advance()
            children.append(CppNode("macro_specifier", token, token, (), name=token.text))
            children.extend(self._attributes())
        name: str = ""
        qualified: str = ""
        name_token: CppToken | None = None
        if self._kind() == "identifier" or self._value() == "::":
            start: int = self._position
            node, components, name_token = self._name(template_head=True)
            qualified = self._text(start, self._position + (1 if self._half else 0))
            name = components[-1]
            children.extend(node.children)
        children.extend(self._attributes())
        final: bool = False
        if self._value() == "final" and self._value(1) in ("{", ":"):
            self._advance()
            final = True
        if self._value() == ":" or self._value() == "{":
            bases: list[CppNode] = self._base_clause() if self._value() == ":" else []
            if self._value() != "{":
                raise ParseFailure("expected '{' after the base classes")
            open_token: CppToken = self._advance()
            self._deeper()
            self._classes.append(name)
            self._access.append("private" if key == "class" else "public")
            try:
                members: list[CppNode] = self._sequence(lambda: self._member(), closer=True)
            finally:
                self._classes.pop()
                self._access.pop()
            close_token: CppToken | None = self._close_scope(members, open_token)
            definition: CppNode = CppNode("class_definition", first, self._last, [*children, *bases, *members], key=key, name=name,
                                          qualified_name=qualified, final=final, bases=tuple(base.fields["name"] for base in bases),
                                          open=open_token, close=close_token, name_token=name_token, template=False)
            result.definition = definition
            result.children.append(definition)
            result.type_parts.append(f"{key} {qualified}".strip())
        else:
            if not name:
                raise ParseFailure(f"expected a name after '{key}'")
            result.elaborated = key
            result.type_parts.append(f"{key} {qualified}")
            result.children.extend(children)
            result.type_node = CppNode("identifier", name_token, name_token, (), name=qualified)
        result.has_type = True
        result.known = True

    def _member(self) -> CppNode | list[CppNode] | None:
        """
            One member of a class body; the current access is recorded in the field `access` of each node.

            Returns
            ----------
            CppNode | list[CppNode] | None
                The member node(s).
        """
        result: CppNode | list[CppNode] | None = self._declaration("class")
        access: str = self._access[-1] if self._access else "public"
        for node in (result if isinstance(result, list) else [result] if result is not None else []):
            if node.kind != "access_specifier":
                node.fields.setdefault("access", access)
        return result

    def _base_clause(self) -> list[CppNode]:
        """
            `: public A, virtual protected B<T>...`.

            Returns
            ----------
            list[CppNode]
                `base_specifier` nodes (fields `name`, `access`, `virtual`, `pack`).
        """
        self._expect(":")
        bases: list[CppNode] = []
        while True:
            first: CppToken = self._token()  # type: ignore[assignment]
            children: list[CppNode] = self._attributes()
            access: str = ""
            virtual: bool = False
            while self._value() in ACCESS_SPECIFIERS or self._value() == "virtual":
                word: str = self._advance().text
                if word == "virtual":
                    virtual = True
                else:
                    access = word
            start: int = self._position
            node, components, _ = self._name(template_head=True)
            name: str = self._text(start, self._position + (1 if self._half else 0))
            pack: bool = self._accept("...") is not None
            bases.append(CppNode("base_specifier", first, self._last, [*children, node], name=name, simple_name=components[-1],
                                 access=access, virtual=virtual, pack=pack))
            if not self._accept(","):
                return bases

    def _enum_specifier(self, result: Specifiers) -> None:
        """
            `enum`, `enum class` or `enum struct`: a definition, an opaque declaration, or an elaborated type.

            Parameters
            ----------
            result : Specifiers
                Specifiers being read.

            Returns
            ----------
            None
                Nothing.
        """
        first: CppToken = self._advance()
        scoped: bool = False
        if self._value() in ("class", "struct"):
            self._advance()
            scoped = True
        children: list[CppNode] = self._attributes()
        name: str = ""
        name_token: CppToken | None = None
        if self._kind() == "identifier" or self._value() == "::":
            start: int = self._position
            _, components, name_token = self._name()
            name = self._text(start, self._position)
        underlying: str = ""
        if self._value() == ":":
            self._advance()
            start = self._position
            specifiers: Specifiers = self._decl_specifiers("type")
            if not specifiers.has_type:
                raise ParseFailure("expected the underlying type of the enumeration")
            underlying = self._text(start, self._position)
        if self._value() == "{":
            open_token: CppToken = self._advance()
            self._deeper()
            while self._value() != "}":
                children.append(self._enumerator())
                if not self._accept(","):
                    break
            close_token: CppToken = self._expect("}")
            self._depth -= 1
            definition: CppNode = CppNode("enum_definition", first, close_token, children, name=name, scoped=scoped, underlying=underlying,
                                          opaque=False, open=open_token, close=close_token, name_token=name_token)
            result.definition = definition
            result.children.append(definition)
        elif underlying or scoped:
            definition = CppNode("enum_definition", first, self._last, children, name=name, scoped=scoped, underlying=underlying,
                                 opaque=True, name_token=name_token)
            result.definition = definition
            result.children.append(definition)
        else:
            if not name:
                raise ParseFailure("expected a name after 'enum'")
            result.elaborated = "enum"
            result.children.extend(children)
        result.type_parts.append(f"enum {name}".strip())
        result.has_type = True
        result.known = True

    def _enumerator(self) -> CppNode:
        """
            One enumerator with its optional value.

            Returns
            ----------
            CppNode
                `enumerator` (fields `name`, `value`).
        """
        first: CppToken = self._advance()
        if first.kind != "identifier":
            raise ParseFailure(f"expected an enumerator, found '{first.text}'")
        children: list[CppNode] = self._attributes()
        value: CppNode | None = None
        if self._accept("="):
            value = self._assignment()
            children.append(value)
        return CppNode("enumerator", first, self._last, children, name=first.text, value=value, name_token=first)

    def _simple_declaration(self, scope: str, friend: bool = False) -> CppNode | list[CppNode] | None:
        """
            A simple declaration: variables, functions (declared or defined), typedefs, class and enum definitions with
            or without declarators, forward declarations.

            Parameters
            ----------
            scope : str
                `file`, `namespace`, `class` or `block`.
            friend : bool
                Whether `friend` came before.

            Returns
            ----------
            CppNode | list[CppNode] | None
                The node(s).
        """
        first: CppToken | None = self._token()
        if first is None:
            raise ParseFailure("unexpected end of file")
        specifiers: Specifiers = self._decl_specifiers(scope)
        if specifiers.definition is not None and self._at_end():
            return specifiers.definition
        if self._value() == ";" and (specifiers.definition is not None or specifiers.elaborated):
            semicolon: CppToken = self._advance()
            if specifiers.definition is not None:
                definition: CppNode = specifiers.definition
                definition.last = semicolon
                definition.first = first
                definition.fields["specifiers"] = frozenset(specifiers.words)
                others: list[CppNode] = [child for child in specifiers.children if child is not definition]
                for child in others:
                    definition.children.insert(0, child)
                    child.parent = definition
                definition.children.sort(key=lambda node: node.start_offset)
                return definition
            node: CppNode = specifiers.type_node or CppNode("identifier", first, first, ())
            kind: str = "class_declaration" if specifiers.elaborated in CLASS_KEYS else "enum_definition"
            fields: dict[str, Any] = {"key": specifiers.elaborated, "name": (node.name or "").split("::")[-1], "qualified_name": node.name or ""}
            if kind == "enum_definition":
                fields.update(scoped=False, underlying="", opaque=True)
            return CppNode(kind, first, semicolon, specifiers.children, **fields)
        if not specifiers.has_type and not specifiers.words and not specifiers.children:
            if not self._declarator_start():
                raise ParseFailure(f"unexpected '{self._value() or 'end of file'}'")
        declarators: list[CppNode] = []
        position_check: int = self._position
        while True:
            declarator: Declarator = self._declarator(specifiers, scope, abstract=scope == "class" and self._value() == ":")
            if declarator.function and not declarators and not declarator.parenthesised:
                return self._function(first, specifiers, declarator, scope, friend)
            if not declarator.name and not declarator.bindings and not (scope == "class" and self._value() == ":"):
                raise ParseFailure(f"expected a declarator, found '{self._value() or 'end of file'}'")
            declarators.append(self._finish_declarator(declarator, scope))
            if self._accept(","):
                continue
            self._expect(";")
            break
        if self._position == position_check:
            raise ParseFailure("empty declaration")
        if "typedef" in specifiers.words:
            kind = "typedef"
        elif scope == "class":
            kind = "field_declaration"
        else:
            kind = "variable_declaration"
        return CppNode(kind, first, self._last, [*specifiers.children, *declarators], type=specifiers.type_text,
                       specifiers=frozenset(specifiers.words), storage=frozenset(specifiers.words & STORAGE_CLASSES), scope=scope, names=tuple(node.fields["name"] for node in declarators),
                       name=declarators[0].fields["name"] if declarators else "", known_type=specifiers.known)

    def _declarator_start(self) -> bool:
        """
            Whether a declarator without a type may start here (constructors, destructors, conversion functions).

            Returns
            ----------
            bool
                True when a declarator starts.
        """
        value: str = self._value()
        return value in ("~", "operator", "::") or self._kind() == "identifier"

    def _finish_declarator(self, declarator: Declarator, scope: str) -> CppNode:
        """
            The bit-field width and the initialiser of a declarator, then its node.

            Parameters
            ----------
            declarator : Declarator
                The declarator.
            scope : str
                The scope.

            Returns
            ----------
            CppNode
                `declarator` (fields `name`, `pointer`, `array`, `bitfield`, `bindings`, `initializer`...).
        """
        children: list[CppNode] = list(declarator.children)
        first: CppToken | None = declarator.first or self._token()
        bitfield: bool = False
        if scope == "class" and self._value() == ":":
            self._advance()
            children.append(self._conditional())
            bitfield = True
        initializer: CppNode | None = self._initializer()
        if initializer is not None:
            children.append(initializer)
        return CppNode("declarator", first, self._last, children, name=declarator.name, qualified_name=declarator.qualified,
                       pointer=declarator.pointer, reference="&" in declarator.pointer, array=declarator.array, bitfield=bitfield,
                       bindings=tuple(declarator.bindings), pack=declarator.pack, initializer=initializer, name_token=declarator.name_token,
                       function_pointer=declarator.parenthesised and declarator.function)

    def _initializer(self) -> CppNode | None:
        """
            `= value`, `= {...}`, `{...}` or `(...)` after a declarator.

            Returns
            ----------
            CppNode | None
                `initializer` (field `style`: `=`, `{}`, `()`), or None.
        """
        first: CppToken | None = self._token()
        if self._value() == "=":
            self._advance()
            value: CppNode = self._braced_init() if self._value() == "{" else self._assignment()
            return CppNode("initializer", first, self._last, (value,), style="=", value=value)
        if self._value() == "{":
            value = self._braced_init()
            return CppNode("initializer", first, self._last, (value,), style="{}", value=value)
        if self._value() == "(":
            arguments: list[CppNode] = self._call_arguments()
            return CppNode("initializer", first, self._last, arguments, style="()", value=None)
        return None

    def _declarator(self, specifiers: Specifiers, scope: str, abstract: bool = False) -> Declarator:
        """
            A declarator: pointer operators, a name (or none when abstract), a parenthesised declarator, structured
            bindings, array and parameter-list suffixes, function qualifiers and a trailing return type.

            Parameters
            ----------
            specifiers : Specifiers
                The specifiers before it.
            scope : str
                The scope (`parameter` and `type` allow abstract declarators).
            abstract : bool
                Whether the name may be absent.

            Returns
            ----------
            Declarator
                What was read.
        """
        result: Declarator = Declarator(first=self._token())
        pointer: list[str] = []
        while True:
            value: str = self._value()
            if value in ("*", "&", "&&", "^"):
                pointer.append(self._advance().text)
                while self._value() in CV_QUALIFIERS or self._value() in ("__restrict", "__restrict__", "restrict"):
                    pointer.append(" " + self._advance().text)
                result.children.extend(self._attributes())
                continue
            if self._kind() == "identifier" and self._member_pointer_ahead():
                while self._value() != "*":
                    self._advance()
                pointer.append(self._advance().text)
                continue
            break
        result.pointer = "".join(pointer)
        value = self._value()
        if value == "(" and self._parenthesised_declarator_ahead(abstract):
            self._advance()
            self._deeper()
            inner: Declarator = self._declarator(specifiers, scope, abstract=True)
            self._expect(")")
            self._depth -= 1
            result.name, result.qualified, result.name_token = inner.name, inner.qualified, inner.name_token
            result.qualifiers = inner.qualifiers
            result.children.extend(inner.children)
            result.pointer += inner.pointer
            result.parenthesised = True
        elif value == "...":
            self._advance()
            result.pack = True
            if self._kind() == "identifier":
                token: CppToken = self._advance()
                result.name = result.qualified = token.text
                result.name_token = token
        elif value == "[" and self._value(1) != "[" and "auto" in specifiers.type_parts and scope not in ("type", "parameter"):
            self._advance()
            while True:
                token = self._advance()
                if token.kind != "identifier":
                    raise ParseFailure("expected a name in a structured binding")
                result.bindings.append(token.text)
                if not self._accept(","):
                    break
            self._expect("]")
            result.name = ""
        elif value in ("~", "operator", "::") or self._kind() == "identifier":
            start: int = self._position
            node, components, name_token = self._name()
            result.name = components[-1]
            result.qualified = self._text(start, self._position + (1 if self._half else 0))
            result.qualifiers = components[:-1]
            result.name_token = name_token
            result.children.append(node)
        elif not abstract:
            raise ParseFailure(f"expected a declarator name, found '{value or 'end of file'}'")
        result.children.extend(self._attributes())
        while True:
            value = self._value()
            if value == "[" and self._value(1) != "[":
                self._skip_balanced()
                result.array = True
                result.children.extend(self._attributes())
                continue
            if value == "(":
                if not self._parameters_ahead(result, scope, abstract):
                    break
                self._parameter_clause(result)
                if result.parenthesised:
                    result.function = True
                    break
                result.function = True
                continue
            break
        result.last = self._last
        return result

    def _member_pointer_ahead(self) -> bool:
        """
            Whether a pointer to member (`C::*`, `ns::C<T>::*`) starts here.

            Returns
            ----------
            bool
                True for a pointer to member.
        """
        position: int = self._position
        while position + 1 < self._count:
            token: CppToken = self.significant[position]
            following: str = self.significant[position + 1].value
            if token.kind != "identifier" or following != "::":
                return False
            if position + 2 < self._count and self.significant[position + 2].value == "*":
                return True
            position += 2
        return False

    def _parenthesised_declarator_ahead(self, abstract: bool) -> bool:
        """
            Whether `(` starts a parenthesised declarator (`(*fp)`, `(&a)`, `(C::*pm)`) rather than parameters.

            Parameters
            ----------
            abstract : bool
                Whether the declarator may be abstract.

            Returns
            ----------
            bool
                True for a parenthesised declarator.
        """
        following: str = self._value(1)
        if following in ("*", "&", "&&", "^"):
            return True
        if self._kind(1) == "identifier" and self._value(2) == "::":
            position: int = self._position + 1
            while position + 1 < self._count and self.significant[position].kind == "identifier" and self.significant[position + 1].value == "::":
                position += 2
            return position < self._count and self.significant[position].value == "*"
        return False

    def _parameters_ahead(self, declarator: Declarator, scope: str, abstract: bool) -> bool:
        """
            Whether the `(` after a declarator name is a parameter list (a function) rather than an initialiser.

            Parameters
            ----------
            declarator : Declarator
                The declarator read so far.
            scope : str
                The scope.
            abstract : bool
                Whether the declarator is abstract.

            Returns
            ----------
            bool
                True for a parameter list.
        """
        if abstract or declarator.parenthesised or scope in ("class", "parameter", "type"):
            return True
        close: int = self._matching(self._position)
        if close < 0:
            return True
        if close == self._position + 1:
            return True
        following: CppToken | None = self.significant[close + 1] if close + 1 < self._count else None
        if following is not None and (following.value in FUNCTION_TAIL or (following.value == "[" and close + 2 < self._count and self.significant[close + 2].value == "[")):
            return True
        if following is not None and following.value == "=" and close + 2 < self._count and self.significant[close + 2].value in ("0", "default", "delete"):
            return True
        mark: tuple[int, bool, int, CppToken | None] = self._mark()
        try:
            self._parameter_list(strict=True)
            return True
        except TooDeep:
            raise
        except ParseFailure:
            return False
        finally:
            self._reset(mark)

    def _parameter_clause(self, declarator: Declarator) -> None:
        """
            A parameter list and the function qualifiers after it: cv, ref-qualifier, `noexcept`, `throw()`,
            attributes, trailing return type.

            Parameters
            ----------
            declarator : Declarator
                Receives the parameters and the qualifiers.

            Returns
            ----------
            None
                Nothing.
        """
        parameters, void, variadic = self._parameter_list(strict=False)
        declarator.parameters = parameters
        declarator.void_parameter = void
        declarator.variadic = variadic
        while True:
            value: str = self._value()
            if value in CV_QUALIFIERS or value in ("&", "&&"):
                declarator.function_qualifiers.add(self._advance().text)
                continue
            if value == "noexcept":
                self._advance()
                declarator.function_qualifiers.add("noexcept")
                if self._value() == "(":
                    self._skip_balanced()
                continue
            if value == "throw" and self._value(1) == "(":
                self._advance()
                self._skip_balanced()
                declarator.function_qualifiers.add("throw")
                continue
            if self._at_attribute():
                declarator.children.extend(self._attributes())
                continue
            break
        if self._value() == "->":
            self._advance()
            start: int = self._position
            specifiers: Specifiers = self._decl_specifiers("type")
            if not specifiers.has_type:
                raise ParseFailure("expected a trailing return type")
            self._declarator(specifiers, "type", abstract=True)
            declarator.trailing_return = self._text(start, self._position + (1 if self._half else 0))

    def _parameter_list(self, strict: bool) -> tuple[list[CppNode], bool, bool]:
        """
            `(parameters)`.

            Parameters
            ----------
            strict : bool
                Whether only clear parameter declarations are accepted (the ambiguity test of `_parameters_ahead`).

            Returns
            ----------
            tuple[list[CppNode], bool, bool]
                The parameters, whether the list is `(void)`, whether it ends with C varargs.
        """
        self._expect("(")
        self._deeper()
        parameters: list[CppNode] = []
        void: bool = False
        variadic: bool = False
        if self._value() == "void" and self._value(1) == ")":
            self._advance()
            void = True
        while self._value() != ")":
            if self._value() == "...":
                self._advance()
                variadic = True
                break
            parameters.append(self._parameter(strict))
            if self._value() == "...":
                self._advance()
                variadic = True
                break
            if not self._accept(","):
                break
        self._expect(")")
        self._depth -= 1
        return parameters, void, variadic

    def _parameter(self, strict: bool) -> CppNode:
        """
            One parameter declaration with its optional default argument.

            Parameters
            ----------
            strict : bool
                Whether a lone unknown name is refused (it is an expression in an initialiser).

            Returns
            ----------
            CppNode
                `parameter` (fields `name`, `type`, `pack`, `default`, `pointer`).
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        specifiers: Specifiers = self._decl_specifiers("parameter")
        if not specifiers.has_type:
            raise ParseFailure(f"expected a parameter, found '{self._value() or 'end of file'}'")
        if strict and not specifiers.known and not (self._kind() == "identifier" or self._value() in ("*", "&", "&&", "...")):
            raise ParseFailure("not a parameter declaration")
        if strict and not specifiers.known and self._value() in ("*", "&", "&&") and self._kind(1) != "identifier" and self._value(1) not in (")", ",", "*", "&", "const"):
            raise ParseFailure("not a parameter declaration")
        declarator: Declarator = self._declarator(specifiers, "parameter", abstract=True)
        children: list[CppNode] = [*specifiers.children, *declarator.children]
        default: CppNode | None = None
        if self._accept("="):
            default = self._braced_init() if self._value() == "{" else self._assignment()
            children.append(default)
        return CppNode("parameter", first, self._last, children, name=declarator.name, type=specifiers.type_text, pointer=declarator.pointer,
                       pack=declarator.pack, default=default is not None, specifiers=frozenset(specifiers.words), name_token=declarator.name_token,
                       array=declarator.array, function=declarator.function)

    def _function(self, first: CppToken, specifiers: Specifiers, declarator: Declarator, scope: str, friend: bool) -> CppNode:
        """
            The rest of a function: virt-specifiers, `= 0`, `= default`, `= delete`, constructor initialisers, body or
            function-try-block, or `;`.

            Parameters
            ----------
            first : CppToken
                First token of the declaration.
            specifiers : Specifiers
                Its specifiers.
            declarator : Declarator
                Its function declarator.
            scope : str
                The scope.
            friend : bool
                Whether `friend` came before.

            Returns
            ----------
            CppNode
                `function_definition` or `function_declaration`.
        """
        children: list[CppNode] = [*specifiers.children, *declarator.children, *declarator.parameters]
        virt: set[str] = set()
        while self._kind() == "identifier" and self._value() in ("override", "final"):
            virt.add(self._advance().text)
        children.extend(self._attributes())
        if self._value() == "requires":
            children.append(self._requires_clause())
        pure: bool = False
        defaulted: bool = False
        deleted: bool = False
        body: CppNode | None = None
        catches: list[CppNode] = []
        if self._accept("="):
            value: str = self._value()
            if value == "0":
                pure = True
            elif value == "default":
                defaulted = True
            elif value == "delete":
                deleted = True
            else:
                raise ParseFailure(f"unexpected '= {value}' after a function declarator")
            self._advance()
            self._expect(";")
        elif self._value() == ";":
            self._advance()
        else:
            try_block: bool = self._accept("try") is not None
            if self._value() == ":":
                children.extend(self._member_initializers())
            if self._value() != "{":
                raise ParseFailure(f"expected a function body, found '{self._value() or 'end of file'}'")
            body = self._block(context="function_body")
            children.append(body)
            if try_block:
                while self._value() == "catch":
                    catch: CppNode = self._catch()
                    catches.append(catch)
                    children.append(catch)
        name: str = declarator.name
        member_of: str = ""
        role: str = "free"
        class_name: str = self._classes[-1] if self._classes and scope == "class" else ""
        if name.startswith("operator\"\""):
            role = "literal_operator"
        elif name.startswith("operator "):
            role = "conversion" if name not in ("operator new", "operator delete", "operator new[]", "operator delete[]", "operator co_await") else "operator"
        elif name.startswith("operator"):
            role = "operator"
        elif name.startswith("~"):
            role = "destructor"
        elif class_name and name == class_name:
            role = "constructor"
        elif declarator.qualifiers and name == declarator.qualifiers[-1].split("<")[0]:
            role = "constructor"
        elif class_name:
            role = "method"
        elif declarator.qualifiers and self._is_type_name(declarator.qualifiers[-1].split("<")[0]):
            role = "method"
        if class_name:
            member_of = class_name
        elif declarator.qualifiers and (role != "free"):
            member_of = declarator.qualifiers[-1]
        if friend:
            member_of = ""
            role = "free" if role == "method" else role
        children.sort(key=lambda node: node.start_offset)
        kind: str = "function_definition" if body is not None else "function_declaration"
        return CppNode(kind, first, self._last, children, name=name, qualified_name=declarator.qualified, role=role,
                       member_of=member_of, return_type=specifiers.type_text, specifiers=frozenset(specifiers.words),
                       storage=frozenset(specifiers.words & STORAGE_CLASSES),
                       virtual="virtual" in specifiers.words, override="override" in virt, final="final" in virt, pure=pure,
                       default=defaulted, delete=deleted, const="const" in declarator.function_qualifiers,
                       noexcept="noexcept" in declarator.function_qualifiers, ref_qualifier="&&" if "&&" in declarator.function_qualifiers else
                       "&" if "&" in declarator.function_qualifiers else "", trailing_return=declarator.trailing_return,
                       static="static" in specifiers.words, inline="inline" in specifiers.words, explicit="explicit" in specifiers.words,
                       constexpr="constexpr" in specifiers.words or "consteval" in specifiers.words, friend=friend, template=False,
                       parameters=tuple(declarator.parameters), void_parameter=declarator.void_parameter, variadic=declarator.variadic,
                       body=body, catches=tuple(catches), name_token=declarator.name_token, scope=scope, pointer=declarator.pointer)

    def _member_initializers(self) -> list[CppNode]:
        """
            `: a(x), b{y}, Base<T>(z)...` of a constructor.

            Returns
            ----------
            list[CppNode]
                `member_initializer` nodes (field `name`).
        """
        self._expect(":")
        nodes: list[CppNode] = []
        while True:
            first: CppToken = self._token()  # type: ignore[assignment]
            start: int = self._position
            name_node, components, _ = self._name()
            name: str = self._text(start, self._position + (1 if self._half else 0))
            if self._value() == "(":
                arguments: list[CppNode] = self._call_arguments()
                style: str = "()"
            elif self._value() == "{":
                arguments = [self._braced_init()]
                style = "{}"
            else:
                raise ParseFailure(f"expected '(' or '{{' after the member initialiser '{name}'")
            self._accept("...")
            nodes.append(CppNode("member_initializer", first, self._last, [name_node, *arguments], name=name, simple_name=components[-1],
                                 style=style, arguments=tuple(arguments)))
            if not self._accept(","):
                return nodes

    # -----------------------------------------------------------------
    # Statements
    # -----------------------------------------------------------------

    def _close_scope(self, children: list[CppNode], open_token: CppToken) -> CppToken | None:
        """
            The `}` that closes a scope; when the file ends first, an error node is added to the children and the scope
            ends at the last token (truncated files keep what they hold).

            Parameters
            ----------
            children : list[CppNode]
                Children of the scope (receives the error node).
            open_token : CppToken
                The `{` of the scope.

            Returns
            ----------
            CppToken | None
                The `}`, or None when the file ends first.
        """
        close_token: CppToken | None = self._accept("}")
        self._depth -= 1
        if close_token is None:
            last: CppToken = self._last or open_token
            children.append(CppNode("error", last, last, (), reason="the file ends before '}'"))
        return close_token

    def _block(self, context: str = "") -> CppNode:
        """
            `{ statements }`. A block the file ends inside is closed at the end of the file, with an error node.

            Parameters
            ----------
            context : str
                `function_body` or `lambda_body` for a body, else "".

            Returns
            ----------
            CppNode
                `block` (fields `open`, `close`).
        """
        open_token: CppToken = self._expect("{")
        self._deeper()
        statements: list[CppNode] = self._sequence(self._statement, closer=True)
        close_token: CppToken | None = self._close_scope(statements, open_token)
        return CppNode("block", open_token, self._last, statements, open=open_token, close=close_token, context=context)

    def _statement(self) -> CppNode | list[CppNode] | None:
        """
            One statement of a block.

            Returns
            ----------
            CppNode | list[CppNode] | None
                The statement node(s).
        """
        value: str = self._value()
        kind: str = self._kind()
        if value == "{":
            return self._block()
        if value == ";":
            token: CppToken = self._advance()
            return CppNode("expression_statement", token, token, (), empty=True)
        if self._at_attribute() and value == "[":
            attributes: list[CppNode] = self._attributes()
            statement: CppNode | list[CppNode] | None = self._statement()
            items: list[CppNode] = statement if isinstance(statement, list) else [statement] if statement is not None else []
            if items:
                for attribute in attributes:
                    attribute.parent = items[0]
                items[0].children[0:0] = attributes
                items[0].first = attributes[0].first if attributes else items[0].first
                return items
            return attributes
        if kind == "keyword":
            handler: Callable[[], CppNode] | None = {
                "if": self._if, "for": self._for, "while": self._while, "do": self._do, "switch": self._switch,
                "case": self._case, "break": self._jump, "continue": self._jump, "return": self._return,
                "co_return": self._return, "goto": self._goto, "try": self._try,
            }.get(value)
            if handler is not None:
                return handler()
            if value == "default" and self._value(1) == ":":
                first: CppToken = self._advance()
                self._advance()
                return CppNode("default", first, self._last, ())
            if value in ("using", "static_assert", "namespace", "template", "typedef", "asm") or (value in CLASS_KEYS | {"enum"}):
                return self._declaration("block")
        if kind == "identifier" and self._value(1) == ":" and value not in ("default",):
            first = self._advance()
            self._advance()
            return CppNode("label", first, self._last, (), name=first.text)
        return self._declaration_or_expression()

    def _declaration_or_expression(self) -> CppNode | list[CppNode] | None:
        """
            A declaration statement or an expression statement ([stmt.ambig], plan 24 section 5.4).

            Returns
            ----------
            CppNode | list[CppNode] | None
                The statement.
        """
        if self._starts_declaration():
            mark: tuple[int, bool, int, CppToken | None] = self._mark()
            try:
                return self._simple_declaration("block")
            except TooDeep:
                raise
            except ParseFailure:
                self._reset(mark)
        first: CppToken = self._token()  # type: ignore[assignment]
        expression: CppNode = self._expression()
        self._expect(";")
        return CppNode("expression_statement", first, self._last, (expression,), expression=expression)

    def _scan_name(self, position: int) -> tuple[int, str, bool]:
        """
            Look ahead over a possibly qualified name with template arguments, without consuming it.

            Parameters
            ----------
            position : int
                Index of its first token.

            Returns
            ----------
            tuple[int, str, bool]
                Index after the name, its last component, whether it ends with template arguments.
        """
        last: str = ""
        templated: bool = False
        if position < self._count and self.significant[position].value == "::":
            position += 1
        while position < self._count:
            token: CppToken = self.significant[position]
            if token.kind == "keyword" and token.value == "template":
                position += 1
                continue
            if token.kind != "identifier":
                break
            last = token.text
            templated = False
            position += 1
            if position < self._count and self.significant[position].value == "<" and self._template_list_ahead(position, self._is_template_name(last)):
                depth: int = 0
                while position < self._count:
                    value: str = self.significant[position].value
                    if value == "<":
                        depth += 1
                    elif value == ">":
                        depth -= 1
                    elif value == ">>":
                        depth -= 2
                    elif value in ("(", "["):
                        end: int = self._matching(position)
                        if end < 0:
                            return position, last, templated
                        position = end
                    position += 1
                    if depth <= 0:
                        break
                templated = True
            if position + 1 < self._count and self.significant[position].value == "::" and self.significant[position + 1].kind in ("identifier", "keyword"):
                position += 1
                continue
            break
        return position, last, templated

    def _starts_declaration(self) -> bool:
        """
            Whether the statement here is a declaration: it starts with a declaration keyword, a known type, two
            adjacent names, unknown all-caps macros before a type or specifier keyword (`FMT_INDETERMINATE auto x = 1;`,
            plan 37 HARDEN-26), or a name, pointer operators, a name and `=`, `;`, `,`, `{` or `[`. An alternative token
            (`and`, `bitand`) after a name is an operator, never a pointer operator: `a and b` is an expression.

            Returns
            ----------
            bool
                True for a declaration.
        """
        value: str = self._value()
        kind: str = self._kind()
        if kind == "keyword":
            return value in DECLARATION_KEYWORDS
        if self._at_attribute():
            return True
        if kind != "identifier" and value != "::":
            return False
        if _all_caps(value) and not self._is_type_name(value):
            count: int = self._macro_run()
            if self._kind(count) == "keyword" and self._specifier_follows(count, False):
                return True
        end, last, templated = self._scan_name(self._position)
        if end >= self._count or not last:
            return False
        following: CppToken = self.significant[end]
        if following.kind == "identifier" or (following.kind == "keyword" and following.value in CV_QUALIFIERS):
            return True
        if following.value in ("*", "&", "&&") and following.text == following.value:
            if self._is_type_name(last) or templated:
                return True
            position: int = end
            while position < self._count and self.significant[position].value in ("*", "&", "&&", "const", "volatile"):
                position += 1
            if position + 1 < self._count and self.significant[position].kind == "identifier":
                return self.significant[position + 1].value in ("=", ";", ",", "{", "[", ")")
        if following.value == "..." and templated:
            return True
        return False

    def _condition(self, allow_init: bool) -> tuple[CppNode | None, CppNode, CppToken, CppToken]:
        """
            `( [init-statement] condition )` of `if`, `switch` and `while`; the condition may be a declaration.

            Parameters
            ----------
            allow_init : bool
                Whether an init-statement is allowed (`if`, `switch`).

            Returns
            ----------
            tuple[CppNode | None, CppNode, CppToken, CppToken]
                The init-statement (or None), the condition, and the parentheses.
        """
        open_paren: CppToken = self._expect("(")
        self._deeper()
        init: CppNode | None = None
        condition: CppNode = self._condition_part(allow_init)
        if allow_init and self._value() == ";":
            first: CppToken = self._advance()
            if condition.kind not in ("variable_declaration",):
                init = CppNode("expression_statement", condition.first or first, first, (condition,), expression=condition)
            else:
                condition.last = first
                init = condition
            condition = self._condition_part()
        close_paren: CppToken = self._expect(")")
        self._depth -= 1
        return init, condition, open_paren, close_paren

    def _condition_part(self, init_statement: bool = False) -> CppNode:
        """
            A condition: an expression, or a declaration with an initialiser (`auto x = f()`), or a full simple
            declaration used as an init-statement (it stops before its `;`). A condition declaration that starts with a
            name has one declarator and an `=` or `{}` initialiser, so `a * b` and `a & b` there are expressions.

            Parameters
            ----------
            init_statement : bool
                Whether the part may be an init-statement (the first part of `if` and `switch`): a declaration
                followed by `;` then needs no initialiser.

            Returns
            ----------
            CppNode
                The expression, or a `variable_declaration`.
        """
        if self._starts_declaration():
            mark: tuple[int, bool, int, CppToken | None] = self._mark()
            try:
                first: CppToken = self._token()  # type: ignore[assignment]
                specifiers: Specifiers = self._decl_specifiers("block")
                declarators: list[CppNode] = []
                while True:
                    declarator: Declarator = self._declarator(specifiers, "block")
                    if not declarator.name and not declarator.bindings:
                        raise ParseFailure("expected a declarator")
                    declarators.append(self._finish_declarator(declarator, "block"))
                    if not self._accept(","):
                        break
                if self._value() not in (";", ")"):
                    raise ParseFailure("bad condition declaration")
                if (first.kind != "keyword" and not (init_statement and self._value() == ";")
                        and not self._condition_declarator(declarators)):
                    raise ParseFailure("a condition declaration needs one declarator with an initialiser")
                return CppNode("variable_declaration", first, self._last, [*specifiers.children, *declarators], type=specifiers.type_text,
                               specifiers=frozenset(specifiers.words), scope="block", names=tuple(node.fields["name"] for node in declarators),
                               name=declarators[0].fields["name"], known_type=specifiers.known, condition=True)
            except TooDeep:
                raise
            except ParseFailure:
                self._reset(mark)
        return self._expression()

    @staticmethod
    def _condition_declarator(declarators: list[CppNode]) -> bool:
        """
            Whether the declarators of a declaration make a condition: one declarator with an `=` or `{}` initialiser.

            Parameters
            ----------
            declarators : list[CppNode]
                The `declarator` nodes.

            Returns
            ----------
            bool
                True for a condition declaration.
        """
        if len(declarators) != 1:
            return False
        initializer: CppNode | None = declarators[0].fields.get("initializer")
        return initializer is not None and initializer.fields.get("style") in ("=", "{}")

    def _if(self) -> CppNode:
        """
            `if`, `if constexpr`, `if consteval`, `if !consteval`, with `else`. An `else if` chain is read in a loop, so
            long chains do not nest the parser.

            Returns
            ----------
            CppNode
                `if` (fields `init`, `condition`, `then`, `else_`, `constexpr`, `consteval`, `negated`, `open_paren`,
                `close_paren`); its `else` holds the next `if` of a chain.
        """
        heads: list[tuple[CppToken, dict[str, Any], list[CppNode], CppToken | None]] = []
        tail: CppNode | None = None
        while True:
            first: CppToken = self._advance()
            fields: dict[str, Any] = {"constexpr": self._accept("constexpr") is not None, "negated": False, "init": None, "condition": None,
                                      "open_paren": None, "close_paren": None}
            children: list[CppNode] = []
            if self._value() == "!" and self._value(1) == "consteval":
                self._advance()
                fields["negated"] = True
            fields["consteval"] = self._accept("consteval") is not None
            if not fields["consteval"]:
                init, condition, open_paren, close_paren = self._condition(allow_init=True)
                fields.update(init=init, condition=condition, open_paren=open_paren, close_paren=close_paren)
                children.extend(node for node in (init, condition) if node is not None)
            then: CppNode = self._substatement()
            fields["then"] = then
            children.append(then)
            else_token: CppToken | None = None
            if self._value() == "else":
                else_token = self._advance()
            heads.append((first, fields, children, else_token))
            if else_token is not None and self._value() == "if":
                continue
            if else_token is not None:
                tail = self._substatement()
            break
        end: CppToken | None = self._last
        node: CppNode | None = tail
        for first, fields, children, else_token in reversed(heads):
            else_node: CppNode | None = None
            if else_token is not None and node is not None:
                else_node = CppNode("else", else_token, end, (node,), body=node)
                children.append(else_node)
            node = CppNode("if", first, end, children, else_=else_node, **fields)
        if node is None:
            raise ParseFailure("bad if statement")
        return node

    def _substatement(self) -> CppNode:
        """
            The statement of a control structure (one node: several are wrapped into nothing, the first is kept).

            Returns
            ----------
            CppNode
                The statement.
        """
        self._deeper()
        result: CppNode | list[CppNode] | None = self._statement()
        self._depth -= 1
        if isinstance(result, list):
            if not result:
                raise ParseFailure("expected a statement")
            return result[-1]
        if result is None:
            raise ParseFailure("expected a statement")
        return result

    def _range_for_ahead(self) -> bool:
        """
            Whether the `for (` here is a range-based for: a `:` at the outer level after the last `;`.

            Returns
            ----------
            bool
                True for a range-based for.
        """
        close: int = self._matching(self._position)
        if close < 0:
            return False
        depth: int = 0
        colon: bool = False
        for position in range(self._position + 1, close):
            value: str = self.significant[position].value
            if value in BRACKET_PAIRS:
                depth += 1
            elif value in CLOSERS:
                depth -= 1
            elif depth == 0 and value == ";":
                colon = False
            elif depth == 0 and value == ":":
                colon = True
            elif depth == 0 and value == "?":
                return False
        return colon

    def _for(self) -> CppNode:
        """
            `for (init; condition; increment)` or `for ([init;] declaration : range)`.

            Returns
            ----------
            CppNode
                `for_statement` or `range_for_statement`.
        """
        first: CppToken = self._advance()
        if self._value() != "(":
            raise ParseFailure("expected '(' after 'for'")
        ranged: bool = self._range_for_ahead()
        open_paren: CppToken = self._advance()
        self._deeper()
        children: list[CppNode] = []
        if ranged:
            init: CppNode | None = None
            declaration: CppNode = self._for_range_declaration()
            if self._value() == ";":
                semicolon: CppToken = self._advance()
                declaration.last = semicolon
                init = declaration
                children.append(init)
                declaration = self._for_range_declaration()
            children.append(declaration)
            self._expect(":")
            iterable: CppNode = self._braced_init() if self._value() == "{" else self._expression()
            children.append(iterable)
            close_paren: CppToken = self._expect(")")
            self._depth -= 1
            body: CppNode = self._substatement()
            children.append(body)
            return CppNode("range_for_statement", first, self._last, children, init=init, declaration=declaration, range=iterable, body=body,
                           open_paren=open_paren, close_paren=close_paren)
        init = None
        if self._value() == ";":
            self._advance()
        elif self._starts_declaration():
            mark: tuple[int, bool, int, CppToken | None] = self._mark()
            try:
                result: CppNode | list[CppNode] | None = self._simple_declaration("block")
                init = result[0] if isinstance(result, list) else result
            except TooDeep:
                raise
            except ParseFailure:
                self._reset(mark)
        if init is None and self._last is not None and self._last.value != ";":
            start: CppToken = self._token()  # type: ignore[assignment]
            expression: CppNode = self._expression()
            self._expect(";")
            init = CppNode("expression_statement", start, self._last, (expression,), expression=expression)
        if init is not None:
            children.append(init)
        condition: CppNode | None = None
        if self._value() != ";":
            condition = self._condition_part()
            children.append(condition)
        self._expect(";")
        increment: CppNode | None = None
        if self._value() != ")":
            increment = self._expression()
            children.append(increment)
        close_paren = self._expect(")")
        self._depth -= 1
        body = self._substatement()
        children.append(body)
        return CppNode("for_statement", first, self._last, children, init=init, condition=condition, increment=increment, body=body,
                       open_paren=open_paren, close_paren=close_paren)

    def _for_range_declaration(self) -> CppNode:
        """
            The declaration of a range-based for (before its `:`), or an init-statement before a `;`.

            Returns
            ----------
            CppNode
                `variable_declaration`, or an expression statement.
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        if not self._starts_declaration():
            expression: CppNode = self._expression()
            return CppNode("expression_statement", first, self._last, (expression,), expression=expression)
        specifiers: Specifiers = self._decl_specifiers("block")
        declarators: list[CppNode] = []
        while True:
            declarator: Declarator = self._declarator(specifiers, "block")
            declarators.append(self._finish_declarator(declarator, "block") if self._value() != ":" else
                               CppNode("declarator", declarator.first, self._last, declarator.children, name=declarator.name,
                                       qualified_name=declarator.qualified, pointer=declarator.pointer, reference="&" in declarator.pointer,
                                       array=declarator.array, bitfield=False, bindings=tuple(declarator.bindings), pack=False,
                                       initializer=None, name_token=declarator.name_token, function_pointer=False))
            if not self._accept(","):
                break
        return CppNode("variable_declaration", first, self._last, [*specifiers.children, *declarators], type=specifiers.type_text,
                       specifiers=frozenset(specifiers.words), scope="block", names=tuple(node.fields["name"] for node in declarators),
                       name=declarators[0].fields["name"], known_type=specifiers.known)

    def _while(self) -> CppNode:
        """
            `while (condition) statement`.

            Returns
            ----------
            CppNode
                `while_statement`.
        """
        first: CppToken = self._advance()
        _, condition, open_paren, close_paren = self._condition(allow_init=False)
        body: CppNode = self._substatement()
        return CppNode("while_statement", first, self._last, (condition, body), condition=condition, body=body, open_paren=open_paren,
                       close_paren=close_paren)

    def _do(self) -> CppNode:
        """
            `do statement while (condition);`.

            Returns
            ----------
            CppNode
                `do_statement`.
        """
        first: CppToken = self._advance()
        body: CppNode = self._substatement()
        self._expect("while")
        open_paren: CppToken = self._expect("(")
        self._deeper()
        condition: CppNode = self._expression()
        close_paren: CppToken = self._expect(")")
        self._depth -= 1
        self._expect(";")
        return CppNode("do_statement", first, self._last, (body, condition), condition=condition, body=body, open_paren=open_paren,
                       close_paren=close_paren)

    def _switch(self) -> CppNode:
        """
            `switch ([init;] condition) statement`.

            Returns
            ----------
            CppNode
                `switch`.
        """
        first: CppToken = self._advance()
        init, condition, open_paren, close_paren = self._condition(allow_init=True)
        body: CppNode = self._substatement()
        children: list[CppNode] = [node for node in (init, condition, body) if node is not None]
        return CppNode("switch", first, self._last, children, init=init, condition=condition, body=body, open_paren=open_paren,
                       close_paren=close_paren)

    def _case(self) -> CppNode:
        """
            `case value:` (the label only; the statements after it are its siblings).

            Returns
            ----------
            CppNode
                `case` (field `value`).
        """
        first: CppToken = self._advance()
        value: CppNode = self._conditional()
        if self._value() == "...":
            self._advance()
            self._conditional()
        self._expect(":")
        return CppNode("case", first, self._last, (value,), value=value)

    def _jump(self) -> CppNode:
        """
            `break;` or `continue;`.

            Returns
            ----------
            CppNode
                `break` or `continue`.
        """
        first: CppToken = self._advance()
        self._expect(";")
        return CppNode(first.text, first, self._last, ())

    def _return(self) -> CppNode:
        """
            `return [value];` or `co_return [value];`.

            Returns
            ----------
            CppNode
                `return` or `co_return` (field `value`).
        """
        first: CppToken = self._advance()
        value: CppNode | None = None
        if self._value() != ";":
            value = self._braced_init() if self._value() == "{" else self._expression()
        self._expect(";")
        return CppNode(first.text, first, self._last, (value,), value=value)

    def _goto(self) -> CppNode:
        """
            `goto label;`.

            Returns
            ----------
            CppNode
                `goto` (field `label`).
        """
        first: CppToken = self._advance()
        label: CppToken = self._advance()
        self._expect(";")
        return CppNode("goto", first, self._last, (), label=label.text)

    def _try(self) -> CppNode:
        """
            `try { ... } catch (...) { ... }...`.

            Returns
            ----------
            CppNode
                `try` (fields `body`, `catches`).
        """
        first: CppToken = self._advance()
        body: CppNode = self._block()
        catches: list[CppNode] = []
        while self._value() == "catch":
            catches.append(self._catch())
        if not catches:
            raise ParseFailure("expected 'catch' after a try block")
        return CppNode("try", first, self._last, (body, *catches), body=body, catches=tuple(catches))

    def _catch(self) -> CppNode:
        """
            `catch (parameter) { ... }` or `catch (...) { ... }`.

            Returns
            ----------
            CppNode
                `catch` (fields `parameter`, `all`, `body`).
        """
        first: CppToken = self._expect("catch")
        self._expect("(")
        parameter: CppNode | None = None
        catch_all: bool = False
        if self._accept("..."):
            catch_all = True
        else:
            parameter = self._parameter(strict=False)
        self._expect(")")
        body: CppNode = self._block()
        return CppNode("catch", first, self._last, (parameter, body), parameter=parameter, all=catch_all, body=body)

    # -----------------------------------------------------------------
    # Expressions
    # -----------------------------------------------------------------

    def _expression(self, no_gt: bool = False) -> CppNode:
        """
            A full expression, with the comma operator.

            Parameters
            ----------
            no_gt : bool
                Whether `>` ends the expression (inside a template argument list).

            Returns
            ----------
            CppNode
                The expression.
        """
        left: CppNode = self._assignment(no_gt)
        while self._value() == ",":
            operator: CppToken = self._advance()
            right: CppNode = self._assignment(no_gt)
            left = CppNode("binary", left.first, self._last, (left, right), operator=operator.value, left=left, right=right)
        return left

    def _assignment(self, no_gt: bool = False) -> CppNode:
        """
            An assignment expression: `throw`, `co_yield`, a conditional, an assignment (right-associative).

            Parameters
            ----------
            no_gt : bool
                Whether `>` ends the expression.

            Returns
            ----------
            CppNode
                The expression.
        """
        value: str = self._value()
        if value == "throw":
            first: CppToken = self._advance()
            operand: CppNode | None = None
            if self._value() not in (";", ")", ",", "]", "}", ":", ""):
                self._deeper()
                operand = self._assignment(no_gt)
                self._depth -= 1
            return CppNode("throw", first, self._last, (operand,), value=operand)
        if value == "co_yield":
            first = self._advance()
            self._deeper()
            operand = self._braced_init() if self._value() == "{" else self._assignment(no_gt)
            self._depth -= 1
            return CppNode("unary", first, self._last, (operand,), operator="co_yield", operand=operand, postfix=False)
        left: CppNode = self._conditional(no_gt)
        value = self._value()
        if value in ASSIGNMENT_OPERATORS and not (no_gt and value == ">>="):
            operator: CppToken = self._advance()
            self._deeper()
            right: CppNode = self._braced_init() if self._value() == "{" else self._assignment(no_gt)
            self._depth -= 1
            return CppNode("binary", left.first, self._last, (left, right), operator=operator.value, left=left, right=right, assignment=True)
        return left

    def _conditional(self, no_gt: bool = False) -> CppNode:
        """
            A conditional expression `a ? b : c` (or a logical-or expression).

            Parameters
            ----------
            no_gt : bool
                Whether `>` ends the expression.

            Returns
            ----------
            CppNode
                The expression.
        """
        condition: CppNode = self._binary(LOWEST_BINARY, no_gt)
        if self._value() != "?":
            return condition
        self._advance()
        self._deeper()
        then: CppNode = self._expression()
        self._expect(":")
        otherwise: CppNode = self._assignment(no_gt)
        self._depth -= 1
        return CppNode("conditional", condition.first, self._last, (condition, then, otherwise), condition=condition, then=then, else_=otherwise)

    def _binary(self, minimum: int, no_gt: bool = False, constraint: bool = False) -> CppNode:
        """
            Binary operators by precedence climbing; fold expressions (`e op ...`) included.

            Parameters
            ----------
            minimum : int
                Lowest precedence read.
            no_gt : bool
                Whether `>` ends the expression.
            constraint : bool
                Whether the operands are primary expressions of a requires-clause.

            Returns
            ----------
            CppNode
                The expression.
        """
        left: CppNode = self._primary_constraint() if constraint else self._unary()
        while True:
            value: str = self._value()
            if no_gt and value in (">", ">>"):
                return left
            if constraint and value not in ("&&", "||"):
                return left
            precedence: int | None = BINARY_PRECEDENCE.get(value)
            token: CppToken | None = self._token()
            if precedence is None or precedence < minimum or token is None or token.kind not in ("punctuator", "keyword"):
                return left
            operator: CppToken = self._advance()
            if self._value() == "...":
                self._advance()
                right: CppNode | None = None
                if self._value() == value:
                    self._advance()
                    right = self._binary(precedence + 1, no_gt)
                left = CppNode("binary", left.first, self._last, (left, right), operator=operator.value, left=left, right=right, fold=True)
                continue
            right = self._primary_constraint() if constraint else self._binary(precedence + 1, no_gt)
            left = CppNode("binary", left.first, self._last, (left, right), operator=operator.value, left=left, right=right)

    def _primary_constraint(self) -> CppNode:
        """
            A primary expression of a requires-clause: a name with template arguments, a parenthesised expression, a
            requires-expression, a literal.

            Returns
            ----------
            CppNode
                The expression.
        """
        return self._primary()

    def _unary(self) -> CppNode:
        """
            Prefix operators (read in a loop, so long chains are safe), `sizeof`, `alignof`, `co_await`, `noexcept`,
            `new`, `delete`, C-style casts, then a postfix expression.

            Returns
            ----------
            CppNode
                The expression.
        """
        prefixes: list[CppToken] = []
        while True:
            value: str = self._value()
            token: CppToken | None = self._token()
            if token is None:
                raise ParseFailure("unexpected end of file in an expression")
            if value in PREFIX_OPERATORS and token.kind in ("punctuator", "keyword"):
                prefixes.append(self._advance())
                continue
            if value == "co_await" and token.kind == "keyword":
                prefixes.append(self._advance())
                continue
            break
        operand: CppNode = self._unary_operand()
        for prefix in reversed(prefixes):
            operand = CppNode("unary", prefix, self._last, (operand,), operator=prefix.value, operand=operand, postfix=False)
        return operand

    def _unary_operand(self) -> CppNode:
        """
            What follows the prefix operators: keyword operators, `new`, `delete`, a C-style cast, or a postfix
            expression.

            Returns
            ----------
            CppNode
                The expression.
        """
        value: str = self._value()
        token: CppToken = self._token()  # type: ignore[assignment]
        if value in ("sizeof", "alignof") and token.kind == "keyword":
            first: CppToken = self._advance()
            if value == "sizeof" and self._accept("..."):
                self._skip_balanced() if self._value() == "(" else self._advance()
                return CppNode("unary", first, self._last, (), operator="sizeof...", operand=None, postfix=False)
            if self._value() == "(" and self._type_in_parentheses_ahead():
                self._skip_balanced()
                return CppNode("unary", first, self._last, (), operator=value, operand=None, postfix=False)
            operand: CppNode = self._unary()
            return CppNode("unary", first, self._last, (operand,), operator=value, operand=operand, postfix=False)
        if value == "noexcept" and self._value(1) == "(":
            first = self._advance()
            self._expect("(")
            self._deeper()
            operand = self._expression()
            self._expect(")")
            self._depth -= 1
            return CppNode("unary", first, self._last, (operand,), operator="noexcept", operand=operand, postfix=False)
        if value == "new" or (value == "::" and self._value(1) == "new"):
            return self._new()
        if value == "delete" or (value == "::" and self._value(1) == "delete"):
            first = self._advance()
            if first.value == "::":
                self._advance()
            array: bool = False
            if self._value() == "[" and self._value(1) == "]":
                self._advance()
                self._advance()
                array = True
            operand = self._unary()
            return CppNode("delete_expression", first, self._last, (operand,), array=array, operand=operand)
        if value == "(" and self._cast_ahead():
            first = self._advance()
            self._deeper()
            start: int = self._position
            specifiers: Specifiers = self._decl_specifiers("type")
            self._declarator(specifiers, "type", abstract=True)
            type_text: str = self._text(start, self._position + (1 if self._half else 0))
            self._expect(")")
            self._depth -= 1
            operand = self._unary()
            return CppNode("cast", first, self._last, (operand,), style="c_style", operator="", type=type_text, operand=operand,
                           builtin=specifiers.known and specifiers.type_node is None)
        return self._postfix()

    def _type_in_parentheses_ahead(self) -> bool:
        """
            Whether `(` starts a parenthesised type-id (`sizeof(int)`, `sizeof(Foo*)`): the next token is a type keyword
            or a known type name followed by `)`, pointer operators or `<`.

            Returns
            ----------
            bool
                True for a type.
        """
        token: CppToken | None = self._token(1)
        if token is None:
            return False
        if token.kind == "keyword":
            return token.value in BUILTIN_TYPES | CV_QUALIFIERS | CLASS_KEYS | {"typename", "enum", "decltype"}
        if token.kind != "identifier" and token.value != "::":
            return False
        end, last, templated = self._scan_name(self._position + 1)
        if end >= self._count:
            return False
        following: str = self.significant[end].value
        if following == ")":
            return self._is_type_name(last) or templated
        if following in ("*", "&", "&&", "const", "volatile"):
            return self._is_type_name(last) or templated
        return False

    def _cast_ahead(self) -> bool:
        """
            Whether `(` starts a C-style cast: a parenthesised type (keyword or known type) followed by an operand.

            Returns
            ----------
            bool
                True for a cast.
        """
        if not self._type_in_parentheses_ahead():
            return False
        close: int = self._matching(self._position)
        if close < 0 or close + 1 >= self._count:
            return False
        following: CppToken = self.significant[close + 1]
        if following.kind in ("identifier", "number", "string", "char"):
            return True
        if following.kind == "keyword":
            return following.value in CAST_OPERAND_KEYWORDS or following.value in ("not", "compl")
        return following.value in CAST_OPERAND_START

    def _new(self) -> CppNode:
        """
            `[::] new [(placement)] type [initialiser]`.

            Returns
            ----------
            CppNode
                `new_expression` (fields `type`, `array`, `placement`).
        """
        first: CppToken = self._advance()
        if first.value == "::":
            self._advance()
        children: list[CppNode] = []
        placement: bool = False
        if self._value() == "(" and not self._type_in_parentheses_ahead():
            children.extend(self._call_arguments())
            placement = True
        start: int = self._position
        if self._value() == "(":
            self._skip_balanced()
        else:
            specifiers: Specifiers = self._decl_specifiers("type")
            if not specifiers.has_type:
                raise ParseFailure("expected a type after 'new'")
            while self._value() in ("*", "&", "&&", "const", "volatile"):
                self._advance()
        type_text: str = self._text(start, self._position + (1 if self._half else 0))
        array: bool = False
        while self._value() == "[" and self._value(1) != "[":
            self._advance()
            self._deeper()
            if self._value() != "]":
                children.append(self._expression())
            self._expect("]")
            self._depth -= 1
            array = True
        if self._value() == "(":
            children.extend(self._call_arguments())
        elif self._value() == "{":
            children.append(self._braced_init())
        return CppNode("new_expression", first, self._last, children, type=type_text, array=array, placement=placement)

    def _postfix(self) -> CppNode:
        """
            A primary expression followed by calls, subscripts, member accesses, `++`, `--` and braced initialisers.

            Returns
            ----------
            CppNode
                The expression.
        """
        node: CppNode = self._primary()
        while True:
            value: str = self._value()
            if value == "(":
                arguments: list[CppNode] = self._call_arguments()
                name: str = node.fields.get("name", "") if node.kind in ("identifier", "qualified_name", "template_id") else ""
                if node.kind == "binary" and node.fields.get("operator") in (".", "->"):
                    member: Any = node.fields.get("right")
                    name = member.fields.get("name", "") if isinstance(member, CppNode) else ""
                node = CppNode("call", node.first, self._last, (node, *arguments), name=name, callee=node, arguments=tuple(arguments),
                               member=node.kind == "binary")
                continue
            if value == "[" and self._value(1) != "[":
                self._advance()
                self._deeper()
                index: CppNode = self._braced_init() if self._value() == "{" else self._expression()
                self._expect("]")
                self._depth -= 1
                node = CppNode("binary", node.first, self._last, (node, index), operator="[]", left=node, right=index)
                continue
            if value == "{" and node.kind in ("identifier", "qualified_name", "template_id") and not node.fields.get("keyword"):
                braced: CppNode = self._braced_init()
                braced.children.insert(0, node)
                node.parent = braced
                braced.first = node.first
                braced.fields["type"] = node.fields.get("name", "")
                node = braced
                continue
            if value in (".", "->"):
                operator: CppToken = self._advance()
                self._accept("template")
                member_node, _, _ = self._name(expression=True)
                node = CppNode("binary", node.first, self._last, (node, member_node), operator=operator.value, left=node, right=member_node)
                continue
            if value in ("++", "--"):
                operator = self._advance()
                node = CppNode("unary", node.first, self._last, (node,), operator=operator.value, operand=node, postfix=True)
                continue
            return node

    def _call_arguments(self) -> list[CppNode]:
        """
            `(arguments)`: initializer-clauses, pack expansions.

            Returns
            ----------
            list[CppNode]
                The arguments.
        """
        self._expect("(")
        self._deeper()
        arguments: list[CppNode] = []
        while self._value() != ")":
            arguments.append(self._braced_init() if self._value() == "{" else self._assignment())
            self._accept("...")
            if not self._accept(","):
                break
        self._expect(")")
        self._depth -= 1
        return arguments

    def _braced_init(self) -> CppNode:
        """
            `{ elements }` with designators (`.x = 1`), nested lists, pack expansions and a trailing comma.

            Returns
            ----------
            CppNode
                `braced_init` (field `elements`).
        """
        first: CppToken = self._expect("{")
        self._deeper()
        elements: list[CppNode] = []
        while self._value() != "}":
            if self._value() == "." and self._kind(1) == "identifier":
                self._advance()
                self._advance()
                if self._value() == "{":
                    elements.append(self._braced_init())
                else:
                    self._expect("=")
                    elements.append(self._braced_init() if self._value() == "{" else self._assignment())
            else:
                elements.append(self._braced_init() if self._value() == "{" else self._assignment())
            self._accept("...")
            if not self._accept(","):
                break
        self._expect("}")
        self._depth -= 1
        return CppNode("braced_init", first, self._last, elements, elements=tuple(elements), type="")

    def _primary(self) -> CppNode:
        """
            Literals, names, `this`, parenthesised and fold expressions, lambdas, braced lists, named and functional
            casts, `typeid`, requires-expressions.

            Returns
            ----------
            CppNode
                The expression.

            Raises
            ----------
            ParseFailure
                No expression here.
        """
        token: CppToken | None = self._token()
        if token is None:
            raise ParseFailure("unexpected end of file in an expression")
        value: str = token.value
        kind: str = token.kind
        if kind == "number":
            self._advance()
            return CppNode("number", token, token, (), text=token.text)
        if kind == "string":
            first: CppToken = self._advance()
            parts: list[str] = [first.text]
            while self._kind() == "string":
                parts.append(self._advance().text)
            raw: bool = any(part.lstrip("uUL8").startswith("R\"") for part in parts)
            return CppNode("string", first, self._last, (), text="".join(parts), parts=tuple(parts), raw=raw)
        if kind == "char":
            self._advance()
            return CppNode("char", token, token, (), text=token.text)
        if kind == "keyword":
            if value in LITERAL_KEYWORDS:
                self._advance()
                return CppNode("identifier", token, token, (), name=value, keyword=True)
            if value in NAMED_CASTS:
                return self._named_cast()
            if value == "typeid":
                first = self._advance()
                self._expect("(")
                self._deeper()
                if self._type_in_parentheses_ahead_inner():
                    self._decl_specifiers("type")
                    self._declarator(Specifiers(), "type", abstract=True)
                    operand: CppNode | None = None
                else:
                    operand = self._expression()
                self._expect(")")
                self._depth -= 1
                return CppNode("unary", first, self._last, (operand,), operator="typeid", operand=operand, postfix=False)
            if value == "requires":
                return self._requires_expression()
            if value in BUILTIN_TYPES or value in ("typename", "decltype") or value in CV_QUALIFIERS:
                return self._functional_cast()
            if value == "operator":
                node, _, _ = self._name(expression=True)
                return node
            if value == "template":
                node, _, _ = self._name(expression=True)
                return node
            raise ParseFailure(f"unexpected '{value}' in an expression")
        if value == "(":
            return self._parenthesised()
        if value == "[" and self._value(1) != "[":
            return self._lambda()
        if value == "{":
            return self._braced_init()
        if kind == "identifier" or value == "::":
            node, _, _ = self._name(expression=True)
            return node
        if value == "~" and self._kind(1) == "identifier":
            node, _, _ = self._name(expression=True)
            return node
        raise ParseFailure(f"unexpected '{value}' in an expression")

    def _type_in_parentheses_ahead_inner(self) -> bool:
        """
            Whether the token here starts a type-id (inside parentheses already opened).

            Returns
            ----------
            bool
                True for a type.
        """
        self._position -= 1
        try:
            return self._type_in_parentheses_ahead()
        finally:
            self._position += 1

    def _parenthesised(self) -> CppNode:
        """
            `(expression)` or a fold expression `(... op e)`, `(e op ...)`, `(e op ... op e)`.

            Returns
            ----------
            CppNode
                The expression (field `parenthesised` set).
        """
        first: CppToken = self._advance()
        self._deeper()
        if self._value() == "...":
            self._advance()
            operator: CppToken = self._advance()
            right: CppNode = self._binary(LOWEST_BINARY)
            self._expect(")")
            self._depth -= 1
            return CppNode("binary", first, self._last, (right,), operator=operator.value, left=None, right=right, fold=True, parenthesised=True)
        inner: CppNode = self._expression()
        self._expect(")")
        self._depth -= 1
        inner.fields["parenthesised"] = True
        return inner

    def _named_cast(self) -> CppNode:
        """
            `static_cast<T>(e)`, `dynamic_cast`, `const_cast`, `reinterpret_cast`.

            Returns
            ----------
            CppNode
                `cast` (fields `style` = `named`, `operator`, `type`).
        """
        first: CppToken = self._advance()
        self._expect("<")
        self._deeper()
        start: int = self._position
        specifiers: Specifiers = self._decl_specifiers("type")
        if not specifiers.has_type:
            raise ParseFailure(f"expected a type in {first.text}")
        self._declarator(specifiers, "type", abstract=True)
        type_text: str = self._text(start, self._position + (1 if self._half else 0))
        self._close_angle()
        self._depth -= 1
        self._expect("(")
        self._deeper()
        operand: CppNode = self._expression()
        self._expect(")")
        self._depth -= 1
        return CppNode("cast", first, self._last, (operand,), style="named", operator=first.text, type=type_text, operand=operand, builtin=False)

    def _functional_cast(self) -> CppNode:
        """
            `int(x)`, `unsigned{x}`, `typename T::type(x)`, `decltype(x)(y)`: a functional cast of a keyword type.

            Returns
            ----------
            CppNode
                `cast` (field `style` = `functional`).
        """
        first: CppToken = self._token()  # type: ignore[assignment]
        start: int = self._position
        specifiers: Specifiers = self._decl_specifiers("type")
        if not specifiers.has_type:
            raise ParseFailure(f"unexpected '{first.text}' in an expression")
        type_text: str = self._text(start, self._position + (1 if self._half else 0))
        if self._value() == "(":
            arguments: list[CppNode] = self._call_arguments()
        elif self._value() == "{":
            arguments = [self._braced_init()]
        elif self._value() == "::" or specifiers.type_parts and specifiers.type_parts[0].startswith("decltype"):
            return CppNode("identifier", first, self._last, (), name=type_text)
        else:
            raise ParseFailure(f"expected '(' or '{{' after '{type_text}'")
        builtin: bool = specifiers.type_node is None
        return CppNode("cast", first, self._last, arguments, style="functional", operator="", type=type_text, operand=arguments[0] if arguments else None,
                       builtin=builtin)

    def _requires_expression(self) -> CppNode:
        """
            `requires [(parameters)] { requirements }`, kept opaque.

            Returns
            ----------
            CppNode
                `requires_clause` with the field `expression`.
        """
        first: CppToken = self._advance()
        if self._value() == "(":
            self._skip_balanced()
        if self._value() != "{":
            raise ParseFailure("expected '{' in a requires-expression")
        self._skip_balanced()
        return CppNode("requires_clause", first, self._last, (), expression=True)

    def _lambda(self) -> CppNode:
        """
            A lambda: captures, template parameters, parameters, specifiers, trailing return type, body.

            Returns
            ----------
            CppNode
                `lambda` (fields `captures`, `default_capture`, `mutable`, `body`, `parameters`).
        """
        first: CppToken = self._advance()
        captures: list[str] = []
        default_capture: str = ""
        start: int = self._position
        depth: int = 0
        while not self._at_end():
            value: str = self._value()
            if value == "]" and depth == 0:
                break
            if value in BRACKET_PAIRS:
                depth += 1
            elif value in CLOSERS:
                depth -= 1
            self._advance()
        end: int = self._position
        self._expect("]")
        items: list[list[str]] = [[]]
        depth = 0
        for token in self.significant[start:end]:
            if token.value == "," and depth == 0:
                items.append([])
                continue
            if token.value in BRACKET_PAIRS:
                depth += 1
            elif token.value in CLOSERS:
                depth -= 1
            items[-1].append(token.text)
        for item in items:
            text: str = "".join(item)
            if text in ("=", "&") and not captures and not default_capture:
                default_capture = text
            elif text:
                captures.append(text)
        self._deeper()
        children: list[CppNode] = []
        template: bool = False
        names: set[str] = set()
        self._local_types.append(names)
        try:
            if self._value() == "<":
                children.extend(self._template_parameters(names))
                template = True
                if self._value() == "requires":
                    children.append(self._requires_clause())
            children.extend(self._attributes())
            parameters: list[CppNode] = []
            if self._value() == "(":
                parameters, _, _ = self._parameter_list(strict=False)
                children.extend(parameters)
            words: set[str] = set()
            while True:
                value = self._value()
                if value in ("mutable", "constexpr", "consteval", "static"):
                    words.add(self._advance().text)
                    continue
                if value == "noexcept":
                    self._advance()
                    words.add("noexcept")
                    if self._value() == "(":
                        self._skip_balanced()
                    continue
                if self._at_attribute():
                    children.extend(self._attributes())
                    continue
                break
            trailing: str = ""
            if self._value() == "->":
                self._advance()
                type_start: int = self._position
                specifiers: Specifiers = self._decl_specifiers("type")
                if not specifiers.has_type:
                    raise ParseFailure("expected a trailing return type")
                self._declarator(specifiers, "type", abstract=True)
                trailing = self._text(type_start, self._position)
            if self._value() == "requires":
                children.append(self._requires_clause())
            body: CppNode = self._block(context="lambda_body")
            children.append(body)
        finally:
            self._local_types.pop()
        self._depth -= 1
        return CppNode("lambda", first, self._last, children, captures=tuple(captures), default_capture=default_capture,
                       mutable="mutable" in words, specifiers=frozenset(words), template=template, parameters=tuple(parameters),
                       trailing_return=trailing, body=body)


def parse(tokens: Sequence[CppToken], types: Iterable[str] = (), templates: Iterable[str] = (), standard: int = 20) -> tuple[CppNode, list[CppNode]]:
    """
        Parse the tokens of one file.

        Parameters
        ----------
        tokens : Sequence[CppToken]
            Every token of the file.
        types : Iterable[str]
            Type names of the project.
        templates : Iterable[str]
            Template names of the project.
        standard : int
            C++ standard.

        Returns
        ----------
        tuple[CppNode, list[CppNode]]
            The `file` node and the error nodes.
    """
    parser: Parser = Parser(tokens, types, templates, standard)
    tree: CppNode = parser.parse()
    return tree, parser.errors
