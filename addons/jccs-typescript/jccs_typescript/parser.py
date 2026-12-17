"""
    Error-tolerant recursive-descent parser of TypeScript files (plan 27, sections 5.3 and 5.4): modules, declarations,
    classes, statements and expressions (precedence climbing), with the type syntax of `jccs_typescript.type_syntax` and the
    JSX of `jccs_typescript.jsx`. It reads the significant tokens of a lazy `TokenStream` and calls its rescanning entry
    points where the grammar decides (TS-06). Ambiguities are decided by the lookahead rules of the TypeScript compiler
    (TS-07): bounded speculative parses that backtrack through `mark` and `reset`.

    Automatic semicolon insertion follows ECMAScript section 12.10: each statement records its `terminator` and the
    offset of its `;` or of the virtual semicolon (`terminator_offset`). A region the grammar cannot parse becomes an
    `error` node that ends at the next `;` of its level, at a line break followed by a statement keyword (or a class
    member), or after a balanced `{...}`; parsing resumes after it. Nesting deeper than `MAX_DEPTH` becomes one `error`
    node instead of a recursion error. Walks of the parser are loops; recursion is bounded by the nesting limit.
"""
from typing import Any

from jccs_typescript.constants import (
    ASSIGNMENT_OPERATORS, BINARY_PRECEDENCE, EMPTY_FIELDS, LOGICAL_OPERATORS, MAX_DEPTH, MEMBER_MODIFIERS, PARAMETER_MODIFIERS, RECOVER_MEMBER,
    RECOVER_STATEMENT, REGEX_AFTER_KEYWORDS, STATEMENT_KEYWORDS, TERMINATOR_ASI_BRACE, TERMINATOR_ASI_DO_WHILE, TERMINATOR_ASI_EOF, TERMINATOR_ASI_NEWLINE,
    TERMINATOR_COMMA, TERMINATOR_EXPLICIT, TERMINATOR_NONE, VISIBILITIES,
)
from jccs_typescript.errors import ParseFailure, TooDeep
from jccs_typescript.jsx import JsxParser
from jccs_typescript.lexer import TokenStream, TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.type_syntax import TypeParser


__all__ = ["Parser", "parse"]


# Lookahead answer: the tokens certainly start an arrow function.
ARROW_YES: int = 1

# Lookahead answer: the tokens certainly do not start an arrow function.
ARROW_NO: int = 0

# Lookahead answer: a speculative parse decides.
ARROW_MAYBE: int = 2

# Keyword tokens that may start an expression.
EXPRESSION_KEYWORDS: frozenset[str] = frozenset({
    "this", "super", "null", "true", "false", "function", "class", "new", "typeof", "void", "delete", "import",
})

# Punctuators that may start an expression.
EXPRESSION_PUNCTUATORS: frozenset[str] = frozenset({
    "(", "[", "{", "+", "-", "!", "~", "++", "--", "/", "/=", "<", "@", "#", "...",
})

# Token kinds that start an expression whatever their text.
EXPRESSION_START_KINDS: frozenset[str] = frozenset({
    "identifier", "number", "bigint", "string", "template_string", "template_head", "regex", "private_name",
})

# Token kinds after which `await` outside an async function is the operator (same line only).
AWAIT_OPERAND_KINDS: frozenset[str] = frozenset({
    "identifier", "keyword", "number", "bigint", "string", "template_string", "template_head", "private_name",
})

# Token kinds that may name a property (with `[` for computed names).
PROPERTY_NAME_KINDS: frozenset[str] = frozenset({"identifier", "keyword", "string", "number", "bigint", "private_name"})

# Punctuators after a word that make it a property name rather than a modifier (`get(`, `static =`, `async:`).
NOT_AFTER_MODIFIER: frozenset[str] = frozenset({"(", "=", ":", ";", "?", "!", "<", ",", "}", ")", "=>", "."})


def is_expression_start(token: TsToken) -> bool:
    """
        Whether a token may start an expression.

        Parameters
        ----------
        token : TsToken
            The token.

        Returns
        ----------
        bool
            True when an expression may start with it.
    """
    kind: str = token.kind
    if kind in EXPRESSION_START_KINDS:
        return True
    if kind == "keyword":
        return token.text in EXPRESSION_KEYWORDS
    return kind == "punctuator" and (token.text in EXPRESSION_PUNCTUATORS or token.text.startswith("<"))


