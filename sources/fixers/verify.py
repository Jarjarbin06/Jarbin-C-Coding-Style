import re
from collections.abc import Callable, Iterable, Mapping

from sources.analysis.directives import MacroDefinition, collect_directives, collect_macros
from sources.analysis.lexer import tokenize
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.syntax import Node
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit, build_unit
from sources.constants import UTF8_BOM
from sources.enums import NodeKind, TokenKind


# Token kinds ignored by the whitespace-only invariant (plan 07, section 6).
LAYOUT_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.NEWLINE})

# Trailing whitespace of each line of a comment, and its line endings (not significant in comments).
COMMENT_LAYOUT: re.Pattern[str] = re.compile(r"[ \t]*(\r\n|\r|\n)")

# Leading and trailing whitespace around each line ending of a comment (`comment_layout_only`: the indentation of the
# lines of a comment after the first is not significant either).
COMMENT_LINE_LAYOUT: re.Pattern[str] = re.compile(r"[ \t]*(\r\n|\r|\n)[ \t]*")

# One item of a significant token stream: (kind, text, space before inside a directive).
StreamItem = tuple[str, str, bool]

# Odd number of backslashes at the end of a Makefile line: the line continues on the next one (a comment too).
MAKE_CONTINUATION: re.Pattern[str] = re.compile(r"(?<!\\)(?:\\\\)*\\$")

# Name of the stream proof of joined continuation lines (plan 28, V-10): line splices are dropped, and the space
# before a directive token is read through them (`#define A 1 + \` then `    2` states a space before `2`, like the
# joined `#define A 1 + 2`; `#define F\` then `(x)` states none, like `#define F(x)`).
SPLICE_PROOF: str = "splice_only"

# Token kinds of the gap between two significant tokens that `splice_only` reads through.
SPLICE_GAP_KINDS: frozenset[TokenKind] = frozenset({TokenKind.WHITESPACE, TokenKind.LINE_SPLICE})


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


def significant_stream(tokens: tuple[Token, ...], proofs: Iterable[str] = ()) -> tuple[StreamItem, ...]:
    """
        Tokens that whitespace-only fixes must not change: every token but whitespace and line breaks, comments
        compared without their trailing spaces and line ending style. Inside directives the presence of a space
        before a token is kept too (`#define F(x)` differs from `#define F (x)`). Each named stream proof
        (`STREAM_PROOFS`, plan 28 C2) then normalises the stream further; an unknown name normalises nothing. With
        `splice_only`, the space before a directive token is read through the line splices before it (`_spaced`).

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens of a file.
        proofs : Iterable[str]
            Names of the stream proofs to apply (none: the whitespace-only stream).

        Returns
        ----------
        tuple[StreamItem, ...]
            (kind, text, space before) for every significant token.
    """
    names: frozenset[str] = frozenset(proofs)
    through: bool = SPLICE_PROOF in names
    stream: list[StreamItem] = []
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
            spaced = _spaced(tokens, token.index, through)
        stream.append((token.kind.value, text, spaced))
    for name in sorted(names):
        normalise: Callable[[StreamItem], StreamItem | None] | None = STREAM_PROOFS.get(name)
        if normalise is not None:
            stream = [normal for normal in map(normalise, stream) if normal is not None]
    return tuple(stream)


def _spaced(tokens: tuple[Token, ...], index: int, through: bool) -> bool:
    """
        Whether whitespace comes right before a token of a directive: the previous token, or with `through` any token of
        the run of whitespace and line splices before it (`splice_only`, plan 28 V-10).

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens of a file.
        index : int
            Index of the token.
        through : bool
            Whether the line splices before the token are read through.

        Returns
        ----------
        bool
            True when the token follows whitespace.
    """
    position: int = index - 1
    while position >= 0:
        kind: TokenKind = tokens[position].kind
        if kind is TokenKind.WHITESPACE:
            return True
        if not through or kind not in SPLICE_GAP_KINDS:
            return False
        position -= 1
    return False


def whitespace_only(before: CUnit, after: CUnit, proofs: Iterable[str] = ()) -> bool:
    """
        Whether two versions of a file differ only by whitespace and line breaks (safe-fix invariant), or also by
        what the named stream proofs allow (plan 28, C2: a "safe with proof" fix).

        Parameters
        ----------
        before : CUnit
            Original file.
        after : CUnit
            Fixed file.
        proofs : Iterable[str]
            Names of the stream proofs accepted besides whitespace (`STREAM_PROOFS`).

        Returns
        ----------
        bool
            True when the significant token streams are identical.
    """
    names: frozenset[str] = frozenset(proofs)
    return significant_stream(before.tokens, names) == significant_stream(after.tokens, names)


