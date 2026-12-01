import re

from sources.analysis.source import EOL_PATTERN
from sources.analysis.tokens import KEYWORDS, Token
from sources.enums import TokenKind


# Encoding prefix of string and character literals.
_LITERAL_PREFIX: str = r"(?:u8|[uUL])?"

# Body character of a string/char literal: anything but the quote, a backslash or an end of line,
# or an escape sequence (a backslash followed by any character, including an end of line).
_LITERAL_BODY: str = r"(?:[^{quote}\\\r\n]|\\(?:\r\n|[\s\S]))*"

# Ordered alternatives of the master pattern; the first one that matches wins.
_TOKEN_ALTERNATIVES: tuple[tuple[str, str], ...] = (
    ("splice", r"\\(?:\r\n|\n|\r)"),
    ("newline", r"\r\n|\n|\r"),
    ("whitespace", r"[ \t\f\v]+"),
    ("block_comment", r"/\*(?:[^*]|\*(?!/))*(?:\*/)?"),
    ("line_comment", r"//[^\r\n]*"),
    ("string", _LITERAL_PREFIX + '"' + _LITERAL_BODY.format(quote='"') + '"?'),
    ("char", _LITERAL_PREFIX + "'" + _LITERAL_BODY.format(quote="'") + "'?"),
    ("number", r"\.?[0-9](?:[eEpP][+-]|[\w.])*"),
    ("identifier", r"[^\W\d]\w*"),
    (
        "punctuator",
        r"%:%:|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\*=|/=|%=|\+=|-=|&=|\^=|\|="
        r"|##|<:|:>|<%|%>|%:|[\[\](){}.&*+\-~!/%<>^|?:;=,#]",
    ),
    ("unknown", r"[\s\S]"),
)

# Master pattern of the lexer: one named group per alternative.
TOKEN_PATTERN: re.Pattern[str] = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _TOKEN_ALTERNATIVES))

# Optional spaces then a directive name, right after a `#` that starts a directive.
DIRECTIVE_NAME_PATTERN: re.Pattern[str] = re.compile(r"[ \t]*([A-Za-z_]\w*)?")

# `<...>` operand of an `#include` directive.
HEADER_NAME_PATTERN: re.Pattern[str] = re.compile(r"<[^>\r\n]*>")

# Mapping from the master pattern group names to token kinds.
GROUP_KINDS: dict[str, TokenKind] = {
    "splice": TokenKind.LINE_SPLICE,
    "newline": TokenKind.NEWLINE,
    "whitespace": TokenKind.WHITESPACE,
    "block_comment": TokenKind.COMMENT,
    "line_comment": TokenKind.COMMENT,
    "string": TokenKind.STRING,
    "char": TokenKind.CHAR,
    "number": TokenKind.NUMBER,
    "identifier": TokenKind.IDENTIFIER,
    "punctuator": TokenKind.PUNCTUATOR,
    "unknown": TokenKind.UNKNOWN,
}

# `#define` parsing state: not inside a `#define`.
DEFINE_NONE: int = 0

# `#define` parsing state: waiting for the macro name.
DEFINE_NAME: int = 1

# `#define` parsing state: inside the parameter list of a function-like macro.
DEFINE_PARAMETERS: int = 2

# `#define` parsing state: inside the replacement list.
DEFINE_BODY: int = 3

# Directive names whose operand may be a `<...>` header name.
INCLUDE_DIRECTIVES: frozenset[str] = frozenset({"include", "include_next", "import"})


def _literal_terminated(text: str, quote: str) -> bool:
    """
        Whether a string or character literal matched by the master pattern has its closing quote.

        Parameters
        ----------
        text : str
            Text of the literal, with its optional prefix.
        quote : str
            The quote character (`"` or `'`).

        Returns
        ----------
        bool
            True when the literal is closed.
    """
    body: str = text[text.index(quote) + 1:]
    index: int = 0
    while index < len(body):
        if body[index] == "\\":
            index += 2
            continue
        if body[index] == quote:
            return index == len(body) - 1
        index += 1
    return False


