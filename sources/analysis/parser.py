import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.constants import ASM_KEYWORDS, PARSE_DEPTH_LIMIT
from sources.enums import NodeKind, TokenKind
from sources.errors.control import ParseError


# Type names defined by the C standard library and POSIX headers, known without reading the headers.
STANDARD_TYPE_NAMES: frozenset[str] = frozenset({
    "size_t", "ssize_t", "ptrdiff_t", "wchar_t", "wint_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t",
    "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
    "FILE", "DIR", "va_list", "off_t", "pid_t", "uid_t", "gid_t", "mode_t", "time_t", "clock_t",
    "socklen_t", "sig_atomic_t", "pthread_t", "pthread_mutex_t", "pthread_cond_t", "jmp_buf", "fpos_t",
    "div_t", "ldiv_t", "regex_t", "regmatch_t", "locale_t", "dev_t", "ino_t", "nlink_t", "blksize_t",
    "blkcnt_t", "suseconds_t", "useconds_t", "sigset_t", "mbstate_t", "char16_t", "char32_t",
    "max_align_t", "timer_t", "key_t", "nfds_t", "in_addr_t", "in_port_t", "sa_family_t",
})

# Identifiers ending with `_t` are treated as type names (Epitech requires this suffix for typedefs).
TYPE_SUFFIX_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z_]\w*_t")

# Keywords naming a basic type.
TYPE_KEYWORDS: frozenset[str] = frozenset({
    "void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool", "_Complex",
    "_Imaginary", "bool",
})

# Keywords qualifying a type.
QUALIFIER_KEYWORDS: frozenset[str] = frozenset({"const", "volatile", "restrict", "_Atomic"})

# Storage class keywords.
STORAGE_KEYWORDS: frozenset[str] = frozenset({"typedef", "extern", "static", "auto", "register", "_Thread_local", "thread_local"})

# Function specifier keywords.
FUNCTION_SPECIFIER_KEYWORDS: frozenset[str] = frozenset({"inline", "_Noreturn"})

# Compiler-specific words that behave like qualifiers and are skipped.
QUALIFIER_IDENTIFIERS: frozenset[str] = frozenset({
    "__extension__", "__inline", "__inline__", "__restrict", "__restrict__", "__volatile__", "__const",
    "__signed__", "__unused",
})

# Compiler-specific words followed by a parenthesised argument that is skipped.
ATTRIBUTE_IDENTIFIERS: frozenset[str] = frozenset({"__attribute__", "__attribute", "__declspec"})

# All-caps macro names that may stand for a calling convention or an export attribute inside a declarator.
CONVENTION_MACRO_PATTERN: re.Pattern[str] = re.compile(r"[A-Z][A-Z0-9_]+")

# Token kinds that, right after `(name)`, make it a cast: no expression puts an operand there.
CAST_OPERAND_KINDS: frozenset[TokenKind] = frozenset({TokenKind.IDENTIFIER, TokenKind.NUMBER, TokenKind.CHAR, TokenKind.STRING})

# Statement keywords that may follow a statement macro call such as `list_for_each(pos, head)` as its body.
MACRO_LOOP_BODY_KEYWORDS: tuple[str, ...] = ("if", "for", "while", "do", "switch", "return", "break", "continue", "goto")

# Keywords followed by a parenthesised argument that is skipped in declaration specifiers.
PARENTHESIZED_SPECIFIERS: frozenset[str] = frozenset({"typeof", "typeof_unqual", "_Alignas", "alignas"})

# Keywords that start a declaration inside a block.
DECLARATION_KEYWORDS: frozenset[str] = (
    TYPE_KEYWORDS | QUALIFIER_KEYWORDS | STORAGE_KEYWORDS | FUNCTION_SPECIFIER_KEYWORDS | PARENTHESIZED_SPECIFIERS
    | {"struct", "union", "enum", "_Static_assert", "static_assert"}
)

# Assignment operators.
ASSIGNMENT_OPERATORS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "^=", "|="})

# Binary operators and their precedence (higher binds tighter).
BINARY_PRECEDENCE: dict[str, int] = {
    "||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6, "<": 7, ">": 7, "<=": 7, ">=": 7,
    "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10,
}

# Prefix unary operators (besides `++`, `--` and `sizeof`).
UNARY_OPERATORS: frozenset[str] = frozenset({"&", "*", "+", "-", "~", "!"})

# Keywords used as constant values.
CONSTANT_KEYWORDS: frozenset[str] = frozenset({"true", "false", "nullptr"})

# Tokens that may follow the declarator name of a declaration in a block (`int a;`, `t_x a = ...`).
DECLARATOR_FOLLOWERS: frozenset[str] = frozenset({";", "=", ",", "[", ")", "("})


@dataclass(slots=True)
class Specifiers:
    """
        Declaration specifiers read before a declarator (storage, qualifiers, type).
        (dataclass)

        Attributes
        ----------
        storage : set[str]
            Storage class and function specifiers (`static`, `extern`, `typedef`, `inline`...).
        qualifiers : set[str]
            Type qualifiers (`const`, `volatile`...).
        type_words : list[str]
            Basic type keywords and typedef name, in order.
        type_node : Node | None
            struct/union/enum specifier node, if any.
        tokens : list[Token]
            Every token read.
    """

    storage: set[str] = field(default_factory=set)
    qualifiers: set[str] = field(default_factory=set)
    type_words: list[str] = field(default_factory=list)
    type_node: Node | None = None
    tokens: list[Token] = field(default_factory=list)

    @property
    def has_type(self) -> bool:
        """
            Whether a type was read.

            Returns
            ----------
            bool
                True when a basic type, a typedef name or a struct/union/enum was read.
        """
        return bool(self.type_words) or self.type_node is not None

    @property
    def text(self) -> str:
        """
            Specifiers as written, tokens separated by one space.

            Returns
            ----------
            str
                The text.
        """
        return " ".join(token.text for token in self.tokens)


def is_type_name(name: str, known: set[str] | frozenset[str]) -> bool:
    """
        Whether an identifier names a type (known typedef, standard type or `_t` suffix).

        Parameters
        ----------
        name : str
            The identifier.
        known : set[str] | frozenset[str]
            Typedef names known so far.

        Returns
        ----------
        bool
            True for a type name.
    """
    return name in known or name in STANDARD_TYPE_NAMES or TYPE_SUFFIX_PATTERN.fullmatch(name) is not None


def collect_typedef_names(tokens: Iterable[Token]) -> set[str]:
    """
        Find the names declared by `typedef` in a token stream without parsing it. Used before parsing so
        that a file can use types defined in another file of the project.

        Parameters
        ----------
        tokens : Iterable[Token]
            Tokens of a file.

        Returns
        ----------
        set[str]
            The typedef names.
    """
    significant: list[Token] = [token for token in tokens if token.is_significant]
    names: set[str] = set()
    index: int = 0
    while index < len(significant):
        if significant[index].text != "typedef":
            index += 1
            continue
        braces: int = 0
        parens: int = 0
        index += 1
        while index < len(significant):
            token: Token = significant[index]
            following: str = significant[index + 1].text if index + 1 < len(significant) else ""
            previous: str = significant[index - 1].text
            if token.text == "{":
                braces += 1
            elif token.text == "}":
                braces -= 1
            elif token.text == "(":
                parens += 1
            elif token.text == ")":
                parens -= 1
            elif token.text == ";" and braces <= 0:
                break
            elif token.kind is TokenKind.IDENTIFIER and braces == 0:
                if parens == 0 and following in (";", ",", "["):
                    names.add(token.text)
                elif parens == 1 and previous == "*" and following == ")":
                    names.add(token.text)
            index += 1
        index += 1
    return names


