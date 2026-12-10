import re

from sources.analysis.source import SourceFile
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.constants import UTF8_BOM
from sources.enums import TokenKind


# Token kinds ignored by the whitespace-only invariant (plan 07, section 6).
LAYOUT_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.NEWLINE})

# Trailing whitespace of each line of a comment, and its line endings (not significant in comments).
COMMENT_LAYOUT: re.Pattern[str] = re.compile(r"[ \t]*(\r\n|\r|\n)")


def encode_text(source: SourceFile, text: str) -> bytes:
    """
        Encode new text with the conventions of the original file (UTF-8, BOM kept).

        Parameters
        ----------
        source : SourceFile
            Original file.
        text : str
            New text.

        Returns
        ----------
        bytes
            The new content.
    """
    return (UTF8_BOM if source.has_bom else b"") + text.encode("utf-8", "surrogateescape")


def fixable_file(source: SourceFile) -> bool:
    """
        Whether a file may be rewritten: loaded, text, valid UTF-8 (plan 07, section 7).

        Parameters
        ----------
        source : SourceFile
            The file.

        Returns
        ----------
        bool
            True when fixes may be applied.
    """
    return source.skipped is None and not source.binary and not source.decode_error


def significant_stream(tokens: tuple[Token, ...]) -> tuple[tuple[str, str, bool], ...]:
    """
        Tokens that whitespace-only fixes must not change: every token but whitespace and line breaks, comments
        compared without their trailing spaces and line ending style. Inside directives the presence of a space
        before a token is kept too (`#define F(x)` differs from `#define F (x)`).

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens of a file.

        Returns
        ----------
        tuple[tuple[str, str, bool], ...]
            (kind, text, space before) for every significant token.
    """
    stream: list[tuple[str, str, bool]] = []
    for token in tokens:
        if token.kind in LAYOUT_KINDS:
            continue
        text: str = token.text
        if token.kind is TokenKind.COMMENT:
            text = COMMENT_LAYOUT.sub("\n", text)
        elif token.kind is TokenKind.LINE_SPLICE:
            text = "\\"
        spaced: bool = False
        if token.in_directive and token.kind is not TokenKind.DIRECTIVE and token.index > 0:
            spaced = tokens[token.index - 1].kind is TokenKind.WHITESPACE
        stream.append((token.kind.value, text, spaced))
    return tuple(stream)


def whitespace_only(before: CUnit, after: CUnit) -> bool:
    """
        Whether two versions of a file differ only by whitespace and line breaks (safe-fix invariant).

        Parameters
        ----------
        before : CUnit
            Original file.
        after : CUnit
            Fixed file.

        Returns
        ----------
        bool
            True when the significant token streams are identical.
    """
    return significant_stream(before.tokens) == significant_stream(after.tokens)


def syntax_health(before: CUnit, after: CUnit) -> str | None:
    """
        Syntax checks of a fixed file: no new parse error region, same number of functions.

        Parameters
        ----------
        before : CUnit
            Original file.
        after : CUnit
            Fixed file.

        Returns
        ----------
        str | None
            Why the fixed file is rejected, or None when it is healthy.
    """
    if len(after.errors) > len(before.errors):
        return f"parse errors went from {len(before.errors)} to {len(after.errors)}"
    if len(after.functions) != len(before.functions):
        return f"function count went from {len(before.functions)} to {len(after.functions)}"
    return None