def _comment_layout(item: StreamItem) -> StreamItem | None:
    """
        Normalisation of `comment_layout_only`: the whitespace at the start of every line of a comment after the first
        is dropped, like its trailing whitespace.

        Parameters
        ----------
        item : StreamItem
            One item of a stream.

        Returns
        ----------
        StreamItem | None
            The normalised item.
    """
    if item[0] != TokenKind.COMMENT.value:
        return item
    return item[0], COMMENT_LINE_LAYOUT.sub("\n", item[1]), item[2]


def _no_comment(item: StreamItem) -> StreamItem | None:
    """
        Normalisation of `comments_only`: comments are dropped.

        Parameters
        ----------
        item : StreamItem
            One item of a stream.

        Returns
        ----------
        StreamItem | None
            The item, or None for a comment.
    """
    return None if item[0] == TokenKind.COMMENT.value else item


# Encoding prefix and opening quote of a string literal or a character constant (`L"`, `u8'`).
LITERAL_START: re.Pattern[str] = re.compile(r"(u8|u|U|L)?(['\"])")

# Value of each simple escape sequence of C, with `\e`, the GNU escape of the escape character (27).
SIMPLE_ESCAPES: dict[str, int] = {
    "'": 39, '"': 34, "?": 63, "\\": 92, "a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, "e": 27,
}

# Digits of an octal escape (at most 3 of them).
OCTAL_DIGITS: str = "01234567"

# Digits of a hexadecimal escape (any number of them) and of a universal character name.
HEX_DIGITS: str = "0123456789abcdefABCDEF"


def literal_values(text: str) -> tuple[str, tuple[int | str, ...]] | None:
    """
        Decoded content of a string literal or a character constant (plan 28, C2: `same_literal_values`): its encoding
        prefix and quote, and the value of each character or escape sequence between the quotes (`\\e`, `\\x1B` and
        `\\033` all give 27; a hexadecimal escape takes every hex digit that follows, so `\\x1BA` gives 0x1BA). An
        unknown escape is kept as its text.

        Parameters
        ----------
        text : str
            Text of the token (line splices included).

        Returns
        ----------
        tuple[str, tuple[int | str, ...]] | None
            (prefix and quote, values), or None when the text is not a closed literal.
    """
    text = text.replace("\\\r\n", "").replace("\\\n", "").replace("\\\r", "")
    start: re.Match[str] | None = LITERAL_START.match(text)
    if start is None or len(text) < start.end() + 1 or text[-1] != start.group(2):
        return None
    body: str = text[start.end():-1]
    values: list[int | str] = []
    index: int = 0
    while index < len(body):
        character: str = body[index]
        if character != "\\" or index + 1 >= len(body):
            values.append(ord(character))
            index += 1
            continue
        escape: str = body[index + 1]
        if escape in SIMPLE_ESCAPES:
            values.append(SIMPLE_ESCAPES[escape])
            index += 2
        elif escape in OCTAL_DIGITS:
            end: int = index + 1
            while end < len(body) and end < index + 4 and body[end] in OCTAL_DIGITS:
                end += 1
            values.append(int(body[index + 1:end], 8))
            index = end
        elif escape in "xuU":
            end = index + 2
            limit: int = len(body) if escape == "x" else index + 2 + (4 if escape == "u" else 8)
            while end < min(limit, len(body)) and body[end] in HEX_DIGITS:
                end += 1
            values.append(int(body[index + 2:end], 16) if end > index + 2 else body[index:end])
            index = end
        else:
            values.append(body[index:index + 2])
            index += 2
    return start.group(0), tuple(values)


def _literal_values(item: StreamItem) -> StreamItem | None:
    """
        Normalisation of `same_literal_values`: a string literal or a character constant is compared by its prefix and
        decoded values, not by its spelling.

        Parameters
        ----------
        item : StreamItem
            One item of a stream.

        Returns
        ----------
        StreamItem | None
            The normalised item.
    """
    if item[0] not in (TokenKind.STRING.value, TokenKind.CHAR.value):
        return item
    decoded: tuple[str, tuple[int | str, ...]] | None = literal_values(item[1])
    return item if decoded is None else (item[0], repr(decoded), item[2])