class Parser:
    """
        Hand-written, error-tolerant recursive-descent parser for C (as written, without preprocessing).
        Regions it cannot understand become ERROR nodes and parsing resumes after them.

        Attributes
        ----------
        tokens : list[Token]
            Significant tokens of the file (no trivia, no directive lines).
        type_names : set[str]
            Typedef names known so far (project names, then this file's as they are parsed).
        errors : list[Node]
            ERROR nodes created while parsing.
    """

    def __init__(self, tokens: Iterable[Token], type_names: Iterable[str] = ()) -> None:
        """
            Prepare the parser.

            Parameters
            ----------
            tokens : Iterable[Token]
                Every token of the file (trivia and directives are filtered out).
            type_names : Iterable[str]
                Typedef names known before parsing (e.g. from the rest of the project).

            Returns
            ----------
            None
                Nothing.
        """
        self.tokens: list[Token] = [token for token in tokens if token.is_significant]
        self.type_names: set[str] = set(type_names)
        self.errors: list[Node] = []
        self._error_marks: list[int] = []
        self._position: int = 0
        self._depth: int = 0

    def _nested(self, parse: Callable[[], Node], token: Token | None) -> Node:
        """
            Run one nested parse step (expression, block, initializer) one level deeper; past `PARSE_DEPTH_LIMIT`
            levels the construct is a parse error, whose region becomes `jccs/syntax-error`, instead of a Python
            `RecursionError` (plan 37, HARDEN-07).

            Parameters
            ----------
            parse : Callable[[], Node]
                The step.
            token : Token | None
                Token the error points at.

            Returns
            ----------
            Node
                The node of the step.

            Raises
            ----------
            ParseError
                The nesting is too deep, or the step fails.
        """
        if self._depth >= PARSE_DEPTH_LIMIT:
            raise ParseError(f"nesting deeper than {PARSE_DEPTH_LIMIT} levels", token)
        self._depth += 1
        try:
            return parse()
        finally:
            self._depth -= 1

    # ------------------------------------------------------------------
    # Token helpers
    # ------------------------------------------------------------------

    def _peek(self, ahead: int = 0) -> Token | None:
        """
            Look at a token without consuming it.

            Parameters
            ----------
            ahead : int
                Distance from the current token.

            Returns
            ----------
            Token | None
                The token, or None past the end.
        """
        index: int = self._position + ahead
        return self.tokens[index] if index < len(self.tokens) else None

    def _at(self, *texts: str, ahead: int = 0) -> bool:
        """
            Whether a token has one of the given texts.

            Parameters
            ----------
            *texts : str
                Accepted texts.
            ahead : int
                Distance from the current token.

            Returns
            ----------
            bool
                True on a match.
        """
        token: Token | None = self._peek(ahead)
        return token is not None and token.text in texts and token.kind not in (TokenKind.STRING, TokenKind.CHAR)

    def _advance(self) -> Token:
        """
            Consume the current token.

            Returns
            ----------
            Token
                The consumed token.

            Raises
            ----------
            ParseError
                The end of the file was reached.
        """
        token: Token | None = self._peek()
        if token is None:
            raise ParseError("unexpected end of file", self.tokens[-1] if self.tokens else None)
        self._position += 1
        return token

    def _accept(self, text: str) -> Token | None:
        """
            Consume the current token when it has the given text.

            Parameters
            ----------
            text : str
                Expected text.

            Returns
            ----------
            Token | None
                The consumed token, or None.
        """
        if self._at(text):
            return self._advance()
        return None

    def _expect(self, text: str) -> Token:
        """
            Consume the current token, which must have the given text.

            Parameters
            ----------
            text : str
                Expected text.

            Returns
            ----------
            Token
                The consumed token.

            Raises
            ----------
            ParseError
                The current token has another text.
        """
        if not self._at(text):
            raise ParseError(f"expected '{text}'", self._peek())
        return self._advance()

    def _expect_identifier(self) -> Token:
        """
            Consume an identifier.

            Returns
            ----------
            Token
                The identifier token.

            Raises
            ----------
            ParseError
                The current token is not an identifier.
        """
        token: Token | None = self._peek()
        if token is None or token.kind is not TokenKind.IDENTIFIER:
            raise ParseError("expected an identifier", token)
        return self._advance()

    @property
    def _previous(self) -> Token:
        """
            Last consumed token.

            Returns
            ----------
            Token
                The token.
        """
        return self.tokens[self._position - 1]

    def _skip_parenthesized(self) -> None:
        """
            Consume a balanced `( ... )` group.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ParseError
                The current token is not `(` or the group is not closed.
        """
        self._expect("(")
        depth: int = 1
        while depth:
            token: Token = self._advance()
            if token.text == "(":
                depth += 1
            elif token.text == ")":
                depth -= 1

    def _skip_braces(self) -> None:
        """
            Consume a balanced `{ ... }` group (until the end of the file when it is not closed).

            Returns
            ----------
            None
                Nothing.
        """
        depth: int = 0
        while (token := self._peek()) is not None:
            self._position += 1
            if token.text == "{":
                depth += 1
            elif token.text == "}":
                depth -= 1
                if depth <= 0:
                    return

    def _skip_attributes(self) -> None:
        """
            Consume GNU attributes, `__declspec(...)`, asm labels and qualifier-like compiler words.

            Returns
            ----------
            None
                Nothing.
        """
        while (token := self._peek()) is not None and token.kind is TokenKind.IDENTIFIER:
            if token.text in ATTRIBUTE_IDENTIFIERS or (token.text in ASM_KEYWORDS and self._at("(", ahead=1)):
                self._advance()
                self._skip_parenthesized()
            elif token.text in QUALIFIER_IDENTIFIERS:
                self._advance()
            else:
                return

    # ------------------------------------------------------------------
    # Recovery
    # ------------------------------------------------------------------

    def _recover(self, start: int, top_level: bool) -> Node:
        """
            Turn the region starting at `start` into an ERROR node. The region ends after a balanced `{...}`
            (and an optional `;`), after a `;` outside parentheses (any `;` at top level), or before a `}`
            that closes the enclosing block.

            Parameters
            ----------
            start : int
                Index of the first token of the region.
            top_level : bool
                True outside any block (a stray `}` is then part of the error).

            Returns
            ----------
            Node
                The ERROR node.
        """
        self._position = start
        del self.errors[self._error_marks.pop() if self._error_marks else len(self.errors):]
        first: Token | None = self._peek()
        depth: int = 0
        while (token := self._peek()) is not None:
            text: str = token.text
            if text in ("(", "["):
                depth += 1
            elif text in (")", "]"):
                depth = max(depth - 1, 0)
            elif text == "{":
                self._skip_braces()
                self._accept(";")
                break
            elif text == "}":
                if not top_level and self._position > start:
                    break
                self._position += 1
                if depth == 0:
                    break
                continue
            elif text == ";" and (depth == 0 or top_level):
                self._position += 1
                break
            self._position += 1
        if self._position == start and self._peek() is not None:
            self._position += 1
        node: Node = Node(NodeKind.ERROR, first, self._previous if self._position else first)
        self.errors.append(node)
        return node

    # ------------------------------------------------------------------
    # Translation unit and declarations
    # ------------------------------------------------------------------

    def parse(self) -> Node:
        """
            Parse the whole file. A linkage specification (`extern "C" { ... }`, `extern "C" int f(void);`, usually
            under `#ifdef __cplusplus`) is read through: its declarations are top-level items (plan 37, HARDEN-25).

            Returns
            ----------
            Node
                The TRANSLATION_UNIT node.
        """
        items: list[Node | None] = []
        linkage: int = 0
        while self._peek() is not None:
            if self._at("extern") and (self._peek(1) is not None and self._peek(1).kind is TokenKind.STRING):  # type: ignore[union-attr]
                self._advance()
                self._advance()
                if self._accept("{"):
                    linkage += 1
                continue
            if linkage and self._at("}"):
                self._advance()
                linkage -= 1
                continue
            start: int = self._position
            self._error_marks.append(len(self.errors))
            try:
                items.append(self._parse_external())
                self._error_marks.pop()
            except ParseError:
                items.append(self._recover(start, top_level=True))
        first: Token | None = self.tokens[0] if self.tokens else None
        last: Token | None = self.tokens[-1] if self.tokens else None
        return Node(NodeKind.TRANSLATION_UNIT, first, last, items)

    def _identifier_starts_type(self, context: str) -> bool:
        """
            Whether the current identifier is a type name in declaration specifiers. Unknown names are accepted
            when what follows can only be a declaration.

            Parameters
            ----------
            context : str
                "declaration", "parameter" or "type_name".

            Returns
            ----------
            bool
                True when the identifier is read as a type.
        """
        token: Token = self._peek()  # type: ignore[assignment]
        if is_type_name(token.text, self.type_names):
            return True
        following: Token | None = self._peek(1)
        if following is None:
            return False
        if following.kind is TokenKind.IDENTIFIER and following.text not in ATTRIBUTE_IDENTIFIERS | ASM_KEYWORDS:
            return True
        if context in ("parameter", "type_name"):
            return following.text in ("*", ")", ",", "[")
        ahead: int = 1
        while self._at("*", ahead=ahead) or self._at("const", "volatile", "restrict", ahead=ahead):
            ahead += 1
        if ahead == 1:
            return False
        after: Token | None = self._peek(ahead)
        return after is not None and (after.kind is TokenKind.IDENTIFIER or after.text == "(")

    def _macro_type_call(self) -> bool:
        """
            Whether the current identifier is a macro call that gives the return type of a function
            (`CJSON_PUBLIC(const char *) cJSON_Version(void)`; plan 37, HARDEN-25): `NAME (...)` followed by a name
            (after optional `*`) and `(`.

            Returns
            ----------
            bool
                True for such a call.
        """
        if not self._at("(", ahead=1):
            return False
        depth: int = 0
        index: int = self._position + 1
        while index < len(self.tokens):
            text: str = self.tokens[index].text
            if text == "(":
                depth += 1
            elif text == ")":
                depth -= 1
                if depth == 0:
                    break
            elif text in (";", "{", "}"):
                return False
            index += 1
        index += 1
        while index < len(self.tokens) and self.tokens[index].text == "*":
            index += 1
        return (index + 1 < len(self.tokens) and self.tokens[index].kind is TokenKind.IDENTIFIER
                and self.tokens[index + 1].text == "(")

    def _export_macro(self) -> bool:
        """
            Whether the current identifier is an export or linkage macro before the type (`LUA_API int f(void)`,
            `LUA_API const char *f(void)`, `l_sinline OpCode f(void)`; plan 37, HARDEN-25). The name is not a known
            type and is followed by:
            - a specifier keyword other than a qualifier (a typedef name may come before `const`);
            - for an all-caps name, qualifiers then a type keyword, or qualifiers then two names;
            - a name, then optional `*`, then another name (a type then its declarator, so the first name is
              extra).

            Returns
            ----------
            bool
                True for such a macro.
        """
        token: Token = self._peek()  # type: ignore[assignment]
        if is_type_name(token.text, self.type_names):
            return False
        following: Token | None = self._peek(1)
        if following is None:
            return False
        if following.kind is TokenKind.KEYWORD and following.text not in QUALIFIER_KEYWORDS:
            return following.text in DECLARATION_KEYWORDS
        ahead: int = 1
        if CONVENTION_MACRO_PATTERN.fullmatch(token.text):
            while self._at(*QUALIFIER_KEYWORDS, ahead=ahead):
                ahead += 1
            typed: Token | None = self._peek(ahead)
            if ahead > 1 and typed is not None and typed.kind is TokenKind.KEYWORD:
                return typed.text in DECLARATION_KEYWORDS
        name: Token | None = self._peek(ahead)
        if name is None or name.kind is not TokenKind.IDENTIFIER or name.text in ATTRIBUTE_IDENTIFIERS:
            return False
        after: Token | None = self._peek(ahead + 1)
        if after is None or not (after.text == "*" or after.kind is TokenKind.IDENTIFIER):
            return False
        if CONVENTION_MACRO_PATTERN.fullmatch(token.text):
            return True
        while self._at("*", ahead=ahead + 1):
            ahead += 1
        last: Token | None = self._peek(ahead + 1)
        return last is not None and last.kind is TokenKind.IDENTIFIER

    def _parse_specifiers(self, context: str = "declaration") -> Specifiers:
        """
            Read declaration specifiers (storage, qualifiers, type).

            Parameters
            ----------
            context : str
                "declaration", "parameter" or "type_name" (changes how unknown type names are guessed).

            Returns
            ----------
            Specifiers
                What was read (possibly nothing).
        """
        specifiers: Specifiers = Specifiers()
        while (token := self._peek()) is not None:
            text: str = token.text
            start: int = self._position
            if token.kind is TokenKind.KEYWORD:
                if text in STORAGE_KEYWORDS or text in FUNCTION_SPECIFIER_KEYWORDS:
                    specifiers.storage.add(text)
                    self._advance()
                elif text == "_Atomic" and self._at("(", ahead=1):
                    self._advance()
                    self._skip_parenthesized()
                    specifiers.type_words.append(text)
                elif text in QUALIFIER_KEYWORDS:
                    specifiers.qualifiers.add(text)
                    self._advance()
                elif text in TYPE_KEYWORDS:
                    specifiers.type_words.append(text)
                    self._advance()
                elif text in ("struct", "union"):
                    specifiers.type_node = self._parse_record()
                elif text == "enum":
                    specifiers.type_node = self._parse_enum()
                elif text in PARENTHESIZED_SPECIFIERS:
                    self._advance()
                    self._skip_parenthesized()
                    if text.startswith("typeof"):
                        specifiers.type_words.append(text)
                else:
                    break
            elif token.kind is TokenKind.IDENTIFIER:
                if text in ATTRIBUTE_IDENTIFIERS or text in QUALIFIER_IDENTIFIERS:
                    self._skip_attributes()
                elif not specifiers.has_type and self._export_macro():
                    self._advance()
                elif not specifiers.has_type and context == "declaration" and self._macro_type_call():
                    specifiers.type_words.append(text)
                    self._advance()
                    self._skip_parenthesized()
                elif not specifiers.has_type and self._identifier_starts_type(context):
                    specifiers.type_words.append(text)
                    self._advance()
                else:
                    break
            else:
                break
            specifiers.tokens.extend(self.tokens[start:self._position])
        return specifiers

    def _parse_external(self) -> Node | None:
        """
            Parse one top-level item: function definition or declaration.

            Returns
            ----------
            Node | None
                The item, or None for a stray `;`.

            Raises
            ----------
            ParseError
                The item is not valid.
        """
        if self._accept(";"):
            return None
        first: Token = self._peek()  # type: ignore[assignment]
        if self._at("_Static_assert", "static_assert"):
            self._advance()
            self._skip_parenthesized()
            return Node(NodeKind.DECLARATION, first, self._expect(";"), static_assert=True, storage=frozenset(), declarators=())
        specifiers: Specifiers = self._parse_specifiers()
        if not specifiers.tokens and not (self._peek() is not None and self._peek().kind is TokenKind.IDENTIFIER and self._at("(", ahead=1)):
            raise ParseError("expected a declaration", first)
        if self._at(";"):
            return self._declaration_node(first, specifiers, [], self._advance())
        declarator: Node = self._parse_declarator(abstract=False)  # type: ignore[assignment]
        if declarator.fields["declares_function"] and self._at("{"):
            body: Node = self._parse_compound()
            return Node(
                NodeKind.FUNCTION_DEFINITION, first, body.last, [specifiers.type_node, declarator, body],
                name=declarator.name,
                storage=frozenset(specifiers.storage),
                specifiers=specifiers,
                return_type=" ".join(token.text for token in specifiers.tokens if token.text not in STORAGE_KEYWORDS | FUNCTION_SPECIFIER_KEYWORDS),
                declarator=declarator,
                body=body,
            )
        return self._finish_declaration(first, specifiers, declarator)

    def _finish_declaration(self, first: Token, specifiers: Specifiers, declarator: Node) -> Node:
        """
            Parse the rest of a declaration after its first declarator (initialiser, other declarators, `;`).

            Parameters
            ----------
            first : Token
                First token of the declaration.
            specifiers : Specifiers
                Specifiers already read.
            declarator : Node
                First declarator, already read.

            Returns
            ----------
            Node
                The DECLARATION or TYPE_DEFINITION node.

            Raises
            ----------
            ParseError
                The declaration is not valid.
        """
        declarators: list[Node] = [self._parse_initializer_part(declarator)]
        while self._accept(","):
            following: Node = self._parse_declarator(abstract=False)  # type: ignore[assignment]
            declarators.append(self._parse_initializer_part(following))
        return self._declaration_node(first, specifiers, declarators, self._expect(";"))

    def _parse_initializer_part(self, declarator: Node) -> Node:
        """
            Read the optional `= initializer` after a declarator.

            Parameters
            ----------
            declarator : Node
                The declarator.

            Returns
            ----------
            Node
                The declarator itself, or an INIT_DECLARATOR wrapping it.

            Raises
            ----------
            ParseError
                The initialiser is not valid.
        """
        equals: Token | None = self._accept("=")
        if equals is None:
            return declarator
        value: Node = self._parse_initializer()
        return Node(NodeKind.INIT_DECLARATOR, declarator.first, value.last, [declarator, value], name=declarator.name, declarator=declarator, value=value,
                    operator_token=equals)

    def _declaration_node(self, first: Token, specifiers: Specifiers, declarators: list[Node], end: Token) -> Node:
        """
            Build a DECLARATION (or TYPE_DEFINITION) node and record new typedef names.

            Parameters
            ----------
            first : Token
                First token of the declaration.
            specifiers : Specifiers
                Its specifiers.
            declarators : list[Node]
                Its declarators (possibly with initialisers).
            end : Token
                The closing `;`.

            Returns
            ----------
            Node
                The node.
        """
        is_typedef: bool = "typedef" in specifiers.storage
        if is_typedef:
            self.type_names.update(declarator.name for declarator in declarators if declarator.name)
        return Node(
            NodeKind.TYPE_DEFINITION if is_typedef else NodeKind.DECLARATION, first, end,
            [specifiers.type_node, *declarators],
            storage=frozenset(specifiers.storage),
            qualifiers=frozenset(specifiers.qualifiers),
            specifiers=specifiers,
            type_node=specifiers.type_node,
            declarators=tuple(declarators),
        )

    def _parse_record(self) -> Node:
        """
            Parse a struct or union specifier, with or without body.

            Returns
            ----------
            Node
                The STRUCT_SPECIFIER or UNION_SPECIFIER node.

            Raises
            ----------
            ParseError
                The specifier is not valid.
        """
        keyword: Token = self._advance()
        self._skip_attributes()
        tag: Token | None = self._peek() if self._peek() is not None and self._peek().kind is TokenKind.IDENTIFIER else None
        if tag is not None:
            self._advance()
        self._skip_attributes()
        members: list[Node] = []
        body_open: Token | None = None
        body_close: Token | None = None
        if self._at("{"):
            body_open = self._advance()
            while not self._at("}"):
                if self._peek() is None:
                    raise ParseError("unterminated structure body", body_open)
                start: int = self._position
                self._error_marks.append(len(self.errors))
                try:
                    members.append(self._parse_field_declaration())
                    self._error_marks.pop()
                except ParseError:
                    members.append(self._recover(start, top_level=False))
            body_close = self._advance()
            self._skip_attributes()
        kind: NodeKind = NodeKind.STRUCT_SPECIFIER if keyword.text == "struct" else NodeKind.UNION_SPECIFIER
        return Node(
            kind, keyword, self._previous, members,
            name=tag.text if tag is not None else None,
            name_token=tag,
            has_body=body_open is not None,
            body_open=body_open,
            body_close=body_close,
            fields=tuple(members),
        )

    def _parse_field_declaration(self) -> Node:
        """
            Parse one declaration inside a struct or union body.

            Returns
            ----------
            Node
                The FIELD_DECLARATION node.

            Raises
            ----------
            ParseError
                The declaration is not valid.
        """
        first: Token = self._peek()  # type: ignore[assignment]
        specifiers: Specifiers = self._parse_specifiers()
        if not specifiers.has_type:
            raise ParseError("expected a field type", first)
        declarators: list[Node] = []
        while not self._at(";"):
            declarator: Node | None = None
            if not self._at(":"):
                declarator = self._parse_declarator(abstract=False)
            if self._accept(":"):
                width: Node = self._parse_conditional()
                if declarator is None:
                    declarator = Node(
                        NodeKind.DECLARATOR, width.first, width.last,
                        name=None, name_token=None, pointers=(), star_tokens=(), pointer_depth=0, suffixes=(), nested=None,
                        declares_function=False, parameters=None, own_parameters=None,
                    )
                declarator.children.append(width)
                width.parent = declarator
                declarator.last = width.last
                declarator.fields["bit_width"] = width
            if declarator is not None:
                declarators.append(declarator)
            if not self._accept(","):
                break
        end: Token = self._expect(";")
        return Node(
            NodeKind.FIELD_DECLARATION, first, end, [specifiers.type_node, *declarators],
            specifiers=specifiers,
            qualifiers=frozenset(specifiers.qualifiers),
            type_node=specifiers.type_node,
            declarators=tuple(declarators),
        )

    def _parse_enum(self) -> Node:
        """
            Parse an enum specifier, with or without body.

            Returns
            ----------
            Node
                The ENUM_SPECIFIER node.

            Raises
            ----------
            ParseError
                The specifier is not valid.
        """
        keyword: Token = self._advance()
        self._skip_attributes()
        tag: Token | None = self._peek() if self._peek() is not None and self._peek().kind is TokenKind.IDENTIFIER else None
        if tag is not None:
            self._advance()
        if self._accept(":"):
            self._parse_specifiers("type_name")
        enumerators: list[Node] = []
        has_body: bool = False
        body_open: Token | None = None
        if self._at("{"):
            has_body = True
            body_open = self._advance()
            while not self._at("}"):
                name: Token = self._expect_identifier()
                self._skip_attributes()
                value: Node | None = None
                if self._accept("="):
                    value = self._parse_conditional()
                enumerators.append(Node(NodeKind.ENUMERATOR, name, self._previous, [value], name=name.text, name_token=name, value=value))
                if not self._accept(","):
                    break
        body_close: Token | None = self._expect("}") if has_body else None
        return Node(
            NodeKind.ENUM_SPECIFIER, keyword, self._previous, enumerators,
            name=tag.text if tag is not None else None,
            name_token=tag,
            has_body=has_body,
            body_open=body_open,
            body_close=body_close,
            enumerators=tuple(enumerators),
        )

    # ------------------------------------------------------------------
    # Declarators
    # ------------------------------------------------------------------

    def _starts_nested_declarator(self, abstract: bool) -> bool:
        """
            Whether the current `(` opens a nested declarator rather than a parameter list.

            Parameters
            ----------
            abstract : bool
                True when the declarator may have no name (parameters, type names).

            Returns
            ----------
            bool
                True for a nested declarator.
        """
        if not abstract:
            return True
        following: Token | None = self._peek(1)
        if following is None:
            return False
        if following.text in ("*", "[", "^"):
            return True
        return following.kind is TokenKind.IDENTIFIER and not is_type_name(following.text, self.type_names) and self._at(")", ahead=2)

    def _skip_convention_macros(self) -> None:
        """
            Skip calling-convention or export macros in a declarator (`CJSON_CDECL`, `LUA_API`, `WINAPI`).

            An all-caps identifier followed by `*`, `(` or another identifier cannot be the declared name, since a
            declarator names one thing: it is a macro that expands to an attribute or to nothing.

            Returns
            ----------
            None
        """
        while (token := self._peek()) is not None and token.kind is TokenKind.IDENTIFIER and CONVENTION_MACRO_PATTERN.fullmatch(token.text) and not is_type_name(token.text, self.type_names):
            following: Token | None = self._peek(1)
            if following is None or not (following.text in ("*", "(") or following.kind is TokenKind.IDENTIFIER):
                return
            if following.text == "(" and not self._at("*", ahead=2):
                return
            self._advance()

    def _parse_declarator(self, abstract: bool) -> Node | None:
        """
            Parse a declarator: pointers, then a name or a nested declarator, then array and function suffixes.

            Parameters
            ----------
            abstract : bool
                True when the name is optional (parameters, type names).

            Returns
            ----------
            Node | None
                DECLARATOR or FUNCTION_DECLARATOR node, or None for an empty abstract declarator.

            Raises
            ----------
            ParseError
                The declarator is not valid.
        """
        start: int = self._position
        pointers: list[tuple[str, ...]] = []
        stars: list[Token] = []
        self._skip_convention_macros()
        while self._at("*"):
            stars.append(self._advance())
            qualifiers: list[str] = []
            while (token := self._peek()) is not None and (token.text in QUALIFIER_KEYWORDS or token.text in QUALIFIER_IDENTIFIERS or token.text in ATTRIBUTE_IDENTIFIERS):
                if token.text in ATTRIBUTE_IDENTIFIERS:
                    self._skip_attributes()
                else:
                    qualifiers.append(self._advance().text)
            pointers.append(tuple(qualifiers))
            self._skip_convention_macros()
        self._skip_attributes()
        name_token: Token | None = None
        nested: Node | None = None
        token: Token | None = self._peek()
        if token is not None and token.kind is TokenKind.IDENTIFIER and token.text not in ASM_KEYWORDS:
            name_token = self._advance()
        elif self._at("(") and self._starts_nested_declarator(abstract):
            self._advance()
            nested = self._parse_declarator(abstract)
            self._expect(")")
        elif not abstract:
            raise ParseError("expected a declarator", token)
        children: list[Node | None] = [nested]
        suffixes: list[str] = []
        parameter_lists: list[Node] = []
        while True:
            if self._at("["):
                self._advance()
                while self._at("static", "const", "volatile", "restrict"):
                    self._advance()
                size: Node | None = None
                if self._at("*") and self._at("]", ahead=1):
                    self._advance()
                elif not self._at("]"):
                    size = self._parse_assignment()
                self._expect("]")
                suffixes.append("array")
                children.append(size)
            elif self._at("("):
                parameters: Node = self._parse_parameter_list()
                suffixes.append("function")
                parameter_lists.append(parameters)
                children.append(parameters)
            else:
                break
        self._skip_attributes()
        if self._position == start:
            return None
        name: str | None = name_token.text if name_token is not None else (nested.name if nested is not None else None)
        declares_function: bool
        own_parameters: Node | None = parameter_lists[0] if suffixes and suffixes[0] == "function" else None
        if nested is not None and nested.fields["suffixes"]:
            declares_function = nested.fields["declares_function"]
            function_parameters: Node | None = nested.fields["parameters"]
        elif nested is not None and nested.fields["pointers"]:
            declares_function = False
            function_parameters = None
        else:
            declares_function = own_parameters is not None
            function_parameters = own_parameters
        pointer_depth: int = len(pointers) + (nested.fields["pointer_depth"] if nested is not None else 0)
        return Node(
            NodeKind.FUNCTION_DECLARATOR if "function" in suffixes else NodeKind.DECLARATOR,
            self.tokens[start], self._previous, children,
            name=name,
            name_token=name_token if name_token is not None else (nested.fields["name_token"] if nested is not None else None),
            pointers=tuple(pointers),
            star_tokens=tuple(stars),
            pointer_depth=pointer_depth,
            suffixes=tuple(suffixes),
            nested=nested,
            declares_function=declares_function,
            parameters=function_parameters,
            own_parameters=own_parameters,
        )

    def _parse_parameter_list(self) -> Node:
        """
            Parse a parenthesised parameter list.

            Returns
            ----------
            Node
                The PARAMETER_LIST node; fields `empty` (no parameter at all), `void` (`(void)`) and `variadic`.

            Raises
            ----------
            ParseError
                The list is not valid.
        """
        opening: Token = self._expect("(")
        parameters: list[Node] = []
        variadic: bool = False
        if not self._at(")"):
            while True:
                if self._accept("..."):
                    variadic = True
                    break
                parameters.append(self._parse_parameter())
                if not self._accept(","):
                    break
        closing: Token = self._expect(")")
        void: bool = (
            len(parameters) == 1 and parameters[0].fields["declarator"] is None
            and parameters[0].fields["specifiers"].type_words == ["void"]
        )
        return Node(
            NodeKind.PARAMETER_LIST, opening, closing, parameters,
            parameters=() if void else tuple(parameters),
            empty=not parameters and not variadic,
            void=void,
            variadic=variadic,
        )

    def _parse_parameter(self) -> Node:
        """
            Parse one parameter declaration.

            Returns
            ----------
            Node
                The PARAMETER node.

            Raises
            ----------
            ParseError
                The parameter is not valid.
        """
        start: int = self._position
        specifiers: Specifiers = self._parse_specifiers("parameter")
        if not specifiers.tokens:
            raise ParseError("expected a parameter type", self._peek())
        declarator: Node | None = self._parse_declarator(abstract=True)
        name_token: Token | None = declarator.fields["name_token"] if declarator is not None else None
        type_text: str = " ".join(token.text for token in self.tokens[start:self._position] if token is not name_token)
        return Node(
            NodeKind.PARAMETER, self.tokens[start], self._previous, [specifiers.type_node, declarator],
            name=declarator.name if declarator is not None else None,
            name_token=name_token,
            specifiers=specifiers,
            qualifiers=frozenset(specifiers.qualifiers),
            declarator=declarator,
            pointer_depth=declarator.fields["pointer_depth"] if declarator is not None else 0,
            type_text=type_text,
        )

    def _parse_type_name(self) -> Node:
        """
            Parse an abstract type (casts, `sizeof`, compound literals).

            Returns
            ----------
            Node
                The TYPE_NAME node.

            Raises
            ----------
            ParseError
                The type is not valid.
        """
        start: int = self._position
        specifiers: Specifiers = self._parse_specifiers("type_name")
        if not specifiers.has_type and not specifiers.qualifiers:
            raise ParseError("expected a type", self._peek())
        declarator: Node | None = self._parse_declarator(abstract=True)
        return Node(
            NodeKind.TYPE_NAME, self.tokens[start], self._previous, [specifiers.type_node, declarator],
            specifiers=specifiers,
            declarator=declarator,
            pointer_depth=declarator.fields["pointer_depth"] if declarator is not None else 0,
        )

    def _parse_initializer(self) -> Node:
        """
            `_parse_initializer_level` one nesting level deeper (`_nested`).

            Returns
            ----------
            Node
                The node.
        """
        return self._nested(self._parse_initializer_level, self._peek())

    def _parse_initializer_level(self) -> Node:
        """
            Parse an initialiser: braced list or expression.

            Returns
            ----------
            Node
                The INITIALIZER_LIST node or the expression.

            Raises
            ----------
            ParseError
                The initialiser is not valid.
        """
        if not self._at("{"):
            return self._parse_assignment()
        opening: Token = self._advance()
        items: list[Node] = []
        while not self._at("}"):
            while self._at(".", "["):
                if self._advance().text == ".":
                    self._expect_identifier()
                else:
                    self._parse_conditional()
                    if self._accept("..."):
                        self._parse_conditional()
                    self._expect("]")
            self._accept("=")
            items.append(self._parse_initializer())
            if not self._accept(","):
                break
        closing: Token = self._expect("}")
        return Node(NodeKind.INITIALIZER_LIST, opening, closing, items)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _looks_like_declaration(self) -> bool:
        """
            Whether the block item at the current token is a declaration rather than a statement.

            Returns
            ----------
            bool
                True for a declaration.
        """
        token: Token | None = self._peek()
        if token is None:
            return False
        if token.kind is TokenKind.KEYWORD:
            return token.text in DECLARATION_KEYWORDS
        if token.kind is not TokenKind.IDENTIFIER:
            return False
        if token.text in ATTRIBUTE_IDENTIFIERS or token.text == "__extension__":
            return True
        following: Token | None = self._peek(1)
        if following is None:
            return False
        if is_type_name(token.text, self.type_names):
            return following.kind is TokenKind.IDENTIFIER or following.text in ("*", "(") or following.text in QUALIFIER_KEYWORDS
        if following.kind is TokenKind.IDENTIFIER:
            return following.text not in ASM_KEYWORDS
        ahead: int = 1
        while self._at("*", ahead=ahead):
            ahead += 1
        name: Token | None = self._peek(ahead)
        return ahead > 1 and name is not None and name.kind is TokenKind.IDENTIFIER and self._at(*DECLARATOR_FOLLOWERS, ahead=ahead + 1)

    def _parse_compound(self) -> Node:
        """
            `_parse_compound_level` one nesting level deeper (`_nested`).

            Returns
            ----------
            Node
                The node.
        """
        return self._nested(self._parse_compound_level, self._peek())

    def _parse_compound_level(self) -> Node:
        """
            Parse a block `{ ... }`; invalid items become ERROR nodes.

            Returns
            ----------
            Node
                The COMPOUND_STATEMENT node.

            Raises
            ----------
            ParseError
                The block is not closed before the end of the file.
        """
        opening: Token = self._expect("{")
        items: list[Node] = []
        while not self._at("}"):
            if self._peek() is None:
                raise ParseError("unterminated block", opening)
            start: int = self._position
            self._error_marks.append(len(self.errors))
            try:
                items.append(self._parse_block_item())
                self._error_marks.pop()
            except ParseError:
                items.append(self._recover(start, top_level=False))
        closing: Token = self._advance()
        return Node(NodeKind.COMPOUND_STATEMENT, opening, closing, items)

    def _parse_block_item(self) -> Node:
        """
            Parse one item of a block: declaration or statement.

            Returns
            ----------
            Node
                The item.

            Raises
            ----------
            ParseError
                The item is not valid.
        """
        if self._looks_like_declaration():
            return self._parse_local_declaration()
        return self._parse_statement()

    def _parse_local_declaration(self) -> Node:
        """
            Parse a declaration inside a block or a `for` header.

            Returns
            ----------
            Node
                The DECLARATION or TYPE_DEFINITION node.

            Raises
            ----------
            ParseError
                The declaration is not valid.
        """
        first: Token = self._peek()  # type: ignore[assignment]
        if self._at("_Static_assert", "static_assert"):
            self._advance()
            self._skip_parenthesized()
            return Node(NodeKind.DECLARATION, first, self._expect(";"), static_assert=True, storage=frozenset(), declarators=())
        specifiers: Specifiers = self._parse_specifiers()
        if not specifiers.tokens:
            raise ParseError("expected a declaration", first)
        if self._at(";"):
            return self._declaration_node(first, specifiers, [], self._advance())
        declarator: Node = self._parse_declarator(abstract=False)  # type: ignore[assignment]
        return self._finish_declaration(first, specifiers, declarator)

    def _parse_condition(self) -> Node:
        """
            Parse a parenthesised controlling expression.

            Returns
            ----------
            Node
                The CONDITION node (its span is the expression; the parentheses are in `open_paren` / `close_paren`).

            Raises
            ----------
            ParseError
                The condition is not valid.
        """
        opening: Token = self._expect("(")
        expression: Node = self._parse_expression()
        closing: Token = self._expect(")")
        return Node(NodeKind.CONDITION, expression.first, expression.last, [expression], expression=expression, open_paren=opening, close_paren=closing)

    def _parse_statement(self) -> Node:
        """
            Parse one statement.

            Returns
            ----------
            Node
                The statement node.

            Raises
            ----------
            ParseError
                The statement is not valid.
        """
        token: Token | None = self._peek()
        if token is None:
            raise ParseError("expected a statement", self.tokens[-1] if self.tokens else None)
        text: str = token.text
        if text == "{" and token.kind is TokenKind.PUNCTUATOR:
            return self._parse_compound()
        if token.kind is TokenKind.KEYWORD:
            if text == "if":
                return self._parse_if()
            if text == "while":
                keyword: Token = self._advance()
                condition: Node = self._parse_condition()
                body: Node = self._parse_statement()
                return Node(NodeKind.WHILE_STATEMENT, keyword, body.last, [condition, body], condition=condition, body=body)
            if text == "do":
                keyword = self._advance()
                body = self._parse_statement()
                while_token: Token = self._expect("while")
                condition = self._parse_condition()
                end: Token = self._expect(";")
                return Node(NodeKind.DO_STATEMENT, keyword, end, [body, condition], condition=condition, body=body, while_token=while_token)
            if text == "for":
                return self._parse_for()
            if text == "switch":
                keyword = self._advance()
                condition = self._parse_condition()
                body = self._parse_statement()
                return Node(NodeKind.SWITCH_STATEMENT, keyword, body.last, [condition, body], condition=condition, body=body)
            if text in ("case", "default"):
                keyword = self._advance()
                value: Node | None = None
                if text == "case":
                    value = self._parse_conditional()
                    if self._accept("..."):
                        self._parse_conditional()
                colon: Token = self._expect(":")
                statement: Node | None = None if self._at("}") else self._parse_statement()
                return Node(NodeKind.CASE_STATEMENT, keyword, statement.last if statement else colon, [value, statement], value=value, statement=statement, default=text == "default")
            if text == "return":
                keyword = self._advance()
                value = None if self._at(";") else self._parse_expression()
                end = self._expect(";")
                return Node(NodeKind.RETURN_STATEMENT, keyword, end, [value], value=value)
            if text in ("break", "continue"):
                keyword = self._advance()
                end = self._expect(";")
                return Node(NodeKind.BREAK_STATEMENT if text == "break" else NodeKind.CONTINUE_STATEMENT, keyword, end)
            if text == "goto":
                keyword = self._advance()
                label: Token = self._expect_identifier()
                end = self._expect(";")
                return Node(NodeKind.GOTO_STATEMENT, keyword, end, name=label.text, name_token=label)
        if token.kind is TokenKind.IDENTIFIER and self._at(":", ahead=1):
            label = self._advance()
            colon = self._advance()
            statement = None if self._at("}") else self._parse_statement()
            return Node(NodeKind.LABELED_STATEMENT, label, statement.last if statement else colon, [statement], name=label.text, name_token=label, statement=statement)
        if text == ";" and token.kind is TokenKind.PUNCTUATOR:
            end = self._advance()
            return Node(NodeKind.EXPRESSION_STATEMENT, end, end, expression=None)
        expression: Node = self._parse_expression()
        if expression.kind is NodeKind.CALL_EXPRESSION and expression.fields["name"] is not None and (self._at("{") or self._at(*MACRO_LOOP_BODY_KEYWORDS)):
            body = self._parse_statement()
            return Node(NodeKind.EXPRESSION_STATEMENT, expression.first, body.last, [expression, body], expression=expression, body=body, macro_loop=True)
        end = self._expect(";")
        return Node(NodeKind.EXPRESSION_STATEMENT, expression.first, end, [expression], expression=expression)

    def _parse_if(self) -> Node:
        """
            Parse an `if` statement with its optional `else` branch.

            Returns
            ----------
            Node
                The IF_STATEMENT node.

            Raises
            ----------
            ParseError
                The statement is not valid.
        """
        keyword: Token = self._advance()
        condition: Node = self._parse_condition()
        consequence: Node = self._parse_statement()
        alternative: Node | None = None
        else_token: Token | None = self._accept("else")
        if else_token is not None:
            alternative = self._parse_statement()
        last: Token = alternative.last if alternative is not None else consequence.last  # type: ignore[assignment]
        return Node(
            NodeKind.IF_STATEMENT, keyword, last, [condition, consequence, alternative],
            condition=condition, consequence=consequence, alternative=alternative, else_token=else_token,
        )

    def _parse_for(self) -> Node:
        """
            Parse a `for` loop. Its three header parts are wrapped in FOR_INIT, CONDITION and FOR_UPDATE nodes.

            Returns
            ----------
            Node
                The FOR_STATEMENT node.

            Raises
            ----------
            ParseError
                The loop is not valid.
        """
        keyword: Token = self._advance()
        opening: Token = self._expect("(")
        init: Node | None = None
        if self._at(";"):
            self._advance()
        elif self._looks_like_declaration():
            declaration: Node = self._parse_local_declaration()
            init = Node(NodeKind.FOR_INIT, declaration.first, declaration.last, [declaration], declaration=declaration)
        else:
            expression: Node = self._parse_expression()
            init = Node(NodeKind.FOR_INIT, expression.first, expression.last, [expression], expression=expression)
            self._expect(";")
        condition: Node | None = None
        if not self._at(";"):
            expression = self._parse_expression()
            condition = Node(NodeKind.CONDITION, expression.first, expression.last, [expression], expression=expression)
        self._expect(";")
        update: Node | None = None
        if not self._at(")"):
            expression = self._parse_expression()
            update = Node(NodeKind.FOR_UPDATE, expression.first, expression.last, [expression], expression=expression)
        closing: Token = self._expect(")")
        body: Node = self._parse_statement()
        return Node(
            NodeKind.FOR_STATEMENT, keyword, body.last, [init, condition, update, body],
            init=init, condition=condition, update=update, body=body, open_paren=opening, close_paren=closing,
        )

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _parse_expression(self) -> Node:
        """
            `_parse_expression_level` one nesting level deeper (`_nested`).

            Returns
            ----------
            Node
                The node.
        """
        return self._nested(self._parse_expression_level, self._peek())

    def _parse_expression_level(self) -> Node:
        """
            Parse an expression, comma operator included.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        first: Node = self._parse_assignment()
        if not self._at(","):
            return first
        items: list[Node] = [first]
        while self._accept(","):
            items.append(self._parse_assignment())
        return Node(NodeKind.COMMA_EXPRESSION, first.first, items[-1].last, items, operands=tuple(items))

    def _parse_assignment(self) -> Node:
        """
            Parse an assignment expression (right-associative).

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        left: Node = self._parse_conditional()
        token: Token | None = self._peek()
        if token is not None and token.kind is TokenKind.PUNCTUATOR and token.text in ASSIGNMENT_OPERATORS:
            operator: Token = self._advance()
            right: Node = self._parse_assignment()
            return Node(NodeKind.ASSIGNMENT_EXPRESSION, left.first, right.last, [left, right], operator=operator.text, operator_token=operator, left=left, right=right)
        return left

    def _parse_conditional(self) -> Node:
        """
            Parse a conditional (ternary) expression.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        condition: Node = self._parse_binary(1)
        if not self._at("?"):
            return condition
        question: Token = self._advance()
        consequence: Node = self._parse_expression()
        colon: Token = self._expect(":")
        alternative: Node = self._parse_conditional()
        return Node(
            NodeKind.CONDITIONAL_EXPRESSION, condition.first, alternative.last, [condition, consequence, alternative],
            condition=condition, consequence=consequence, alternative=alternative, question_token=question, colon_token=colon,
        )

    def _parse_binary(self, minimum: int) -> Node:
        """
            Parse binary operators by precedence climbing.

            Parameters
            ----------
            minimum : int
                Lowest precedence accepted at this level.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        left: Node = self._parse_cast()
        while (token := self._peek()) is not None and token.kind is TokenKind.PUNCTUATOR and BINARY_PRECEDENCE.get(token.text, 0) >= minimum:
            precedence: int = BINARY_PRECEDENCE[token.text]
            operator: Token = self._advance()
            right: Node = self._parse_binary(precedence + 1)
            kind: NodeKind = NodeKind.LOGICAL_EXPRESSION if operator.text in ("&&", "||") else NodeKind.BINARY_EXPRESSION
            left = Node(kind, left.first, right.last, [left, right], operator=operator.text, operator_token=operator, left=left, right=right)
        return left

    def _starts_type_name(self, ahead: int) -> bool:
        """
            Whether the token at `ahead` starts a type name (to tell a cast from a parenthesised expression).

            Parameters
            ----------
            ahead : int
                Distance from the current token.

            Returns
            ----------
            bool
                True when a type name starts there.
        """
        token: Token | None = self._peek(ahead)
        if token is None:
            return False
        if token.kind is TokenKind.KEYWORD:
            return token.text in TYPE_KEYWORDS | QUALIFIER_KEYWORDS | PARENTHESIZED_SPECIFIERS | {"struct", "union", "enum"}
        if token.kind is not TokenKind.IDENTIFIER:
            return False
        if is_type_name(token.text, self.type_names):
            return True
        stars: int = 1
        while self._at("*", ahead=ahead + stars):
            stars += 1
        if stars > 1:
            return self._at(")", ahead=ahead + stars)
        if not self._at(")", ahead=ahead + 1):
            return False
        operand: Token | None = self._peek(ahead + 2)
        return operand is not None and (operand.kind in CAST_OPERAND_KINDS or (operand.kind is TokenKind.PUNCTUATOR and operand.text in ("~", "!")))

    def _pointer_type_argument(self) -> bool:
        """
            Whether the argument is a name followed only by `*` up to `,` or `)` (`cast(GCObject *, p)`; plan 37,
            HARDEN-25): no expression ends with `*`, so it is a pointer type name.

            Returns
            ----------
            bool
                True for such an argument.
        """
        ahead: int = 1
        while self._at("*", ahead=ahead):
            ahead += 1
        return ahead > 1 and (self._at(",", ahead=ahead) or self._at(")", ahead=ahead))

    def _parse_argument(self) -> Node:
        """
            Parse one argument of a call: an expression, or a type name when the argument is only a type (a macro
            such as `offsetof(struct s, f)`, `va_arg(ap, int)` or `sizeof_field(struct s, f)`, plan 36 POLISH-08). A
            type name starts with a type keyword or a known typedef name (never the `_t` suffix guess alone, which a
            variable may carry) and must be followed by `,` or `)`; anything else is read as an expression.

            Returns
            ----------
            Node
                The expression, or the TYPE_NAME node.

            Raises
            ----------
            ParseError
                The argument is not valid.
        """
        token: Token | None = self._peek()
        typed: bool = token is not None and (
            (token.kind is TokenKind.KEYWORD and self._starts_type_name(0))
            or (token.kind is TokenKind.IDENTIFIER and (token.text in self.type_names or token.text in STANDARD_TYPE_NAMES or self._pointer_type_argument()))
        )
        if typed:
            start: int = self._position
            recorded: int = len(self.errors)
            type_name: Node | None = None
            try:
                type_name = self._parse_type_name()
            except ParseError:
                type_name = None
            if type_name is not None and (self._at(",") or self._at(")")):
                return type_name
            self._position = start
            del self.errors[recorded:]
        return self._parse_assignment()

    def _parse_cast(self) -> Node:
        """
            Parse a cast or compound literal, or fall back to a unary expression.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        if self._at("(") and self._starts_type_name(1):
            opening: Token = self._advance()
            type_name: Node = self._parse_type_name()
            self._expect(")")
            if self._at("{"):
                initializer: Node = self._parse_initializer()
                literal: Node = Node(NodeKind.COMPOUND_LITERAL, opening, initializer.last, [type_name, initializer], type=type_name, value=initializer)
                return self._parse_postfix_operators(literal)
            operand: Node = self._parse_cast()
            return Node(NodeKind.CAST_EXPRESSION, opening, operand.last, [type_name, operand], type=type_name, value=operand)
        return self._parse_unary()

    def _parse_unary(self) -> Node:
        """
            Parse prefix operators, `sizeof` and `_Alignof`.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        token: Token | None = self._peek()
        if token is None:
            raise ParseError("expected an expression", self.tokens[-1] if self.tokens else None)
        if token.kind is TokenKind.PUNCTUATOR and token.text in ("++", "--"):
            operator: Token = self._advance()
            operand: Node = self._parse_unary()
            return Node(NodeKind.UPDATE_EXPRESSION, operator, operand.last, [operand], operator=operator.text, operator_token=operator, prefix=True, operand=operand)
        if token.kind is TokenKind.PUNCTUATOR and token.text in UNARY_OPERATORS:
            operator = self._advance()
            operand = self._parse_cast()
            return Node(NodeKind.UNARY_EXPRESSION, operator, operand.last, [operand], operator=operator.text, operator_token=operator, operand=operand)
        if token.text in ("sizeof", "_Alignof", "alignof") and token.kind is TokenKind.KEYWORD:
            keyword: Token = self._advance()
            if self._at("(") and self._starts_type_name(1):
                self._advance()
                type_name: Node = self._parse_type_name()
                closing: Token = self._expect(")")
                return Node(NodeKind.SIZEOF_EXPRESSION, keyword, closing, [type_name], operator=keyword.text, type=type_name, value=None)
            operand = self._parse_unary()
            return Node(NodeKind.SIZEOF_EXPRESSION, keyword, operand.last, [operand], operator=keyword.text, type=None, value=operand)
        return self._parse_postfix_operators(self._parse_primary())

    def _parse_postfix_operators(self, expression: Node) -> Node:
        """
            Parse calls, subscripts, member accesses and postfix `++` / `--` after an expression.

            Parameters
            ----------
            expression : Node
                The operand already parsed.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                The expression is not valid.
        """
        while (token := self._peek()) is not None and token.kind is TokenKind.PUNCTUATOR:
            if token.text == "[":
                self._advance()
                index: Node = self._parse_expression()
                closing: Token = self._expect("]")
                expression = Node(NodeKind.SUBSCRIPT_EXPRESSION, expression.first, closing, [expression, index], value=expression, index=index)
            elif token.text == "(":
                opening: Token = self._advance()
                arguments: list[Node] = []
                if not self._at(")"):
                    arguments.append(self._parse_argument())
                    while self._accept(","):
                        arguments.append(self._parse_argument())
                closing = self._expect(")")
                callee_name: str | None = expression.name if expression.kind is NodeKind.IDENTIFIER else None
                expression = Node(
                    NodeKind.CALL_EXPRESSION, expression.first, closing, [expression, *arguments],
                    name=callee_name, function=expression, arguments=tuple(arguments), open_paren=opening, close_paren=closing,
                )
            elif token.text in (".", "->"):
                operator: Token = self._advance()
                member: Token = self._expect_identifier()
                expression = Node(NodeKind.MEMBER_EXPRESSION, expression.first, member, [expression], operator=operator.text, operator_token=operator, value=expression, field=member.text)
            elif token.text in ("++", "--"):
                operator = self._advance()
                expression = Node(NodeKind.UPDATE_EXPRESSION, expression.first, operator, [expression], operator=operator.text, operator_token=operator, prefix=False, operand=expression)
            else:
                break
        return expression

    def _string_literal(self, start: int) -> Node:
        """
            Read adjacent string literals from `start`, with the macro names between them (`"a" PRId64 "b"`,
            `LUA_GNAME "."`; plan 37, HARDEN-25): a name next to a string can only be a macro that expands to one.

            Parameters
            ----------
            start : int
                Index of the first token (a string or a macro name).

            Returns
            ----------
            Node
                The STRING_LITERAL node.
        """
        self._position = start + 1
        while (following := self._peek()) is not None:
            if following.kind is TokenKind.STRING:
                self._advance()
            elif following.kind is TokenKind.IDENTIFIER and (self._previous.kind is TokenKind.STRING or ((after := self._peek(1)) is not None and after.kind is TokenKind.STRING)):
                self._advance()
            else:
                break
        parts: list[Token] = self.tokens[start:self._position]
        return Node(NodeKind.STRING_LITERAL, parts[0], parts[-1], value=" ".join(part.text for part in parts))

    def _parse_primary(self) -> Node:
        """
            Parse a primary expression: name, constant, string, parenthesised expression or GNU statement
            expression.

            Returns
            ----------
            Node
                The expression node.

            Raises
            ----------
            ParseError
                No primary expression starts here.
        """
        token: Token = self._advance()
        if token.kind is TokenKind.IDENTIFIER or (token.kind is TokenKind.KEYWORD and token.text in CONSTANT_KEYWORDS):
            if token.text in ASM_KEYWORDS and self._at("(", "volatile", "__volatile__", "goto", "inline"):
                self._position -= 1
                return self._parse_opaque_call()
            if token.kind is TokenKind.IDENTIFIER and (following := self._peek()) is not None and following.kind is TokenKind.STRING:
                return self._string_literal(self._position - 1)
            return Node(NodeKind.IDENTIFIER, token, token, name=token.text, constant=token.kind is TokenKind.KEYWORD)
        if token.kind is TokenKind.KEYWORD and token.text == "_Generic":
            self._position -= 1
            return self._parse_opaque_call()
        if token.kind is TokenKind.NUMBER:
            return Node(NodeKind.NUMBER_LITERAL, token, token, value=token.text)
        if token.kind is TokenKind.CHAR:
            return Node(NodeKind.CHAR_LITERAL, token, token, value=token.text)
        if token.kind is TokenKind.STRING:
            return self._string_literal(self._position - 1)
        if token.text == "(" and token.kind is TokenKind.PUNCTUATOR:
            if self._at("{"):
                block: Node = self._parse_compound()
                closing: Token = self._expect(")")
                return Node(NodeKind.PARENTHESIZED_EXPRESSION, token, closing, [block], expression=block, statement_expression=True)
            expression: Node = self._parse_expression()
            closing = self._expect(")")
            return Node(NodeKind.PARENTHESIZED_EXPRESSION, token, closing, [expression], expression=expression, statement_expression=False)
        raise ParseError("expected an expression", token)

    def _parse_opaque_call(self) -> Node:
        """
            Parse `_Generic(...)` or `asm(...)` as a call whose arguments are skipped.

            Returns
            ----------
            Node
                The CALL_EXPRESSION node (no argument nodes).

            Raises
            ----------
            ParseError
                The parentheses are not balanced.
        """
        name: Token = self._advance()
        while self._at("volatile", "__volatile__", "goto", "inline"):
            self._advance()
        opening: Token | None = self._peek()
        self._skip_parenthesized()
        callee: Node = Node(NodeKind.IDENTIFIER, name, name, name=name.text, constant=False)
        return Node(
            NodeKind.CALL_EXPRESSION, name, self._previous, [callee],
            name=name.text, function=callee, arguments=(), open_paren=opening, close_paren=self._previous, opaque=True,
        )


def parse_tokens(tokens: Iterable[Token], type_names: Iterable[str] = ()) -> tuple[Node, tuple[Node, ...]]:
    """
        Parse the tokens of a C or H file.

        Parameters
        ----------
        tokens : Iterable[Token]
            Every token of the file.
        type_names : Iterable[str]
            Typedef names known before parsing.

        Returns
        ----------
        tuple[Node, tuple[Node, ...]]
            The TRANSLATION_UNIT node and the ERROR nodes; a file whose parse exhausts the Python stack despite
            `PARSE_DEPTH_LIMIT` is one ERROR region (plan 37, HARDEN-07), never a crash of the run.
    """
    parser: Parser = Parser(tokens, type_names)
    try:
        tree: Node = parser.parse()
    except RecursionError:
        first: Token | None = parser.tokens[0] if parser.tokens else None
        last: Token | None = parser.tokens[-1] if parser.tokens else None
        region: Node = Node(NodeKind.ERROR, first, last, [])
        return Node(NodeKind.TRANSLATION_UNIT, first, last, [region]), (region,)
    return tree, tuple(parser.errors)
