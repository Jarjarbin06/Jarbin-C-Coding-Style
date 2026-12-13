"""
    Frontend of the test-only `demo` language: a lossless tokenizer, a line-based parser that gives a syntax tree with
    error nodes, a `hints` pre-pass, a setting read from `[addon:demo]` or from the project file `demo.toml`, and the
    generic token verifier of `jccs_api`.

    One statement per line: `fn name(a, b)` opens a function, `while <condition>` opens a loop, `end` closes the
    innermost block, `call name` calls a function; `#` starts a comment, strings are between double quotes. A
    statement has the fields `unknown_call` (bool) and `verb` (its first word); the unit gives the positional context
    `in_loop` to the nodes inside a loop (`DemoUnit.node_contexts`), a context no node kind names. A file
    that contains the word `CRASH` makes `analyse` raise, and one that contains `HINTSBUG` makes `hints` raise, to test
    `jccs/analysis-error`.
"""
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, TokenVerifier, Verifier, Vocabulary
from jccs_api.primitives import Layer
from tests.JT.LANG.demo_addon.settings import project_keyword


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

# Token kinds that carry no meaning.
TRIVIA_KINDS: frozenset[str] = frozenset({"newline", "whitespace", "comment"})

# Default function keyword; `[addon:demo] keyword` replaces it.
DEFAULT_KEYWORD: str = "fn"

# Word that makes `analyse` raise (a deliberate frontend bug).
CRASH_WORD: str = "CRASH"

# Word that makes the `hints` pre-pass raise (a deliberate frontend bug that hits every file of the language).
HINTS_CRASH_WORD: str = "HINTSBUG"

# Positional context of the nodes inside a `while` loop, given by `DemoUnit.node_contexts` (no node kind names it).
LOOP_CONTEXT: str = "in_loop"

# The vocabulary: common kinds of JCCS aliased to demo kinds.
VOCABULARY: Vocabulary = Vocabulary(
    token_kinds=frozenset(kind for kind, _ in TOKEN_PATTERNS),
    trivia_kinds=TRIVIA_KINDS,
    node_kinds=frozenset({"file", "function", "param", "while_loop", "statement", "error"}),
    contexts=frozenset({"comment", "string", "function", LOOP_CONTEXT}),
    aliases=MappingProxyType({
        "function_definition": frozenset({"function"}),
        "parameter": frozenset({"param"}),
        "loop": frozenset({"while_loop"}),
        "identifier": frozenset({"word"}),
        "punctuator": frozenset({"symbol"}),
    }),
)