def _no_splice(item: StreamItem) -> StreamItem | None:
    """
        Normalisation of `splice_only` (plan 28, V-10): line splices are dropped (the space before the tokens of a
        directive is read through them by `significant_stream`). A splice inside a token, a comment or a string is part
        of that token, so joining it changes the stream.

        Parameters
        ----------
        item : StreamItem
            One item of a stream.

        Returns
        ----------
        StreamItem | None
            The item, or None for a line splice.
    """
    return None if item[0] == TokenKind.LINE_SPLICE.value else item


# Named stream proofs of C (plan 28, C2): each normalises one item of a significant token stream (None drops it).
# Two texts pass a set of proofs when their streams, normalised by every proof of the set, are identical. A new proof
# that can be written as a normalisation is one function here; `whitespace_only` is the empty set.
STREAM_PROOFS: dict[str, Callable[[StreamItem], StreamItem | None]] = {
    "whitespace_only": lambda item: item,
    "comment_layout_only": _comment_layout,
    "comments_only": _no_comment,
    SPLICE_PROOF: _no_splice,
    "same_literal_values": _literal_values,
}


def stream_proof(before: str, after: str, proofs: Iterable[str]) -> bool:
    """
        Whether two versions of a C text pass a set of named stream proofs (`STREAM_PROOFS`): their significant token
        streams, normalised by every proof of the set, are identical. A name that is not a stream proof fails, so that
        a fixer cannot claim a proof nobody checks.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        proofs : Iterable[str]
            Names of the proofs.

        Returns
        ----------
        bool
            True when the proofs hold.
    """
    names: frozenset[str] = frozenset(proofs)
    if not names <= STREAM_PROOFS.keys():
        return False
    return significant_stream(tokenize(before), names) == significant_stream(tokenize(after), names)


def comment_layout_only(before: str, after: str) -> bool:
    """
        Whether two versions of a C text differ only by whitespace and line breaks, the indentation of the lines of a
        comment after its first line included (plan 28, C2; V-55: a tab in a block comment body becomes spaces).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    return stream_proof(before, after, ("comment_layout_only",))


def comments_only(before: str, after: str) -> bool:
    """
        Whether two versions of a C text differ only by comments, whitespace and line breaks (the proof of the
        comment template fixes, which are unsafe: the engine itself then only checks for new parse errors).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.

        Returns
        ----------
        bool
            True when the significant tokens other than comments are identical.
    """
    return stream_proof(before, after, ("comments_only",))


def make_leading_layout(text: str) -> int:
    """
        Length of the comment lines and blank lines that open a Makefile: a line whose first character that is not a
        space or a tab is `#`, the lines it continues with a final backslash, and empty lines. Make ignores them all.

        Parameters
        ----------
        text : str
            Text of the Makefile.

        Returns
        ----------
        int
            Offset of the first line that is neither a comment nor blank (the length of the text when there is none).
    """
    offset: int = 0
    continued: bool = False
    for line in text.splitlines(keepends=True):
        content: str = line.rstrip("\r\n")
        if not continued and content.strip(" \t") and not content.lstrip(" \t").startswith("#"):
            return offset
        continued = (continued or content.lstrip(" \t").startswith("#")) and MAKE_CONTINUATION.search(content) is not None
        offset += len(line)
    return offset


def make_comments_only(before: str, after: str) -> bool:
    """
        Whether two versions of a Makefile differ only by the comment lines and blank lines that open the file
        (`make_leading_layout`), everything after them being identical (the proof of the Makefile header template).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.

        Returns
        ----------
        bool
            True when the rest of the file is unchanged.
    """
    return before[make_leading_layout(before):] == after[make_leading_layout(after):]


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


# Nodes whose body may be a block of one statement that `same_tree_modulo_braces` flattens, by the field of the body.
BRACE_BODY_FIELDS: dict[NodeKind, tuple[str, ...]] = {
    NodeKind.IF_STATEMENT: ("consequence", "alternative"),
    NodeKind.WHILE_STATEMENT: ("body",),
    NodeKind.FOR_STATEMENT: ("body",),
    NodeKind.DO_STATEMENT: ("body",),
}

# Nodes that `same_declarations` compares declarator by declarator.
DECLARATION_NODE_KINDS: frozenset[NodeKind] = frozenset({NodeKind.DECLARATION, NodeKind.FIELD_DECLARATION})


def code_items(tokens: tuple[Token, ...]) -> tuple[tuple[str, str], ...]:
    """
        (kind, text) of the significant tokens of a file (`significant_stream` without the spacing inside directives).

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens of a file.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            The items.
    """
    return tuple((kind, text) for kind, text, _ in significant_stream(tokens))


def inserted_tokens_only(before: str, after: str, allowed: Iterable[str]) -> bool:
    """
        Whether the only significant tokens a fix added have their text in a set, every other token being kept in
        order (plan 28, C2: `inserted_tokens_only(set)`). Whitespace, and the spacing inside directives, are not
        compared: a fixer whose insertion inside a directive matters checks the directive itself
        (`wrapped_macro_body`).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        allowed : Iterable[str]
            Texts of the tokens that may be added.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    texts: frozenset[str] = frozenset(allowed)
    kept: tuple[tuple[str, str], ...] = code_items(tokenize(before))
    position: int = 0
    for item in code_items(tokenize(after)):
        if position < len(kept) and item == kept[position]:
            position += 1
        elif item[1] not in texts:
            return False
    return position == len(kept)


