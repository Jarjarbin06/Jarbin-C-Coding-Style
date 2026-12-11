"""
    Lossless lexer of C++ files (plan 24, section 5.3). Joining the text of every token gives the decoded text of the
    file back; positions are exact; the lexer never raises: unterminated strings, raw strings, characters and comments
    are tokens with `terminated` False, and any other character is at least an `unknown` token.

    The lexer reads the C++ standard of the project (`[addon:cpp] standard`): digit separators from C++14, `<=>` and the
    C++20 keywords from C++20. Contextual keywords (`override`, `final`, `import`, `module`) stay identifiers.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


__all__ = [
    "ALTERNATIVE_TOKENS",
    "CppToken",
    "DEFAULT_STANDARD",
    "DIGRAPHS",
    "STANDARDS",
    "TOKEN_KINDS",
    "TRIVIA_KINDS",
    "keywords_of",
    "tokenize",
]


# C++ standards the lexer knows, as the two-digit year of each (`[addon:cpp] standard`).
STANDARDS: tuple[int, ...] = (11, 14, 17, 20, 23)

# Standard used when none is given (plan 24, CPP-19).
DEFAULT_STANDARD: int = 20

# Token kinds (plan 24, section 5.3).
TOKEN_KINDS: frozenset[str] = frozenset({
    "identifier", "keyword", "number", "string", "char", "punctuator", "comment", "whitespace", "newline", "directive",
    "header_name", "line_splice", "unknown",
})

# Token kinds that carry no meaning (plan 24, section 5.3).
TRIVIA_KINDS: frozenset[str] = frozenset({"whitespace", "newline", "comment"})

# Token kinds the parser never reads (trivia and line splices); directive lines are skipped too.
SKIPPED_KINDS: frozenset[str] = TRIVIA_KINDS | {"line_splice"}

# Keywords of C++11 (the alternative tokens are listed apart).
KEYWORDS_11: frozenset[str] = frozenset({
    "alignas", "alignof", "asm", "auto", "bool", "break", "case", "catch", "char", "char16_t", "char32_t", "class",
    "const", "constexpr", "const_cast", "continue", "decltype", "default", "delete", "do", "double", "dynamic_cast",
    "else", "enum", "explicit", "export", "extern", "false", "float", "for", "friend", "goto", "if", "inline", "int",
    "long", "mutable", "namespace", "new", "noexcept", "nullptr", "operator", "private", "protected", "public",
    "register", "reinterpret_cast", "return", "short", "signed", "sizeof", "static", "static_assert", "static_cast",
    "struct", "switch", "template", "this", "thread_local", "throw", "true", "try", "typedef", "typeid", "typename",
    "union", "unsigned", "using", "virtual", "void", "volatile", "wchar_t", "while",
})

# Keywords added by C++20 (identifiers below it).
KEYWORDS_20: frozenset[str] = frozenset({
    "char8_t", "concept", "consteval", "constinit", "co_await", "co_return", "co_yield", "requires",
})

# Alternative tokens ([lex.digraph]): keyword tokens whose `operator` field is the operator they spell.
ALTERNATIVE_TOKENS: Mapping[str, str] = MappingProxyType({
    "and": "&&", "and_eq": "&=", "bitand": "&", "bitor": "|", "compl": "~", "not": "!", "not_eq": "!=", "or": "||",
    "or_eq": "|=", "xor": "^", "xor_eq": "^=",
})

# Digraphs: punctuator tokens whose `operator` field is the punctuator they spell.
DIGRAPHS: Mapping[str, str] = MappingProxyType({"<%": "{", "%>": "}", "<:": "[", ":>": "]", "%:": "#", "%:%:": "##"})

# Encoding prefix of string and character literals.
LITERAL_PREFIX: str = r"(?:u8|[uUL])?"

# Body of a string or character literal: any character but the quote, a backslash or an end of line, or an escape
# sequence (a backslash followed by any character, an end of line included).
LITERAL_BODY: str = r"(?:[^{quote}\\\r\n]|\\(?:\r\n|[\s\S]))*"

# Universal character name ([lex.charset]).
UCN: str = r"\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8}"

# Identifier: a letter or `_` (any Unicode letter) or a universal character name, then letters, digits, `_` or UCNs.
IDENTIFIER: str = rf"(?:[^\W\d]|{UCN})(?:\w|{UCN})*"

# User-defined literal suffix after a closed string or character literal.
UD_SUFFIX: str = rf"(?:{IDENTIFIER})?"

# pp-number of C++11: digits, letters, `_`, `.`, and signs after an exponent letter.
NUMBER_11: str = r"\.?[0-9](?:[eEpP][+-]|[\w.])*"

# pp-number from C++14: digit separators (`'` followed by a digit or a letter) are part of the number.
NUMBER_14: str = r"\.?[0-9](?:[eEpP][+-]|'[0-9A-Za-z_]|[\w.])*"

# Punctuators, longest first; `{three_way}` is `<=>|` from C++20 and empty below.
PUNCTUATORS: str = (
    r"%:%:|\.\.\.|{three_way}<<=|>>=|->\*|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\*=|/=|%=|\+=|-=|&=|\^=|\|="
    r"|##|::|\.\*|<:|:>|<%|%>|%:|[\[\](){{}}.&*+\-~!/%<>^|?:;=,#]"
)

# Start of a raw string literal: optional encoding prefix, `R"`, a delimiter of at most 16 characters, `(`.
RAW_STRING_START: re.Pattern[str] = re.compile(r'(?:u8|[uUL])?R"([^()\\ \t\v\f\r\n"]{0,16})\(')

# User-defined literal suffix right after a raw string.
UD_SUFFIX_PATTERN: re.Pattern[str] = re.compile(UD_SUFFIX)

# Optional spaces then a directive name, right after a `#` that starts a directive.
DIRECTIVE_NAME_PATTERN: re.Pattern[str] = re.compile(r"[ \t]*([A-Za-z_]\w*)?")

# `<...>` operand of an `#include` directive or of `__has_include(...)`.
HEADER_NAME_PATTERN: re.Pattern[str] = re.compile(r"<[^>\r\n]*>")

# End of line, as the file model splits lines.
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\n|\r")

# Directive names whose operand may be a `<...>` header name.
INCLUDE_DIRECTIVES: frozenset[str] = frozenset({"include", "include_next", "import"})

# Identifiers after which `(<...>)` holds a header name inside a directive (C++17).
HAS_INCLUDE_NAMES: frozenset[str] = frozenset({"__has_include", "__has_include_next"})

# `#define` parsing state: not inside a `#define`.
DEFINE_NONE: int = 0

# `#define` parsing state: waiting for the macro name.
DEFINE_NAME: int = 1

# `#define` parsing state: inside the parameter list of a function-like macro.
DEFINE_PARAMETERS: int = 2

# `#define` parsing state: inside the replacement list.
DEFINE_BODY: int = 3

# `__has_include` state: not after `__has_include`.
HAS_INCLUDE_NONE: int = 0

# `__has_include` state: `__has_include` seen, waiting for `(`.
HAS_INCLUDE_NAME: int = 1

# `__has_include` state: `(` seen, a `<...>` header name may follow.
HAS_INCLUDE_PAREN: int = 2


def _master_pattern(standard: int) -> re.Pattern[str]:
    """
        Master pattern of the lexer for one standard: one named group per alternative, tried in order.

        Parameters
        ----------
        standard : int
            C++ standard (11, 14, 17, 20, 23).

        Returns
        ----------
        re.Pattern[str]
            The pattern.
    """
    string_body: str = LITERAL_BODY.format(quote='"')
    char_body: str = LITERAL_BODY.format(quote="'")
    alternatives: tuple[tuple[str, str], ...] = (
        ("line_splice", r"\\(?:\r\n|\n|\r)"),
        ("newline", r"\r\n|\n|\r"),
        ("whitespace", r"[ \t\f\v]+"),
        ("block_comment", r"/\*(?:[^*]|\*(?!/))*(?:\*/)?"),
        ("line_comment", r"//(?:\\(?:\r\n|\n|\r)|[^\r\n])*"),
        ("string", LITERAL_PREFIX + '"' + string_body + '(?P<string_close>"' + UD_SUFFIX + ")?"),
        ("char", LITERAL_PREFIX + "'" + char_body + "(?P<char_close>'" + UD_SUFFIX + ")?"),
        ("number", NUMBER_14 if standard >= 14 else NUMBER_11),
        ("identifier", IDENTIFIER),
        ("punctuator", PUNCTUATORS.format(three_way=r"<=>|" if standard >= 20 else "")),
        ("unknown", r"[\s\S]"),
    )
    return re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in alternatives))


# Master pattern of each standard, built once.
MASTER_PATTERNS: Mapping[int, re.Pattern[str]] = MappingProxyType({standard: _master_pattern(standard) for standard in STANDARDS})


def keywords_of(standard: int) -> frozenset[str]:
    """
        Keywords of a C++ standard, the alternative tokens included.

        Parameters
        ----------
        standard : int
            C++ standard (11, 14, 17, 20, 23).

        Returns
        ----------
        frozenset[str]
            The keywords.
    """
    return KEYWORDS_11 | ALTERNATIVE_TOKENS.keys() | (KEYWORDS_20 if standard >= 20 else frozenset())


# Keywords of each standard, built once.
KEYWORD_TABLES: Mapping[int, frozenset[str]] = MappingProxyType({standard: keywords_of(standard) for standard in STANDARDS})


@dataclass(frozen=True, slots=True)
class CppToken:
    """
        One token of a C++ file (the generic token shape of `jccs_api.analysis.Token`).
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind (`identifier`, `keyword`, `number`, `string`, `char`, `punctuator`, `comment`, `whitespace`,
            `newline`, `directive`, `header_name`, `line_splice`, `unknown`).
        text : str
            Exact text; joining every token gives the file back.
        index : int
            Position in the token stream.
        offset : int
            0-based character offset of the first character.
        line : int
            1-based line of the first character.
        column : int
            1-based column of the first character.
        end_line : int
            1-based line of the last character.
        end_column : int
            1-based column just after the last character.
        terminated : bool
            False for an unterminated comment, string, raw string or character literal.
        in_directive : bool
            Whether the token belongs to a preprocessor directive line (continuation lines included).
        in_macro_body : bool
            Whether the token belongs to the replacement list of a `#define`.
        operator : str
            Operator spelled by an alternative token or a digraph (`and` -> `&&`, `<%` -> `{`), else "".
    """

    kind: str
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int
    terminated: bool = True
    in_directive: bool = False
    in_macro_body: bool = False
    operator: str = ""

    @property
    def end_offset(self) -> int:
        """
            0-based character offset just after the token.

            Returns
            ----------
            int
                The offset.
        """
        return self.offset + len(self.text)

    @property
    def is_trivia(self) -> bool:
        """
            Whether the token carries no meaning (whitespace, newline, comment).

            Returns
            ----------
            bool
                True for trivia.
        """
        return self.kind in TRIVIA_KINDS

    @property
    def is_significant(self) -> bool:
        """
            Whether the parser reads the token: not trivia, not a line splice, not part of a directive line.

            Returns
            ----------
            bool
                True for tokens of the C++ syntax.
        """
        return self.kind not in SKIPPED_KINDS and not self.in_directive

    @property
    def value(self) -> str:
        """
            Spelling the parser matches: the operator of an alternative token or a digraph, else the text.

            Returns
            ----------
            str
                The value.
        """
        return self.operator or self.text


class Lexer:
    """
        Lossless C++ lexer of one text. It never raises.

        Attributes
        ----------
        text : str
            Decoded content of the file.
        standard : int
            C++ standard the text is lexed with.
    """

    def __init__(self, text: str, standard: int = DEFAULT_STANDARD) -> None:
        """
            Prepare the lexer.

            Parameters
            ----------
            text : str
                Decoded content of the file.
            standard : int
                C++ standard (11, 14, 17, 20, 23); another value is read as the default standard.

            Returns
            ----------
            None
                Nothing.
        """
        self.text: str = text
        self.standard: int = standard if standard in MASTER_PATTERNS else DEFAULT_STANDARD
        self._pattern: re.Pattern[str] = MASTER_PATTERNS[self.standard]
        self._keywords: frozenset[str] = KEYWORD_TABLES[self.standard]
        self._tokens: list[CppToken] = []
        self._line: int = 1
        self._line_start: int = 0
        self._at_line_start: bool = True
        self._directive: str | None = None
        self._define_state: int = DEFINE_NONE
        self._has_include: int = HAS_INCLUDE_NONE
        self._last_significant: str = ""

    def _emit(self, kind: str, start: int, end: int, *, terminated: bool = True, operator: str = "") -> CppToken:
        """
            Create a token from a slice of the text and advance the line counters.

            Parameters
            ----------
            kind : str
                Kind of the token.
            start : int
                Offset of the first character.
            end : int
                Offset just after the last character.
            terminated : bool
                False for unterminated literals and comments.
            operator : str
                Operator spelled by an alternative token or a digraph.

            Returns
            ----------
            CppToken
                The created token.
        """
        text: str = self.text[start:end]
        line: int = self._line
        column: int = start - self._line_start + 1
        if "\n" in text or "\r" in text:
            for match in EOL_PATTERN.finditer(text):
                self._line += 1
                self._line_start = start + match.end()
        in_directive: bool = (self._directive is not None and kind != "newline") or kind == "directive"
        token: CppToken = CppToken(kind, text, len(self._tokens), start, line, column, self._line, end - self._line_start + 1, terminated,
                                   in_directive, in_directive and self._define_state == DEFINE_BODY, operator)
        self._tokens.append(token)
        return token

    def _track_directive(self, token: CppToken, next_char: str) -> None:
        """
            Track the parts of a `#define` (name, parameters, body) and `__has_include(` after each directive token.

            Parameters
            ----------
            token : CppToken
                Token just emitted.
            next_char : str
                Character right after the token ("" at the end of the text).

            Returns
            ----------
            None
                Nothing.
        """
        if token.kind in SKIPPED_KINDS:
            return
        if self._define_state == DEFINE_NAME and token.kind in ("identifier", "keyword"):
            self._define_state = DEFINE_PARAMETERS if next_char == "(" else DEFINE_BODY
        elif self._define_state == DEFINE_PARAMETERS and token.text == ")":
            self._define_state = DEFINE_BODY
        if token.kind == "identifier" and token.text in HAS_INCLUDE_NAMES:
            self._has_include = HAS_INCLUDE_NAME
        elif self._has_include == HAS_INCLUDE_NAME and token.text == "(":
            self._has_include = HAS_INCLUDE_PAREN
        else:
            self._has_include = HAS_INCLUDE_NONE

    def _lex_directive_start(self, hash_start: int, hash_end: int) -> int:
        """
            Emit the `directive` token of a `#` (or `%:`) found at the start of a line.

            Parameters
            ----------
            hash_start : int
                Offset of the `#`.
            hash_end : int
                Offset just after it.

            Returns
            ----------
            int
                Offset where lexing continues.
        """
        match: re.Match[str] | None = DIRECTIVE_NAME_PATTERN.match(self.text, hash_end)
        name: str = match.group(1) or "" if match is not None else ""
        end: int = match.end() if match is not None and name else hash_end
        self._directive = name
        self._emit("directive", hash_start, end)
        self._define_state = DEFINE_NAME if name == "define" else DEFINE_NONE
        self._has_include = HAS_INCLUDE_NONE
        return end

    def _lex_raw_string(self, position: int) -> int | None:
        """
            Emit a raw string literal starting at a position, when one starts there. Its content has no escape and no
            line splice; an unterminated raw string runs to the end of the text.

            Parameters
            ----------
            position : int
                Offset of the possible raw string.

            Returns
            ----------
            int | None
                Offset after the token, or None when no raw string starts there.
        """
        match: re.Match[str] | None = RAW_STRING_START.match(self.text, position)
        if match is None:
            return None
        closing: str = ")" + match.group(1) + '"'
        found: int = self.text.find(closing, match.end())
        if found < 0:
            self._emit("string", position, len(self.text), terminated=False)
            return len(self.text)
        end: int = found + len(closing)
        suffix: re.Match[str] | None = UD_SUFFIX_PATTERN.match(self.text, end)
        end = suffix.end() if suffix is not None else end
        self._emit("string", position, end)
        return end

    def tokenize(self) -> tuple[CppToken, ...]:
        """
            Split the whole text into tokens.

            Returns
            ----------
            tuple[CppToken, ...]
                Every token of the text, in order.
        """
        text: str = self.text
        length: int = len(text)
        position: int = 0
        while position < length:
            char: str = text[position]
            if char == "<" and (self._directive in INCLUDE_DIRECTIVES or self._has_include == HAS_INCLUDE_PAREN):
                header: re.Match[str] | None = HEADER_NAME_PATTERN.match(text, position)
                if header is not None:
                    self._has_include = HAS_INCLUDE_NONE
                    self._last_significant = header.group()
                    self._emit("header_name", position, header.end())
                    self._at_line_start = False
                    position = header.end()
                    continue
            if char in "uULR":
                end_of_raw: int | None = self._lex_raw_string(position)
                if end_of_raw is not None:
                    self._at_line_start = False
                    self._last_significant = '"'
                    position = end_of_raw
                    continue
            match: re.Match[str] = self._pattern.match(text, position)  # type: ignore[assignment]
            group: str = match.lastgroup or "unknown"
            if group in ("string_close", "char_close"):
                group = group.split("_")[0]
            start, end = match.span()
            value: str = match.group()
            if group == "punctuator" and value in ("#", "%:") and self._at_line_start and self._directive is None:
                position = self._lex_directive_start(start, end)
                self._at_line_start = False
                continue
            kind: str = group
            terminated: bool = True
            operator: str = ""
            if group in ("block_comment", "line_comment"):
                kind = "comment"
                terminated = group == "line_comment" or (len(value) >= 4 and value.endswith("*/"))
            elif group == "string":
                terminated = match.group("string_close") is not None
                if terminated and value.startswith('""') and len(value) > 2 and self._last_significant == "operator":
                    end = start + 2
                    value = '""'
            elif group == "char":
                terminated = match.group("char_close") is not None
            elif group == "identifier" and value in self._keywords:
                kind = "keyword"
                operator = ALTERNATIVE_TOKENS.get(value, "")
            elif group == "punctuator":
                if value == "<:" and text.startswith("<::", start) and text[start + 3:start + 4] not in (":", ">"):
                    end = start + 1
                    value = "<"
                operator = DIGRAPHS.get(value, "")
            token: CppToken = self._emit(kind, start, end, terminated=terminated, operator=operator)
            if kind == "newline":
                self._directive = None
                self._define_state = DEFINE_NONE
                self._has_include = HAS_INCLUDE_NONE
                self._at_line_start = True
            elif self._directive is not None:
                self._track_directive(token, text[end:end + 1])
            elif kind not in SKIPPED_KINDS:
                self._at_line_start = False
                self._last_significant = value
            position = end
        return tuple(self._tokens)


def tokenize(text: str, standard: int = DEFAULT_STANDARD) -> tuple[CppToken, ...]:
    """
        Split a C++ text into tokens (see `Lexer`).

        Parameters
        ----------
        text : str
            Decoded content of the file.
        standard : int
            C++ standard (11, 14, 17, 20, 23).

        Returns
        ----------
        tuple[CppToken, ...]
            Every token of the text, in order, lossless.
    """
    return Lexer(text, standard).tokenize()
