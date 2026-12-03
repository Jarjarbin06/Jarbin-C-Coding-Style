from dataclasses import dataclass

from sources.enums import TokenKind


# Token kinds that carry no syntax (layout and comments).
TRIVIA_KINDS: frozenset[TokenKind] = frozenset({
    TokenKind.WHITESPACE,
    TokenKind.NEWLINE,
    TokenKind.COMMENT,
    TokenKind.LINE_SPLICE,
})

# C keywords (C11, plus the C23 spellings of the most common ones).
KEYWORDS: frozenset[str] = frozenset({
    "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "else", "enum",
    "extern", "float", "for", "goto", "if", "inline", "int", "long", "register", "restrict", "return",
    "short", "signed", "sizeof", "static", "struct", "switch", "typedef", "union", "unsigned", "void",
    "volatile", "while", "_Alignas", "_Alignof", "_Atomic", "_Bool", "_Complex", "_Generic",
    "_Imaginary", "_Noreturn", "_Static_assert", "_Thread_local", "bool", "true", "false",
    "alignas", "alignof", "static_assert", "thread_local", "nullptr", "typeof", "typeof_unqual",
})


@dataclass(frozen=True, slots=True)
class Token:
    """
        One token of a C or H file. Concatenating the text of every token of a file gives the file back
        exactly (lossless lexer).
        (dataclass)

        Attributes
        ----------
        kind : TokenKind
            Kind of the token.
        text : str
            Exact text of the token.
        index : int
            Position of the token in the full token stream.
        offset : int
            0-based character offset of the first character.
        line : int
            1-based line of the first character.
        column : int
            1-based column (code points) of the first character.
        end_line : int
            1-based line of the last character.
        end_column : int
            1-based column just after the last character (exclusive).
        in_directive : bool
            Whether the token belongs to a preprocessor directive line (continuation lines included).
        in_macro_body : bool
            Whether the token belongs to the replacement list of a `#define`.
        terminated : bool
            False for an unterminated comment, string or character literal.
    """

    kind: TokenKind
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int
    in_directive: bool = False
    in_macro_body: bool = False
    terminated: bool = True

    @property
    def end_offset(self) -> int:
        """
            0-based character offset just after the token.

            Returns
            ----------
            int
                The end offset.
        """
        return self.offset + len(self.text)

    @property
    def is_trivia(self) -> bool:
        """
            Whether the token carries no syntax (whitespace, newline, comment, line splice).

            Returns
            ----------
            bool
                True for trivia.
        """
        return self.kind in TRIVIA_KINDS

    @property
    def is_significant(self) -> bool:
        """
            Whether the parser reads this token (not trivia, not part of a preprocessor directive).

            Returns
            ----------
            bool
                True for tokens of the C syntax.
        """
        return not self.is_trivia and not self.in_directive and self.kind is not TokenKind.DIRECTIVE

    @property
    def is_block_comment(self) -> bool:
        """
            Whether the token is a `/* ... */` comment.

            Returns
            ----------
            bool
                True for a block comment.
        """
        return self.kind is TokenKind.COMMENT and self.text.startswith("/*")