def removed_tokens_only(before: str, after: str, allowed: Iterable[str]) -> bool:
    """
        Whether the only significant tokens a fix removed have their text in a set, every other token being kept in
        order (plan 28, C2: `removed_tokens_only(set)`).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        allowed : Iterable[str]
            Texts of the tokens that may be removed.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    return inserted_tokens_only(after, before, allowed)


def type_names_of(unit: CUnit) -> frozenset[str]:
    """
        Type names a unit was parsed with, as far as it shows them: its typedef names and the identifiers used as
        type words in its specifiers (typedefs of other files). A proof parses both versions of a file with them.

        Parameters
        ----------
        unit : CUnit
            The unit.

        Returns
        ----------
        frozenset[str]
            The names.
    """
    names: set[str] = {typedef.name for typedef in unit.typedefs}
    for node in unit.tree.walk():
        specifiers: object = node.fields.get("specifiers")
        names.update(word for word in getattr(specifiers, "type_words", ()) if isinstance(word, str))
    return frozenset(name for name in names if name.isidentifier())


def reparse(path: str, text: str, type_names: Iterable[str]) -> CUnit:
    """
        Parse a version of a C file in memory (the proofs that compare syntax trees).

        Parameters
        ----------
        path : str
            Path of the file (its kind).
        text : str
            Text to parse.
        type_names : Iterable[str]
            Typedef names to parse with (`type_names_of` of the original unit).

        Returns
        ----------
        CUnit
            The unit.
    """
    return build_unit(build_source_file(path, text.encode("utf-8", "surrogateescape")), type_names)


def _significant_indexes(tokens: tuple[Token, ...]) -> list[int]:
    """
        Indexes of the tokens that `significant_stream` keeps.

        Parameters
        ----------
        tokens : tuple[Token, ...]
            Tokens of a file.

        Returns
        ----------
        list[int]
            The indexes, in order.
    """
    return [token.index for token in tokens if token.kind not in LAYOUT_KINDS]


def _item(token: Token) -> tuple[str, str]:
    """
        (kind, text) of a significant token, compared like `significant_stream` does.

        Parameters
        ----------
        token : Token
            The token.

        Returns
        ----------
        tuple[str, str]
            The item.
    """
    if token.kind is TokenKind.COMMENT:
        return token.kind.value, COMMENT_LAYOUT.sub("\n", token.text)
    return token.kind.value, "\\" if token.kind is TokenKind.LINE_SPLICE else token.text


def _declaration_parts(unit: CUnit) -> tuple[list[tuple[tuple[str, str], ...]], tuple[tuple[str, str], ...]]:
    """
        Declarators of a unit with their specifiers, and the significant tokens outside every declaration.

        Parameters
        ----------
        unit : CUnit
            The unit.

        Returns
        ----------
        tuple[list[tuple[tuple[str, str], ...]], tuple[tuple[str, str], ...]]
            (one item per declarator: its specifier tokens, a separator, its own tokens; the tokens outside).
    """
    tokens: tuple[Token, ...] = unit.tokens
    inside: list[bool] = [False] * len(tokens)
    declared: list[tuple[tuple[str, str], ...]] = []
    for node in unit.tree.walk():
        if node.kind not in DECLARATION_NODE_KINDS or node.first is None or node.last is None:
            continue
        for index in range(node.first.index, node.last.index + 1):
            inside[index] = True
        declarators: tuple[Node, ...] = tuple(node.fields.get("declarators") or ())
        end: int = declarators[0].first.index if declarators and declarators[0].first is not None else node.last.index + 1
        nested: set[int] = {index for inner in node.walk() if inner is not node and inner.kind in DECLARATION_NODE_KINDS and inner.first is not None and inner.last is not None
                            for index in range(inner.first.index, inner.last.index + 1)}
        specifiers: tuple[tuple[str, str], ...] = tuple(_item(token) for token in tokens[node.first.index:end] if token.kind not in LAYOUT_KINDS and token.index not in nested)
        for declarator in declarators or (None,):
            own: tuple[tuple[str, str], ...] = ()
            if declarator is not None and declarator.first is not None and declarator.last is not None:
                own = tuple(_item(token) for token in tokens[declarator.first.index:declarator.last.index + 1] if token.kind not in LAYOUT_KINDS)
            declared.append(specifiers + (("", "|"),) + own)
    outside: tuple[tuple[str, str], ...] = tuple(_item(tokens[index]) for index in _significant_indexes(tokens) if not inside[index])
    return declared, outside


def same_declarations(before: CUnit, after: CUnit) -> bool:
    """
        Whether two versions of a C file declare the same names with the same specifiers, declarators and
        initializers, in order, and are identical outside their declarations (plan 28, C2: `same_declarations`; V-13
        splits `int *a, b;` into `int *a;` and `int b;`).

        Parameters
        ----------
        before : CUnit
            Original file.
        after : CUnit
            Fixed file.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    return _declaration_parts(before) == _declaration_parts(after)