@dataclass(frozen=True, slots=True)
class DemoToken:
    """
        One token of a demo file.
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind.
        text : str
            Exact text.
        index : int
            Position in the token stream.
        offset : int
            0-based character offset.
        line : int
            1-based line.
        column : int
            1-based column.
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


@dataclass(eq=False, slots=True)
class DemoNode:
    """
        One node of a demo syntax tree (the generic node shape of `jccs_api.analysis.Node`).
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind.
        first : Any
            First token, or None for an empty file.
        last : Any
            Last token, or None for an empty file.
        children : list[Any]
            Child nodes.
        fields : dict[str, Any]
            Named parts (`name`: the name token).
        parent : Any
            Parent node, or None for the root.
    """

    kind: str
    first: Any
    last: Any
    children: list[Any] = field(default_factory=list)
    fields: dict[str, Any] = field(default_factory=dict)
    parent: Any = None

    @property
    def line(self) -> int:
        """
            1-based line of the first token.

            Returns
            ----------
            int
                The line.
        """
        return self.first.line if self.first is not None else 1

    @property
    def column(self) -> int:
        """
            1-based column of the first token.

            Returns
            ----------
            int
                The column.
        """
        return self.first.column if self.first is not None else 1

    @property
    def end_line(self) -> int:
        """
            1-based line of the last token.

            Returns
            ----------
            int
                The line.
        """
        return self.last.end_line if self.last is not None else 1

    @property
    def end_column(self) -> int:
        """
            1-based column just after the last token.

            Returns
            ----------
            int
                The column.
        """
        return self.last.end_column if self.last is not None else 1

    def walk(self) -> Iterator[Any]:
        """
            The node and every node below it, depth first.

            Returns
            ----------
            Iterator[Any]
                The nodes.
        """
        yield self
        for child in self.children:
            yield from child.walk()

    def descendants(self, *kinds: str) -> Iterator[Any]:
        """
            Nodes below this one, optionally of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds kept (none: every kind).

            Returns
            ----------
            Iterator[Any]
                The nodes.
        """
        for node in self.walk():
            if node is not self and (not kinds or node.kind in kinds):
                yield node

    def nearest(self, *kinds: str) -> Any:
        """
            Closest enclosing node of some kinds.

            Parameters
            ----------
            *kinds : str
                Kinds looked for.

            Returns
            ----------
            Any
                The node, or None.
        """
        node: Any = self.parent
        while node is not None and node.kind not in kinds:
            node = node.parent
        return node


@dataclass(frozen=True, slots=True)
class DemoUnit:
    """
        Analysis of one demo file.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : tuple[DemoToken, ...]
            Lossless token stream.
        tree : DemoNode
            Root node (`file`).
    """

    source: SourceFile
    tokens: tuple[DemoToken, ...]
    tree: DemoNode

    def node_contexts(self, node: DemoNode) -> frozenset[str]:
        """
            Positional contexts of a node (the optional unit method of the frontend contract): LOOP_CONTEXT when a
            `while_loop` encloses it.

            Parameters
            ----------
            node : DemoNode
                A node of this unit.

            Returns
            ----------
            frozenset[str]
                The contexts.
        """
        return frozenset({LOOP_CONTEXT}) if node.nearest("while_loop") is not None else frozenset()


def tokenize(text: str) -> tuple[DemoToken, ...]:
    """
        Split a text into tokens. Never raises.

        Parameters
        ----------
        text : str
            Decoded file content.

        Returns
        ----------
        tuple[DemoToken, ...]
            The tokens, lossless.
    """
    tokens: list[DemoToken] = []
    offset: int = 0
    line: int = 1
    column: int = 1
    while offset < len(text):
        kind: str = "symbol"
        match: re.Match[str] | None = None
        for kind, pattern in TOKEN_PATTERNS:
            match = pattern.match(text, offset)
            if match is not None and match.end() > offset:
                break
        assert match is not None
        value: str = match.group()
        tokens.append(DemoToken(kind, value, len(tokens), offset, line, column, line, column + len(value)))
        if kind == "newline":
            line, column = line + 1, 1
        else:
            column += len(value)
        offset = match.end()
    return tuple(tokens)


def _lines(tokens: Sequence[DemoToken]) -> Iterator[list[DemoToken]]:
    """
        Significant tokens of each line that has some.

        Parameters
        ----------
        tokens : Sequence[DemoToken]
            Tokens of a file.

        Returns
        ----------
        Iterator[list[DemoToken]]
            One list per non-empty line.
    """
    current: list[DemoToken] = []
    for token in tokens:
        if token.kind == "newline":
            if current:
                yield current
            current = []
        elif token.kind not in TRIVIA_KINDS:
            current.append(token)
    if current:
        yield current


def _attach(parent: DemoNode, child: DemoNode) -> DemoNode:
    """
        Add a child node to a parent.

        Parameters
        ----------
        parent : DemoNode
            The parent.
        child : DemoNode
            The child.

        Returns
        ----------
        DemoNode
            The child.
    """
    child.parent = parent
    parent.children.append(child)
    return child


def parse(tokens: Sequence[DemoToken], keyword: str, functions: frozenset[str]) -> DemoNode:
    """
        Build the syntax tree of a file; unmatched `end` lines and unclosed blocks give `error` nodes. Never raises.

        Parameters
        ----------
        tokens : Sequence[DemoToken]
            Tokens of the file.
        keyword : str
            Function keyword.
        functions : frozenset[str]
            Functions defined anywhere in the project (hints): a `call` of another name has `unknown_call = true`.

        Returns
        ----------
        DemoNode
            The root node.
    """
    significant: list[DemoToken] = [token for token in tokens if token.kind not in TRIVIA_KINDS]
    root: DemoNode = DemoNode("file", significant[0] if significant else None, significant[-1] if significant else None)
    stack: list[DemoNode] = [root]
    for line in _lines(tokens):
        head: str = line[0].text
        if head == "end":
            if len(stack) > 1:
                stack[-1].last = line[-1]
                stack.pop()
            else:
                _attach(root, DemoNode("error", line[0], line[-1]))
            continue
        if head == keyword and len(line) > 1 and line[1].kind == "word":
            function: DemoNode = _attach(stack[-1], DemoNode("function", line[0], line[-1], fields={"name": line[1]}))
            for token in line[2:]:
                if token.kind == "word":
                    _attach(function, DemoNode("param", token, token, fields={"name": token}))
            stack.append(function)
        elif head == "while":
            stack.append(_attach(stack[-1], DemoNode("while_loop", line[0], line[-1])))
        else:
            called: str | None = line[1].text if head == "call" and len(line) > 1 else None
            _attach(stack[-1], DemoNode("statement", line[0], line[-1], fields={"unknown_call": called is not None and called not in functions, "verb": head}))
    for block in stack[1:]:
        _attach(block, DemoNode("error", block.last, block.last))
    return root


class DemoFrontend(LanguageFrontend):
    """
        Frontend of the `demo` language: every layer, hints (the function names of the project), the function keyword
        from `[addon:demo] keyword`, and the generic token verifier.
        (LanguageFrontend)

        Attributes
        ----------
        name : str
            `demo`.
        version : str
            Analysis version.
        layers : frozenset[Layer]
            Every layer.
        vocabulary : Vocabulary
            VOCABULARY.
    """

    name = "demo"
    version = "1"
    layers = frozenset(Layer)
    vocabulary = VOCABULARY

    def _keyword(self) -> str:
        """
            Function keyword of the project.

            Returns
            ----------
            str
                `[addon:demo] keyword`, else the keyword of `demo.toml`, else DEFAULT_KEYWORD.
        """
        return str(self.settings.get("keyword") or project_keyword(self.project_files, strict=False) or DEFAULT_KEYWORD)

    def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
        """
            Names of the functions defined in every file.

            Parameters
            ----------
            sources : Sequence[SourceFile]
                Files of the language.
            cached : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Mapping[str, Any]
                `{"functions": [names]}`, sorted.

            Raises
            ----------
            DemoProjectFileError
                `demo.toml` has a malformed line (a configuration error, exit 3).
            ValueError
                A file contains HINTS_CRASH_WORD (a deliberate bug, for the tests of `jccs/analysis-error`).
        """
        project_keyword(self.project_files, strict=True)
        keyword: str = self._keyword()
        names: set[str] = set()
        if any(HINTS_CRASH_WORD in source.text for source in sources):
            raise ValueError("demo hints bug")
        for source in sources:
            for line in _lines(tokenize(source.text)):
                if line[0].text == keyword and len(line) > 1 and line[1].kind == "word":
                    names.add(line[1].text)
        return MappingProxyType({"functions": tuple(sorted(names))})

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> DemoUnit:
        """
            Tokenize and parse one file.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Result of `hints`.

            Returns
            ----------
            DemoUnit
                The unit.

            Raises
            ----------
            RuntimeError
                The file contains CRASH_WORD (a deliberate bug, for the tests of `jccs/analysis-error`).
        """
        if CRASH_WORD in source.text:
            raise RuntimeError("demo frontend bug")
        tokens: tuple[DemoToken, ...] = tokenize(source.text)
        return DemoUnit(source, tokens, parse(tokens, self._keyword(), frozenset(hints.get("functions", ()))))

    def verifier(self) -> Verifier | None:
        """
            The generic token verifier.

            Returns
            ----------
            Verifier | None
                A TokenVerifier of VOCABULARY.
        """
        return TokenVerifier(self.vocabulary)
