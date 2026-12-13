"""
    Lossless lexer of TypeScript files (plan 27, section 5.2). Joining the text of every token gives the decoded text of
    the file back; positions are exact; the lexer never raises: unterminated strings, templates, regular expressions and
    comments are tokens with `terminated` False, and any other character is at least an `unknown` token.

    TypeScript cannot be tokenized without the grammar (`/`, `}`, `>` and `<` in `.tsx`), so the lexer is a lazy
    `TokenStream`: the parser asks for the significant tokens one by one and calls the rescanning entry points
    (`rescan_slash`, `rescan_template`, `rescan_greater`, `rescan_less`, `rescan_jsx_text`, `rescan_jsx_identifier`,
    `rescan_jsx_attribute_value`) where the grammar decides, as the TypeScript compiler does (TS-06). A rescan drops the
    tokens lexed after the rescanned one; they are lexed again on demand. One master regular expression scans the
    simple tokens; the rescans use their own patterns.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from jccs_typescript.constants import NEWLINE_NAMES, NOT_SYNTAX_KINDS, RESERVED_WORDS, TRIVIA_KINDS


__all__ = [
    "TokenStream",
    "TsToken",
    "cook_string",
    "tokenize",
]


# Whitespace characters of ECMAScript (U+FEFF included: a byte order mark the decoder kept is whitespace).
WHITESPACE: str = "\t\v\f \xa0\ufeff\u1680\u2000-\u200a\u202f\u205f\u3000"

# Unicode escape sequence of an identifier (`\u0041`, `\u{1F600}`).
UNICODE_ESCAPE: str = r"\\u(?:[0-9A-Fa-f]{4}|\{[0-9A-Fa-f]+\})"

# First character of an identifier.
ID_START: str = rf"(?:[^\W\d]|\$|{UNICODE_ESCAPE})"

# Other characters of an identifier (ZWNJ and ZWJ included).
ID_PART: str = rf"(?:[\w$\u200c\u200d]|{UNICODE_ESCAPE})"

# Body of a template part, up to its end (`` ` `` or `${`), escapes included.
TEMPLATE_BODY: str = r"[^`\\$]*(?:(?:\\[\s\S]|\$(?!\{))[^`\\$]*)*"

# Punctuators, longest first; `>` is always a single token (rescan_greater joins it in expressions).
PUNCTUATORS: str = (
    r"\.\.\.|\?\?=|\?\.(?![0-9])|\?\?|\*\*=|\*\*|===|!==|==|!=|=>|<<=|<<|<=|&&=|\|\|=|&&|\|\||\+\+|--|\+=|-=|\*=|/=|%="
    r"|&=|\|=|\^=|[{}()\[\];,<>+\-*/%&|^!~?:=@.#]"
)

# Numbers: hexadecimal, octal, binary, decimal (with separators and exponent), legacy octal; a final `n` is a BigInt.
NUMBER: str = (
    r"0[xX][0-9A-Fa-f_]*n?|0[oO][0-7_]*n?|0[bB][01_]*n?"
    r"|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9_]+)?n?"
)

# Master pattern of the simple tokens, one named group per alternative, tried in order.
MASTER_PATTERN: re.Pattern[str] = re.compile(
    r"(?P<newline>\r\n|[\n\r\u2028\u2029])"
    rf"|(?P<whitespace>[{WHITESPACE}]+)"
    r"|(?P<line_comment>//[^\n\r\u2028\u2029]*)"
    r"|(?P<block_comment>/\*[^*]*(?:\*+[^*/][^*]*)*(?:(?P<block_end>\*+/)|\**))"
    r"|(?P<string>\"[^\"\\\n\r]*(?:\\(?:\r\n|[\s\S])[^\"\\\n\r]*)*(?P<dq_end>\")?"
    r"|'[^'\\\n\r]*(?:\\(?:\r\n|[\s\S])[^'\\\n\r]*)*(?P<sq_end>')?)"
    rf"|(?P<template>`{TEMPLATE_BODY}(?P<template_end>`|\$\{{)?)"
    rf"|(?P<number>{NUMBER})"
    rf"|(?P<identifier>{ID_START}{ID_PART}*)"
    rf"|(?P<private_name>\#{ID_START}{ID_PART}*)"
    rf"|(?P<punctuator>{PUNCTUATORS})"
    r"|(?P<unknown>[\s\S])"
)

# Continuation of a template at the `}` that ends a substitution.
TEMPLATE_CONTINUATION: re.Pattern[str] = re.compile(rf"\}}{TEMPLATE_BODY}(?P<end>`|\$\{{)?")

# Regular expression literal: body (classes may hold `/`), then flags.
REGEX_PATTERN: re.Pattern[str] = re.compile(
    r"/(?:[^/\\\[\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029]|\[(?:[^\]\\\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029])*\]?)*"
    r"(?P<end>/[\w$\u200c\u200d]*)?"
)

# Operators that start with `>`, longest first (rescan_greater).
GREATER_PATTERN: re.Pattern[str] = re.compile(r">>>=|>>>|>>=|>>|>=|>")

# JSX text: everything up to `{` or `<`.
JSX_TEXT_PATTERN: re.Pattern[str] = re.compile(r"[^{<]+")

# JSX identifier: an identifier that may also hold `-`.
JSX_IDENTIFIER_PATTERN: re.Pattern[str] = re.compile(rf"{ID_START}(?:{ID_PART}|-)*")

# JSX attribute string: no escape sequences.
JSX_STRING_PATTERN: re.Pattern[str] = re.compile(r"\"[^\"]*(?P<dq_end>\")?|'[^']*(?P<sq_end>')?")

# Hashbang line at the very start of a file.
HASHBANG_PATTERN: re.Pattern[str] = re.compile(r"#![^\n\r\u2028\u2029]*")

# Triple-slash directive (`/// <reference path="x" />`): the tag name is the directive.
TRIPLE_SLASH_PATTERN: re.Pattern[str] = re.compile(r"///\s*<(?P<name>[A-Za-z][\w-]*)")

# Compiler comment directive (`// @ts-ignore`, `/* @ts-expect-error */`).
TS_DIRECTIVE_PATTERN: re.Pattern[str] = re.compile(r"(?://+|/\*+)\s*@(?P<name>ts-ignore|ts-expect-error|ts-nocheck|ts-check)\b")

# Line terminators of ECMAScript (a block comment that holds one counts as a line break for ASI).
LINE_TERMINATOR_PATTERN: re.Pattern[str] = re.compile(r"[\n\r  ]")

# Line ends that start a new line of the file model (U+2028 and U+2029 end no line of the file).
EOL_PATTERN: re.Pattern[str] = re.compile(r"\r\n|\n|\r")

# Escape sequences of a string or template.
ESCAPE_PATTERN: re.Pattern[str] = re.compile(
    r"\\(?:(?P<line>\r\n|[\n\r\u2028\u2029])|u\{(?P<code>[0-9A-Fa-f]+)\}|u(?P<u4>[0-9A-Fa-f]{4})|x(?P<x2>[0-9A-Fa-f]{2})"
    r"|(?P<octal>[0-7]{1,3}|[89])|(?P<char>[\s\S]))"
)

# Escapes of one character that are not identity escapes.
SPECIAL_ESCAPES: Mapping[str, str] = MappingProxyType({
    "n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "'": "'", '"': '"', "\\": "\\", "`": "`",
})

# Kinds of tokens that may span several lines.
MULTILINE_KINDS: frozenset[str] = frozenset({
    "comment", "jsdoc", "directive", "string", "template_head", "template_middle", "template_tail", "template_string",
    "jsx_text", "unknown",
})

# Kinds of the template tokens, by (starts with a backtick, ends with `${`).
TEMPLATE_KIND_OF: Mapping[tuple[bool, bool], str] = MappingProxyType({
    (True, True): "template_head", (True, False): "template_string", (False, True): "template_middle",
    (False, False): "template_tail",
})

# Keywords after which a `/` starts a regular expression (heuristic of `tokenize` and of the error-region skip).
REGEX_AFTER_KEYWORDS: frozenset[str] = frozenset({
    "return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "instanceof", "yield", "await",
})


@dataclass(slots=True, eq=False)
class TsToken:
    """
        One token of a TypeScript file (the generic token shape of `jccs_api.analysis.Token`). The fields of section
        5.2 that only some kinds have (`value`, `radix`, `legacy_octal`, `quote`, `escapes`, `name`, `directive`,
        `block`, `terminator`) are properties computed from the text on demand.
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind (one of `TOKEN_KINDS`).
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
            False for an unterminated string, template, regular expression or comment.
        keyword : str
            Role of a contextual keyword given by the parser (`type`, `async`, `readonly`...), else "".
        data : dict[str, Any] | None
            Rare extra fields: `jsx` (a JSX attribute string), and the fields later layers attach.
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
    keyword: str = ""
    data: dict[str, Any] | None = None

    def __repr__(self) -> str:
        """
            Short debug representation, such as `<identifier 'x' 3:5>`.

            Returns
            ----------
            str
                The representation.
        """
        return f"<{self.kind} {self.text!r} {self.line}:{self.column}>"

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
            Whether the token carries no meaning (whitespace, newline, comment, JSDoc).

            Returns
            ----------
            bool
                True for trivia.
        """
        return self.kind in TRIVIA_KINDS

    @property
    def is_significant(self) -> bool:
        """
            Whether the parser reads the token: not trivia, not a comment directive, not the hashbang line.

            Returns
            ----------
            bool
                True for tokens of the syntax.
        """
        return self.kind not in NOT_SYNTAX_KINDS

    @property
    def block(self) -> bool:
        """
            Whether a comment, JSDoc or directive token is a block comment (`/* */`).

            Returns
            ----------
            bool
                True for a block comment.
        """
        return self.text.startswith("/*")

    @property
    def directive(self) -> str:
        """
            Directive of a `directive` token: `reference` (or another triple-slash tag), `ts-ignore`,
            `ts-expect-error`, `ts-nocheck` or `ts-check`.

            Returns
            ----------
            str
                The directive, or "" for another kind.
        """
        if self.kind != "directive":
            return ""
        match: re.Match[str] | None = TRIPLE_SLASH_PATTERN.match(self.text) or TS_DIRECTIVE_PATTERN.match(self.text)
        return match.group("name") if match is not None else ""

    @property
    def terminator(self) -> str:
        """
            Line terminator of a `newline` token: `lf`, `crlf`, `cr`, `ls` (U+2028) or `ps` (U+2029).

            Returns
            ----------
            str
                The terminator, or "" for another kind.
        """
        return NEWLINE_NAMES.get(self.text, "") if self.kind == "newline" else ""

    @property
    def quote(self) -> str:
        """
            Quote of a string token (`'` or `"`), or the backtick of a template token.

            Returns
            ----------
            str
                The quote, or "".
        """
        if self.kind == "string":
            return self.text[:1]
        if self.kind in ("template_string", "template_head"):
            return "`"
        return ""

    @property
    def name(self) -> str:
        """
            Name of an identifier, private name or keyword, unicode escapes decoded (`\\u0061b` -> `ab`).

            Returns
            ----------
            str
                The name, or "" for another kind.
        """
        if self.kind not in ("identifier", "private_name", "keyword"):
            return ""
        if "\\" not in self.text:
            return self.text
        return ESCAPE_PATTERN.sub(_cook_escape, self.text)

    @property
    def radix(self) -> int:
        """
            Radix of a number or BigInt token: 16, 8 (`0o17` and legacy `017`), 2 or 10.

            Returns
            ----------
            int
                The radix, or 0 for another kind.
        """
        if self.kind not in ("number", "bigint"):
            return 0
        prefix: str = self.text[:2].lower()
        if prefix == "0x":
            return 16
        if prefix == "0b":
            return 2
        if prefix == "0o" or self.legacy_octal:
            return 8
        return 10

    @property
    def legacy_octal(self) -> bool:
        """
            Whether a number is a legacy octal literal (`017`: a leading zero and octal digits only).

            Returns
            ----------
            bool
                True for a legacy octal literal.
        """
        text: str = self.text
        return self.kind == "number" and len(text) > 1 and text[0] == "0" and text[1:].isdigit() and all(char in "01234567" for char in text)

    @property
    def escapes(self) -> tuple[tuple[str, str], ...]:
        """
            Escape sequences of a string or template token, with their kinds (`special`, `hex`, `unicode`,
            `legacy_octal`, `line_continuation`, `identity`), in order. A JSX attribute string has none.

            Returns
            ----------
            tuple[tuple[str, str], ...]
                (kind, text) of each escape.
        """
        if self.kind not in ("string", "template_head", "template_middle", "template_tail", "template_string") or "\\" not in self.text:
            return ()
        if self.data is not None and self.data.get("jsx"):
            return ()
        return tuple((_escape_kind(match), match.group()) for match in ESCAPE_PATTERN.finditer(self.text))

    @property
    def value(self) -> Any:
        """
            Value of the token: the cooked text of a string or template part, the number of a number or BigInt token
            (None when the text is not a valid number), the name of an identifier, else the text.

            Returns
            ----------
            Any
                The value.
        """
        kind: str = self.kind
        if kind == "string":
            body: str = self.text[1:-1] if self.terminated and len(self.text) >= 2 else self.text[1:]
            return body if self.data is not None and self.data.get("jsx") else cook_string(body)
        if kind in ("template_head", "template_middle", "template_tail", "template_string"):
            return cook_string(_template_body(self))
        if kind in ("number", "bigint"):
            return _number_value(self.text, self.legacy_octal)
        if kind in ("identifier", "private_name", "keyword"):
            return self.name
        return self.text


def _template_body(token: TsToken) -> str:
    """
        Raw text of a template part without its delimiters (`` ` ``, `}`, `${`).

        Parameters
        ----------
        token : TsToken
            A template token.

        Returns
        ----------
        str
            The raw body.
    """
    text: str = token.text[1:]
    if token.kind in ("template_head", "template_middle") and text.endswith("${"):
        return text[:-2]
    if token.terminated and text.endswith("`"):
        return text[:-1]
    return text


def _number_value(text: str, legacy_octal: bool) -> int | float | None:
    """
        Value of a number or BigInt literal.

        Parameters
        ----------
        text : str
            Its text.
        legacy_octal : bool
            Whether it is a legacy octal literal.

        Returns
        ----------
        int | float | None
            The value, or None for an invalid literal (`0x`, `1e`).
    """
    clean: str = text.replace("_", "").removesuffix("n")
    try:
        prefix: str = clean[:2].lower()
        if prefix in ("0x", "0o", "0b"):
            return int(clean[2:], {"0x": 16, "0o": 8, "0b": 2}[prefix])
        if legacy_octal:
            return int(clean, 8)
        if any(char in clean for char in ".eE"):
            return float(clean)
        return int(clean)
    except ValueError:
        return None


def _escape_kind(match: re.Match[str]) -> str:
    """
        Kind of one escape sequence.

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN.

        Returns
        ----------
        str
            `special`, `hex`, `unicode`, `legacy_octal`, `line_continuation` or `identity`.
    """
    if match.group("line") is not None:
        return "line_continuation"
    if match.group("code") is not None or match.group("u4") is not None:
        return "unicode"
    if match.group("x2") is not None:
        return "hex"
    octal: str | None = match.group("octal")
    if octal is not None:
        return "special" if octal == "0" and not _digit_follows(match) else "legacy_octal"
    return "special" if match.group("char") in SPECIAL_ESCAPES else "identity"


def _digit_follows(match: re.Match[str]) -> bool:
    """
        Whether a decimal digit follows an escape (`\\0` then `1` is a legacy octal escape, `\\0` alone is NUL).

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN.

        Returns
        ----------
        bool
            True when a digit follows.
    """
    text: str = match.string
    return match.end() < len(text) and text[match.end()].isdigit()


def _cook_escape(match: re.Match[str]) -> str:
    """
        Character(s) an escape sequence stands for.

        Parameters
        ----------
        match : re.Match[str]
            A match of ESCAPE_PATTERN.

        Returns
        ----------
        str
            The cooked text ("" for a line continuation).
    """
    if match.group("line") is not None:
        return ""
    code: str | None = match.group("code") or match.group("u4") or match.group("x2")
    if code is not None:
        number: int = int(code, 16)
        return chr(number) if number <= 0x10FFFF else match.group()
    octal: str | None = match.group("octal")
    if octal is not None:
        return octal if octal in "89" else chr(int(octal, 8) & 0xFF)
    char: str = match.group("char")
    return SPECIAL_ESCAPES.get(char, char)


def cook_string(body: str) -> str:
    """
        Cooked value of the body of a string or template part: escape sequences replaced by what they stand for.

        Parameters
        ----------
        body : str
            Raw text between the quotes.

        Returns
        ----------
        str
            The cooked text.
    """
    return ESCAPE_PATTERN.sub(_cook_escape, body) if "\\" in body else body


class TokenStream:
    """
        Lazy lossless lexer of one text: significant tokens are lexed on demand, with their leading trivia, and the
        rescanning entry points replace the current token when the grammar decides. It never raises.

        Attributes
        ----------
        text : str
            Decoded content of the file.
        tokens : list[TsToken]
            Every token lexed so far (trivia included), in order.
        eof : TsToken
            End-of-file sentinel (kind `eof`, empty text, index -1); never part of `tokens`.
    """

    __slots__ = ("text", "tokens", "eof", "_sig", "_nl", "_pos", "_line", "_line_start", "_newline")

    def __init__(self, text: str) -> None:
        """
            Prepare the stream; a hashbang line at the very start is lexed at once.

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
        self.tokens: list[TsToken] = []
        self._sig: list[TsToken] = []
        self._nl: list[bool] = []
        self._pos: int = 0
        self._line: int = 1
        self._line_start: int = 0
        self._newline: bool = False
        if text.startswith("#!"):
            match: re.Match[str] | None = HASHBANG_PATTERN.match(text)
            if match is not None:
                self._emit("hashbang", 0, match.end())
        self.eof: TsToken = TsToken("eof", "", -1, len(text), 1, 1, 1, 1)

    # -----------------------------------------------------------------------
    # Emission
    # -----------------------------------------------------------------------

    def _emit(self, kind: str, start: int, end: int, terminated: bool = True) -> TsToken:
        """
            Create a token from a slice of the text, append it and advance the position and the line counters.

            Parameters
            ----------
            kind : str
                Kind of the token.
            start : int
                Offset of the first character (the current position).
            end : int
                Offset just after the last character.
            terminated : bool
                False for unterminated literals and comments.

            Returns
            ----------
            TsToken
                The created token.
        """
        text: str = self.text[start:end]
        line: int = self._line
        column: int = start - self._line_start + 1
        if kind == "newline":
            if text not in ("\u2028", "\u2029"):
                self._line += 1
                self._line_start = end
        elif kind in MULTILINE_KINDS and ("\n" in text or "\r" in text):
            for match in EOL_PATTERN.finditer(text):
                self._line += 1
                self._line_start = start + match.end()
        token: TsToken = TsToken(kind, text, len(self.tokens), start, line, column, self._line, end - self._line_start + 1, terminated)
        self.tokens.append(token)
        self._pos = end
        return token

    def _significant(self, token: TsToken) -> TsToken:
        """
            Record a just-emitted token as the next significant token, with the newline flag of its leading trivia.

            Parameters
            ----------
            token : TsToken
                The token.

            Returns
            ----------
            TsToken
                The token.
        """
        self._sig.append(token)
        self._nl.append(self._newline)
        self._newline = False
        return token

    def _lex_one(self) -> bool:
        """
            Lex the trivia and the next significant token in the normal mode.

            Returns
            ----------
            bool
                False at the end of the text (no significant token left).
        """
        text: str = self.text
        size: int = len(text)
        match_at: Any = MASTER_PATTERN.match
        while self._pos < size:
            start: int = self._pos
            match: re.Match[str] | None = match_at(text, start)
            if match is None:  # pragma: no cover - the last alternative matches any character
                self._significant(self._emit("unknown", start, start + 1))
                return True
            group: str | None = match.lastgroup
            end: int = match.end()
            if group == "whitespace":
                self._emit("whitespace", start, end)
            elif group == "newline":
                self._emit("newline", start, end)
                self._newline = True
            elif group == "identifier":
                if end < size and text[end] > "\x7f":
                    end = _extend_identifier(text, end)
                word: str = text[start:end]
                self._significant(self._emit("keyword" if word in RESERVED_WORDS else "identifier", start, end))
                return True
            elif group == "punctuator":
                self._significant(self._emit("punctuator", start, end))
                return True
            elif group == "line_comment" or group == "block_comment":
                self._emit_comment(start, end, group == "line_comment" or match.group("block_end") is not None)
                if group == "block_comment" and LINE_TERMINATOR_PATTERN.search(text, start, end) is not None:
                    self._newline = True
            elif group == "string":
                self._significant(self._emit("string", start, end, match.group("dq_end") is not None or match.group("sq_end") is not None))
                return True
            elif group == "number":
                self._significant(self._emit("bigint" if text[end - 1] == "n" else "number", start, end))
                return True
            elif group == "template":
                closing: str | None = match.group("template_end")
                kind: str = TEMPLATE_KIND_OF[(True, closing == "${")]
                self._significant(self._emit(kind, start, end, closing is not None))
                return True
            elif group == "private_name":
                self._significant(self._emit("private_name", start, end))
                return True
            else:
                self._significant(self._emit("unknown", start, end))
                return True
        return False

    def _emit_comment(self, start: int, end: int, terminated: bool) -> None:
        """
            Emit a comment as `comment`, `jsdoc` (`/**`, not `/**/`) or `directive` (triple-slash or `@ts-`).

            Parameters
            ----------
            start : int
                Offset of the comment.
            end : int
                Offset after it.
            terminated : bool
                False for an unterminated block comment.

            Returns
            ----------
            None
                Nothing.
        """
        text: str = self.text
        kind: str = "comment"
        if text.startswith("///", start) and TRIPLE_SLASH_PATTERN.match(text, start, end):
            kind = "directive"
        elif "@ts-" in text[start:end] and TS_DIRECTIVE_PATTERN.match(text, start, end):
            kind = "directive"
        elif text.startswith("/**", start) and not text.startswith("/**/", start):
            kind = "jsdoc"
        self._emit(kind, start, end, terminated)

    # -----------------------------------------------------------------------
    # Access
    # -----------------------------------------------------------------------

    def at(self, index: int) -> TsToken:
        """
            Significant token of an index, lexed on demand.

            Parameters
            ----------
            index : int
                0-based index among the significant tokens.

            Returns
            ----------
            TsToken
                The token, or the `eof` sentinel past the last one.
        """
        sig: list[TsToken] = self._sig
        while len(sig) <= index:
            if not self._lex_one():
                return self.eof
        return sig[index]

    def newline_before(self, index: int) -> bool:
        """
            Whether a line terminator (or a block comment holding one) precedes a significant token.

            Parameters
            ----------
            index : int
                0-based index among the significant tokens (past the last one: the end of the text).

            Returns
            ----------
            bool
                True after a line break.
        """
        if self.at(index) is self.eof:
            return True
        return self._nl[index]

    def finish(self) -> tuple[TsToken, ...]:
        """
            Lex the rest of the text in the normal mode and return every token.

            Returns
            ----------
            tuple[TsToken, ...]
                The tokens, in order.
        """
        while self._lex_one():
            pass
        return tuple(self.tokens)

    # -----------------------------------------------------------------------
    # Speculation
    # -----------------------------------------------------------------------

    def mark(self, index: int) -> tuple[int, TsToken, str, bool]:
        """
            State to come back to after a speculative parse that starts at a significant token.

            Parameters
            ----------
            index : int
                Index of the current significant token.

            Returns
            ----------
            tuple[int, TsToken, str, bool]
                The index, the token, its `keyword` field and its newline flag.
        """
        token: TsToken = self.at(index)
        return index, token, token.keyword, token is self.eof or self._nl[index]

    def reset(self, mark: tuple[int, TsToken, str, bool]) -> None:
        """
            Come back to a mark: the marked token stays as it is, every token after it is dropped and lexed again on
            demand (rescans made by the speculative parse are undone).

            Parameters
            ----------
            mark : tuple[int, TsToken, str, bool]
                A result of `mark`.

            Returns
            ----------
            None
                Nothing.
        """
        index, token, keyword, newline = mark
        if token is self.eof:
            return
        token.keyword = keyword
        del self.tokens[token.index:]
        self.tokens.append(token)
        del self._sig[index:]
        del self._nl[index:]
        self._sig.append(token)
        self._nl.append(newline)
        self._restart_after(token)

    def _restart_after(self, token: TsToken) -> None:
        """
            Move the scanner to just after a token, with the line counters of its end.

            Parameters
            ----------
            token : TsToken
                The token.

            Returns
            ----------
            None
                Nothing.
        """
        self._pos = token.offset + len(token.text)
        self._line = token.end_line
        self._line_start = self._pos - token.end_column + 1
        self._newline = False

    def _drop_from(self, index: int) -> bool:
        """
            Drop the significant token of an index and every token after it, and move the scanner to its offset.

            Parameters
            ----------
            index : int
                Index of the significant token (it must exist).

            Returns
            ----------
            bool
                The newline flag of the dropped token.
        """
        token: TsToken = self._sig[index]
        newline: bool = self._nl[index]
        del self.tokens[token.index:]
        del self._sig[index:]
        del self._nl[index:]
        self._pos = token.offset
        self._line = token.line
        self._line_start = token.offset - token.column + 1
        self._newline = newline
        return newline

    def _replace(self, index: int, pattern: re.Pattern[str], kind: str) -> TsToken:
        """
            Rescan the significant token of an index with a pattern that matches at its offset.

            Parameters
            ----------
            index : int
                Index of the significant token.
            pattern : re.Pattern[str]
                Pattern of the new token.
            kind : str
                Kind of the new token.

            Returns
            ----------
            TsToken
                The new token (or the old one when the pattern does not match).
        """
        token: TsToken = self.at(index)
        if token is self.eof:
            return token
        match: re.Match[str] | None = pattern.match(self.text, token.offset)
        if match is None or match.end() == token.offset:
            return token
        self._drop_from(index)
        return self._significant(self._emit(kind, token.offset, match.end()))

    # -----------------------------------------------------------------------
    # Rescanning entry points (plan 27, section 5.2)
    # -----------------------------------------------------------------------

    def rescan_slash(self, index: int) -> TsToken:
        """
            Rescan a `/` or `/=` token where an expression starts: one `regex` token with its flags.

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The `regex` token (terminated False when no closing `/` is found on the line).
        """
        token: TsToken = self.at(index)
        if token.kind != "punctuator" or token.text not in ("/", "/="):
            return token
        match: re.Match[str] | None = REGEX_PATTERN.match(self.text, token.offset)
        if match is None:  # pragma: no cover - the pattern matches any `/`
            return token
        self._drop_from(index)
        return self._significant(self._emit("regex", token.offset, match.end(), match.group("end") is not None))

    def rescan_template(self, index: int) -> TsToken:
        """
            Rescan the `}` that ends a template substitution: a `template_middle` or `template_tail` token.

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The template token (or the token itself when it is not `}`).
        """
        token: TsToken = self.at(index)
        if token.kind != "punctuator" or token.text != "}":
            return token
        match: re.Match[str] | None = TEMPLATE_CONTINUATION.match(self.text, token.offset)
        if match is None:  # pragma: no cover - the pattern matches any `}`
            return token
        closing: str | None = match.group("end")
        self._drop_from(index)
        return self._significant(self._emit(TEMPLATE_KIND_OF[(False, closing == "${")], token.offset, match.end(), closing is not None))

    def rescan_greater(self, index: int) -> TsToken:
        """
            Join a `>` with the adjacent `>` and `=` characters in an expression: `>>`, `>>>`, `>=`, `>>=`, `>>>=`.

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The joined token (the `>` itself when nothing is adjacent).
        """
        token: TsToken = self.at(index)
        if token.kind != "punctuator" or token.text != ">":
            return token
        match: re.Match[str] | None = GREATER_PATTERN.match(self.text, token.offset)
        if match is None or match.end() == token.offset + 1:
            return token
        self._drop_from(index)
        return self._significant(self._emit("punctuator", token.offset, match.end()))

    def rescan_less(self, index: int) -> TsToken:
        """
            Split `<<`, `<=` or `<<=` into a single `<` where type arguments or type parameters start.

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The `<` token (the token itself when it does not start with `<`).
        """
        token: TsToken = self.at(index)
        if token.kind != "punctuator" or not token.text.startswith("<") or token.text == "<":
            return token
        self._drop_from(index)
        return self._significant(self._emit("punctuator", token.offset, token.offset + 1))

    def rescan_jsx_text(self, index: int) -> TsToken:
        """
            Rescan from the end of the previous significant token as JSX text (up to `{` or `<`), whitespace and line
            breaks included in the token text.

            Parameters
            ----------
            index : int
                Index of the significant token that follows the `>` or `}` before the text.

            Returns
            ----------
            TsToken
                The `jsx_text` token, or the next token in the normal mode when the text is empty.
        """
        if index == 0:
            return self.at(index)
        previous: TsToken = self._sig[index - 1]
        del self.tokens[previous.index + 1:]
        del self._sig[index:]
        del self._nl[index:]
        self._restart_after(previous)
        match: re.Match[str] | None = JSX_TEXT_PATTERN.match(self.text, self._pos)
        if match is not None:
            return self._significant(self._emit("jsx_text", self._pos, match.end()))
        return self.at(index)

    def rescan_jsx_identifier(self, index: int) -> TsToken:
        """
            Rescan an identifier or keyword of a JSX tag or attribute name, which may hold `-` (`data-id`).

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The `identifier` token (the token itself when no JSX name starts there).
        """
        token: TsToken = self.at(index)
        if token.kind not in ("identifier", "keyword"):
            return token
        match: re.Match[str] | None = JSX_IDENTIFIER_PATTERN.match(self.text, token.offset)
        if match is None or (match.end() == token.offset + len(token.text) and token.kind == "identifier"):
            return token
        self._drop_from(index)
        return self._significant(self._emit("identifier", token.offset, match.end()))

    def rescan_jsx_attribute_value(self, index: int) -> TsToken:
        """
            Rescan a string that is the value of a JSX attribute: JSX strings have no escape sequences.

            Parameters
            ----------
            index : int
                Index of the significant token.

            Returns
            ----------
            TsToken
                The `string` token (field `data["jsx"]` True), or the token itself when it is not a string.
        """
        token: TsToken = self.at(index)
        if token.kind != "string":
            return token
        match: re.Match[str] | None = JSX_STRING_PATTERN.match(self.text, token.offset)
        if match is None:  # pragma: no cover - the pattern matches any quote
            return token
        self._drop_from(index)
        rescanned: TsToken = self._emit("string", token.offset, match.end(), match.group("dq_end") is not None or match.group("sq_end") is not None)
        rescanned.data = {"jsx": True}
        return self._significant(rescanned)


def _extend_identifier(text: str, end: int) -> int:
    """
        Extend an identifier over the non-ASCII characters Python accepts in identifiers (combining marks) that the
        master pattern does not take.

        Parameters
        ----------
        text : str
            The text.
        end : int
            End of the identifier found by the master pattern.

        Returns
        ----------
        int
            The new end.
    """
    size: int = len(text)
    while end < size and (text[end] in "\u200c\u200d" or ("a" + text[end]).isidentifier()):
        end += 1
    return end


def heuristic_rescan(stream: TokenStream, index: int, stack: list[str]) -> TsToken:
    """
        Rescan a significant token without the grammar (the whole-file `tokenize` and the skip of an error region):
        a `/` starts a regular expression after an operator, `(`, `,` or an expression keyword; a `}` continues a
        template when it closes a substitution (`stack` holds `T` for open substitutions).

        Parameters
        ----------
        stream : TokenStream
            The stream.
        index : int
            Index of the significant token.
        stack : list[str]
            Open brackets: `{`, `(`, `[`, and `T` for a template substitution; updated.

        Returns
        ----------
        TsToken
            The token, rescanned or not.
    """
    token: TsToken = stream.at(index)
    kind: str = token.kind
    text: str = token.text
    if kind == "punctuator":
        if text in ("/", "/="):
            previous: TsToken | None = stream.at(index - 1) if index > 0 else None
            if previous is None or (previous.kind == "punctuator" and previous.text not in (")", "]", "}")) or (
                    previous.kind == "keyword" and previous.text in REGEX_AFTER_KEYWORDS):
                return stream.rescan_slash(index)
        elif text in ("{", "(", "["):
            stack.append(text)
        elif text == "}":
            if stack and stack[-1] == "T":
                token = stream.rescan_template(index)
                if token.kind == "template_tail":
                    stack.pop()
                return token
            if stack and stack[-1] == "{":
                stack.pop()
        elif text in (")", "]"):
            if stack and stack[-1] == ("(" if text == ")" else "["):
                stack.pop()
    elif kind == "template_head":
        stack.append("T")
    return token


def tokenize(text: str) -> tuple[TsToken, ...]:
    """
        Lossless tokens of a text without the parser: a `/` and a `}` are decided by `heuristic_rescan`, JSX is not
        recognised. The units of the frontend use the tokens of the parse instead (TS-06).

        Parameters
        ----------
        text : str
            Decoded content of a file.

        Returns
        ----------
        tuple[TsToken, ...]
            The tokens.
    """
    stream: TokenStream = TokenStream(text)
    stack: list[str] = []
    index: int = 0
    while stream.at(index) is not stream.eof:
        heuristic_rescan(stream, index, stack)
        index += 1
    return stream.finish()