def _flattened(node: Node) -> bool:
    """
        Whether a node is a block of one statement that is the body of a control statement (its braces are not
        compared by `same_tree_modulo_braces`).

        Parameters
        ----------
        node : Node
            The node.

        Returns
        ----------
        bool
            True when flattened.
    """
    parent: Node | None = node.parent
    if node.kind is not NodeKind.COMPOUND_STATEMENT or len(node.children) != 1 or parent is None:
        return False
    return any(parent.fields.get(name) is node for name in BRACE_BODY_FIELDS.get(parent.kind, ()))


def _shape(unit: CUnit) -> tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, str], ...]]:
    """
        Shape of a syntax tree with the flattened blocks left out (pre-order open and close marks), and the significant
        tokens without their braces.

        Parameters
        ----------
        unit : CUnit
            The unit.

        Returns
        ----------
        tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, str], ...]]
            (the marks, the tokens).
    """
    marks: list[tuple[str, ...]] = []
    braces: set[int] = set()
    stack: list[Node | None] = [unit.tree]
    while stack:
        node: Node | None = stack.pop()
        if node is None:
            marks.append(("close",))
            continue
        if _flattened(node):
            if node.first is not None and node.last is not None:
                braces.update((node.first.index, node.last.index))
            stack.append(node.children[0])
            continue
        marks.append(("open", node.kind.value))
        stack.append(None)
        stack.extend(reversed(node.children))
    tokens: tuple[Token, ...] = unit.tokens
    return tuple(marks), tuple(_item(tokens[index]) for index in _significant_indexes(tokens) if index not in braces)


def same_tree_modulo_braces(before: CUnit, after: CUnit) -> bool:
    """
        Whether two versions of a C file have the same syntax tree and tokens once the blocks of one statement that
        are the body of an `if`, `else`, `while`, `for` or `do` are flattened (plan 28, C2: `same_tree_modulo_braces`;
        V-14 adds or removes such braces). An `else` that moves to another `if` changes the tree, so it fails.

        Parameters
        ----------
        before : CUnit
            Original file.
        after : CUnit
            Fixed file.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    return _shape(before) == _shape(after)


def wrapped_macro_body(before: str, after: str, name: str) -> bool:
    """
        Whether the object-like macros named `name` of a C text kept their name and form, the fixed text wrapping at
        least one of their bodies in parentheses and leaving the others as they were (V-44: a re-lex of the directives).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        name : str
            Macro name.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: list[MacroDefinition] = [macro for macro in collect_macros(collect_directives(tokenize(before))) if macro.name == name]
    new: list[MacroDefinition] = [macro for macro in collect_macros(collect_directives(tokenize(after))) if macro.name == name]
    if len(old) != len(new) or not old:
        return False
    wrapped: int = 0
    for first, second in zip(old, new):
        body: list[str] = [token.text for token in first.body if not token.is_trivia and token.kind is not TokenKind.LINE_SPLICE]
        fixed: list[str] = [token.text for token in second.body if not token.is_trivia and token.kind is not TokenKind.LINE_SPLICE]
        if first.parameters is not None or second.parameters is not None:
            return False
        if fixed == ["("] + body + [")"]:
            wrapped += 1
        elif fixed != body:
            return False
    return wrapped > 0


# Item of a stream of directives and code (`added_directives_only`): a directive is one item, (DIRECTIVE kind, its
# normalised text, its significant items), and any other significant token is (kind, text, ()).
DirectiveItem = tuple[str, str, tuple[StreamItem, ...]]


