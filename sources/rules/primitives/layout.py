from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import TokenKind


# Marker returned when a token is the first code of its line (only indentation before it).
LINE_START: str = "<line start>"

# Marker returned when a token is the last thing on its line (only trailing whitespace after it).
LINE_END: str = "<line end>"

# Marker returned when the neighbour of a token is a comment (separated by the given whitespace).
BEFORE_COMMENT: str = "<comment>"

# Token kinds that end a physical line.
LINE_BREAK_KINDS: frozenset[TokenKind] = frozenset({TokenKind.NEWLINE, TokenKind.LINE_SPLICE})


def gap_before(unit: CUnit, token: Token) -> str:
    """
        Whitespace between a token and the previous token on the same line.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        str
            The whitespace ("" when attached), or LINE_START when nothing but indentation precedes the token.
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index - 1
    if index < 0 or tokens[index].kind in LINE_BREAK_KINDS:
        return LINE_START
    if tokens[index].kind is TokenKind.WHITESPACE:
        if index == 0 or tokens[index - 1].kind in LINE_BREAK_KINDS:
            return LINE_START
        return tokens[index].text
    return ""


def gap_after(unit: CUnit, token: Token) -> str:
    """
        Whitespace between a token and the next token on the same line.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        str
            The whitespace ("" when attached), LINE_END when nothing but whitespace follows the token on its line,
            or BEFORE_COMMENT when a comment follows (possibly after whitespace).
    """
    tokens: tuple[Token, ...] = unit.tokens
    index: int = token.index + 1
    if index >= len(tokens) or tokens[index].kind in LINE_BREAK_KINDS:
        return LINE_END
    if tokens[index].kind is TokenKind.COMMENT:
        return BEFORE_COMMENT
    if tokens[index].kind is TokenKind.WHITESPACE:
        following: Token | None = tokens[index + 1] if index + 1 < len(tokens) else None
        if following is None or following.kind in LINE_BREAK_KINDS:
            return LINE_END
        if following.kind is TokenKind.COMMENT:
            return BEFORE_COMMENT
        return tokens[index].text
    return ""


def previous_code(unit: CUnit, token: Token) -> Token | None:
    """
        Previous token that is not whitespace, a newline or a line splice.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        Token | None
            The token, or None at the start of the file.
    """
    index: int = token.index - 1
    while index >= 0 and unit.tokens[index].kind in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE):
        index -= 1
    return unit.tokens[index] if index >= 0 else None


def next_code(unit: CUnit, token: Token) -> Token | None:
    """
        Next token that is not whitespace, a newline or a line splice.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        Token | None
            The token, or None at the end of the file.
    """
    index: int = token.index + 1
    while index < len(unit.tokens) and unit.tokens[index].kind in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE):
        index += 1
    return unit.tokens[index] if index < len(unit.tokens) else None


def first_code_of_line(unit: CUnit, line: int) -> Token | None:
    """
        First token of a line that is neither whitespace nor a newline.

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.

        Returns
        ----------
        Token | None
            The token, or None for a blank line.
    """
    for token in line_tokens(unit, line):
        if token.kind not in (TokenKind.WHITESPACE, TokenKind.NEWLINE, TokenKind.LINE_SPLICE):
            return token
    return None


def line_tokens(unit: CUnit, line: int) -> list[Token]:
    """
        Tokens that start on a line, in order.

        Parameters
        ----------
        unit : CUnit
            The file.
        line : int
            1-based line.

        Returns
        ----------
        list[Token]
            The tokens.
    """
    return unit.tokens_on_line(line)


def starts_line(unit: CUnit, token: Token) -> bool:
    """
        Whether a token is the first code of its line.

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        bool
            True when only indentation precedes it.
    """
    return gap_before(unit, token) == LINE_START


def ends_line(unit: CUnit, token: Token) -> bool:
    """
        Whether a token is the last code of its line (a trailing comment is allowed after it).

        Parameters
        ----------
        unit : CUnit
            File of the token.
        token : Token
            The token.

        Returns
        ----------
        bool
            True when only whitespace or a comment follows it on its line.
    """
    return gap_after(unit, token) in (LINE_END, BEFORE_COMMENT)