class Lexer:
    """
        Lossless lexer for C and H files. It never raises: unterminated literals and comments, and stray
        characters, become tokens flagged as such.

        Attributes
        ----------
        text : str
            Decoded content of the file.
    """

    def __init__(self, text: str) -> None:
        """
            Prepare the lexer.

            Parameters
            ----------
            text : str
                Decoded content of the file.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = text
        self._tokens: list[Token] = []
        self._line: int = 1
        self._line_start: int = 0
        self._at_line_start: bool = True
        self._directive: str | None = None
        self._define_state: int = DEFINE_NONE

    def _emit(self, kind: TokenKind, start: int, end: int, *, terminated: bool = True) -> Token:
        """
            Create a token from a slice of the text and advance the line counters.

            Parameters
            ----------
            kind : TokenKind
                Kind of the token.
            start : int
                Offset of the first character.
            end : int
                Offset just after the last character.
            terminated : bool
                False for unterminated literals and comments.

            Returns
            ----------
            Token
                The created token.
        """
        text: str = self.text[start:end]
        line: int = self._line
        column: int = start - self._line_start + 1
        for match in EOL_PATTERN.finditer(text):
            self._line += 1
            self._line_start = start + match.end()
        in_directive: bool = self._directive is not None and kind is not TokenKind.NEWLINE
        token: Token = Token(
            kind=kind,
            text=text,
            index=len(self._tokens),
            offset=start,
            line=line,
            column=column,
            end_line=self._line,
            end_column=end - self._line_start + 1,
            in_directive=in_directive or kind is TokenKind.DIRECTIVE,
            in_macro_body=self._define_state == DEFINE_BODY and in_directive,
            terminated=terminated,
        )
        self._tokens.append(token)
        return token

    def _update_define_state(self, token: Token, next_char: str) -> None:
        """
            Track the parts of a `#define` (name, parameters, body) after each token of the directive.

            Parameters
            ----------
            token : Token
                Token just emitted.
            next_char : str
                Character right after the token ("" at the end of the text).

            Returns
            ----------
            None
                Nothing.
        """
        if token.is_trivia:
            return
        if self._define_state == DEFINE_NAME and token.kind in (TokenKind.IDENTIFIER, TokenKind.KEYWORD):
            self._define_state = DEFINE_PARAMETERS if next_char == "(" else DEFINE_BODY
        elif self._define_state == DEFINE_PARAMETERS and token.text == ")":
            self._define_state = DEFINE_BODY

    def _lex_directive_start(self, hash_start: int, hash_end: int) -> int:
        """
            Emit the DIRECTIVE token for a `#` found at the start of a line.

            Parameters
            ----------
            hash_start : int
                Offset of the `#` (or `%:`).
            hash_end : int
                Offset just after it.

            Returns
            ----------
            int
                Offset where lexing continues.
        """
        match: re.Match[str] = DIRECTIVE_NAME_PATTERN.match(self.text, hash_end)  # type: ignore[assignment]
        name: str = match.group(1) or ""
        end: int = match.end() if name else hash_end
        self._directive = name
        self._emit(TokenKind.DIRECTIVE, hash_start, end)
        self._define_state = DEFINE_NAME if name == "define" else DEFINE_NONE
        return end

    def tokenize(self) -> tuple[Token, ...]:
        """
            Split the whole text into tokens.

            Returns
            ----------
            tuple[Token, ...]
                Every token of the file, in order.
        """
        position: int = 0
        length: int = len(self.text)
        while position < length:
            if self._directive in INCLUDE_DIRECTIVES and self.text[position] == "<":
                header: re.Match[str] | None = HEADER_NAME_PATTERN.match(self.text, position)
                if header is not None:
                    self._emit(TokenKind.HEADER_NAME, position, header.end())
                    position = header.end()
                    continue
            match: re.Match[str] = TOKEN_PATTERN.match(self.text, position)  # type: ignore[assignment]
            group: str = match.lastgroup or "unknown"
            start, end = match.span()
            text: str = match.group()
            if group == "punctuator" and text in ("#", "%:") and self._at_line_start and self._directive is None:
                position = self._lex_directive_start(start, end)
                self._at_line_start = False
                continue
            kind: TokenKind = GROUP_KINDS[group]
            if kind is TokenKind.IDENTIFIER and text in KEYWORDS:
                kind = TokenKind.KEYWORD
            terminated: bool = True
            if group == "block_comment":
                terminated = len(text) >= 4 and text.endswith("*/")
            elif group == "string":
                terminated = _literal_terminated(text, '"')
            elif group == "char":
                terminated = _literal_terminated(text, "'")
            token: Token = self._emit(kind, start, end, terminated=terminated)
            if kind is TokenKind.NEWLINE:
                self._directive = None
                self._define_state = DEFINE_NONE
                self._at_line_start = True
            elif self._directive is not None:
                self._update_define_state(token, self.text[end:end + 1])
            elif not token.is_trivia:
                self._at_line_start = False
            position = end
        return tuple(self._tokens)


def tokenize(text: str) -> tuple[Token, ...]:
    """
        Split a C or H file into tokens (see Lexer).

        Parameters
        ----------
        text : str
            Decoded content of the file.

        Returns
        ----------
        tuple[Token, ...]
            Every token of the file, in order.
    """
    return Lexer(text).tokenize()