def _directive_stream(text: str) -> list[DirectiveItem]:
    """
        Significant stream of a C text in which each preprocessor directive is one item: its text, normalised to its
        name and the texts of its tokens joined by one space (comments left out: `#define A_H_`, `#pragma once`), and
        its significant items (`significant_stream`, spacing inside the directive and comments included).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        list[DirectiveItem]
            The items, in order.
    """
    tokens: tuple[Token, ...] = tokenize(text)
    significant: list[Token] = [token for token in tokens if token.kind not in LAYOUT_KINDS]
    items: list[DirectiveItem] = []
    group: list[tuple[Token, StreamItem]] = []

    def close() -> None:
        """
            Turn the open directive group into one item.

            Returns
            ----------
            None
                Nothing.
        """
        if group:
            words: list[str] = ["#" + "".join(group[0][0].text.lstrip("#%:").split())]
            words.extend(token.text for token, _ in group[1:] if token.kind is not TokenKind.COMMENT)
            items.append((TokenKind.DIRECTIVE.value, " ".join(words), tuple(item for _, item in group)))
            group.clear()

    for token, item in zip(significant, significant_stream(tokens)):
        if token.kind is TokenKind.DIRECTIVE:
            close()
            group.append((token, item))
        elif token.in_directive and group:
            group.append((token, item))
        else:
            close()
            items.append((item[0], item[1], ()))
    close()
    return items


def added_directives_only(before: str, after: str, added: Iterable[str], removed: Iterable[str] = ()) -> bool:
    """
        Whether a fix only added whole directive lines, and removed some named ones (plan 28, C2: `added_directives_only`,
        V-43: an include guard replacing `#pragma once`): with the directives re-lexed as single items, the stream of
        the fixed text is the original stream without the removed directives, with exactly the added directives
        inserted (each compared by its normalised text: `#ifndef A_H_`, `#endif`). Every other token, comment and
        directive is kept in order, with its spacing inside directives.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        added : Iterable[str]
            Normalised texts of the directives the fix adds, in order.
        removed : Iterable[str]
            Normalised texts of the directives the fix may remove (each removed once at most).

        Returns
        ----------
        bool
            True when the proof holds.
    """
    removable: list[str] = list(removed)
    kept: list[DirectiveItem] = []
    for item in _directive_stream(before):
        if item[0] == TokenKind.DIRECTIVE.value and item[1] in removable:
            removable.remove(item[1])
            continue
        kept.append(item)
    expected: list[str] = list(added)
    position: int = 0
    inserted: list[str] = []
    for item in _directive_stream(after):
        if position < len(kept) and item == kept[position]:
            position += 1
        elif item[0] == TokenKind.DIRECTIVE.value:
            inserted.append(item[1])
        else:
            return False
    return position == len(kept) and inserted == expected


def consistent_rename(before: str, after: str, names: dict[str, str]) -> bool:
    """
        Whether a fix only renamed identifiers (plan 28, C2: `consistent_rename(map)`, V-53): the significant stream of
        the original text, every identifier of `names` replaced by its new name (in directives too), is the stream of
        the fixed text, and no new name was already an identifier of the original text. Comments and strings are
        compared as they are, so a rename never touches them.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        names : dict[str, str]
            Old name to new name.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    tokens: tuple[Token, ...] = tokenize(before)
    if not names or any(token.kind is TokenKind.IDENTIFIER and token.text in names.values() for token in tokens):
        return False
    identifier: str = TokenKind.IDENTIFIER.value
    mapped: list[StreamItem] = [(kind, names.get(text, text) if kind == identifier else text, spaced) for kind, text, spaced in significant_stream(tokens)]
    return tuple(mapped) == significant_stream(tokenize(after))


def replaced_tokens_only(before: str, after: str, pairs: Mapping[str, Iterable[str]]) -> bool:
    """
        Whether a fix only replaced significant tokens by allowed texts, one token for one token, every other token
        being kept in order (V-24 `,` to `;`, V-28 `0` to `false`): both streams have the same length and each item
        that differs has an original text in `pairs` and a new text among its allowed replacements. At least one token
        must differ.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        pairs : Mapping[str, Iterable[str]]
            Allowed new texts by original text.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: tuple[tuple[str, str], ...] = code_items(tokenize(before))
    new: tuple[tuple[str, str], ...] = code_items(tokenize(after))
    if len(old) != len(new):
        return False
    changed: int = 0
    for first, second in zip(old, new):
        if first == second:
            continue
        if second[1] not in tuple(pairs.get(first[1], ())):
            return False
        changed += 1
    return changed > 0


