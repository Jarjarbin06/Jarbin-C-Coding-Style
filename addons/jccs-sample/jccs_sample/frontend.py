"""
    Frontend of the `sample` language (plan 20, section 4): a lossless tokenizer and a fix verifier.

    The sample language has one statement per line: `let x = 1`, `print x`, `if x`, `end`. Keywords are
    case-insensitive (`LET` is `let`), `#` starts a comment, a string runs between double quotes on one line.
"""
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from jccs_api.primitives import Layer
from jccs_api.analysis import SourceFile
from jccs_api.frontend import Health, LanguageFrontend, Verifier, Vocabulary


__all__ = [
    "KEYWORDS",
    "SampleFrontend",
    "SampleToken",
    "SampleUnit",
    "SampleVerifier",
    "statements",
    "tokenize",
]


# Keywords of the language, in their canonical (lower-case) spelling.
KEYWORDS: frozenset[str] = frozenset({"end", "if", "let", "print"})

# Token kinds, in the order the tokenizer tries them (the first pattern that matches at a position wins).
TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("newline", re.compile(r"\r\n|\n|\r")),
    ("whitespace", re.compile(r"[ \t\f\v]+")),
    ("comment", re.compile(r"#[^\r\n]*")),
    ("string", re.compile(r"\"[^\"\r\n]*\"?")),
    ("number", re.compile(r"[0-9]+")),
    ("word", re.compile(r"[A-Za-z_][A-Za-z0-9_]*")),
    ("symbol", re.compile(r".", re.DOTALL)),
)

# Token kind of a word that is a keyword (any case).
KEYWORD_KIND: str = "keyword"

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"newline", "whitespace", "comment"})

# Every token kind the tokenizer produces.
TOKEN_KINDS: frozenset[str] = frozenset({kind for kind, _ in TOKEN_PATTERNS} | {KEYWORD_KIND})

# Common token kinds of JCCS (`jccs_api.analysis.CommonTokenKind`) that stand for sample kinds, so that rules using
# the vanilla generic primitives (`token_forbid`) may name them: `kinds = punctuator` means the sample `symbol` tokens.
TOKEN_ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "identifier": frozenset({"word"}),
    "punctuator": frozenset({"symbol"}),
})


@dataclass(frozen=True, slots=True)
class SampleToken:
    """
        One token of a sample file (the generic token shape of `jccs_api.analysis.Token`).
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind (`keyword`, `word`, `number`, `string`, `comment`, `whitespace`, `newline`, `symbol`).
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
    """

    kind: str
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int


@dataclass(frozen=True, slots=True)
class SampleUnit:
    """
        Analysis of one sample file: its tokens, no syntax tree.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[SampleToken, ...]
            Lossless token stream.
        tree : Any
            Always None (the language has no parser).
    """

    source: SourceFile
    tokens: tuple[SampleToken, ...]
    tree: Any = None


def tokenize(text: str) -> tuple[SampleToken, ...]:
    """
        Split a text into tokens. Never raises: any character is at least a `symbol`.

        Parameters
        ----------
        text : str
            Decoded file content.

        Returns
        ----------
        tuple[SampleToken, ...]
            The tokens, lossless.
    """
    tokens: list[SampleToken] = []
    offset: int = 0
    line: int = 1
    column: int = 1
    while offset < len(text):
        for kind, pattern in TOKEN_PATTERNS:
            match: re.Match[str] | None = pattern.match(text, offset)
            if match is not None and match.end() > offset:
                break
        assert match is not None
        value: str = match.group()
        if kind == "word" and value.lower() in KEYWORDS:
            kind = KEYWORD_KIND
        if kind == "newline":
            tokens.append(SampleToken(kind, value, len(tokens), offset, line, column, line, column + len(value)))
            line, column = line + 1, 1
        else:
            tokens.append(SampleToken(kind, value, len(tokens), offset, line, column, line, column + len(value)))
            column += len(value)
        offset = match.end()
    return tuple(tokens)


def statements(tokens: Sequence[SampleToken]) -> tuple[int, ...]:
    """
        Lines that hold a statement: at least one token that is not trivia.

        Parameters
        ----------
        tokens : Sequence[SampleToken]
            Tokens of a file.

        Returns
        ----------
        tuple[int, ...]
            1-based line numbers, in order.
    """
    return tuple(sorted({token.line for token in tokens if token.kind not in TRIVIA_KINDS}))


def _meaning(unit: Any) -> tuple[tuple[str, str], ...]:
    """
        What a unit means: its tokens without trivia, keywords in their canonical spelling.

        Parameters
        ----------
        unit : Any
            A SampleUnit.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (kind, text) of every meaningful token.
    """
    return tuple((token.kind, token.text.lower() if token.kind == KEYWORD_KIND else token.text)
                 for token in unit.tokens if token.kind not in TRIVIA_KINDS)


class SampleVerifier(Verifier):
    """
        Safe-fix verification of the sample language (plan 20, section 8): a safe fix may change layout and the case of
        keywords, nothing else.
        (Verifier)
    """

    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Whether a fix changed nothing but layout and keyword case.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when equivalent, else the reason.
        """
        return None if _meaning(before) == _meaning(after) else "the meaningful tokens changed"

    def health(self, unit: Any) -> Health:
        """
            Health of a unit: unterminated strings are errors, statements are items.

            Parameters
            ----------
            unit : Any
                The unit.

            Returns
            ----------
            Health
                Its health.
        """
        errors: int = sum(1 for token in unit.tokens if token.kind == "string" and (len(token.text) < 2 or not token.text.endswith("\"")))
        return Health(errors, len(statements(unit.tokens)))


class SampleFrontend(LanguageFrontend):
    """
        Frontend of the `sample` language: tokens only, no tree, no facts.
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `sample`.
        version : str
            Analysis version (part of every cache key).
        layers : frozenset[Layer]
            REPOSITORY, TEXT and TOKENS.
        vocabulary : Vocabulary
            Token kinds, trivia kinds, contexts and the common kinds aliased to sample kinds.
    """

    name = "sample"
    version = "1"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS})
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, contexts=frozenset({"comment", "string"}), aliases=TOKEN_ALIASES)

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> SampleUnit:
        """
            Tokenize one file.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused (the language has no pre-pass).

            Returns
            ----------
            SampleUnit
                The unit.
        """
        return SampleUnit(source, tokenize(source.text))

    def verifier(self) -> Verifier | None:
        """
            Verifier of the safe fixes.

            Returns
            ----------
            Verifier | None
                A SampleVerifier.
        """
        return SampleVerifier()