class Parser(TypeParser, JsxParser):
    """
        Parser of one TypeScript text. `parse_items` gives the top-level nodes; the token stream then holds every token
        of the parse, rescans included.

        Attributes
        ----------
        stream : TokenStream
            The lazy lexer.
        jsx : bool
            Whether JSX syntax is on (kind `tsx`); angle-bracket type assertions are then off.
        ambient : bool
            Whether the file is a declaration file (every declaration is ambient).
        tok : TsToken
            Current significant token (the `eof` sentinel at the end).
        prev : TsToken | None
            Last consumed significant token.
        nl : bool
            Whether a line break precedes the current token.
    """

    def __init__(self, text: str, jsx: bool = False, ambient: bool = False) -> None:
        """
            Prepare the parser of a text.

            Parameters
            ----------
            text : str
                Decoded content of the file.
            jsx : bool
                JSX syntax on (kind `tsx`).
            ambient : bool
                Declaration file (kind `declaration`).

            Returns
            ----------
            None
                Nothing.
        """
        self.stream: TokenStream = TokenStream(text)
        self.eof: TsToken = self.stream.eof
        self.jsx: bool = jsx
        self.ambient: bool = ambient
        self.i: int = 0
        self.tok: TsToken = self.stream.at(0)
        self.nl: bool = self.stream.newline_before(0)
        self.prev: TsToken | None = None
        self.depth: int = 0
        self.in_generator: bool = False
        self.in_async: bool = True
        self.no_conditional: bool = False
        self.failed_arrows: set[int] = set()

    # -----------------------------------------------------------------------
    # Tokens
    # -----------------------------------------------------------------------

    def advance(self) -> TsToken:
        """
            Consume the current token.

            Returns
            ----------
            TsToken
                The consumed token.
        """
        token: TsToken = self.tok
        self.prev = token
        self.i += 1
        stream: TokenStream = self.stream
        self.tok = stream.at(self.i)
        self.nl = stream.newline_before(self.i)
        return token

    def peek(self, distance: int = 1) -> TsToken:
        """
            Significant token after the current one.

            Parameters
            ----------
            distance : int
                1 for the next token.

            Returns
            ----------
            TsToken
                The token (`eof` past the end).
        """
        return self.stream.at(self.i + distance)

    def peek_nl(self, distance: int = 1) -> bool:
        """
            Whether a line break precedes a token after the current one.

            Parameters
            ----------
            distance : int
                1 for the next token.

            Returns
            ----------
            bool
                True after a line break.
        """
        return self.stream.newline_before(self.i + distance)

    def at_punct(self, text: str) -> bool:
        """
            Whether the current token is a punctuator.

            Parameters
            ----------
            text : str
                Its text.

            Returns
            ----------
            bool
                True when it is.
        """
        return self.tok.text == text and self.tok.kind == "punctuator"

    def at_word(self, text: str) -> bool:
        """
            Whether the current token is a keyword or an identifier of a text.

            Parameters
            ----------
            text : str
                Its text.

            Returns
            ----------
            bool
                True when it is.
        """
        return self.tok.text == text and self.tok.kind in ("identifier", "keyword")

    def expect(self, text: str) -> TsToken:
        """
            Consume a punctuator or a word of a text.

            Parameters
            ----------
            text : str
                The expected text.

            Returns
            ----------
            TsToken
                The consumed token.

            Raises
            ----------
            ParseFailure
                The current token is another one.
        """
        token: TsToken = self.tok
        if token.text != text or token.kind not in ("punctuator", "keyword", "identifier"):
            raise ParseFailure(f"'{text}' expected, found {token.text or 'the end of the file'!r}")
        return self.advance()

    def optional(self, text: str) -> TsToken | None:
        """
            Consume a punctuator of a text when it is the current token.

            Parameters
            ----------
            text : str
                The text.

            Returns
            ----------
            TsToken | None
                The consumed token, or None.
        """
        if self.tok.text == text and self.tok.kind == "punctuator":
            return self.advance()
        return None

    def contextual(self, text: str) -> TsToken:
        """
            Consume an identifier used as a contextual keyword and record its role.

            Parameters
            ----------
            text : str
                The keyword.

            Returns
            ----------
            TsToken
                The consumed token.

            Raises
            ----------
            ParseFailure
                The current token is another one.
        """
        token: TsToken = self.expect(text)
        if token.kind == "identifier":
            token.keyword = text
        return token

    def name_token(self) -> TsToken:
        """
            Consume an identifier.

            Returns
            ----------
            TsToken
                The identifier.

            Raises
            ----------
            ParseFailure
                The current token is not an identifier.
        """
        if self.tok.kind != "identifier":
            raise ParseFailure(f"identifier expected, found {self.tok.text or 'the end of the file'!r}")
        return self.advance()

    def rescan(self, method: Any) -> TsToken:
        """
            Rescan the current token with an entry point of the stream.

            Parameters
            ----------
            method : Any
                A `rescan_*` method of the stream.

            Returns
            ----------
            TsToken
                The new current token.
        """
        self.tok = method(self.i)
        self.nl = self.stream.newline_before(self.i)
        return self.tok

    def mark(self) -> tuple[Any, ...]:
        """
            State to come back to after a speculative parse.

            Returns
            ----------
            tuple[Any, ...]
                The state.
        """
        return self.stream.mark(self.i), self.prev, self.depth, self.in_generator, self.in_async, self.no_conditional

    def reset(self, state: tuple[Any, ...]) -> None:
        """
            Come back to a state of `mark`.

            Parameters
            ----------
            state : tuple[Any, ...]
                The state.

            Returns
            ----------
            None
                Nothing.
        """
        stream_mark, self.prev, self.depth, self.in_generator, self.in_async, self.no_conditional = state
        self.stream.reset(stream_mark)
        self.i = stream_mark[0]
        self.tok = self.stream.at(self.i)
        self.nl = self.stream.newline_before(self.i)

    def enter(self) -> None:
        """
            One more level of nesting.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            TooDeep
                The nesting is deeper than MAX_DEPTH.
        """
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise TooDeep(f"nesting deeper than {MAX_DEPTH} levels")

    def node(self, kind: str, first: TsToken | None, children: Any = (), fields: dict[str, Any] | None = None) -> TsNode:
        """
            Create a node that ends at the last consumed token.

            Parameters
            ----------
            kind : str
                Kind of the node.
            first : TsToken | None
                Its first token.
            children : Any
                Child nodes in source order (None entries are dropped).
            fields : dict[str, Any] | None
                Named parts and facts.

            Returns
            ----------
            TsNode
                The node.
        """
        return TsNode(kind, first, self.prev, tuple(child for child in children if child is not None), fields or EMPTY_FIELDS)

    def terminate(self, fields: dict[str, Any]) -> None:
        """
            End a statement: an explicit `;`, or automatic semicolon insertion at the end of the file, at a line break,
            or before a `}` on the same line, in this order of precedence (plan 27, section 5.4). Records `terminator`
            and `terminator_offset`.

            Parameters
            ----------
            fields : dict[str, Any]
                Fields of the statement; updated.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ParseFailure
                No `;` and no semicolon insertion applies.
        """
        token: TsToken = self.tok
        if token.kind == "punctuator" and token.text == ";":
            fields["terminator"] = TERMINATOR_EXPLICIT
            fields["terminator_offset"] = token.offset
            self.advance()
            return
        if token is self.eof:
            fields["terminator"] = TERMINATOR_ASI_EOF
        elif self.nl:
            fields["terminator"] = TERMINATOR_ASI_NEWLINE
        elif token.kind == "punctuator" and token.text == "}":
            fields["terminator"] = TERMINATOR_ASI_BRACE
        else:
            raise ParseFailure(f"';' expected, found {token.text!r}")
        fields["terminator_offset"] = self.prev.offset + len(self.prev.text) if self.prev is not None else 0

    def terminate_member(self, fields: dict[str, Any]) -> None:
        """
            End a member of an interface or a type literal: `;`, `,`, a line break or `}` (plan 27, section 5.4).

            Parameters
            ----------
            fields : dict[str, Any]
                Fields of the member; updated.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ParseFailure
                No separator.
        """
        token: TsToken = self.tok
        if token.kind == "punctuator" and token.text == ",":
            fields["terminator"] = TERMINATOR_COMMA
            fields["terminator_offset"] = token.offset
            self.advance()
            return
        self.terminate(fields)

    # -----------------------------------------------------------------------
    # Error recovery
    # -----------------------------------------------------------------------

    def recover(self, state: tuple[Any, ...], reason: str, mode: int) -> TsNode:
        """
            Turn the region of a statement or member the grammar could not parse into an `error` node: back to its
            first token, then skip with balanced brackets up to the next `;` of its level (consumed), the `}` that
            closes the enclosing body (not consumed), a line break followed by a statement keyword (or a member start),
            or a balanced `{...}` followed by a line break.

            Parameters
            ----------
            state : tuple[Any, ...]
                Mark taken at the first token of the region.
            reason : str
                Why the region could not be parsed.
            mode : int
                RECOVER_STATEMENT or RECOVER_MEMBER.

            Returns
            ----------
            TsNode
                The `error` node (at least one token).
        """
        self.reset(state)
        first: TsToken = self.tok
        stack: list[str] = []
        blocks: list[int] = [0]
        self.skip_one(stack, blocks)
        while self.tok is not self.eof:
            token: TsToken = self.tok
            kind: str = token.kind
            text: str = token.text
            open_block: bool = blocks[0] > 0
            if kind == "punctuator":
                if not stack and text == ";":
                    self.advance()
                    break
                if text == "}" and not open_block:
                    break
            if self.nl and not open_block and self.starts_region(token, mode):
                break
            if self.skip_one(stack, blocks) and not stack:
                if self.at_punct(";"):
                    self.advance()
                    break
                if self.nl:
                    break
        return self.node("error", first, (), {"reason": reason})

    def starts_region(self, token: TsToken, mode: int) -> bool:
        """
            Whether a token after a line break ends an error region: a statement keyword, or in a member sequence any
            token that may start a member.

            Parameters
            ----------
            token : TsToken
                The token.
            mode : int
                RECOVER_STATEMENT or RECOVER_MEMBER.

            Returns
            ----------
            bool
                True when the region ends before it.
        """
        if token.kind in ("identifier", "keyword") and token.text in STATEMENT_KEYWORDS:
            return True
        if mode == RECOVER_MEMBER:
            return token.kind in PROPERTY_NAME_KINDS or token.text in ("[", "@", "*", "(", "<")
        return token.kind == "punctuator" and token.text == "@"

    def skip_one(self, stack: list[str], blocks: list[int]) -> bool:
        """
            Consume one token of an error region, keeping track of the brackets and template substitutions; a `/` that
            follows an operator is rescanned as a regular expression, a `}` that closes a substitution as a template.

            Parameters
            ----------
            stack : list[str]
                Open `{`, `(`, `[` and `T` (template substitution); updated.
            blocks : list[int]
                One item: how many `{` and `T` the stack holds (kept so that no step scans the stack); updated.

            Returns
            ----------
            bool
                True when the token was a `}` that closed a `{`.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        text: str = token.text
        closed: bool = False
        if kind == "punctuator":
            if text in ("/", "/="):
                previous: TsToken | None = self.prev
                if previous is None or (previous.kind == "punctuator" and previous.text not in (")", "]", "}", "<")) or (
                        previous.kind == "keyword" and previous.text in REGEX_AFTER_KEYWORDS):
                    self.rescan(self.stream.rescan_slash)
            elif text in ("{", "(", "["):
                stack.append(text)
                if text == "{":
                    blocks[0] += 1
            elif text == "}":
                while stack and stack[-1] not in ("{", "T"):
                    stack.pop()
                if stack and stack[-1] == "T":
                    if self.rescan(self.stream.rescan_template).kind == "template_tail":
                        stack.pop()
                        blocks[0] -= 1
                elif stack:
                    stack.pop()
                    blocks[0] -= 1
                    closed = True
            elif text in (")", "]"):
                if stack and stack[-1] == ("(" if text == ")" else "["):
                    stack.pop()
        elif kind == "template_head":
            stack.append("T")
            blocks[0] += 1
        self.advance()
        return closed

    def guarded(self, parse: Any, mode: int) -> TsNode:
        """
            Run the parse of one statement or member; a region it cannot parse becomes an `error` node.

            Parameters
            ----------
            parse : Any
                The parse method (no argument).
            mode : int
                RECOVER_STATEMENT or RECOVER_MEMBER.

            Returns
            ----------
            TsNode
                The parsed node or the `error` node.
        """
        state: tuple[Any, ...] = self.mark()
        try:
            return parse()
        except ParseFailure as failure:
            return self.recover(state, str(failure), mode)
        except RecursionError:
            return self.recover(state, f"nesting deeper than {MAX_DEPTH} levels", mode)

    # -----------------------------------------------------------------------
    # Statements
    # -----------------------------------------------------------------------

    def parse_items(self) -> list[TsNode]:
        """
            Every top-level statement of the file; a stray `}` becomes an `error` node.

            Returns
            ----------
            list[TsNode]
                The nodes, in source order.
        """
        return self.parse_statements(False)

    def parse_statements(self, in_block: bool) -> list[TsNode]:
        """
            A statement sequence, up to the closing `}` of a block (not consumed) or the end of the file.

            Parameters
            ----------
            in_block : bool
                Whether a `}` ends the sequence (else a stray `}` is an error node).

            Returns
            ----------
            list[TsNode]
                The statements.
        """
        items: list[TsNode] = []
        while True:
            token: TsToken = self.tok
            if token is self.eof:
                break
            if token.kind == "punctuator" and token.text == "}":
                if in_block:
                    break
                self.advance()
                items.append(self.node("error", token, (), {"reason": "unexpected '}'"}))
                continue
            items.append(self.guarded(self.parse_statement, RECOVER_STATEMENT))
        return items

    def parse_statement(self) -> TsNode:
        """
            One statement or declaration (plan 27, section 5.3), with the contextual-keyword rules of the
            "Ambiguities" table.

            Returns
            ----------
            TsNode
                The node.

            Raises
            ----------
            ParseFailure
                The statement cannot be parsed.
        """
        self.enter()
        token: TsToken = self.tok
        kind: str = token.kind
        text: str = token.text
        result: TsNode
        if kind == "keyword":
            result = self.parse_keyword_statement(token, text)
        elif kind == "identifier":
            result = self.parse_word_statement(token, text)
        elif kind == "punctuator" and text == "{":
            result = self.parse_block(True)
        elif kind == "punctuator" and text == ";":
            self.advance()
            result = self.node("empty_statement", token, (), {"terminator": TERMINATOR_EXPLICIT, "terminator_offset": token.offset})
        elif kind == "punctuator" and text == "@":
            result = self.parse_decorated(token)
        else:
            result = self.parse_expression_statement(token)
        self.depth -= 1
        return result

    def parse_keyword_statement(self, token: TsToken, text: str) -> TsNode:
        """
            A statement that starts with a reserved word.

            Parameters
            ----------
            token : TsToken
                The keyword.
            text : str
                Its text.

            Returns
            ----------
            TsNode
                The node.
        """
        if text in ("var", "const"):
            if text == "const" and self.peek().text == "enum":
                self.advance()
                return self.parse_enum(token, {"const": True})
            self.advance()
            return self.parse_variable_statement(token, text, {})
        if text == "function":
            return self.parse_function(token, "function_declaration", {})
        if text == "class":
            return self.parse_class(token, "class_declaration", [], {})
        if text == "if":
            return self.parse_if()
        if text == "for":
            return self.parse_for()
        if text == "while":
            self.advance()
            opening, condition, closing = self.parse_condition()
            body: TsNode = self.parse_statement()
            return self.node("while_statement", token, (condition, body), {"condition": condition, "body": body, "open_paren": opening,
                                                                          "close_paren": closing, "terminator": TERMINATOR_NONE})
        if text == "do":
            return self.parse_do()
        if text == "switch":
            return self.parse_switch()
        if text == "try":
            return self.parse_try()
        if text == "return":
            return self.parse_return()
        if text == "throw":
            self.advance()
            if self.nl:
                raise ParseFailure("line break after 'throw'")
            argument: TsNode = self.parse_expression()
            fields: dict[str, Any] = {"argument": argument}
            self.terminate(fields)
            return self.node("throw", token, (argument,), fields)
        if text in ("break", "continue"):
            self.advance()
            fields = {}
            label: TsNode | None = None
            if self.tok.kind == "identifier" and not self.nl:
                label = self.identifier()
                fields["label"] = label.name
            self.terminate(fields)
            return self.node(text, token, (label,), fields)
        if text == "with":
            self.advance()
            opening, condition, closing = self.parse_condition()
            body = self.parse_statement()
            return self.node("with_statement", token, (condition, body), {"object": condition, "body": body, "open_paren": opening,
                                                                         "close_paren": closing, "terminator": TERMINATOR_NONE})
        if text == "debugger":
            self.advance()
            fields = {}
            self.terminate(fields)
            return self.node("debugger_statement", token, (), fields)
        if text == "import" and self.peek().text not in ("(", "."):
            return self.parse_import(token, {})
        if text == "export":
            return self.parse_export(token, [])
        if text == "enum":
            return self.parse_enum(token, {})
        return self.parse_expression_statement(token)

    def parse_word_statement(self, token: TsToken, text: str) -> TsNode:
        """
            A statement that starts with an identifier: contextual declarations (`let`, `using`, `await using`,
            `async function`, `type`, `interface`, `namespace`, `module`, `declare`, `abstract`, `global`), labels, or
            an expression statement.

            Parameters
            ----------
            token : TsToken
                The identifier.
            text : str
                Its text.

            Returns
            ----------
            TsNode
                The node.
        """
        following: TsToken = self.peek()
        same_line: bool = not self.peek_nl()
        if following.kind == "punctuator" and following.text == ":":
            return self.parse_labeled(token)
        if text == "let" and self.let_declaration():
            token.keyword = "let"
            self.advance()
            return self.parse_variable_statement(token, "let", {})
        if text == "using" and same_line and following.kind == "identifier" and following.text not in ("in", "of"):
            token.keyword = "using"
            self.advance()
            return self.parse_variable_statement(token, "using", {})
        if text == "await" and same_line and following.text == "using" and following.kind == "identifier" and not self.peek_nl(2) and self.peek(2).kind == "identifier":
            token.keyword = "await"
            self.advance()
            self.contextual("using")
            return self.parse_variable_statement(token, "await using", {})
        if text == "async" and same_line and following.text == "function" and following.kind == "keyword":
            token.keyword = "async"
            self.advance()
            return self.parse_function(token, "function_declaration", {"async": True})
        if not same_line:
            return self.parse_expression_statement(token)
        if text in ("type", "interface") and following.kind == "identifier":
            token.keyword = text
            if text == "type":
                return self.parse_type_alias(token, {})
            return self.parse_interface(token, {})
        if text in ("namespace", "module") and (following.kind in ("identifier", "string")):
            return self.parse_namespace(token, {})
        if text == "global" and following.text == "{":
            return self.parse_namespace(token, {})
        if text == "abstract" and following.text == "class":
            token.keyword = "abstract"
            self.advance()
            return self.parse_class(token, "class_declaration", [], {"abstract": True})
        if text == "declare" and following.kind in ("identifier", "keyword"):
            return self.parse_declare(token)
        return self.parse_expression_statement(token)

    def let_declaration(self) -> bool:
        """
            Whether `let` starts a declaration: `let [`, `let {` on the same line, or an identifier (plan 27, "let as an
            identifier").

            Returns
            ----------
            bool
                True for a declaration.
        """
        following: TsToken = self.peek()
        if following.kind == "punctuator":
            return following.text == "[" or (following.text == "{" and not self.peek_nl())
        if following.kind == "identifier":
            return following.text not in ("in", "of", "instanceof") or self.peek(2).text in ("=", ":", ",", ";")
        return following.kind == "keyword" and following.text in ("yield", "await")

    def parse_declare(self, token: TsToken) -> TsNode:
        """
            An ambient declaration: `declare` and the declaration it modifies (fields `ambient` and `declare`).

            Parameters
            ----------
            token : TsToken
                The `declare` identifier.

            Returns
            ----------
            TsNode
                The declaration, which starts at `declare`.
        """
        token.keyword = "declare"
        self.advance()
        saved: bool = self.ambient
        self.ambient = True
        try:
            result: TsNode = self.parse_declaration(token, {"ambient": True, "declare": True})
        finally:
            self.ambient = saved
        return result

    def parse_declaration(self, first: TsToken, fields: dict[str, Any], decorators: list[TsNode] | None = None) -> TsNode:
        """
            A declaration after modifiers (`declare`, `export`): variables, functions, classes, interfaces, type
            aliases, enumerations, namespaces and modules.

            Parameters
            ----------
            first : TsToken
                First token of the whole declaration (its first modifier).
            fields : dict[str, Any]
                Fields the modifiers give.
            decorators : list[TsNode] | None
                Decorators of a class.

            Returns
            ----------
            TsNode
                The node.

            Raises
            ----------
            ParseFailure
                No declaration follows.
        """
        token: TsToken = self.tok
        text: str = token.text
        following: TsToken = self.peek()
        if token.kind == "keyword":
            if text in ("var", "const") and not (text == "const" and following.text == "enum"):
                self.advance()
                return self.parse_variable_statement(first, text, fields)
            if text == "const":
                self.advance()
                return self.parse_enum(first, {**fields, "const": True})
            if text == "function":
                return self.parse_function(first, "function_declaration", fields)
            if text == "class":
                return self.parse_class(first, "class_declaration", decorators or [], fields)
            if text == "enum":
                return self.parse_enum(first, fields)
            if text == "import":
                return self.parse_import(first, fields)
            raise ParseFailure(f"declaration expected, found {text!r}")
        if token.kind != "identifier":
            raise ParseFailure(f"declaration expected, found {text or 'the end of the file'!r}")
        if text == "let" or text == "using":
            token.keyword = text
            self.advance()
            return self.parse_variable_statement(first, text, fields)
        if text == "async" and following.text == "function":
            token.keyword = "async"
            self.advance()
            return self.parse_function(first, "function_declaration", {**fields, "async": True})
        if text == "abstract" and following.text == "class":
            token.keyword = "abstract"
            self.advance()
            return self.parse_class(first, "class_declaration", decorators or [], {**fields, "abstract": True})
        if text == "type":
            token.keyword = "type"
            return self.parse_type_alias(first, fields)
        if text == "interface":
            token.keyword = "interface"
            return self.parse_interface(first, fields)
        if text in ("namespace", "module", "global"):
            return self.parse_namespace(first, fields)
        if text == "declare":
            token.keyword = "declare"
            self.advance()
            saved: bool = self.ambient
            self.ambient = True
            try:
                return self.parse_declaration(first, {**fields, "ambient": True, "declare": True}, decorators)
            finally:
                self.ambient = saved
        raise ParseFailure(f"declaration expected, found {text!r}")

    def parse_decorated(self, first: TsToken) -> TsNode:
        """
            Decorators before a class, `abstract class`, `export` or `export default`.

            Parameters
            ----------
            first : TsToken
                The first `@`.

            Returns
            ----------
            TsNode
                The class or export declaration.
        """
        decorators: list[TsNode] = self.parse_decorators()
        if self.at_word("export"):
            return self.parse_export(first, decorators)
        if self.at_word("class"):
            return self.parse_class(first, "class_declaration", decorators, {})
        if self.at_word("abstract") and self.peek().text == "class":
            self.tok.keyword = "abstract"
            self.advance()
            return self.parse_class(first, "class_declaration", decorators, {"abstract": True})
        raise ParseFailure("class expected after decorators")

    def parse_decorators(self) -> list[TsNode]:
        """
            Decorators: `@` then a member chain with an optional call, or a parenthesised expression; anything else
            is an error (plan 27, "Decorator forms").

            Returns
            ----------
            list[TsNode]
                The `decorator` nodes.

            Raises
            ----------
            ParseFailure
                A decorator of another form.
        """
        decorators: list[TsNode] = []
        while self.at_punct("@"):
            first: TsToken = self.advance()
            expression: TsNode
            if self.at_punct("("):
                opening: TsToken = self.advance()
                inner: TsNode = self.parse_expression()
                self.expect(")")
                expression = self.node("parenthesized", opening, (inner,))
            else:
                if self.tok.kind not in ("identifier", "keyword"):
                    raise ParseFailure("decorator expected")
                expression = self.identifier()
                while self.at_punct("."):
                    self.advance()
                    expression = self.member(expression, False)
                if self.tok.text in ("<", "<<") and self.tok.kind == "punctuator":
                    arguments: list[TsNode] | None = self.try_type_arguments()
                    if arguments is not None:
                        expression = self.node("instantiation_expression", expression.first, (expression, *arguments),
                                               {"expression": expression, "type_arguments": tuple(arguments), "name": expression.name})
                if self.at_punct("("):
                    expression = self.call(expression, None, False)
            decorators.append(self.node("decorator", first, (expression,), {"expression": expression, "name": expression.name}))
        return decorators

    def parse_block(self, statement: bool = False, role: str = "") -> TsNode:
        """
            A `{ ... }` block of statements; a block left open at the end of the file gets an `error` node at its `{`.

            Parameters
            ----------
            statement : bool
                Whether the block is a statement (field `terminator` = `none`).
            role : str
                Role of the block (`function_body`, `namespace_body`...), stored in field `role` when not empty.

            Returns
            ----------
            TsNode
                The `block` node.
        """
        opening: TsToken = self.expect("{")
        items: list[TsNode] = self.parse_statements(True)
        fields: dict[str, Any] = {"open": opening}
        if self.at_punct("}"):
            fields["close"] = self.advance()
        else:
            items.insert(0, TsNode("error", opening, opening, (), {"reason": "'{' is never closed"}))
        if statement:
            fields["terminator"] = TERMINATOR_NONE
        if role:
            fields["role"] = role
        return self.node("block", opening, items, fields)

    def parse_function_body(self, generator: bool, is_async: bool) -> TsNode:
        """
            The body block of a function, with its generator and async contexts.

            Parameters
            ----------
            generator : bool
                Whether `yield` is an expression in it.
            is_async : bool
                Whether `await` is an expression in it.

            Returns
            ----------
            TsNode
                The `block` node.
        """
        saved: tuple[bool, bool] = (self.in_generator, self.in_async)
        self.in_generator, self.in_async = generator, is_async
        body: TsNode = self.parse_block(False, "function_body")
        self.in_generator, self.in_async = saved
        return body

    def parse_expression_statement(self, first: TsToken) -> TsNode:
        """
            An expression statement.

            Parameters
            ----------
            first : TsToken
                Its first token.

            Returns
            ----------
            TsNode
                The node.
        """
        expression: TsNode = self.parse_expression()
        fields: dict[str, Any] = {"expression": expression}
        self.terminate(fields)
        return self.node("expression_statement", first, (expression,), fields)

    def parse_labeled(self, first: TsToken) -> TsNode:
        """
            A labelled statement `label: statement`.

            Parameters
            ----------
            first : TsToken
                The label.

            Returns
            ----------
            TsNode
                The node.
        """
        self.advance()
        self.expect(":")
        body: TsNode = self.parse_statement()
        return self.node("labeled_statement", first, (body,), {"label": first.name, "name": first.name, "body": body, "terminator": TERMINATOR_NONE})

    def parse_condition(self) -> tuple[TsToken, TsNode, TsToken]:
        """
            A parenthesised condition `( expression )`.

            Returns
            ----------
            tuple[TsToken, TsNode, TsToken]
                The `(`, the expression and the `)`.
        """
        opening: TsToken = self.expect("(")
        condition: TsNode = self.parse_expression()
        closing: TsToken = self.expect(")")
        return opening, condition, closing

    def parse_if(self) -> TsNode:
        """
            An `if` statement; `else if` chains are read in a loop (no nesting limit on long chains).

            Returns
            ----------
            TsNode
                The `if` node; an `else` node holds the alternative statement.
        """
        chain: list[tuple[TsToken, TsToken, TsNode, TsToken, TsNode, TsToken | None]] = []
        alternative: TsNode | None = None
        while True:
            first: TsToken = self.advance()
            opening, condition, closing = self.parse_condition()
            consequent: TsNode = self.parse_statement()
            if not self.at_word("else"):
                chain.append((first, opening, condition, closing, consequent, None))
                break
            else_token: TsToken = self.advance()
            chain.append((first, opening, condition, closing, consequent, else_token))
            if not self.at_word("if"):
                alternative = self.parse_statement()
                break
        last: TsToken | None = self.prev
        result: TsNode | None = alternative
        for first, opening, condition, closing, consequent, else_token in reversed(chain):
            else_node: TsNode | None = None
            if else_token is not None and result is not None:
                else_node = TsNode("else", else_token, last, (result,), {"body": result})
            result = TsNode("if", first, last, (condition, consequent) + ((else_node,) if else_node is not None else ()),
                            {"condition": condition, "consequent": consequent, "alternate": else_node, "open_paren": opening,
                             "close_paren": closing, "terminator": TERMINATOR_NONE})
        assert result is not None
        return result

    def for_declaration_keyword(self) -> str:
        """
            Keyword of a declaration that starts a `for` header (`var`, `let`, `const`, `using`, `await using`), "" for
            an expression.

            Returns
            ----------
            str
                The keyword.
        """
        token: TsToken = self.tok
        if token.kind == "keyword" and token.text in ("var", "const"):
            return token.text
        if token.kind != "identifier":
            return ""
        following: TsToken = self.peek()
        if token.text == "let" and (following.kind == "identifier" or following.text in ("[", "{")):
            return "let"
        if token.text == "using" and following.kind == "identifier" and following.text != "of" and not self.peek_nl():
            return "using"
        if token.text == "await" and following.text == "using" and self.peek(2).kind == "identifier":
            return "await using"
        return ""

    def parse_for(self) -> TsNode:
        """
            `for (;;)`, `for...in`, `for...of` and `for await...of`.

            Returns
            ----------
            TsNode
                The `for_statement`, `for_in_statement` or `for_of_statement` node.
        """
        first: TsToken = self.advance()
        is_await: bool = False
        if self.at_word("await"):
            self.contextual("await")
            is_await = True
        opening: TsToken = self.expect("(")
        initializer: TsNode | None = None
        if not self.at_punct(";"):
            keyword: str = self.for_declaration_keyword()
            if keyword:
                start: TsToken = self.tok
                for _ in keyword.split():
                    if self.tok.kind == "identifier":
                        self.tok.keyword = self.tok.text
                    self.advance()
                declarators: list[TsNode] = self.parse_declarators(True)
                initializer = self.node("variable_statement", start, declarators, {"keyword": keyword, "terminator": TERMINATOR_NONE})
            else:
                initializer = self.parse_expression(True)
        fields: dict[str, Any] = {"open_paren": opening, "terminator": TERMINATOR_NONE}
        if initializer is not None and self.at_word("of"):
            self.contextual("of")
            right: TsNode = self.parse_assignment()
            fields["close_paren"] = self.expect(")")
            body: TsNode = self.parse_statement()
            fields.update({"left": initializer, "right": right, "body": body, "await": is_await})
            return self.node("for_of_statement", first, (initializer, right, body), fields)
        if initializer is not None and self.at_word("in"):
            self.advance()
            right = self.parse_expression()
            fields["close_paren"] = self.expect(")")
            body = self.parse_statement()
            fields.update({"left": initializer, "right": right, "body": body})
            return self.node("for_in_statement", first, (initializer, right, body), fields)
        self.expect(";")
        condition: TsNode | None = None if self.at_punct(";") else self.parse_expression()
        self.expect(";")
        update: TsNode | None = None if self.at_punct(")") else self.parse_expression()
        fields["close_paren"] = self.expect(")")
        body = self.parse_statement()
        fields.update({"initializer": initializer, "condition": condition, "update": update, "body": body})
        return self.node("for_statement", first, (initializer, condition, update, body), fields)

    def parse_do(self) -> TsNode:
        """
            `do statement while (condition)`, whose `;` ASI inserts even on the same line (ECMAScript 12.10.1).

            Returns
            ----------
            TsNode
                The `do_statement` node.
        """
        first: TsToken = self.advance()
        body: TsNode = self.parse_statement()
        self.expect("while")
        opening, condition, closing = self.parse_condition()
        fields: dict[str, Any] = {"body": body, "condition": condition, "open_paren": opening, "close_paren": closing}
        token: TsToken = self.tok
        if token.kind == "punctuator" and token.text == ";":
            fields["terminator"] = TERMINATOR_EXPLICIT
            fields["terminator_offset"] = token.offset
            self.advance()
        else:
            if token is self.eof:
                fields["terminator"] = TERMINATOR_ASI_EOF
            elif self.nl:
                fields["terminator"] = TERMINATOR_ASI_NEWLINE
            elif token.kind == "punctuator" and token.text == "}":
                fields["terminator"] = TERMINATOR_ASI_BRACE
            else:
                fields["terminator"] = TERMINATOR_ASI_DO_WHILE
            fields["terminator_offset"] = closing.offset + 1
        return self.node("do_statement", first, (body, condition), fields)

    def parse_switch(self) -> TsNode:
        """
            `switch (value) { case ...: default: }`.

            Returns
            ----------
            TsNode
                The `switch` node with its `case` and `default` children.
        """
        first: TsToken = self.advance()
        opening, discriminant, closing = self.parse_condition()
        brace: TsToken = self.expect("{")
        clauses: list[TsNode] = [discriminant]
        while not self.at_punct("}"):
            if self.tok is self.eof:
                raise ParseFailure("'}' expected at the end of the switch")
            clause_first: TsToken = self.tok
            test: TsNode | None = None
            if self.at_word("case"):
                self.advance()
                test = self.parse_expression()
                kind: str = "case"
            elif self.at_word("default"):
                self.advance()
                kind = "default"
            else:
                raise ParseFailure(f"'case' or 'default' expected, found {clause_first.text!r}")
            colon: TsToken = self.expect(":")
            items: list[TsNode] = []
            while not (self.at_word("case") or self.at_word("default") or self.at_punct("}") or self.tok is self.eof):
                items.append(self.guarded(self.parse_statement, RECOVER_STATEMENT))
            clauses.append(self.node(kind, clause_first, (test, *items), {"test": test, "colon": colon}))
        close: TsToken = self.advance()
        return self.node("switch", first, clauses, {"discriminant": discriminant, "open_paren": opening, "close_paren": closing, "open": brace,
                                                    "close": close, "terminator": TERMINATOR_NONE})

    def parse_try(self) -> TsNode:
        """
            `try` with `catch` (optional binding, optional type) and `finally`.

            Returns
            ----------
            TsNode
                The `try` node with its `catch` and `finally` children.
        """
        first: TsToken = self.advance()
        block: TsNode = self.parse_block()
        children: list[TsNode] = [block]
        fields: dict[str, Any] = {"block": block, "terminator": TERMINATOR_NONE}
        if self.at_word("catch"):
            catch_first: TsToken = self.advance()
            binding: TsNode | None = None
            annotation: TsNode | None = None
            if self.at_punct("("):
                self.advance()
                binding = self.parse_binding_target()
                if self.optional(":") is not None:
                    annotation = self.parse_type()
                self.expect(")")
            body: TsNode = self.parse_block()
            handler: TsNode = self.node("catch", catch_first, (binding, annotation, body), {"binding": binding, "type": annotation, "body": body})
            children.append(handler)
            fields["handler"] = handler
        if self.at_word("finally"):
            finally_first: TsToken = self.advance()
            body = self.parse_block()
            finalizer: TsNode = self.node("finally", finally_first, (body,), {"body": body})
            children.append(finalizer)
            fields["finalizer"] = finalizer
        if len(children) == 1:
            raise ParseFailure("'catch' or 'finally' expected")
        return self.node("try", first, children, fields)

    def parse_return(self) -> TsNode:
        """
            `return` with an optional value on the same line (restricted production).

            Returns
            ----------
            TsNode
                The `return` node.
        """
        first: TsToken = self.advance()
        argument: TsNode | None = None
        token: TsToken = self.tok
        if not self.nl and token is not self.eof and not (token.kind == "punctuator" and token.text in (";", "}")):
            argument = self.parse_expression()
        fields: dict[str, Any] = {"argument": argument}
        self.terminate(fields)
        return self.node("return", first, (argument,), fields)

    # -----------------------------------------------------------------------
    # Declarations
    # -----------------------------------------------------------------------

    def parse_variable_statement(self, first: TsToken, keyword: str, fields: dict[str, Any]) -> TsNode:
        """
            The declarators of a `var`, `let`, `const`, `using` or `await using` statement (its keyword consumed).

            Parameters
            ----------
            first : TsToken
                First token of the statement.
            keyword : str
                The declaration keyword.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `variable_statement` node.
        """
        declarators: list[TsNode] = self.parse_declarators(False)
        own: dict[str, Any] = {**fields, "keyword": keyword, "ambient": bool(fields.get("ambient")) or self.ambient}
        self.terminate(own)
        return self.node("variable_statement", first, declarators, own)

    def parse_declarators(self, no_in: bool) -> list[TsNode]:
        """
            Comma-separated variable declarators.

            Parameters
            ----------
            no_in : bool
                Whether `in` ends an initializer (a `for` header).

            Returns
            ----------
            list[TsNode]
                The `variable_declarator` nodes.
        """
        declarators: list[TsNode] = [self.parse_declarator(no_in)]
        while self.at_punct(","):
            self.advance()
            declarators.append(self.parse_declarator(no_in))
        return declarators

    def parse_declarator(self, no_in: bool) -> TsNode:
        """
            One declarator: binding, definite assignment `!`, type annotation, initializer.

            Parameters
            ----------
            no_in : bool
                Whether `in` ends the initializer.

            Returns
            ----------
            TsNode
                The `variable_declarator` node.
        """
        first: TsToken = self.tok
        binding: TsNode = self.parse_binding_target()
        fields: dict[str, Any] = {"binding": binding, "name": binding.name}
        if self.at_punct("!"):
            self.advance()
            fields["definite"] = True
        annotation: TsNode | None = None
        if self.optional(":") is not None:
            annotation = self.parse_type()
            fields["type"] = annotation
        initializer: TsNode | None = None
        if self.optional("=") is not None:
            initializer = self.parse_assignment(no_in)
            fields["initializer"] = initializer
        return self.node("variable_declarator", first, (binding, annotation, initializer), fields)

    def identifier(self) -> TsNode:
        """
            An `identifier` node of the current identifier or keyword token.

            Returns
            ----------
            TsNode
                The node.
        """
        token: TsToken = self.advance()
        return TsNode("identifier", token, token)

    def parse_binding_target(self) -> TsNode:
        """
            A binding: an identifier or a destructuring pattern.

            Returns
            ----------
            TsNode
                The `identifier` or `binding_pattern` node.

            Raises
            ----------
            ParseFailure
                No binding.
        """
        token: TsToken = self.tok
        if token.kind == "identifier":
            return self.identifier()
        if token.kind == "punctuator" and token.text == "[":
            return self.parse_array_binding()
        if token.kind == "punctuator" and token.text == "{":
            return self.parse_object_binding()
        raise ParseFailure(f"binding name expected, found {token.text or 'the end of the file'!r}")

    def parse_object_binding(self) -> TsNode:
        """
            An object destructuring pattern `{ a, b: c, d = 1, [e]: f, "g": h, ...rest }`. A property element has the
            fields `property` (its name node), `target`, `initializer`, `name`, `shorthand`, `computed` and `quoted`; a
            rest element has `rest`, `target` and `name`.

            Returns
            ----------
            TsNode
                The `binding_pattern` node (field `shape` = `object`).
        """
        self.enter()
        first: TsToken = self.advance()
        elements: list[TsNode] = []
        while not self.at_punct("}"):
            element_first: TsToken = self.tok
            if self.optional("...") is not None:
                target: TsNode = self.parse_binding_target()
                elements.append(self.node("binding_element", element_first, (target,), {"rest": True, "target": target, "name": target.name}))
            else:
                key, info = self.parse_property_name()
                target_node: TsNode | None = None
                if self.optional(":") is not None:
                    target_node = self.parse_binding_target()
                elif key.kind != "identifier" or info["computed_name"]:
                    raise ParseFailure("':' expected in a destructuring pattern")
                initializer: TsNode | None = None
                if self.optional("=") is not None:
                    initializer = self.parse_assignment()
                name: str | None = target_node.name if target_node is not None else key.name
                elements.append(self.node("binding_element", element_first, (key, target_node, initializer),
                                          {"property": key, "target": target_node, "initializer": initializer, "name": name,
                                           "shorthand": target_node is None, "computed": info["computed_name"], "quoted": info["quoted_name"]}))
            if self.optional(",") is None:
                break
        self.expect("}")
        self.depth -= 1
        return self.node("binding_pattern", first, elements, {"shape": "object"})

    def parse_array_binding(self) -> TsNode:
        """
            An array destructuring pattern `[a, , b = 1, ...rest]`.

            Returns
            ----------
            TsNode
                The `binding_pattern` node (field `shape` = `array`).
        """
        self.enter()
        first: TsToken = self.advance()
        elements: list[TsNode] = []
        while not self.at_punct("]"):
            if self.at_punct(","):
                self.advance()
                continue
            element_first: TsToken = self.tok
            rest: bool = self.optional("...") is not None
            target: TsNode = self.parse_binding_target()
            initializer: TsNode | None = None
            if self.optional("=") is not None:
                initializer = self.parse_assignment()
            elements.append(self.node("binding_element", element_first, (target, initializer),
                                      {"target": target, "initializer": initializer, "rest": rest, "name": target.name}))
            if self.optional(",") is None:
                break
        self.expect("]")
        self.depth -= 1
        return self.node("binding_pattern", first, elements, {"shape": "array"})

    def parse_parameters(self) -> list[TsNode]:
        """
            A parenthesised parameter list.

            Returns
            ----------
            list[TsNode]
                The `parameter` nodes.
        """
        self.expect("(")
        parameters: list[TsNode] = []
        while not self.at_punct(")"):
            parameters.append(self.parse_parameter())
            if self.optional(",") is None:
                break
        self.expect(")")
        return parameters

    def parse_parameter(self) -> TsNode:
        """
            One parameter: decorators, parameter-property modifiers, rest `...`, binding or `this`, `?`, type,
            default value. A `this` parameter (`function f(this: Window)`) has field `this_parameter` and a `this`
            node as its binding.

            Returns
            ----------
            TsNode
                The `parameter` node.
        """
        first: TsToken = self.tok
        decorators: list[TsNode] = self.parse_decorators() if self.at_punct("@") else []
        modifiers: list[str] = []
        while (self.tok.kind == "identifier" and self.tok.text in PARAMETER_MODIFIERS and not self.peek_nl()
               and (self.peek().kind == "identifier" or self.peek().text in ("[", "{", "this"))):
            self.tok.keyword = self.tok.text
            modifiers.append(self.advance().text)
        rest: bool = self.optional("...") is not None
        target: TsNode
        this_parameter: bool = self.tok.kind == "keyword" and self.tok.text == "this"
        if this_parameter:
            token: TsToken = self.advance()
            target = TsNode("this", token, token)
        else:
            target = self.parse_binding_target()
        fields: dict[str, Any] = {"name": "this" if this_parameter else target.name, "binding": target, "rest": rest,
                                  "optional": self.optional("?") is not None, "property_modifiers": tuple(modifiers), "this_parameter": this_parameter}
        annotation: TsNode | None = None
        if self.optional(":") is not None:
            annotation = self.parse_type()
            fields["type"] = annotation
        initializer: TsNode | None = None
        if self.optional("=") is not None:
            initializer = self.parse_assignment()
            fields["initializer"] = initializer
        fields["has_initializer"] = initializer is not None
        return self.node("parameter", first, (*decorators, target, annotation, initializer), fields)

    def parse_signature(self) -> tuple[list[TsNode], list[TsNode], TsNode | None]:
        """
            The signature of a function: type parameters, parameters and return type.

            Returns
            ----------
            tuple[list[TsNode], list[TsNode], TsNode | None]
                Type parameters, parameters and the return type (None when absent).
        """
        type_parameters: list[TsNode] = self.parse_type_parameters() if self.tok.text in ("<", "<<", "<=", "<<=") and self.tok.kind == "punctuator" else []
        parameters: list[TsNode] = self.parse_parameters()
        returned: TsNode | None = None
        if self.optional(":") is not None:
            returned = self.parse_return_type()
        return type_parameters, parameters, returned

    def parse_function(self, first: TsToken, kind: str, fields: dict[str, Any]) -> TsNode:
        """
            A function declaration or expression from its `function` keyword: generator `*`, name, signature, body
            (a bodiless declaration is an overload or an ambient declaration and takes a terminator).

            Parameters
            ----------
            first : TsToken
                First token of the whole function (`async`, `export`...).
            kind : str
                `function_declaration` or `function_expression`.
            fields : dict[str, Any]
                Fields of the modifiers (`async`, `ambient`...).

            Returns
            ----------
            TsNode
                The node.
        """
        self.expect("function")
        own: dict[str, Any] = {**fields}
        generator: bool = self.optional("*") is not None
        is_async: bool = bool(own.get("async"))
        name: TsNode | None = None
        if self.tok.kind == "identifier":
            name = self.identifier()
        own.update({"generator": generator, "async": is_async, "name": name.name if name is not None else None, "named": name is not None})
        type_parameters, parameters, returned = self.parse_signature()
        body: TsNode | None = None
        if self.at_punct("{"):
            body = self.parse_function_body(generator, is_async)
        elif kind == "function_expression":
            raise ParseFailure("'{' expected: a function expression has a body")
        own.update({"type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned, "body": body})
        if kind == "function_declaration":
            own["ambient"] = bool(own.get("ambient")) or self.ambient
            own["overload"] = body is None and not own["ambient"]
            if body is None:
                self.terminate(own)
            else:
                own["terminator"] = TERMINATOR_NONE
        return self.node(kind, first, (name, *type_parameters, *parameters, returned, body), own)

    def parse_class(self, first: TsToken, kind: str, decorators: list[TsNode], fields: dict[str, Any]) -> TsNode:
        """
            A class declaration or expression from its `class` keyword: name, type parameters, `extends` and
            `implements` clauses, members.

            Parameters
            ----------
            first : TsToken
                First token of the whole class (decorator, `export`, `abstract`...).
            kind : str
                `class_declaration` or `class_expression`.
            decorators : list[TsNode]
                Its decorators.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The node.
        """
        self.enter()
        self.expect("class")
        if decorators and decorators[0].first is not None and decorators[0].first.offset < first.offset:
            first = decorators[0].first
        own: dict[str, Any] = {**fields}
        name: TsNode | None = None
        token: TsToken = self.tok
        if token.kind == "identifier" and (token.text != "implements" or self.peek().text in ("{", "<", "extends")):
            name = self.identifier()
        type_parameters: list[TsNode] = self.parse_type_parameters() if self.at_punct("<") else []
        clauses: list[TsNode] = []
        while True:
            if self.at_word("extends"):
                clause_first: TsToken = self.advance()
                bases: list[TsNode] = [self.parse_heritage_expression()]
                while self.optional(",") is not None:
                    bases.append(self.parse_heritage_expression())
                clauses.append(self.node("heritage_clause", clause_first, bases, {"token": "extends"}))
            elif self.at_word("implements"):
                clause_first = self.contextual("implements")
                interfaces: list[TsNode] = [self.parse_type_reference()]
                while self.optional(",") is not None:
                    interfaces.append(self.parse_type_reference())
                clauses.append(self.node("heritage_clause", clause_first, interfaces, {"token": "implements"}))
            else:
                break
        opening: TsToken = self.expect("{")
        members: list[TsNode] = []
        while not self.at_punct("}") and self.tok is not self.eof:
            members.append(self.guarded(self.parse_class_member, RECOVER_MEMBER))
        own.update({"name": name.name if name is not None else None, "open": opening, "decorators": tuple(decorators),
                    "type_parameters": tuple(type_parameters), "heritage": tuple(clauses), "members": tuple(members)})
        if self.at_punct("}"):
            own["close"] = self.advance()
        else:
            members.insert(0, TsNode("error", opening, opening, (), {"reason": "'{' is never closed"}))
        if kind == "class_declaration":
            own["terminator"] = TERMINATOR_NONE
            own["ambient"] = bool(own.get("ambient")) or self.ambient
        self.depth -= 1
        return self.node(kind, first, (*decorators, name, *type_parameters, *clauses, *members), own)

    def parse_heritage_expression(self) -> TsNode:
        """
            One base of an `extends` clause: a left-hand-side expression with optional type arguments.

            Returns
            ----------
            TsNode
                The expression (an `instantiation_expression` with type arguments).
        """
        first: TsToken = self.tok
        expression: TsNode = self.parse_call_tail(self.parse_primary(), True, True)
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<"):
            arguments: list[TsNode] = self.parse_type_arguments()
            expression = self.node("instantiation_expression", first, (expression, *arguments),
                                   {"expression": expression, "type_arguments": tuple(arguments), "name": expression.name})
        return expression

    def modifier_follows(self) -> bool:
        """
            Whether the current word is a modifier: a property name follows it on the same line (plan 27, `get`,
            `set`, `static`, `async`, `readonly`, `accessor` rule).

            Returns
            ----------
            bool
                True for a modifier.
        """
        if self.peek_nl():
            return False
        following: TsToken = self.peek()
        if following.kind in PROPERTY_NAME_KINDS:
            return True
        return following.kind == "punctuator" and following.text in ("[", "{", "*", "#")

    def parse_class_member(self) -> TsNode:
        """
            One class member: `;`, static block, index signature, constructor, method, accessor or property, with
            decorators and modifiers (fields `visibility`, `static`, `readonly`, `abstract`, `override`, `declare`,
            `accessor`, `optional`, `private_name`, `quoted_name`, `computed_name`).

            Returns
            ----------
            TsNode
                The member node.
        """
        first: TsToken = self.tok
        if first.kind == "punctuator" and first.text == ";":
            self.advance()
            return self.node("semicolon_element", first, (), {"terminator": TERMINATOR_EXPLICIT, "terminator_offset": first.offset})
        decorators: list[TsNode] = self.parse_decorators() if self.at_punct("@") else []
        fields: dict[str, Any] = {"visibility": "none", "static": False, "readonly": False, "abstract": False, "override": False,
                                  "declare": False, "accessor": False, "decorators": tuple(decorators)}
        while self.tok.kind == "identifier" and self.tok.text in MEMBER_MODIFIERS:
            word: str = self.tok.text
            if word == "static" and self.peek().text == "{" and self.peek().kind == "punctuator":
                self.tok.keyword = "static"
                self.advance()
                body: TsNode = self.parse_function_body(False, False)
                return self.node("static_block", first, (*decorators, body), {"body": body, "terminator": TERMINATOR_NONE})
            if not self.modifier_follows():
                break
            self.tok.keyword = word
            self.advance()
            if word in VISIBILITIES:
                fields["visibility"] = word
            else:
                fields[word] = True
        if self.at_punct("[") and self.index_signature_follows():
            return self.parse_index_signature(first, decorators, fields)
        is_async: bool = False
        if self.at_word("async") and self.modifier_follows() and self.peek().text not in NOT_AFTER_MODIFIER:
            self.contextual("async")
            is_async = True
        generator: bool = self.optional("*") is not None
        accessor_kind: str = ""
        if self.tok.kind == "identifier" and self.tok.text in ("get", "set") and not generator and self.modifier_follows():
            accessor_kind = self.tok.text
            self.contextual(accessor_kind)
        token: TsToken = self.tok
        if (not accessor_kind and token.text == "constructor" and token.kind in ("identifier", "string")
                and self.peek().text == "(" and not fields["static"]):
            self.advance()
            type_parameters, parameters, returned = self.parse_signature()
            fields.update({"name": "constructor", "parameters": tuple(parameters), "return_type": returned})
            body_node: TsNode | None = None
            if self.at_punct("{"):
                body_node = self.parse_function_body(False, False)
                fields["terminator"] = TERMINATOR_NONE
            else:
                self.terminate(fields)
            fields["body"] = body_node
            return self.node("constructor", first, (*decorators, *type_parameters, *parameters, returned, body_node), fields)
        name, info = self.parse_property_name()
        fields.update(info)
        if self.at_punct("?"):
            self.advance()
            fields["optional"] = True
        elif self.at_punct("!"):
            self.advance()
            fields["definite"] = True
        if accessor_kind or self.tok.text in ("(", "<") and self.tok.kind == "punctuator":
            type_parameters, parameters, returned = self.parse_signature()
            fields.update({"async": is_async, "generator": generator, "type_parameters": tuple(type_parameters),
                           "parameters": tuple(parameters), "return_type": returned})
            body_node = None
            if self.at_punct("{"):
                body_node = self.parse_function_body(generator, is_async)
                fields["terminator"] = TERMINATOR_NONE
            else:
                self.terminate(fields)
            fields["body"] = body_node
            if accessor_kind:
                fields["kind"] = accessor_kind
                return self.node("accessor", first, (*decorators, name, *type_parameters, *parameters, returned, body_node), fields)
            fields["overload"] = body_node is None and not fields["abstract"] and not self.ambient
            return self.node("method_declaration", first, (*decorators, name, *type_parameters, *parameters, returned, body_node), fields)
        annotation: TsNode | None = None
        if self.optional(":") is not None:
            annotation = self.parse_type()
        initializer: TsNode | None = None
        if self.optional("=") is not None:
            initializer = self.parse_assignment()
        fields.update({"type": annotation, "initializer": initializer})
        self.terminate(fields)
        return self.node("property_declaration", first, (*decorators, name, annotation, initializer), fields)

    def index_signature_follows(self) -> bool:
        """
            Whether the current `[` starts an index signature `[key: K]` rather than a computed name.

            Returns
            ----------
            bool
                True for an index signature.
        """
        following: TsToken = self.peek()
        return following.kind in ("identifier", "keyword") and self.peek(2).kind == "punctuator" and self.peek(2).text in (":", ",")

    def parse_index_signature(self, first: TsToken, decorators: list[TsNode], fields: dict[str, Any]) -> TsNode:
        """
            An index signature `[key: K]: T` with its member terminator.

            Parameters
            ----------
            first : TsToken
                First token of the member.
            decorators : list[TsNode]
                Its decorators.
            fields : dict[str, Any]
                Fields of its modifiers.

            Returns
            ----------
            TsNode
                The `index_signature` node.
        """
        self.expect("[")
        parameter_first: TsToken = self.tok
        key: TsNode = self.identifier()
        self.expect(":")
        key_type: TsNode = self.parse_type()
        parameter: TsNode = self.node("parameter", parameter_first, (key, key_type),
                                      {"name": key.name, "binding": key, "type": key_type, "rest": False, "optional": False, "property_modifiers": ()})
        self.expect("]")
        annotation: TsNode | None = None
        if self.optional(":") is not None:
            annotation = self.parse_type()
        own: dict[str, Any] = {**fields, "parameter": parameter, "type": annotation}
        self.terminate_member(own)
        return self.node("index_signature", first, (*decorators, parameter, annotation), own)

    def parse_property_name(self) -> tuple[TsNode, dict[str, Any]]:
        """
            A property name: identifier or keyword, string, number, `#private` or computed `[expression]`.

            Returns
            ----------
            tuple[TsNode, dict[str, Any]]
                The name node and its fields (`name`, `quoted_name`, `computed_name`, `private_name`).

            Raises
            ----------
            ParseFailure
                No property name.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        if kind in ("identifier", "keyword"):
            self.advance()
            return TsNode("identifier", token, token), {"name": token.name, "quoted_name": False, "computed_name": False, "private_name": False}
        if kind == "string":
            self.advance()
            return TsNode("string", token, token), {"name": token.value, "quoted_name": True, "computed_name": False, "private_name": False}
        if kind in ("number", "bigint"):
            self.advance()
            return TsNode(kind, token, token), {"name": token.text, "quoted_name": False, "computed_name": False, "private_name": False}
        if kind == "private_name":
            self.advance()
            return TsNode("identifier", token, token, (), {"name": token.text, "private": True}), {
                "name": token.text, "quoted_name": False, "computed_name": False, "private_name": True}
        if kind == "punctuator" and token.text == "[":
            self.advance()
            expression: TsNode = self.parse_assignment()
            self.expect("]")
            return expression, {"name": None, "quoted_name": False, "computed_name": True, "private_name": False, "computed_key": expression.name}
        raise ParseFailure(f"property name expected, found {token.text or 'the end of the file'!r}")

    def parse_enum(self, first: TsToken, fields: dict[str, Any]) -> TsNode:
        """
            An enumeration from its `enum` keyword (`const` and `declare` given by the fields).

            Parameters
            ----------
            first : TsToken
                First token of the declaration.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `enum_declaration` node.
        """
        self.expect("enum")
        name: TsNode = self.identifier() if self.tok.kind == "identifier" else self._fail("enumeration name expected")
        opening: TsToken = self.expect("{")
        members: list[TsNode] = []
        while not self.at_punct("}"):
            member_first: TsToken = self.tok
            key, info = self.parse_property_name()
            initializer: TsNode | None = None
            if self.optional("=") is not None:
                initializer = self.parse_assignment()
            members.append(self.node("enum_member", member_first, (key, initializer), {**info, "initializer": initializer}))
            if self.optional(",") is None:
                break
        close: TsToken = self.expect("}")
        own: dict[str, Any] = {**fields, "name": name.name, "const": bool(fields.get("const")), "ambient": bool(fields.get("ambient")) or self.ambient,
                               "open": opening, "close": close, "members": tuple(members), "terminator": TERMINATOR_NONE}
        return self.node("enum_declaration", first, (name, *members), own)

    def _fail(self, reason: str) -> Any:
        """
            Raise a parse failure (usable in an expression).

            Parameters
            ----------
            reason : str
                Why.

            Returns
            ----------
            Any
                Never returns.

            Raises
            ----------
            ParseFailure
                Always.
        """
        raise ParseFailure(reason)

    def parse_type_alias(self, first: TsToken, fields: dict[str, Any]) -> TsNode:
        """
            `type Name<T> = Type;` from its `type` word.

            Parameters
            ----------
            first : TsToken
                First token of the declaration.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `type_alias` node.
        """
        self.contextual("type")
        name: TsNode = self.identifier() if self.tok.kind == "identifier" else self._fail("type name expected")
        type_parameters: list[TsNode] = self.parse_type_parameters() if self.at_punct("<") else []
        self.expect("=")
        value: TsNode = self.parse_type()
        own: dict[str, Any] = {**fields, "name": name.name, "type_parameters": tuple(type_parameters), "type": value,
                               "ambient": bool(fields.get("ambient")) or self.ambient}
        self.terminate(own)
        return self.node("type_alias", first, (name, *type_parameters, value), own)

    def parse_interface(self, first: TsToken, fields: dict[str, Any]) -> TsNode:
        """
            `interface Name<T> extends A, B { members }` from its `interface` word.

            Parameters
            ----------
            first : TsToken
                First token of the declaration.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `interface_declaration` node.
        """
        self.enter()
        self.contextual("interface")
        name: TsNode = self.identifier() if self.tok.kind == "identifier" else self._fail("interface name expected")
        type_parameters: list[TsNode] = self.parse_type_parameters() if self.at_punct("<") else []
        clauses: list[TsNode] = []
        if self.at_word("extends"):
            clause_first: TsToken = self.advance()
            bases: list[TsNode] = [self.parse_type_reference()]
            while self.optional(",") is not None:
                bases.append(self.parse_type_reference())
            clauses.append(self.node("heritage_clause", clause_first, bases, {"token": "extends"}))
        opening: TsToken = self.tok
        members: list[TsNode] = self.parse_type_members()
        own: dict[str, Any] = {**fields, "name": name.name, "type_parameters": tuple(type_parameters), "heritage": tuple(clauses),
                               "members": tuple(members), "open": opening, "close": self.prev, "terminator": TERMINATOR_NONE,
                               "ambient": bool(fields.get("ambient")) or self.ambient}
        self.depth -= 1
        return self.node("interface_declaration", first, (name, *type_parameters, *clauses, *members), own)

    def parse_namespace(self, first: TsToken, fields: dict[str, Any]) -> TsNode:
        """
            `namespace A.B { }`, `module A { }`, `module "x" { }` (or `declare module "x";`) and `declare global { }`
            from the `namespace`, `module` or `global` word.

            Parameters
            ----------
            first : TsToken
                First token of the declaration.
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `namespace_declaration` node (fields `keyword`, `ambient`, `string_name`, `global`; an identifier
                name has one `identifier` child per dotted part, a string name a `string` child).
        """
        keyword_token: TsToken = self.tok
        keyword: str = keyword_token.text
        keyword_token.keyword = keyword
        self.advance()
        own: dict[str, Any] = {**fields, "keyword": "namespace" if keyword == "namespace" else "module", "string_name": False, "global": False}
        children: list[TsNode] = []
        if keyword == "global":
            own.update({"name": "global", "global": True})
        elif self.tok.kind == "string":
            token: TsToken = self.advance()
            children.append(TsNode("string", token, token))
            own.update({"name": token.value, "string_name": True})
        else:
            parts: list[TsToken] = [self.name_token()]
            while self.optional(".") is not None:
                parts.append(self.name_token())
            own["name"] = ".".join(part.name for part in parts)
            children.extend(TsNode("identifier", part, part) for part in parts)
        own["ambient"] = bool(own.get("ambient")) or self.ambient
        if self.at_punct("{"):
            saved: bool = self.ambient
            self.ambient = bool(own["ambient"])
            try:
                body: TsNode = self.parse_block(False, "module_body" if own["string_name"] or own["global"] else "namespace_body")
            finally:
                self.ambient = saved
            children.append(body)
            own.update({"body": body, "terminator": TERMINATOR_NONE})
        else:
            own["body"] = None
            self.terminate(own)
        return self.node("namespace_declaration", first, children, own)

    # -----------------------------------------------------------------------
    # Modules
    # -----------------------------------------------------------------------

    def parse_module_specifier(self) -> TsNode:
        """
            The string of a module specifier.

            Returns
            ----------
            TsNode
                The `string` node.

            Raises
            ----------
            ParseFailure
                No string.
        """
        token: TsToken = self.tok
        if token.kind != "string":
            raise ParseFailure("module specifier expected")
        self.advance()
        return TsNode("string", token, token)

    def parse_attributes(self) -> TsNode | None:
        """
            Import attributes `with { type: "json" }` (or the older `assert { ... }` on the same line).

            Returns
            ----------
            TsNode | None
                The `object_literal` node, or None.
        """
        if (self.at_word("with") or (self.at_word("assert") and not self.nl)) and self.peek().text == "{":
            if self.tok.kind == "identifier":
                self.tok.keyword = self.tok.text
            self.advance()
            return self.parse_object_literal()
        return None

    def import_type_modifier(self) -> bool:
        """
            Whether the current `type` word of an import makes it type-only (`import type X from`, `import type {`),
            rather than being the default binding (`import type from "m"`).

            Returns
            ----------
            bool
                True for the modifier.
        """
        following: TsToken = self.peek()
        if following.kind == "punctuator":
            return following.text in ("{", "*")
        if following.kind == "identifier":
            return following.text != "from" or self.peek(2).text == "from"
        return False

    def parse_import(self, first: TsToken, fields: dict[str, Any]) -> TsNode:
        """
            `import` declarations (default, named, namespace, side-effect, `import type`, attributes) and
            `import x = require("y")` / `import x = A.B` (plan 27, "Modules").

            Parameters
            ----------
            first : TsToken
                First token of the declaration (`export` for `export import`).
            fields : dict[str, Any]
                Fields of the modifiers.

            Returns
            ----------
            TsNode
                The `import_declaration` or `import_equals` node.
        """
        self.expect("import")
        own: dict[str, Any] = {**fields, "type_only": False}
        if self.at_word("type") and self.import_type_modifier():
            self.contextual("type")
            own["type_only"] = True
        if self.tok.kind == "string":
            specifier: TsNode = self.parse_module_specifier()
            attributes: TsNode | None = self.parse_attributes()
            own.update({"form": "side_effect", "module": specifier.first.value, "specifiers": (), "default": None, "namespace": None,
                        "parent_relative": specifier.first.value.startswith("../")})
            self.terminate(own)
            return self.node("import_declaration", first, (specifier, attributes), own)
        children: list[TsNode | None] = []
        if self.tok.kind == "identifier" and self.peek().text == "=":
            name: TsNode = self.identifier()
            self.expect("=")
            if self.at_word("require") and self.peek().text == "(":
                self.contextual("require")
                self.expect("(")
                specifier = self.parse_module_specifier()
                self.expect(")")
                own.update({"name": name.name, "external": True, "module": specifier.first.value})
                children = [name, specifier]
            else:
                reference: TsNode = self.parse_entity_reference()
                own.update({"name": name.name, "external": False, "module": None, "target": reference.name})
                children = [name, reference]
            self.terminate(own)
            return self.node("import_equals", first, children, own)
        default: TsNode | None = None
        namespace: TsNode | None = None
        specifiers: list[TsNode] = []
        if self.tok.kind == "identifier" and not (self.tok.text == "from" and self.peek().kind == "string"):
            default = self.identifier()
            children.append(default)
            if self.optional(",") is None and not self.at_word("from"):
                raise ParseFailure("',' or 'from' expected")
        if self.at_punct("*"):
            self.advance()
            self.contextual("as")
            namespace = self.identifier() if self.tok.kind == "identifier" else self._fail("namespace name expected")
            children.append(namespace)
        elif self.at_punct("{"):
            specifiers = self.parse_specifiers("import_specifier")
            children.extend(specifiers)
        elif default is None:
            raise ParseFailure("import clause expected")
        self.contextual("from")
        specifier = self.parse_module_specifier()
        attributes = self.parse_attributes()
        form: str = "namespace" if namespace is not None else "named" if specifiers or default is None else "default"
        own.update({"form": form, "module": specifier.first.value, "default": default.name if default is not None else None,
                    "namespace": namespace.name if namespace is not None else None, "specifiers": tuple(specifiers),
                    "has_default": default is not None, "has_named": bool(specifiers) or (default is None and namespace is None),
                    "has_namespace": namespace is not None, "parent_relative": specifier.first.value.startswith("../")})
        self.terminate(own)
        return self.node("import_declaration", first, (*children, specifier, attributes), own)

    def parse_entity_reference(self) -> TsNode:
        """
            A dotted name `A.B.C` (the target of `import x = A.B`).

            Returns
            ----------
            TsNode
                An `identifier` or `member_access` node (its name is the dotted name).
        """
        expression: TsNode = self.identifier() if self.tok.kind in ("identifier", "keyword") else self._fail("name expected")
        names: list[str] = [expression.name or ""]
        while self.optional(".") is not None:
            expression = self.member(expression, False)
            names.append(expression.fields.get("member", ""))
        expression.set("name", ".".join(names))
        return expression

    def parse_specifiers(self, kind: str) -> list[TsNode]:
        """
            `{ a, b as c, type d, "e-f" as g }` of an import or export.

            Parameters
            ----------
            kind : str
                `import_specifier` or `export_specifier`.

            Returns
            ----------
            list[TsNode]
                The specifier nodes (fields `name`: the name before `as`, `alias`: the name after it, `type_only`, and
                `local`: the local binding, the alias of an import, the name of an export; an export specifier also has
                `exported`: the name it is exported under, its alias or its name).
        """
        self.expect("{")
        specifiers: list[TsNode] = []
        while not self.at_punct("}"):
            first: TsToken = self.tok
            type_only: bool = False
            following: TsToken = self.peek()
            if self.at_word("type") and following.kind in ("identifier", "keyword", "string") and (following.text != "as" or self.peek(2).text == "as"):
                self.contextual("type")
                type_only = True
            token: TsToken = self.tok
            if token.kind not in ("identifier", "keyword", "string"):
                raise ParseFailure("specifier name expected")
            self.advance()
            name: str = token.value if token.kind == "string" else token.name
            alias: str | None = None
            children: list[TsNode] = [TsNode("string" if token.kind == "string" else "identifier", token, token)]
            if self.at_word("as"):
                self.contextual("as")
                alias_token: TsToken = self.tok
                if alias_token.kind not in ("identifier", "keyword", "string"):
                    raise ParseFailure("alias expected after 'as'")
                self.advance()
                alias = alias_token.value if alias_token.kind == "string" else alias_token.name
                children.append(TsNode("string" if alias_token.kind == "string" else "identifier", alias_token, alias_token))
            own: dict[str, Any] = {"name": name, "alias": alias, "type_only": type_only, "renamed": alias is not None}
            if kind == "export_specifier":
                own.update({"local": name, "exported": alias or name})
            else:
                own["local"] = alias or name
            specifiers.append(self.node(kind, first, children, own))
            if self.optional(",") is None:
                break
        self.expect("}")
        return specifiers

    def parse_export(self, first: TsToken, decorators: list[TsNode]) -> TsNode:
        """
            `export` declarations: `export =`, `export as namespace`, `export default`, `export *`, `export { }`
            (with or without `from`), `export type`, `export import`, and `export <declaration>` (form `named` with
            field `declaration`; the declaration gets field `exported`).

            Parameters
            ----------
            first : TsToken
                First token (a decorator or `export`).
            decorators : list[TsNode]
                Decorators before `export`.

            Returns
            ----------
            TsNode
                The `export_declaration` node.
        """
        self.expect("export")
        own: dict[str, Any] = {"type_only": False, "declaration": None, "module": None}
        token: TsToken = self.tok
        if token.kind == "punctuator" and token.text == "=":
            self.advance()
            value: TsNode = self.parse_assignment()
            own.update({"form": "assignment", "expression": value})
            self.terminate(own)
            return self.node("export_declaration", first, (*decorators, value), own)
        if self.at_word("as") and self.peek().text == "namespace":
            self.contextual("as")
            self.contextual("namespace")
            name: TsNode = self.identifier() if self.tok.kind == "identifier" else self._fail("namespace name expected")
            own.update({"form": "as_namespace", "name": name.name})
            self.terminate(own)
            return self.node("export_declaration", first, (name,), own)
        if self.at_word("import"):
            declaration: TsNode = self.parse_import(self.tok, {"exported": True})
            own.update({"form": "named", "declaration": declaration})
            return self.node("export_declaration", first, (declaration,), {**own, "terminator": TERMINATOR_NONE})
        if self.at_word("default"):
            self.advance()
            own["form"] = "default"
            declaration_node: TsNode | None = None
            if self.at_word("function") or (self.at_word("async") and self.peek().text == "function" and not self.peek_nl()):
                is_async: bool = self.at_word("async")
                if is_async:
                    self.contextual("async")
                declaration_node = self.parse_function(self.tok if not is_async else self.prev, "function_declaration",
                                                       {"async": is_async, "exported": True, "default_export": True})
            elif self.at_word("class") or self.at_punct("@"):
                class_decorators: list[TsNode] = [*decorators, *self.parse_decorators()]
                declaration_node = self.parse_class(self.tok, "class_declaration", class_decorators, {"exported": True, "default_export": True})
                decorators = []
            elif self.at_word("abstract") and self.peek().text == "class":
                abstract_token: TsToken = self.contextual("abstract")
                declaration_node = self.parse_class(abstract_token, "class_declaration", decorators, {"abstract": True, "exported": True, "default_export": True})
                decorators = []
            elif self.at_word("interface") and self.peek().kind == "identifier" and not self.peek_nl():
                declaration_node = self.parse_interface(self.tok, {"exported": True, "default_export": True})
            if declaration_node is not None:
                own.update({"declaration": declaration_node, "terminator": TERMINATOR_NONE})
                return self.node("export_declaration", first, (*decorators, declaration_node), own)
            value = self.parse_assignment()
            own["expression"] = value
            self.terminate(own)
            return self.node("export_declaration", first, (*decorators, value), own)
        if self.at_word("type") and self.peek().text in ("{", "*"):
            self.contextual("type")
            own["type_only"] = True
        if self.at_punct("*"):
            self.advance()
            children: list[TsNode] = []
            if self.at_word("as"):
                self.contextual("as")
                alias_token: TsToken = self.advance()
                children.append(TsNode("string" if alias_token.kind == "string" else "identifier", alias_token, alias_token))
                own["alias"] = alias_token.value if alias_token.kind == "string" else alias_token.name
            self.contextual("from")
            specifier: TsNode = self.parse_module_specifier()
            attributes: TsNode | None = self.parse_attributes()
            own.update({"form": "star", "module": specifier.first.value})
            self.terminate(own)
            return self.node("export_declaration", first, (*children, specifier, attributes), own)
        if self.at_punct("{"):
            specifiers: list[TsNode] = self.parse_specifiers("export_specifier")
            specifier_node: TsNode | None = None
            attributes = None
            if self.at_word("from"):
                self.contextual("from")
                specifier_node = self.parse_module_specifier()
                attributes = self.parse_attributes()
            own.update({"form": "reexport" if specifier_node is not None else "named", "specifiers": tuple(specifiers),
                        "module": specifier_node.first.value if specifier_node is not None else None})
            self.terminate(own)
            return self.node("export_declaration", first, (*specifiers, specifier_node, attributes), own)
        if own["type_only"]:
            raise ParseFailure("'{' or '*' expected after 'export type'")
        if self.at_punct("@"):
            decorators = [*decorators, *self.parse_decorators()]
        declaration = self.parse_declaration(self.tok, {"exported": True}, decorators)
        own.update({"form": "named", "declaration": declaration, "terminator": TERMINATOR_NONE})
        if declaration.kind == "class_declaration":
            decorators = []
        return self.node("export_declaration", first, (*decorators, declaration), own)

    # -----------------------------------------------------------------------
    # Expressions
    # -----------------------------------------------------------------------

    def parse_expression(self, no_in: bool = False) -> TsNode:
        """
            An expression, comma operator included.

            Parameters
            ----------
            no_in : bool
                Whether `in` is not an operator (a `for` header).

            Returns
            ----------
            TsNode
                The node (`comma` for several expressions).
        """
        first: TsToken = self.tok
        expression: TsNode = self.parse_assignment(no_in)
        if not self.at_punct(","):
            return expression
        items: list[TsNode] = [expression]
        while self.optional(",") is not None:
            items.append(self.parse_assignment(no_in))
        return self.node("comma", first, items)

    def parse_assignment(self, no_in: bool = False, allow_return_type: bool = True) -> TsNode:
        """
            An assignment expression: arrow functions, `yield`, conditional expressions and right-associative
            assignments (read in a loop).

            Parameters
            ----------
            no_in : bool
                Whether `in` is not an operator.
            allow_return_type : bool
                False in the true branch of `?:`, where `(a): b => c` must be followed by `:` to be an arrow.

            Returns
            ----------
            TsNode
                The node.
        """
        self.enter()
        pending: list[tuple[TsNode, TsToken]] = []
        while True:
            expression, final = self.parse_assignment_head(no_in, allow_return_type)
            if final:
                break
            token: TsToken = self.tok
            if token.kind == "punctuator" and token.text in ASSIGNMENT_OPERATORS:
                pending.append((expression, self.advance()))
                continue
            break
        for target, operator in reversed(pending):
            expression = TsNode("assignment", target.first, expression.last, (target, expression),
                                {"operator": operator.text, "left": target, "right": expression})
        self.depth -= 1
        return expression

    def parse_assignment_head(self, no_in: bool, allow_return_type: bool) -> tuple[TsNode, bool]:
        """
            The start of an assignment expression: an arrow function or `yield` (final: no assignment follows), else a
            conditional expression.

            Parameters
            ----------
            no_in : bool
                Whether `in` is not an operator.
            allow_return_type : bool
                Whether an arrow may have a return type here without being followed by `:`.

            Returns
            ----------
            tuple[TsNode, bool]
                The node, and whether it is final.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        if kind == "identifier":
            following: TsToken = self.peek()
            if following.text == "=>" and following.kind == "punctuator" and not self.peek_nl():
                return self.parse_simple_arrow(token, False, no_in), True
            if token.text == "async" and not self.peek_nl():
                if following.kind == "identifier" and self.peek(2).text == "=>" and not self.peek_nl(2):
                    return self.parse_simple_arrow(token, True, no_in), True
                if following.kind == "punctuator" and following.text in ("(", "<") and token.offset not in self.failed_arrows:
                    arrow: TsNode | None = self.try_arrow(True, no_in, allow_return_type)
                    if arrow is not None:
                        return arrow, True
            if token.text == "yield" and self.in_generator:
                return self.parse_yield(no_in), True
        elif kind == "punctuator" and token.text in ("(", "<") and token.offset not in self.failed_arrows:
            answer: int = self.arrow_lookahead()
            if answer == ARROW_YES:
                arrow = self.parse_arrow(token, False, no_in, allow_return_type, False)
                assert arrow is not None
                return arrow, True
            if answer == ARROW_MAYBE:
                arrow = self.try_arrow(False, no_in, allow_return_type)
                if arrow is not None:
                    return arrow, True
        return self.parse_conditional(no_in, allow_return_type), False

    def arrow_lookahead(self) -> int:
        """
            The tri-state lookahead of the TypeScript compiler at `(` or `<` (plan 27, "Arrow function or parenthesised
            expression"; in `.tsx`, `<T,>` and `<T extends U>` start a generic arrow, other `<` start JSX).

            Returns
            ----------
            int
                ARROW_YES, ARROW_NO or ARROW_MAYBE.
        """
        token: TsToken = self.tok
        second: TsToken = self.peek()
        if token.text == "<":
            if second.kind != "identifier" and second.text != "const":
                return ARROW_NO
            if not self.jsx:
                return ARROW_MAYBE
            offset: int = 2 if second.text == "const" else 1
            third: TsToken = self.peek(offset + 1)
            if third.text == "extends":
                return ARROW_NO if self.peek(offset + 2).text in ("=", ">", "/") else ARROW_YES
            return ARROW_YES if third.text in (",", "=") else ARROW_NO
        if second.kind == "punctuator":
            if second.text == ")":
                return ARROW_YES if self.peek(2).text in ("=>", ":") else ARROW_NO
            if second.text in ("[", "{"):
                return ARROW_MAYBE
            if second.text == "...":
                return ARROW_YES
            if second.text == "@":
                return ARROW_MAYBE
            return ARROW_NO
        if second.kind == "identifier" and second.text in PARAMETER_MODIFIERS and self.peek(2).kind == "identifier":
            return ARROW_NO if self.peek(2).text == "as" else ARROW_YES
        if second.kind != "identifier" and second.text != "this":
            return ARROW_NO
        third = self.peek(2)
        if third.text == ":":
            return ARROW_YES
        if third.text == "?":
            return ARROW_YES if self.peek(3).text in (":", ",", "=", ")") else ARROW_NO
        if third.text in (",", "=", ")"):
            return ARROW_MAYBE
        return ARROW_NO

    def try_arrow(self, is_async: bool, no_in: bool, allow_return_type: bool) -> TsNode | None:
        """
            Speculative parse of a parenthesised arrow function; on failure the position comes back and the start is
            remembered, so that the same tokens are never tried twice.

            Parameters
            ----------
            is_async : bool
                Whether it starts with `async`.
            no_in : bool
                Whether `in` is not an operator in a concise body.
            allow_return_type : bool
                Whether a return type is allowed without a following `:`.

            Returns
            ----------
            TsNode | None
                The `arrow_function` node, or None.
        """
        first: TsToken = self.tok
        state: tuple[Any, ...] = self.mark()
        try:
            return self.parse_arrow(first, is_async, no_in, allow_return_type, True)
        except TooDeep:
            raise
        except ParseFailure:
            self.reset(state)
            self.failed_arrows.add(first.offset)
            return None

    def parse_arrow(self, first: TsToken, is_async: bool, no_in: bool, allow_return_type: bool, speculative: bool) -> TsNode | None:
        """
            A parenthesised arrow function: type parameters, parameters, return type, `=>`, body. A speculative parse
            commits at `=>` (except when a return type must be followed by `:`).

            Parameters
            ----------
            first : TsToken
                Its first token (`async`, `(` or `<`).
            is_async : bool
                Whether it starts with `async`.
            no_in : bool
                Whether `in` is not an operator in a concise body.
            allow_return_type : bool
                Whether a return type is allowed without a following `:`.
            speculative : bool
                Whether failures before `=>` backtrack (raised to `try_arrow`).

            Returns
            ----------
            TsNode | None
                The `arrow_function` node.

            Raises
            ----------
            ParseFailure
                The tokens are not an arrow function.
        """
        if is_async:
            self.contextual("async")
        type_parameters, parameters, returned = self.parse_signature()
        if not self.at_punct("=>") or self.nl:
            raise ParseFailure("'=>' expected")
        self.advance()
        body: TsNode = self.parse_arrow_body(is_async, no_in)
        if returned is not None and not allow_return_type and not self.at_punct(":"):
            raise ParseFailure("an arrow with a return type in the true branch of '?:' must be followed by ':'")
        return self.node("arrow_function", first, (*type_parameters, *parameters, returned, body),
                         {"async": is_async, "concise": body.kind != "block", "parenthesized_parameters": True,
                          "type_parameters": tuple(type_parameters), "parameters": tuple(parameters), "return_type": returned, "body": body})

    def parse_simple_arrow(self, first: TsToken, is_async: bool, no_in: bool) -> TsNode:
        """
            An arrow function with one unparenthesised parameter: `x => body`, `async x => body`.

            Parameters
            ----------
            first : TsToken
                Its first token.
            is_async : bool
                Whether it starts with `async`.
            no_in : bool
                Whether `in` is not an operator in a concise body.

            Returns
            ----------
            TsNode
                The `arrow_function` node.
        """
        if is_async:
            self.contextual("async")
        name: TsNode = self.identifier()
        parameter: TsNode = TsNode("parameter", name.first, name.last, (name,),
                                   {"name": name.name, "binding": name, "rest": False, "optional": False, "property_modifiers": ()})
        self.expect("=>")
        body: TsNode = self.parse_arrow_body(is_async, no_in)
        return self.node("arrow_function", first, (parameter, body),
                         {"async": is_async, "concise": body.kind != "block", "parenthesized_parameters": False, "type_parameters": (),
                          "parameters": (parameter,), "return_type": None, "body": body})

    def parse_arrow_body(self, is_async: bool, no_in: bool) -> TsNode:
        """
            The body of an arrow function: a block, or a concise expression.

            Parameters
            ----------
            is_async : bool
                Whether `await` is an expression in it.
            no_in : bool
                Whether `in` is not an operator in a concise body.

            Returns
            ----------
            TsNode
                The `block` node (field `role` = `function_body`) or the expression.
        """
        if self.at_punct("{"):
            return self.parse_function_body(False, is_async)
        saved: tuple[bool, bool] = (self.in_generator, self.in_async)
        self.in_generator, self.in_async = False, is_async
        body: TsNode = self.parse_assignment(no_in)
        self.in_generator, self.in_async = saved
        return body

    def parse_yield(self, no_in: bool) -> TsNode:
        """
            `yield`, `yield value`, `yield* value` (no line break before the value).

            Parameters
            ----------
            no_in : bool
                Whether `in` is not an operator.

            Returns
            ----------
            TsNode
                The `yield` node.
        """
        first: TsToken = self.contextual("yield")
        delegate: bool = False
        if self.at_punct("*") and not self.nl:
            self.advance()
            delegate = True
        argument: TsNode | None = None
        if not self.nl and is_expression_start(self.tok):
            argument = self.parse_assignment(no_in)
        return self.node("yield", first, (argument,), {"delegate": delegate, "argument": argument})

    def parse_conditional(self, no_in: bool, allow_return_type: bool) -> TsNode:
        """
            A conditional expression `a ? b : c`, or a binary expression.

            Parameters
            ----------
            no_in : bool
                Whether `in` is not an operator.
            allow_return_type : bool
                Passed to the false branch.

            Returns
            ----------
            TsNode
                The node.
        """
        condition: TsNode = self.parse_binary(0, no_in)
        if not self.at_punct("?"):
            return condition
        self.advance()
        consequent: TsNode = self.parse_assignment(False, False)
        self.expect(":")
        alternate: TsNode = self.parse_assignment(no_in, allow_return_type)
        return TsNode("conditional", condition.first, self.prev, (condition, consequent, alternate),
                      {"condition": condition, "consequent": consequent, "alternate": alternate})

    def parse_binary(self, minimum: int, no_in: bool) -> TsNode:
        """
            Binary and logical operators by precedence climbing; `>` is joined with the adjacent `>` and `=` here
            (rescan_greater), `as` and `satisfies` take a type on their right.

            Parameters
            ----------
            minimum : int
                Operators of this precedence or lower end the expression.
            no_in : bool
                Whether `in` is not an operator.

            Returns
            ----------
            TsNode
                The node.
        """
        left: TsNode = self.parse_unary()
        while True:
            token: TsToken = self.tok
            kind: str = token.kind
            if kind == "punctuator":
                if token.text == ">":
                    token = self.rescan(self.stream.rescan_greater)
                text: str = token.text
            elif kind == "keyword" or (kind == "identifier" and token.text in ("as", "satisfies") and not self.nl):
                text = token.text
            else:
                break
            precedence: int | None = BINARY_PRECEDENCE.get(text)
            if precedence is None or precedence <= minimum or (no_in and text == "in"):
                break
            self.advance()
            if text in ("as", "satisfies"):
                token.keyword = text
                if text == "as" and self.at_word("const"):
                    self.advance()
                    left = TsNode("as_expression", left.first, self.prev, (left,), {"expression": left, "const": True, "style": "as", "type": None})
                    continue
                annotation: TsNode = self.parse_type()
                kind_name: str = "as_expression" if text == "as" else "satisfies_expression"
                left = TsNode(kind_name, left.first, self.prev, (left, annotation), {"expression": left, "type": annotation, "const": False, "style": "as"})
                continue
            if text == "**":
                self.enter()
                right: TsNode = self.parse_binary(precedence - 1, no_in)
                self.depth -= 1
            else:
                right = self.parse_binary(precedence, no_in)
            if text in LOGICAL_OPERATORS:
                mixed: bool = any(side.kind == "logical" and side.fields["operator"] != text for side in (left, right))
                left = TsNode("logical", left.first, right.last, (left, right), {"operator": text, "left": left, "right": right, "mixed": mixed})
            else:
                left = TsNode("binary", left.first, right.last, (left, right), {"operator": text, "left": left, "right": right})
        return left

    def parse_unary(self) -> TsNode:
        """
            Prefix operators (read in a loop: no recursion on `!!!x`), angle-bracket type assertions `<T>x` and
            `<const>x` (field `const`, no type; not in `.tsx`), then a postfix expression.

            Returns
            ----------
            TsNode
                The node.
        """
        operators: list[tuple[TsToken, str, TsNode | None]] = []
        while True:
            token: TsToken = self.tok
            kind: str = token.kind
            text: str = token.text
            if kind == "punctuator" and text in ("!", "~", "+", "-", "++", "--"):
                operators.append((self.advance(), "update" if text in ("++", "--") else "unary", None))
            elif kind == "keyword" and text in ("typeof", "void", "delete"):
                operators.append((self.advance(), text, None))
            elif kind == "identifier" and text == "await" and self.await_operator():
                token.keyword = "await"
                operators.append((self.advance(), "await", None))
            elif kind == "punctuator" and text == "<" and not self.jsx:
                self.advance()
                if self.at_word("const") and self.peek().kind == "punctuator" and self.peek().text == ">":
                    self.advance()
                    self.advance()
                    operators.append((token, "const_assertion", None))
                    continue
                annotation: TsNode = self.parse_type()
                self.expect(">")
                operators.append((token, "type_assertion", annotation))
            else:
                break
        expression: TsNode = self.parse_postfix()
        last: TsToken | None = self.prev
        for token, kind_name, annotation in reversed(operators):
            if kind_name == "type_assertion":
                expression = TsNode("type_assertion", token, last, (annotation, expression),
                                    {"type": annotation, "expression": expression, "style": "angle", "const": False})  # type: ignore[arg-type]
            elif kind_name == "const_assertion":
                expression = TsNode("type_assertion", token, last, (expression,), {"type": None, "expression": expression, "style": "angle", "const": True})
            elif kind_name == "update":
                expression = TsNode("update", token, last, (expression,), {"operator": token.text, "prefix": True, "argument": expression})
            elif kind_name == "unary":
                expression = TsNode("unary", token, last, (expression,), {"operator": token.text, "argument": expression})
            else:
                expression = TsNode(kind_name, token, last, (expression,), {"argument": expression})
        return expression

    def await_operator(self) -> bool:
        """
            Whether the current `await` is the operator: in an async context when an expression follows, elsewhere
            when an expression follows on the same line.

            Returns
            ----------
            bool
                True for the operator.
        """
        following: TsToken = self.peek()
        if self.in_async:
            return is_expression_start(following)
        return not self.peek_nl() and following.kind in AWAIT_OPERAND_KINDS

    def parse_postfix(self) -> TsNode:
        """
            A left-hand-side expression with postfix `++` / `--` (no line break before them).

            Returns
            ----------
            TsNode
                The node.
        """
        expression: TsNode = self.parse_lhs()
        token: TsToken = self.tok
        if token.kind == "punctuator" and token.text in ("++", "--") and not self.nl:
            self.advance()
            return TsNode("update", expression.first, token, (expression,), {"operator": token.text, "prefix": False, "argument": expression})
        return expression

    def parse_lhs(self) -> TsNode:
        """
            `new`, `super`, `import(...)`, `import.meta` or a primary expression, then its member, call and template
            tail.

            Returns
            ----------
            TsNode
                The node.
        """
        token: TsToken = self.tok
        expression: TsNode
        if token.kind == "keyword" and token.text == "new":
            expression = self.parse_new()
        elif token.kind == "keyword" and token.text == "super":
            self.advance()
            expression = TsNode("super", token, token)
        elif token.kind == "keyword" and token.text == "import":
            self.advance()
            if self.at_punct("."):
                self.advance()
                name: TsToken = self.name_token()
                expression = self.node("member_access", token, (), {"meta": "import", "member": name.text, "name": f"import.{name.text}", "optional": False})
            else:
                arguments: list[TsNode] = self.parse_arguments()
                expression = self.node("call", token, arguments, {"dynamic_import": True, "callee": None, "arguments": tuple(arguments),
                                                                  "optional": False, "type_arguments": (), "name": "import"})
        else:
            expression = self.parse_primary()
        return self.parse_call_tail(expression, True, False)

    def parse_new(self) -> TsNode:
        """
            `new X`, `new X<T>(args)`, `new new X()()` and `new.target`.

            Returns
            ----------
            TsNode
                The `new_expression` (or the `new.target` `member_access`) node.
        """
        first: TsToken = self.advance()
        if self.at_punct("."):
            self.advance()
            name: TsToken = self.name_token()
            return self.node("member_access", first, (), {"meta": "new", "member": name.text, "name": f"new.{name.text}", "optional": False})
        callee: TsNode = self.parse_new() if self.at_word("new") else self.parse_call_tail(self.parse_primary(), False, False)
        type_arguments: list[TsNode] = []
        if self.tok.kind == "punctuator" and self.tok.text in ("<", "<<"):
            type_arguments = self.try_type_arguments() or []
        arguments: list[TsNode] = []
        has_arguments: bool = self.at_punct("(")
        if has_arguments:
            arguments = self.parse_arguments()
        return self.node("new_expression", first, (callee, *type_arguments, *arguments),
                         {"callee": callee, "type_arguments": tuple(type_arguments), "arguments": tuple(arguments), "has_arguments": has_arguments,
                          "name": callee.name})

    def parse_arguments(self) -> list[TsNode]:
        """
            A parenthesised argument list (spread included).

            Returns
            ----------
            list[TsNode]
                The argument nodes.
        """
        self.expect("(")
        arguments: list[TsNode] = []
        while not self.at_punct(")"):
            if self.at_punct("..."):
                first: TsToken = self.advance()
                value: TsNode = self.parse_assignment()
                arguments.append(self.node("spread", first, (value,), {"argument": value}))
            else:
                arguments.append(self.parse_assignment())
            if self.optional(",") is None:
                break
        self.expect(")")
        return arguments

    def member(self, expression: TsNode, optional: bool) -> TsNode:
        """
            The member access after a consumed `.` or `?.`.

            Parameters
            ----------
            expression : TsNode
                The object.
            optional : bool
                Whether the access is `?.`.

            Returns
            ----------
            TsNode
                The `member_access` node (fields `object`, `member`, `optional`, `name`).

            Raises
            ----------
            ParseFailure
                No member name.
        """
        token: TsToken = self.tok
        if token.kind not in ("identifier", "keyword", "private_name"):
            raise ParseFailure("member name expected")
        self.advance()
        member: str = token.name if token.kind != "private_name" else token.text
        owner: str | None = expression.name
        return TsNode("member_access", expression.first, token, (expression, TsNode("identifier", token, token)),
                      {"object": expression, "member": member, "optional": optional, "name": f"{owner}.{member}" if owner else member})

    def call(self, callee: TsNode, type_arguments: list[TsNode] | None, optional: bool) -> TsNode:
        """
            The call of a callee whose `(` is the current token.

            Parameters
            ----------
            callee : TsNode
                The callee.
            type_arguments : list[TsNode] | None
                Explicit type arguments.
            optional : bool
                Whether the call is `?.(`.

            Returns
            ----------
            TsNode
                The `call` node.
        """
        arguments: list[TsNode] = self.parse_arguments()
        types: list[TsNode] = type_arguments or []
        return TsNode("call", callee.first, self.prev, (callee, *types, *arguments),
                      {"callee": callee, "type_arguments": tuple(types), "arguments": tuple(arguments), "optional": optional, "name": callee.name})

    def parse_call_tail(self, expression: TsNode, allow_call: bool, heritage: bool) -> TsNode:
        """
            Member accesses, element accesses, calls, non-null `!`, tagged templates, optional chains and explicit
            type arguments after an expression (read in a loop).

            Parameters
            ----------
            expression : TsNode
                The expression so far.
            allow_call : bool
                False for the callee of `new` (its arguments belong to `new`).
            heritage : bool
                True in an `extends` clause (type arguments end the tail).

            Returns
            ----------
            TsNode
                The node.
        """
        while True:
            token: TsToken = self.tok
            kind: str = token.kind
            if kind == "punctuator":
                text: str = token.text
                if text == ".":
                    self.advance()
                    expression = self.member(expression, False)
                elif text == "?.":
                    self.advance()
                    if self.at_punct("(") and allow_call:
                        expression = self.call(expression, None, True)
                    elif self.at_punct("["):
                        expression = self.element(expression, True)
                    elif self.tok.kind == "punctuator" and self.tok.text in ("<", "<<"):
                        arguments: list[TsNode] = self.parse_type_arguments()
                        expression = self.call(expression, arguments, True)
                    elif self.tok.kind in ("template_string", "template_head"):
                        raise ParseFailure("a tagged template cannot follow '?.'")
                    else:
                        expression = self.member(expression, True)
                elif text == "[":
                    expression = self.element(expression, False)
                elif text == "(" and allow_call:
                    expression = self.call(expression, None, False)
                elif text == "!" and not self.nl:
                    self.advance()
                    expression = TsNode("non_null", expression.first, token, (expression,), {"expression": expression, "name": expression.name})
                elif text in ("<", "<<") and allow_call and not heritage:
                    type_arguments: list[TsNode] | None = self.try_type_arguments()
                    if type_arguments is None:
                        break
                    if self.at_punct("("):
                        expression = self.call(expression, type_arguments, False)
                    elif self.tok.kind in ("template_string", "template_head"):
                        template: TsNode = self.parse_template()
                        expression = TsNode("tagged_template", expression.first, self.prev, (expression, *type_arguments, template),
                                            {"tag": expression, "type_arguments": tuple(type_arguments), "template": template, "name": expression.name})
                    else:
                        expression = TsNode("instantiation_expression", expression.first, self.prev, (expression, *type_arguments),
                                            {"expression": expression, "type_arguments": tuple(type_arguments), "name": expression.name})
                else:
                    break
            elif kind in ("template_string", "template_head"):
                template = self.parse_template()
                expression = TsNode("tagged_template", expression.first, self.prev, (expression, template),
                                    {"tag": expression, "type_arguments": (), "template": template, "name": expression.name})
            else:
                break
        return expression

    def element(self, expression: TsNode, optional: bool) -> TsNode:
        """
            The element access `[index]` whose `[` is the current token.

            Parameters
            ----------
            expression : TsNode
                The object.
            optional : bool
                Whether the access is `?.[`.

            Returns
            ----------
            TsNode
                The `element_access` node.
        """
        self.advance()
        index: TsNode = self.parse_expression()
        self.expect("]")
        return TsNode("element_access", expression.first, self.prev, (expression, index), {"object": expression, "index": index, "optional": optional})

    def try_type_arguments(self) -> list[TsNode] | None:
        """
            Speculative type arguments in an expression: kept when they parse and are followed by `(`, a template, a
            line break, a binary operator or a token that cannot start an expression (TypeScript 4.7 rule).

            Returns
            ----------
            list[TsNode] | None
                The type nodes, or None (the position comes back).
        """
        state: tuple[Any, ...] = self.mark()
        try:
            arguments: list[TsNode] = self.parse_type_arguments()
            if not self.type_arguments_can_end():
                raise ParseFailure("not type arguments")
            return arguments
        except TooDeep:
            raise
        except ParseFailure:
            self.reset(state)
            return None

    def type_arguments_can_end(self) -> bool:
        """
            Whether the token after a type argument list keeps it a type argument list (`canFollowTypeArgumentsInExpression`).

            Returns
            ----------
            bool
                True to keep it.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        if kind in ("template_string", "template_head"):
            return True
        if kind == "punctuator":
            text: str = token.text
            if text == "(":
                return True
            if text in ("<", ">", "+", "-") or text.startswith("<") or text.startswith(">"):
                return False
            if text in BINARY_PRECEDENCE:
                return True
        if kind == "keyword" and token.text in ("in", "instanceof"):
            return True
        if kind == "identifier" and token.text in ("as", "satisfies"):
            return True
        return self.nl or not is_expression_start(token)

    def parse_primary(self) -> TsNode:
        """
            A primary expression: identifiers, literals, `this`, function and class expressions, templates, regular
            expressions (rescan_slash), parenthesised expressions, array and object literals, JSX, decorated classes.

            Returns
            ----------
            TsNode
                The node.

            Raises
            ----------
            ParseFailure
                No expression starts here.
        """
        token: TsToken = self.tok
        kind: str = token.kind
        text: str = token.text
        if kind == "identifier":
            if text == "async" and self.peek().text == "function" and not self.peek_nl():
                self.contextual("async")
                return self.parse_function(token, "function_expression", {"async": True})
            self.advance()
            return TsNode("identifier", token, token)
        if kind in ("number", "bigint", "string", "regex"):
            self.advance()
            return TsNode(kind, token, token)
        if kind in ("template_string", "template_head"):
            return self.parse_template()
        if kind == "keyword":
            if text == "this":
                self.advance()
                return TsNode("this", token, token)
            if text == "null":
                self.advance()
                return TsNode("null", token, token)
            if text in ("true", "false"):
                self.advance()
                return TsNode("boolean", token, token, (), {"value": text == "true"})
            if text == "function":
                return self.parse_function(token, "function_expression", {})
            if text == "class":
                return self.parse_class(token, "class_expression", [], {})
            if text in ("super", "new", "import"):
                return self.parse_lhs()
            raise ParseFailure(f"expression expected, found {text!r}")
        if kind == "private_name":
            self.advance()
            return TsNode("identifier", token, token, (), {"name": text, "private": True})
        if kind == "punctuator":
            if text == "(":
                self.advance()
                inner: TsNode = self.parse_expression()
                self.expect(")")
                return self.node("parenthesized", token, (inner,), {"expression": inner})
            if text == "[":
                return self.parse_array_literal()
            if text == "{":
                return self.parse_object_literal()
            if text in ("/", "/="):
                regex: TsToken = self.rescan(self.stream.rescan_slash)
                self.advance()
                return TsNode("regex", regex, regex)
            if text == "<" and self.jsx:
                return self.parse_jsx_element()
            if text == "@":
                decorators: list[TsNode] = self.parse_decorators()
                return self.parse_class(token, "class_expression", decorators, {})
        raise ParseFailure(f"expression expected, found {text or 'the end of the file'!r}")

    def parse_template(self) -> TsNode:
        """
            A template literal; each `}` that ends a substitution is rescanned as its continuation (rescan_template),
            so nesting has no depth limit of its own.

            Returns
            ----------
            TsNode
                The `template_literal` node, its substitutions as children.
        """
        first: TsToken = self.advance()
        if first.kind == "template_string":
            return TsNode("template_literal", first, first, (), {"parts": (first,)})
        parts: list[TsToken] = [first]
        substitutions: list[TsNode] = []
        while True:
            substitutions.append(self.parse_expression())
            token: TsToken = self.tok
            if token.kind == "punctuator" and token.text == "}":
                token = self.rescan(self.stream.rescan_template)
            if token.kind == "template_middle":
                parts.append(self.advance())
                continue
            if token.kind == "template_tail":
                parts.append(self.advance())
                break
            raise ParseFailure("'}' expected in a template literal")
        return self.node("template_literal", first, substitutions, {"parts": tuple(parts)})

    def parse_array_literal(self) -> TsNode:
        """
            An array literal with holes and spread elements.

            Returns
            ----------
            TsNode
                The `array_literal` node.
        """
        self.enter()
        first: TsToken = self.advance()
        elements: list[TsNode] = []
        while not self.at_punct("]"):
            if self.at_punct(","):
                self.advance()
                continue
            if self.at_punct("..."):
                spread_first: TsToken = self.advance()
                value: TsNode = self.parse_assignment()
                elements.append(self.node("spread", spread_first, (value,), {"argument": value}))
            else:
                elements.append(self.parse_assignment())
            if self.optional(",") is None:
                break
        self.expect("]")
        self.depth -= 1
        return self.node("array_literal", first, elements)

    def parse_object_literal(self) -> TsNode:
        """
            An object literal: properties, shorthand (with a cover initializer), computed and quoted names, spread,
            methods, getters and setters.

            Returns
            ----------
            TsNode
                The `object_literal` node.
        """
        self.enter()
        first: TsToken = self.advance()
        members: list[TsNode] = []
        while not self.at_punct("}"):
            members.append(self.parse_object_member())
            if self.optional(",") is None:
                break
        self.expect("}")
        self.depth -= 1
        return self.node("object_literal", first, members)

    def parse_object_member(self) -> TsNode:
        """
            One member of an object literal.

            Returns
            ----------
            TsNode
                A `property_assignment` (fields `shorthand`, `quoted`, `computed`, `method`), `accessor` or `spread`.
        """
        first: TsToken = self.tok
        if self.at_punct("..."):
            self.advance()
            value: TsNode = self.parse_assignment()
            return self.node("spread", first, (value,), {"argument": value})
        is_async: bool = False
        if self.at_word("async") and self.modifier_follows() and self.peek().text not in NOT_AFTER_MODIFIER:
            self.contextual("async")
            is_async = True
        generator: bool = self.optional("*") is not None
        accessor_kind: str = ""
        if (not generator and self.tok.kind == "identifier" and self.tok.text in ("get", "set") and self.modifier_follows()
                and self.peek().text not in NOT_AFTER_MODIFIER):
            accessor_kind = self.tok.text
            self.contextual(accessor_kind)
        name, info = self.parse_property_name()
        fields: dict[str, Any] = {"name": info["name"], "quoted": info["quoted_name"], "computed": info["computed_name"], "shorthand": False,
                                  "method": False}
        if accessor_kind or is_async or generator or (self.tok.kind == "punctuator" and self.tok.text in ("(", "<")):
            type_parameters, parameters, returned = self.parse_signature()
            body: TsNode = self.parse_function_body(generator, is_async)
            fields.update({"async": is_async, "generator": generator, "type_parameters": tuple(type_parameters), "parameters": tuple(parameters),
                           "return_type": returned, "body": body})
            if accessor_kind:
                fields["kind"] = accessor_kind
                return self.node("accessor", first, (name, *type_parameters, *parameters, returned, body), fields)
            fields["method"] = True
            return self.node("property_assignment", first, (name, *type_parameters, *parameters, returned, body), fields)
        if self.optional(":") is not None:
            value = self.parse_assignment()
            fields["value"] = value
            return self.node("property_assignment", first, (name, value), fields)
        if name.kind != "identifier" or info["computed_name"]:
            raise ParseFailure("':' expected in an object literal")
        fields["shorthand"] = True
        initializer: TsNode | None = None
        if self.optional("=") is not None:
            initializer = self.parse_assignment()
            fields["initializer"] = initializer
        return self.node("property_assignment", first, (name, initializer), fields)


def parse(text: str, jsx: bool = False, ambient: bool = False) -> tuple[list[TsNode], tuple[TsToken, ...]]:
    """
        Parse a text: the top-level nodes and every token of the parse (rescans included).

        Parameters
        ----------
        text : str
            Decoded content of a file.
        jsx : bool
            JSX syntax on (kind `tsx`).
        ambient : bool
            Declaration file (kind `declaration`).

        Returns
        ----------
        tuple[list[TsNode], tuple[TsToken, ...]]
            The top-level nodes and the tokens.
    """
    parser: Parser = Parser(text, jsx, ambient)
    items: list[TsNode] = parser.parse_items()
    return items, parser.stream.finish()