def token_permutation(before: str, after: str, proofs: Iterable[str] = ()) -> bool:
    """
        Whether a fix only moved one contiguous run of significant tokens, comments included, to another place (plan
        28, C2: `token_permutation`; V-25 moves `EXPORT_SYMBOL(name);`): once the common start of both streams is left
        out, a part of the fixed stream that runs to a common end is a rotation of the same part of the original
        stream (the run and what it jumped over swapped places). `proofs` names stream proofs (`STREAM_PROOFS`) that
        normalise both streams first: `comment_layout_only` lets a moved comment change the indentation of its lines
        (V-52).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        proofs : Iterable[str]
            Names of the stream proofs applied to both streams (none by default).

        Returns
        ----------
        bool
            True when the proof holds (False when nothing moved, or for a name that is not a stream proof).
    """
    names: frozenset[str] = frozenset(proofs)
    if not names <= STREAM_PROOFS.keys():
        return False
    old: tuple[StreamItem, ...] = significant_stream(tokenize(before), names)
    new: tuple[StreamItem, ...] = significant_stream(tokenize(after), names)
    if len(old) != len(new) or old == new:
        return False
    start: int = 0
    while old[start] == new[start]:
        start += 1
    end: int = len(old)
    while end > start and old[end - 1] == new[end - 1]:
        end -= 1
    codes: dict[StreamItem, str] = {}
    first: str = "".join(codes.setdefault(item, chr(0x100 + len(codes))) for item in old)
    second: str = "".join(codes.setdefault(item, chr(0x100 + len(codes))) for item in new)
    for limit in range(end, len(old) + 1):
        if second[start:limit] in first[start:limit] * 2:
            return True
    return False


def macros_named(text: str, name: str) -> list[MacroDefinition]:
    """
        `#define` directives of a C text that define a name, re-lexed (plan 28, C10).

        Parameters
        ----------
        text : str
            The text.
        name : str
            Macro name.

        Returns
        ----------
        list[MacroDefinition]
            The definitions, in order.
    """
    return [macro for macro in collect_macros(collect_directives(tokenize(text))) if macro.name == name]


def _rewritten_macro(before: str, after: str, name: str, rewritten: Callable[[list[str], list[str], MacroDefinition], bool]) -> bool:
    """
        Whether the macros named `name` of a C text kept their name, form and parameters, and each replacement list of
        the fixed text is either the original one or a rewrite that `rewritten` accepts, at least one being rewritten
        (a re-lex of the directives, plan 28 C10).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        name : str
            Macro name.
        rewritten : Callable[[list[str], list[str], MacroDefinition], bool]
            Whether a fixed body (texts of its significant tokens) is an accepted rewrite of the original body, given
            the original definition.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: list[MacroDefinition] = macros_named(before, name)
    new: list[MacroDefinition] = macros_named(after, name)
    if len(old) != len(new) or not old:
        return False
    changed: int = 0
    for first, second in zip(old, new):
        if first.parameters != second.parameters:
            return False
        body: list[str] = [token.text for token in first.code]
        fixed: list[str] = [token.text for token in second.code]
        if fixed == body:
            continue
        if not rewritten(body, fixed, first):
            return False
        changed += 1
    return changed > 0


def parenthesized_parameters(before: str, after: str, name: str, parameter: str) -> bool:
    """
        Whether the function-like macros `name` kept their name and parameters, and the fixed body is the original one
        with some uses of `parameter` wrapped in `(` `)` and nothing else changed (V-45; a re-lex of the directives,
        plan 28 C10).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        name : str
            Macro name.
        parameter : str
            Parameter whose uses may be wrapped.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    def wrapped(body: list[str], fixed: list[str], macro: MacroDefinition) -> bool:
        """
            Whether the fixed body is the original one with uses of the parameter wrapped.

            Parameters
            ----------
            body : list[str]
                Original body.
            fixed : list[str]
                Fixed body.
            macro : MacroDefinition
                The original definition.

            Returns
            ----------
            bool
                True when accepted.
        """
        if parameter not in (macro.parameters or ()):
            return False
        position: int = 0
        for text in body:
            if fixed[position:position + 1] == [text]:
                position += 1
            elif text == parameter and fixed[position:position + 3] == ["(", parameter, ")"]:
                position += 3
            else:
                return False
        return position == len(fixed)

    return _rewritten_macro(before, after, name, wrapped)


# Tokens `do_while_body` adds before a macro body.
DO_WHILE_OPENING: tuple[str, ...] = ("do", "{")

# Tokens `do_while_body` adds after a macro body (a `;` is added first when the body does not end with one).
DO_WHILE_CLOSING: tuple[str, ...] = ("}", "while", "(", "0", ")")


def do_while_body(before: str, after: str, name: str) -> bool:
    """
        Whether the macros `name` kept their name and parameters, and the fixed body is the original one wrapped in
        `do {` and `} while (0)`, with a `;` added after the last statement when it had none (V-46; a re-lex of the
        directives, plan 28 C10).

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        name : str
            Macro name.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    def wrapped(body: list[str], fixed: list[str], macro: MacroDefinition) -> bool:
        """
            Whether the fixed body is the original one in a do-while block.

            Parameters
            ----------
            body : list[str]
                Original body.
            fixed : list[str]
                Fixed body.
            macro : MacroDefinition
                The original definition.

            Returns
            ----------
            bool
                True when accepted.
        """
        return bool(body) and fixed == [*DO_WHILE_OPENING, *body, *([] if body[-1] == ";" else [";"]), *DO_WHILE_CLOSING]

    return _rewritten_macro(before, after, name, wrapped)


def alias_tokens(before: str, after: str, aliases: Mapping[str, str]) -> bool:
    """
        Whether a fix only wrote some tokens under another spelling of the same keyword (plan 28, C2:
        `alias_tokens(map)`; V-33 `__inline__` to `inline`): `replaced_tokens_only` with one allowed text per alias.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        aliases : Mapping[str, str]
            Standard spelling by original spelling.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    return replaced_tokens_only(before, after, {old: (new,) for old, new in aliases.items()})


# Value of the newline character in a decoded literal (`same_concatenated_literals`, assembly layout).
NEWLINE_VALUE: int = 10

# Values of the blanks an assembler ignores at the start of an instruction line (tab and space).
ASM_BLANK_VALUES: frozenset[int] = frozenset({9, 32})


def _concatenated_stream(text: str, asm_layout: bool) -> tuple[tuple[str, str], ...] | None:
    """
        Significant items of a C text (`code_items`), each run of adjacent string literals merged into one item: the
        encoding prefixes of its pieces and the concatenation of their decoded values (what the compiler sees after
        translation phase 6).

        Parameters
        ----------
        text : str
            The text.
        asm_layout : bool
            Whether the blanks after each newline of a merged literal are dropped (the layout of an assembly template).

        Returns
        ----------
        tuple[tuple[str, str], ...] | None
            The items, or None when a literal does not decode.
    """
    items: list[tuple[str, str]] = []
    run: list[str] = []

    def close() -> bool:
        """
            Merge the pending string pieces into one item.

            Returns
            ----------
            bool
                False when a piece does not decode.
        """
        if not run:
            return True
        prefixes: set[str] = set()
        values: list[int | str] = []
        for piece in run:
            decoded: tuple[str, tuple[int | str, ...]] | None = literal_values(piece)
            if decoded is None:
                return False
            prefixes.add(decoded[0])
            values.extend(decoded[1])
        if asm_layout:
            kept: list[int | str] = []
            for value in values:
                if not (kept and kept[-1] == NEWLINE_VALUE and value in ASM_BLANK_VALUES):
                    kept.append(value)
            values = kept
        items.append((TokenKind.STRING.value, repr((sorted(prefixes), values))))
        run.clear()
        return True

    for kind, item in code_items(tokenize(text)):
        if kind == TokenKind.STRING.value:
            run.append(item)
            continue
        if not close():
            return None
        items.append((kind, item))
    return tuple(items) if close() else None


def same_concatenated_literals(before: str, after: str, asm_layout: bool = False) -> bool:
    """
        Whether a fix only re-split adjacent string literals (plan 28, C2: `same_literal_values` on the concatenation;
        V-41 joins pieces, V-42 splits an assembly template): with each run of adjacent literals merged into its
        prefixes and concatenated decoded values, both streams are identical. `"\\x1" "F"` joined into `"\\x1F"` fails
        (one value 0x1F instead of 1 and `F`). With `asm_layout`, the tabs and spaces after a newline are dropped too,
        since an assembler ignores them at the start of an instruction (`"nop\\n" "nop"` and `"nop\\n\\t" "nop"`
        agree). The texts must differ.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Fixed text.
        asm_layout : bool
            Whether the blanks at the start of a template line are ignored.

        Returns
        ----------
        bool
            True when the proof holds.
    """
    old: tuple[tuple[str, str], ...] | None = _concatenated_stream(before, asm_layout)
    return before != after and old is not None and old == _concatenated_stream(after, asm_layout)
