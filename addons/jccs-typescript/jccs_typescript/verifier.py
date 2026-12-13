"""
    Safe-fix verifier of TypeScript (plan 27, section 5.9, TS-17). Two proofs, each with its own normalisation:

    1. Whitespace proof: the tokens that are not whitespace or newlines keep their kinds and texts (comments, JSDoc,
       directives and JSX text included: JSX text is compared with its whitespace); every `//` comment still ends at a
       line break; and the parse keeps its shape: every node keeps its kind, its significant-token span and its
       statement terminator (section 5.4). A line break added or removed where it changes automatic semicolon insertion
       (`return` then a line break then a value, `x` then a line break then `++y`) is refused.
    2. Normalised-tree proof: the syntax trees are equal after exactly this normalisation: parentheses that do not
       change the tree are dropped; string and template literals compare by cooked value (raw text for tagged
       templates, whose tag reads it); numbers by value; an ASI-inserted terminator equals an explicit `;` (or a `,`
       member separator); empty statements directly in a statement list and `;` class elements are dropped; `new X`
       equals `new X()`; `<T>x` equals `x as T`; arrow parameters compare without their parentheses; an empty `default:`
       clause that ends a `switch` is dropped (it runs nothing); `==` and `!=` equal `===` and `!==` when both operands
       are provably of one primitive type (`typeof x`, string, template, number, bigint, boolean and `null` literals);
       `module Name` equals `namespace Name` (never a string name or `global`); a quoted (`'a'`), computed string
       (`['a']`) or identifier property name compares by string value (never a computed `['constructor']` class member or
       `['__proto__']` object property, which differ from the plain name); a UTF-16 surrogate pair of a cooked
       string or template value (`\\ud83d\\ude00`) equals the code point it encodes (plan 28, TS3); JSDoc compares by
       content (lines without leading whitespace and one `*`). Other comments compare by text.

    Both require the fixed file to have no more error nodes than the original (`health`).

    JCCS gives `Verifier.same_program` only the two units, not the fixer, and applies the edits of several fixers of
    one file together: `same_program` therefore accepts a change when either proof holds, the whitespace proof first
    (it is cheaper and stricter). Each fixer of the addon declares the proof it needs in its `proof` attribute
    (`whitespace` or `tree`, `proof_of`); `TypeScriptVerifier.prove` checks one proof alone, which the fixer tests use
    to show that a fixer stays inside its own proof.

    A third proof, `comments_proof`, serves the unsafe documentation fixers, which JCCS only health-checks: the code
    tokens and directives are the same, the parse has the same shape measured by its code, `//` comments still end
    their lines and no error node is added; comments may be added, removed, moved or rewritten. The fixers run it
    themselves and propose nothing when it fails.

    A fourth proof, `bindings_proof`, serves the unsafe declaration fixers (`var_to_let`, `let_to_const`), which run it
    themselves too: every reference of the file resolves to the same binding before and after (a binding is identified
    by the position of its declaring name, counted in significant tokens), the fix creates or changes no duplicate
    block-scoped declaration (`let c` twice, `let x` next to a parameter `x`, a `var x` hoisted through a block that
    declares `let x`), and no new reference reads a block-scoped binding before its declaration (temporal dead zone).
    Without a mapping, positions are counted in significant tokens one for one (edits that swap keywords). With a
    `renames` mapping (plan 28, TS2), the renames of `rename` and `private_modifier` first align the tokens
    (`align_tokens`: each one kept or renamed, a shorthand `{x}` written `{x: y}`, declared keywords inserted); a binding
    whose declaring name is renamed must then be used under its new name only, every other use keeps its name and its
    binding, and only declaring names and references are renamed unless the fixer renames members.

    A fifth proof, `span_proof` (plan 28, TS4), serves the unsafe code fixers that rewrite one node or statement
    (`function_to_arrow`, `wrap_error`, `remove_statement`, `remove_constructor`), which run it themselves too: the text
    outside the edited span is the same, no token crosses an edge of the span, the tokens and comments before and after
    the span are the same, every node outside the span or around it keeps its kind, its significant-token extent and its
    terminator (the parse of the rest of the file is unchanged), every `//` comment still ends its line, and no error
    node is added. What the span itself now does is the fixer's own refusal list.
"""
import re
from collections.abc import Iterator, Mapping
from typing import Any

from jccs_api.frontend import Health, Verifier
from jccs_typescript.constants import LAYOUT_KINDS, PROOF_WHITESPACE, PROOFS, TEMPLATE_KINDS, TERMINATOR_COMMA, TERMINATOR_EXPLICIT, TRIVIA_KINDS
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS
from jccs_typescript.scopes import VALUE, ScopeModel, scopes


__all__ = ["TypeScriptVerifier", "align_tokens", "code_points", "dead_zone_reads", "duplicate_declarations", "empty_trailing_default", "jsdoc_content",
           "module_keyword", "operand_type", "proof_of", "property_key", "resolutions", "same_type_equality", "tree_signature", "whitespace_signature"]


# Node kinds of comments placed in the tree; they are compared as a sequence, not by their place in the tree.
COMMENT_KINDS: frozenset[str] = frozenset({"comment", "jsdoc", "directive", "triple_slash_directive"})

# Node kinds that are not top-level items for `health`.
NOT_ITEMS: frozenset[str] = COMMENT_KINDS | {"empty_statement"}

# Parent kinds whose children form a statement list (an empty statement there is dropped by the tree proof).
STATEMENT_LIST_KINDS: frozenset[str] = frozenset({"file", "block", "case", "default"})

# Expression kinds that start or continue an optional chain: parentheses around them end the chain and are kept.
CHAIN_KINDS: frozenset[str] = frozenset({"member_access", "element_access", "call", "non_null"})

# Token kinds compared by value in the tree proof.
NUMBER_KINDS: frozenset[str] = frozenset({"number", "bigint"})

# Binding kinds that a second declaration of the same name in the same scope makes a syntax error.
BLOCK_SCOPED_KINDS: frozenset[str] = frozenset({"let", "const", "using", "class"})

# Binding kinds that a `var` of the same name may redeclare in the scope it is hoisted through (Annex B allows a
# `var` named like the parameter of its `catch`).
HOISTABLE_OVER_KINDS: frozenset[str] = frozenset({"catch"})

# Primitive type of the operand kinds whose type is known without a type checker (plan 28, TS3): a comparison of two
# operands of one type is the same with `==` and `===`. An untagged template is always a string.
OPERAND_TYPES: dict[str, str] = {
    "typeof": "string", "string": "string", "template_literal": "string", "number": "number", "bigint": "bigint", "boolean": "boolean",
    "null": "null",
}

# Unary operators that keep a number literal a number (`-1`).
NUMBER_SIGNS: frozenset[str] = frozenset({"-", "+"})

# Strict forms of the loose equality operators, which the tree proof writes for a comparison of one primitive type.
STRICT_FORMS: dict[str, str] = {"==": "===", "!=": "!=="}

# Opening and closing parentheses.
PARENS: frozenset[str] = frozenset({"(", ")"})

# Terminators that are a token of the file (an explicit `;` or a `,` member separator).
TOKEN_TERMINATORS: frozenset[str] = frozenset({TERMINATOR_EXPLICIT, TERMINATOR_COMMA})

# Token kinds a rename may rewrite (plan 28, TS2): names, and private names (`#x` becomes `x`, T-52).
RENAMED_TOKEN_KINDS: frozenset[str] = frozenset({"identifier", "private_name"})

# Forms in which a rename may rewrite a name inside a comment (plan 28, TS1): a backticked mention `` `x` ``, a JSDoc
# `@param x` (with an optional `{type}` and `[`) and a `{@link x}` (`linkcode`, `linkplain`). `{name}` is the escaped name.
COMMENT_RENAME_FORMS: tuple[str, ...] = (r"`{name}`", r"(?<=@param)(\s+(?:\{{[^}}]*\}}\s*)?\[?){name}(?![\w$])",
                                         r"(?<=\{{@link)((?:code|plain)?\s+){name}(?![\w$])")

# Placeholder that stands for an old or a new name in the comments the rename proof compares.
RENAMED_PLACEHOLDER: str = "\x00"

# Tokens a rename may insert after a kept name, followed by the new name: `{x}` written `{x: y}` (shorthand property or
# destructuring element).
SHORTHAND_SEPARATOR: str = ":"


# A UTF-16 surrogate pair in a cooked value (two escapes `\uD8xx\uDCxx` cook to two lone surrogates in Python).
SURROGATE_PAIR_PATTERN: re.Pattern[str] = re.compile("[\ud800-\udbff][\udc00-\udfff]")

# Keyword of a namespace written with the old spelling (plan 28, TS3).
MODULE_KEYWORD: str = "module"

# Keyword the tree proof compares in its place.
NAMESPACE_KEYWORD: str = "namespace"

# Node kinds whose property name the tree proof compares by string value (plan 28, TS3): `'a'`, `['a']` and `a` name
# the same member, property, signature, enum member or destructured property.
KEYED_KINDS: frozenset[str] = frozenset({"method_declaration", "property_declaration", "accessor", "method_signature", "property_signature",
                                         "property_assignment", "binding_element", "enum_member"})

# Class element kinds where a computed name is not the same as a plain one for `constructor` (`['constructor']()` is a
# method, `'constructor'()` the constructor).
CLASS_MEMBER_KINDS: frozenset[str] = frozenset({"method_declaration", "property_declaration", "accessor"})

# Category of a property name compared by value in the tree proof.
PROPERTY_NAME_CATEGORY: str = "property_name"


def code_points(value: str) -> str:
    """
        A cooked string value with every UTF-16 surrogate pair joined into the code point it encodes (plan 28, TS3):
        `'\\ud83d\\ude00'` and `'\\u{1F600}'` are the same string in JavaScript. Lone surrogates stay.

        Parameters
        ----------
        value : str
            The cooked value.

        Returns
        ----------
        str
            The value with joined pairs.
    """
    if not SURROGATE_PAIR_PATTERN.search(value):
        return value
    return SURROGATE_PAIR_PATTERN.sub(lambda match: chr(0x10000 + ((ord(match.group()[0]) - 0xD800) << 10) + ord(match.group()[1]) - 0xDC00), value)


def module_keyword(node: Any) -> bool:
    """
        Whether a node is a namespace declared with the `module` keyword and an identifier name (`module Foo {}`,
        `declare module Foo.Bar {}`), which is the same declaration as `namespace Foo {}` (plan 28, TS3).

        Parameters
        ----------
        node : Any
            A TsNode.

        Returns
        ----------
        bool
            True for such a declaration.
    """
    fields: Any = node.fields
    return node.kind == "namespace_declaration" and fields.get("keyword") == MODULE_KEYWORD and not fields.get("string_name") and not fields.get("global")


def proof_of(fixer: Any) -> str:
    """
        Proof a fixer declares in its `proof` attribute (`whitespace` when it declares none or an unknown one).

        Parameters
        ----------
        fixer : Any
            The fixer (class or instance).

        Returns
        ----------
        str
            `whitespace` or `tree`.
    """
    proof: Any = getattr(fixer, "proof", PROOF_WHITESPACE)
    return proof if proof in PROOFS else PROOF_WHITESPACE


def jsdoc_content(text: str) -> tuple[str, ...]:
    """
        Content of a JSDoc block: its lines without the delimiters, leading whitespace and one `*`, stripped, with the
        empty first and last lines dropped (`/** a */` and the multi-line form of `a` are equal).

        Parameters
        ----------
        text : str
            The JSDoc token text.

        Returns
        ----------
        tuple[str, ...]
            The lines.
    """
    body: str = text[3:-2] if text.startswith("/**") and text.endswith("*/") and len(text) >= 5 else text
    lines: list[str] = []
    for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped: str = line.strip()
        if stripped.startswith("*"):
            stripped = stripped[1:].strip()
        lines.append(stripped)
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return tuple(lines)


def _comments(unit: Any, normalise_jsdoc: bool) -> tuple[tuple[str, Any], ...]:
    """
        Comment, JSDoc, directive and hashbang tokens of a unit, in order.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.
        normalise_jsdoc : bool
            Compare JSDoc by content (tree proof) instead of by text.

        Returns
        ----------
        tuple[tuple[str, Any], ...]
            (kind, text or content) of each.
    """
    found: list[tuple[str, Any]] = []
    for token in unit.tokens:
        if token.kind == "jsdoc" and normalise_jsdoc:
            found.append(("jsdoc", jsdoc_content(token.text)))
        elif token.kind in ("comment", "jsdoc", "directive", "hashbang"):
            found.append((token.kind, token.text))
    return tuple(found)


def _line_comment_problem(unit: Any) -> str | None:
    """
        Whether every `//` comment or directive still ends at a line break (or at the end of the file).

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        str | None
            None when they do, else the reason.
    """
    tokens: Any = unit.tokens
    for index, token in enumerate(tokens):
        if token.kind in ("comment", "directive", "hashbang") and (token.text.startswith("//") or token.kind == "hashbang"):
            following: Any = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and following.kind != "newline":
                return f"the // comment at line {token.line} no longer ends its line"
    return None


def _shape(unit: Any) -> tuple[tuple[str, int, int, str], ...]:
    """
        Shape of the parse: (kind, first and last significant-token ordinals, terminator) of every node that is not a
        comment, in walk order.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[tuple[str, int, int, str], ...]
            The shape.
    """
    ordinals: dict[int, int] = {}
    position: int = 0
    for token in unit.tokens:
        if token.is_significant:
            ordinals[token.index] = position
            position += 1
    shape: list[tuple[str, int, int, str]] = []
    for node in unit.tree.walk():
        if node.kind in COMMENT_KINDS:
            continue
        first: Any = node.first
        last: Any = node.last
        start: int = ordinals.get(first.index, -1) if first is not None else -1
        end: int = ordinals.get(last.index, -1) if last is not None else -1
        shape.append((node.kind, start, end, str(node.fields.get("terminator", ""))))
    return tuple(shape)


def _code_tokens(unit: Any) -> tuple[tuple[str, str], ...]:
    """
        Tokens that a comment-only change keeps: every token but whitespace, newlines, comments and JSDoc (directives
        and the hashbang are kept: tools read them).

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (kind, text) of each.
    """
    return tuple((token.kind, token.text) for token in unit.tokens if token.kind not in TRIVIA_KINDS)


def _code_shape(unit: Any) -> tuple[tuple[str, int, int, str], ...]:
    """
        Shape of the parse that comments do not change: (kind, ordinals of the first and last significant tokens inside
        the node, terminator) of every node that is not a comment, in walk order. Unlike `_shape`, a node that starts or
        ends with a comment (the file) is measured by its code.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[tuple[str, int, int, str], ...]
            The shape.
    """
    tokens: Any = unit.tokens
    following: list[int] = [-1] * (len(tokens) + 1)
    preceding: list[int] = [-1] * len(tokens)
    ordinal: int = 0
    for index, token in enumerate(tokens):
        if token.is_significant:
            ordinal += 1
        preceding[index] = ordinal - 1
    for index in range(len(tokens) - 1, -1, -1):
        following[index] = ordinal - 1 if tokens[index].is_significant else following[index + 1]
        if tokens[index].is_significant:
            ordinal -= 1
    shape: list[tuple[str, int, int, str]] = []
    for node in unit.tree.walk():
        if node.kind in COMMENT_KINDS:
            continue
        first: Any = node.first
        last: Any = node.last
        start: int = following[first.index] if first is not None else -1
        end: int = preceding[last.index] if last is not None else -1
        shape.append((node.kind, start, end, str(node.fields.get("terminator", ""))))
    return tuple(shape)


def whitespace_signature(unit: Any) -> tuple[Any, ...]:
    """
        What the whitespace proof compares: the non-layout tokens (kind, text) and the shape of the parse.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[Any, ...]
            (tokens, shape).
    """
    tokens: tuple[tuple[str, str], ...] = tuple((token.kind, token.text) for token in unit.tokens if token.kind not in LAYOUT_KINDS)
    return tokens, _shape(unit)


def _token_value(token: Any, raw: bool) -> tuple[str, Any]:
    """
        Normalised form of a significant token for the tree proof.

        Parameters
        ----------
        token : Any
            The token.
        raw : bool
            Compare template parts by text (inside a tagged template).

        Returns
        ----------
        tuple[str, Any]
            (category, value).
    """
    kind: str = token.kind
    if kind == "string":
        value: Any = token.value
        return "string", code_points(value) if isinstance(value, str) else value
    if kind in TEMPLATE_KINDS:
        return (kind, token.text) if raw else (kind, code_points(token.value))
    if kind in NUMBER_KINDS:
        value = token.value
        return (kind, token.text) if value is None else (kind, repr(value))
    return kind, token.text


def _terminator_offsets(unit: Any) -> frozenset[int]:
    """
        Offsets of the terminator tokens of the file (explicit `;` and `,` member separators recorded by the parser).

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        frozenset[int]
            The offsets.
    """
    found: set[int] = set()
    for node in unit.tree.walk():
        fields: Any = node.fields
        if fields and fields.get("terminator") in TOKEN_TERMINATORS and isinstance(fields.get("terminator_offset"), int):
            found.add(fields["terminator_offset"])
    return frozenset(found)


def _bare(node: Any) -> Any:
    """
        A node without the parentheses around it.

        Parameters
        ----------
        node : Any
            A TsNode (or anything else).

        Returns
        ----------
        Any
            The innermost node.
    """
    while hasattr(node, "kind") and node.kind == "parenthesized":
        inner: list[Any] = [child for child in node.children if child.kind not in COMMENT_KINDS]
        if len(inner) != 1:
            return node
        node = inner[0]
    return node


def operand_type(node: Any) -> str | None:
    """
        Primitive type of an operand when its kind proves it (plan 28, TS3): `typeof x`, string, template, number,
        bigint, boolean and `null` literals, and a signed number literal.

        Parameters
        ----------
        node : Any
            The operand (a TsNode).

        Returns
        ----------
        str | None
            The type, or None when it is not known.
    """
    node = _bare(node)
    if not hasattr(node, "kind"):
        return None
    if node.kind == "unary" and node.fields.get("operator") in NUMBER_SIGNS:
        argument: Any = _bare(node.fields.get("argument"))
        return "number" if hasattr(argument, "kind") and argument.kind == "number" else None
    return OPERAND_TYPES.get(node.kind)


def same_type_equality(node: Any) -> bool:
    """
        Whether a node is a loose equality (`==`, `!=`) of two operands of one primitive type, which `===` and `!==`
        compute the same way (no conversion happens between values of one type).

        Parameters
        ----------
        node : Any
            A TsNode.

        Returns
        ----------
        bool
            True when the loose operator can be written strict.
    """
    if node.kind != "binary" or node.fields.get("operator") not in STRICT_FORMS:
        return False
    left: str | None = operand_type(node.fields.get("left"))
    return left is not None and left == operand_type(node.fields.get("right"))


def _statements(clause: Any) -> list[Any]:
    """
        Statements of a `case` or `default` clause, without its test, comments and empty statements.

        Parameters
        ----------
        clause : Any
            The clause.

        Returns
        ----------
        list[Any]
            The statements.
    """
    test: Any = clause.fields.get("test")
    return [child for child in clause.children if child is not test and child.kind not in COMMENT_KINDS and child.kind != "empty_statement"]


def empty_trailing_default(switch: Any) -> Any:
    """
        The `default` clause that ends a `switch` and holds no statement (comments and empty statements aside), which
        runs nothing: the tree proof drops it (plan 28, TS3).

        Parameters
        ----------
        switch : Any
            A `switch` node.

        Returns
        ----------
        Any
            The clause, or None.
    """
    clauses: list[Any] = [child for child in switch.children if child.kind in ("case", "default")]
    if clauses and clauses[-1].kind == "default" and not _statements(clauses[-1]) and clauses[-1].first is not None:
        return clauses[-1]
    return None


def property_key(node: Any) -> tuple[Any, str, bool] | None:
    """
        Property name of a member, property, signature, enum member or destructured property that the tree proof
        compares by string value (plan 28, TS3): an identifier or keyword (escapes decoded), a string literal, or a
        computed string literal (`['a']`). Kept as written (None): number, private and other computed names, shorthand
        properties, a computed `['constructor']` class member (a method, while `constructor` is the constructor) and a
        computed `['__proto__']` property of an object literal (an own property, while `__proto__: x` sets the
        prototype).

        Parameters
        ----------
        node : Any
            A TsNode.

        Returns
        ----------
        tuple[Any, str, bool] | None
            (key node, string value, computed), or None.
    """
    if node.kind not in KEYED_KINDS:
        return None
    fields: Any = node.fields
    if fields.get("shorthand") or fields.get("private_name"):
        return None
    computed: bool = bool(fields.get("computed_name") or fields.get("computed"))
    key: Any = fields.get("property") if node.kind == "binding_element" else \
        next((child for child in node.children if child.kind not in COMMENT_KINDS and child.kind != "decorator"), None)
    if key is None or not hasattr(key, "kind") or key.first is None or key.first is not key.last:
        return None
    token: Any = key.first
    if key.kind == "string" and token.kind == "string" and isinstance(token.value, str):
        value: str = code_points(token.value)
    elif key.kind == "identifier" and not computed and token.kind in ("identifier", "keyword"):
        value = token.name
    else:
        return None
    if computed and ((value == "constructor" and node.kind in CLASS_MEMBER_KINDS) or (value == "__proto__" and node.kind == "property_assignment")):
        return None
    return key, value, computed


def _brackets_around(tokens: Any, index: int) -> frozenset[int]:
    """
        Indexes of the significant tokens right before and right after a token (the `[` and `]` of a computed name).

        Parameters
        ----------
        tokens : Any
            Every token of the unit.
        index : int
            Index of the token.

        Returns
        ----------
        frozenset[int]
            The two indexes (those found).
    """
    found: set[int] = set()
    before: int = index - 1
    while before >= 0 and not tokens[before].is_significant:
        before -= 1
    after: int = index + 1
    while after < len(tokens) and not tokens[after].is_significant:
        after += 1
    found.update(position for position in (before, after) if 0 <= position < len(tokens))
    return frozenset(found)


class _TreeWriter:
    """
        Internal: writes the normalised form of a syntax tree as a flat list of items (node openings, tokens, closings).

        Attributes
        ----------
        tokens : Any
            Every token of the unit.
        terminators : frozenset[int]
            Offsets of the terminator tokens (dropped).
        items : list[Any]
            The output.
    """

    def __init__(self, unit: Any) -> None:
        """
            Prepare the writer of a unit.

            Parameters
            ----------
            unit : Any
                A TypeScriptUnit.

            Returns
            ----------
            None
                Nothing.
        """
        self.tokens: Any = unit.tokens
        self.terminators: frozenset[int] = _terminator_offsets(unit)
        self.items: list[Any] = []

    def _children(self, node: Any) -> list[Any]:
        """
            Children of a node that the proof compares (comments and dropped empty statements removed), by position.

            Parameters
            ----------
            node : Any
                The node.

            Returns
            ----------
            list[Any]
                The children.
        """
        kept: list[Any] = []
        dropped: Any = empty_trailing_default(node) if node.kind == "switch" else None
        for child in node.children:
            if child.kind in COMMENT_KINDS or child.first is None or child is dropped:
                continue
            if child.kind == "semicolon_element" or (child.kind == "empty_statement" and node.kind in STATEMENT_LIST_KINDS):
                continue
            kept.append(child)
        kept.sort(key=lambda item: item.first.index)
        return kept

    @staticmethod
    def _transparent(node: Any) -> Any:
        """
            The child a parenthesised node stands for when its parentheses do not change the tree, else None. Kept:
            parentheses around an optional chain (they end it) and around a string statement (not a directive then).

            Parameters
            ----------
            node : Any
                The node.

            Returns
            ----------
            Any
                The inner node, or None.
        """
        if node.kind not in ("parenthesized", "parenthesized_type"):
            return None
        inner: list[Any] = [child for child in node.children if child.kind not in COMMENT_KINDS]
        if len(inner) != 1:
            return None
        child: Any = inner[0]
        if node.kind == "parenthesized" and child.kind in CHAIN_KINDS:
            current: Any = child
            while current is not None and current.kind in CHAIN_KINDS:
                if current.fields.get("optional"):
                    return None
                current = current.fields.get("object") or current.fields.get("callee") or current.fields.get("expression")
                if current is not None and not hasattr(current, "kind"):
                    current = None
        parent: Any = node.parent
        if child.kind == "string" and parent is not None and parent.kind == "expression_statement":
            return None
        return child

    def write(self, root: Any) -> list[Any]:
        """
            Normalised form of a tree. Iterative (explicit stack), so deep trees are safe.

            Parameters
            ----------
            root : Any
                The `file` node.

            Returns
            ----------
            list[Any]
                The items.
        """
        stack: list[Any] = [("node", root, False)]
        tokens: Any = self.tokens
        items: list[Any] = self.items
        while stack:
            entry: Any = stack.pop()
            if entry[0] == "close":
                items.append(")")
                continue
            if entry[0] == "token":
                items.append(entry[1])
                continue
            node: Any = entry[1]
            raw: bool = entry[2]
            inner: Any = self._transparent(node)
            while inner is not None:
                node = inner
                inner = self._transparent(node)
            if node.first is None:
                items.append(("(", node.kind))
                items.append(")")
                continue
            kind: str = node.kind
            raw = raw or kind == "tagged_template"
            children: list[Any] = self._children(node)
            skipped: Any = empty_trailing_default(node) if kind == "switch" else None
            strict: bool = same_type_equality(node)
            renamed_keyword: bool = module_keyword(node)
            if kind == "type_assertion" and node.fields.get("style") == "angle":
                kind = "as_expression"
                children = [child for child in (node.fields.get("expression"), node.fields.get("type")) if child is not None and hasattr(child, "kind")]
                own_skip: frozenset[str] = frozenset({"<", ">"})
            elif kind == "as_expression":
                own_skip = frozenset({"as"})
            elif kind in ("new_expression", "arrow_function"):
                own_skip = PARENS
            else:
                own_skip = frozenset()
            keyed: tuple[Any, str, bool] | None = property_key(node)
            brackets: frozenset[int] = frozenset()
            if keyed is not None and keyed[2]:
                brackets = _brackets_around(tokens, keyed[0].first.index)
            items.append(("(", kind))
            pending: list[Any] = [("close",)]
            position: int = node.first.index
            end: int = node.last.index if node.last is not None else position
            sequence: list[Any] = []
            covered: list[tuple[int, int]] = [(child.first.index, child.last.index if child.last is not None else child.first.index) for child in children]
            if kind == "as_expression" and node.kind == "type_assertion":
                for child in children:
                    sequence.append(("node", child, raw))
                for index in range(position, end + 1):
                    token: Any = tokens[index]
                    if token.is_significant and not any(start <= index <= stop for start, stop in covered) and token.text not in own_skip \
                            and token.text not in ("<", ">") and token.offset not in self.terminators:
                        sequence.append(("token", _token_value(token, raw)))
            else:
                child_index: int = 0
                index = position
                while index <= end:
                    if child_index < len(children) and children[child_index].first.index <= index:
                        child: Any = children[child_index]
                        child_index += 1
                        stop: int = covered[child_index - 1][1]
                        if stop < index:
                            continue
                        if keyed is not None and child is keyed[0]:
                            sequence.append(("token", (PROPERTY_NAME_CATEGORY, keyed[1])))
                        else:
                            sequence.append(("node", child, raw))
                        index = stop + 1
                        continue
                    if skipped is not None and skipped.first.index <= index:
                        index = (skipped.last.index if skipped.last is not None else skipped.first.index) + 1
                        skipped = None
                        continue
                    token = tokens[index]
                    if index in brackets and token.text in ("[", "]"):
                        index += 1
                        continue
                    if token.is_significant and token.offset not in self.terminators and not (own_skip and token.text in own_skip):
                        value: tuple[str, Any] = _token_value(token, raw)
                        if strict and token.text in STRICT_FORMS:
                            value = (value[0], STRICT_FORMS[token.text])
                        elif renamed_keyword and token.text == MODULE_KEYWORD:
                            value = (value[0], NAMESPACE_KEYWORD)
                        sequence.append(("token", value))
                    index += 1
                while child_index < len(children):
                    sequence.append(("node", children[child_index], raw))
                    child_index += 1
            if kind == "as_expression" and node.kind == "as_expression":
                sequence = [item for item in sequence if item[0] == "node"] + [item for item in sequence if item[0] == "token"]
            pending.extend(reversed(sequence))
            stack.extend(pending)
        return items


def tree_signature(unit: Any) -> tuple[Any, ...]:
    """
        What the normalised-tree proof compares: the normalised tree and the comments (JSDoc by content).

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[Any, ...]
            (tree items, comments).
    """
    return tuple(_TreeWriter(unit).write(unit.tree)), _comments(unit, True)


def _ordinals(unit: Any) -> dict[int, int]:
    """
        Ordinal of every significant token among the significant tokens of a unit, by token index.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        dict[int, int]
            {token index: ordinal}.
    """
    ordinals: dict[int, int] = {}
    position: int = 0
    for token in unit.tokens:
        if token.is_significant:
            ordinals[token.index] = position
            position += 1
    return ordinals


def _place(node: Any, ordinals: dict[int, int]) -> int:
    """
        Position of a node, as the ordinal of its first significant token (-1 without one).

        Parameters
        ----------
        node : Any
            A TsNode.
        ordinals : dict[int, int]
            Ordinals of the unit (`_ordinals`).

        Returns
        ----------
        int
            The ordinal.
    """
    first: Any = node.first
    return ordinals.get(first.index, -1) if first is not None else -1


def _in_nested_function(node: Any, boundary: Any) -> bool:
    """
        Whether a node sits in a function (or a class body) nested inside a boundary node.

        Parameters
        ----------
        node : Any
            The node.
        boundary : Any
            The enclosing node where the search stops.

        Returns
        ----------
        bool
            True when a function-like or class node lies between them.
    """
    current: Any = node.parent
    while current is not None and current is not boundary:
        if current.kind in FUNCTION_LIKE_KINDS or current.kind in ("class_declaration", "class_expression"):
            return True
        current = current.parent
    return False


def resolutions(unit: Any) -> tuple[tuple[str, int, int], ...]:
    """
        Where every reference of a unit resolves: (name, position of the reference, position of the declaring name of
        its binding, or -1 for a global), positions counted in significant tokens, in walk order.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        tuple[tuple[str, int, int], ...]
            The resolutions.
    """
    model: ScopeModel = scopes(unit)
    ordinals: dict[int, int] = _ordinals(unit)
    result: list[tuple[str, int, int]] = []
    for reference in model.all_references:
        binding: Any = reference.binding
        result.append((reference.name, _place(reference.node, ordinals), _place(binding.node, ordinals) if binding is not None else -1))
    return tuple(result)


def duplicate_declarations(unit: Any) -> dict[tuple[Any, ...], str]:
    """
        The duplicate block-scoped declarations of a unit: a `let`, `const`, `using` or class declared in a scope that
        declares the same value name again (a parameter, a `var`, a function, another `let`), and a `var` hoisted
        through a scope that declares the name with `let`, `const`, `using` or `class`. Each is keyed by the name and
        the kinds and positions (in significant tokens) of the declarations involved, so that a fix that changes one of
        them makes a new key.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        dict[tuple[Any, ...], str]
            {key: reason}.
    """
    model: ScopeModel = scopes(unit)
    ordinals: dict[int, int] = _ordinals(unit)
    found: dict[tuple[Any, ...], str] = {}
    for scope in model.scopes:
        for name, bindings in scope.bindings.items():
            values: list[Any] = [binding for binding in bindings if binding.meaning & VALUE]
            if len(values) > 1 and any(binding.kind in BLOCK_SCOPED_KINDS for binding in values):
                key: tuple[Any, ...] = (name, tuple((binding.kind, _place(binding.node, ordinals)) for binding in values))
                found[key] = f"'{name}' is declared twice in one scope (line {values[1].node.line})"
    for binding in model.bindings:
        if binding.kind != "var":
            continue
        for declaration in binding.declarations:
            current: Any = model.scope_of(declaration)
            while current is not None and current is not binding.scope:
                other: Any = current.own(binding.name, VALUE)
                if other is not None and other is not binding and other.kind not in HOISTABLE_OVER_KINDS:
                    key = (binding.name, (("var", _place(declaration, ordinals)), (other.kind, _place(other.node, ordinals))))
                    found[key] = f"var '{binding.name}' at line {declaration.line} is hoisted through a {other.kind} declaration of the same name"
                current = current.parent
    return found


def dead_zone_reads(unit: Any) -> frozenset[tuple[str, int]]:
    """
        References that use a `let`, `const`, `using` or class binding before its declaration, outside a function or
        class nested in its scope (a temporal-dead-zone error when the code runs): (name, position in significant
        tokens). Type positions are not counted.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        frozenset[tuple[str, int]]
            The early references.
    """
    model: ScopeModel = scopes(unit)
    ordinals: dict[int, int] = _ordinals(unit)
    found: set[tuple[str, int]] = set()
    for binding in model.bindings:
        if binding.kind not in BLOCK_SCOPED_KINDS or binding.ambient:
            continue
        end: int = binding.declaration.end_offset if binding.kind != "class" else binding.node.start_offset
        for reference in binding.references:
            if reference.in_type or reference.node.start_offset >= end:
                continue
            boundary: Any = binding.declaration if reference.node.start_offset >= binding.declaration.start_offset else binding.scope.node
            if not _in_nested_function(reference.node, boundary):
                found.add((reference.name, _place(reference.node, ordinals)))
    return frozenset(found)


def _canonical_comment(text: str, renames: Mapping[str, str]) -> str:
    """
        A comment with every old and new name of a rename written in COMMENT_RENAME_FORMS replaced by
        RENAMED_PLACEHOLDER.

        Parameters
        ----------
        text : str
            The comment.
        renames : Mapping[str, str]
            Old name -> new name.

        Returns
        ----------
        str
            The canonical text.
    """
    names: str = "|".join(re.escape(name) for name in sorted({*renames, *renames.values()}, key=len, reverse=True) if name)
    if not names:
        return text
    result: str = text
    for form in COMMENT_RENAME_FORMS:
        pattern: re.Pattern[str] = re.compile(form.format(name=f"(?:{names})"))
        result = pattern.sub(lambda match: (match.group(1) if match.groups() else "") + RENAMED_PLACEHOLDER, result)
    return result


def renamed_comments_problem(before: Any, after: Any, renames: Mapping[str, str]) -> str | None:
    """
        The comment part of the rename proof (plan 28, TS2): the comments of the two units, in order, are the same
        once the names of the rename written as a backticked mention, a `@param` name or a `{@link}` target are
        replaced by one placeholder; any other change of a comment fails.

        Parameters
        ----------
        before : Any
            Unit before the fix.
        after : Any
            Unit after the fix.
        renames : Mapping[str, str]
            Old name -> new name.

        Returns
        ----------
        str | None
            None when the comments differ only by the rename, else the reason.
    """
    old: list[Any] = [token for token in before.tokens if token.kind in ("comment", "jsdoc")]
    new: list[Any] = [token for token in after.tokens if token.kind in ("comment", "jsdoc")]
    if len(old) != len(new):
        return f"the number of comments changed from {len(old)} to {len(new)}"
    for first, second in zip(old, new):
        if first.text != second.text and _canonical_comment(first.text, renames) != _canonical_comment(second.text, renames):
            return f"the comment at line {first.line} changed other than by the rename"
    return None


def align_tokens(before: Any, after: Any, renames: Mapping[str, str], inserted: frozenset[str] = frozenset()) -> tuple[dict[int, int], frozenset[int]] | str:
    """
        Align the significant tokens of two units across a rename (plan 28, TS2): a token is kept (same kind and text)
        or renamed (a name whose text `renames` maps to the text after, or a quoted string of such a name: the key of
        `Enum['x']`); a kept name followed by `:` and its new name
        is a shorthand written out (`{x}` becomes `{x: y}`); a token whose text is in `inserted` may be added. Nothing
        else may change.

        Parameters
        ----------
        before : Any
            Unit before the fix.
        after : Any
            Unit after the fix.
        renames : Mapping[str, str]
            Old name -> new name.
        inserted : frozenset[str]
            Texts of the tokens the fix may add (`private` for T-52).

        Returns
        ----------
        tuple[dict[int, int], frozenset[int]] | str
            ({ordinal before: ordinal after}, ordinals before of the shorthands written out), or the reason the tokens
            do not align.
    """
    old: list[Any] = [token for token in before.tokens if token.is_significant]
    new: list[Any] = [token for token in after.tokens if token.is_significant]
    mapping: dict[int, int] = {}
    expanded: set[int] = set()
    index: int = 0
    other: int = 0
    while index < len(old) or other < len(new):
        first: Any = old[index] if index < len(old) else None
        second: Any = new[other] if other < len(new) else None
        if first is not None and second is not None and (first.kind, first.text) == (second.kind, second.text):
            mapping[index] = other
            index, other = index + 1, other + 1
        elif first is not None and second is not None and first.kind in RENAMED_TOKEN_KINDS and second.kind == "identifier" \
                and renames.get(first.text) == second.text:
            mapping[index] = other
            index, other = index + 1, other + 1
        elif first is not None and second is not None and first.kind == second.kind == "string" and len(first.text) > 1 and first.text[0] in "'\"" \
                and first.text[-1] == first.text[0] and renames.get(first.text[1:-1]) is not None \
                and second.text == first.text[0] + renames[first.text[1:-1]] + first.text[0]:
            mapping[index] = other
            index, other = index + 1, other + 1
        elif second is not None and second.text == SHORTHAND_SEPARATOR and index > 0 and other > 0 and other + 1 < len(new) \
                and old[index - 1].text in renames and new[other - 1].text == old[index - 1].text and new[other + 1].text == renames[old[index - 1].text] \
                and index - 1 not in expanded:
            expanded.add(index - 1)
            other += 2
        elif second is not None and second.text in inserted:
            other += 1
        elif first is None:
            return f"token {other + 1} {second.text!r} was added"
        else:
            return f"token {index + 1} changed from {first.text!r} to {second.text if second is not None else 'the end of the file'!r}"
    return mapping, frozenset(expanded)


def _renamed_places(unit: Any) -> frozenset[int]:
    """
        Ordinals of the significant tokens a rename of bindings may rewrite: the declaring names of the bindings and
        the names inside the reference nodes (a JSX element's opening and closing tags, a qualified type head, the name
        of a `typeof` query).

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.

        Returns
        ----------
        frozenset[int]
            The ordinals.
    """
    model: ScopeModel = scopes(unit)
    ordinals: dict[int, int] = _ordinals(unit)
    places: set[int] = set()
    spans: list[tuple[str, Any]] = [(binding.name, binding.node) for binding in model.bindings]
    spans.extend((reference.name, reference.node) for reference in model.all_references)
    for name, node in spans:
        first: Any = node.first
        last: Any = node.last
        if first is None or last is None:
            continue
        for token in unit.tokens[first.index:last.index + 1]:
            if token.is_significant and token.text == name and token.kind in RENAMED_TOKEN_KINDS:
                places.add(ordinals[token.index])
    return frozenset(places)


def _span_parts(unit: Any, start: int, end: int) -> tuple[Any, ...] | None:
    """
        The tokens of a unit around a span: (kind, text) of the non-layout tokens before it and after it, and the
        ordinals of the first significant token of the span and of the first one after it. None when a token other
        than whitespace or a line break crosses an edge of the span.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.
        start : int
            Start offset of the span.
        end : int
            End offset of the span (exclusive).

        Returns
        ----------
        tuple[Any, ...] | None
            (tokens before, tokens after, first ordinal inside, first ordinal after), or None.
    """
    prefix: list[tuple[str, str]] = []
    suffix: list[tuple[str, str]] = []
    first_inside: int = 0
    first_after: int = 0
    ordinal: int = 0
    for token in unit.tokens:
        significant: bool = token.is_significant
        layout: bool = token.kind in LAYOUT_KINDS
        if token.end_offset <= start and not (token.offset == token.end_offset == start):
            if not layout:
                prefix.append((token.kind, token.text))
            first_inside = first_after = ordinal + (1 if significant else 0)
        elif token.offset >= end:
            if not layout:
                suffix.append((token.kind, token.text))
        elif token.offset >= start and token.end_offset <= end:
            if significant:
                first_after = ordinal + 1
        elif not layout:
            return None
        if significant:
            ordinal += 1
    return tuple(prefix), tuple(suffix), first_inside, first_after


def _span_shape(unit: Any, first_inside: int, first_after: int) -> tuple[Any, ...]:
    """
        Shape of the parse outside a span: (kind, place of the first and last significant tokens, terminator) of every
        node that is not a comment and not wholly inside the span, in walk order. A place is counted from the start of
        the file before the span, from the end of the span after it, and is `in` inside it.

        Parameters
        ----------
        unit : Any
            A TypeScriptUnit.
        first_inside : int
            Ordinal of the first significant token of the span.
        first_after : int
            Ordinal of the first significant token after the span.

        Returns
        ----------
        tuple[Any, ...]
            The shape.
    """
    ordinals: dict[int, int] = _ordinals(unit)

    def place(ordinal: int) -> tuple[str, int]:
        """
            Place of a significant token relative to the span.

            Parameters
            ----------
            ordinal : int
                Its ordinal.

            Returns
            ----------
            tuple[str, int]
                (`before`, ordinal), (`after`, distance from the span end) or (`in`, 0).
        """
        if ordinal < first_inside:
            return "before", ordinal
        if ordinal >= first_after:
            return "after", ordinal - first_after
        return "in", 0

    shape: list[tuple[Any, ...]] = []
    for node in unit.tree.walk():
        if node.kind in COMMENT_KINDS or node.first is None:
            continue
        first: int = ordinals.get(node.first.index, -1)
        last: int = ordinals.get(node.last.index, first) if node.last is not None else first
        if first < 0 or (first_inside <= first and last < first_after):
            continue
        shape.append((node.kind, place(first), place(last), str(node.fields.get("terminator", ""))))
    return tuple(shape)


class TypeScriptVerifier(Verifier):
    """
        Safe-fix verification of TypeScript (plan 27, section 5.9): the whitespace proof or the normalised-tree proof,
        and no new error node.
        (Verifier)
    """

    def _health_problem(self, before: Any, after: Any) -> str | None:
        """
            Whether the fixed unit has more error nodes than the original.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when healthy, else the reason.
        """
        old: Health = self.health(before)
        new: Health = self.health(after)
        if new.errors > old.errors:
            return f"parse errors went from {old.errors} to {new.errors}"
        return None

    def whitespace_proof(self, before: Any, after: Any) -> str | None:
        """
            The whitespace proof alone (section 5.9, proof 1).

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when it holds, else the reason.
        """
        old_tokens, old_shape = whitespace_signature(before)
        new_tokens, new_shape = whitespace_signature(after)
        if old_tokens != new_tokens:
            for position, (first, second) in enumerate(zip(old_tokens, new_tokens)):
                if first != second:
                    if first[0] == "jsx_text" or second[0] == "jsx_text":
                        return f"JSX text changed from {first[1]!r} to {second[1]!r}"
                    return f"token {position + 1} changed from {first[1]!r} to {second[1]!r}"
            return f"the number of tokens changed from {len(old_tokens)} to {len(new_tokens)}"
        reason: str | None = _line_comment_problem(after)
        if reason is not None:
            return reason
        if old_shape != new_shape:
            for first_node, second_node in zip(old_shape, new_shape):
                if first_node != second_node:
                    if first_node[3] != second_node[3]:
                        return f"the terminator of a {first_node[0]} changed from {first_node[3]} to {second_node[3]} (semicolon insertion)"
                    if first_node[0] == second_node[0]:
                        return f"a line break changed the extent of a {first_node[0]} (semicolon insertion or a restricted production)"
                    return f"a line break changed the parse: {first_node[0]} became {second_node[0]}"
            return "a line break changed the parse"
        return None

    def tree_proof(self, before: Any, after: Any) -> str | None:
        """
            The normalised-tree proof alone (section 5.9, proof 2).

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when it holds, else the reason.
        """
        try:
            old_tree, old_comments = tree_signature(before)
            new_tree, new_comments = tree_signature(after)
        except (IndexError, AttributeError, RecursionError) as error:
            return f"the syntax tree cannot be compared: {type(error).__name__}"
        if old_tree != new_tree:
            for first, second in zip(old_tree, new_tree):
                if first != second:
                    return f"the syntax tree changed: {first!r} became {second!r}"
            return "the syntax tree changed"
        if old_comments != new_comments:
            return "a comment changed"
        return _line_comment_problem(after)

    def comments_proof(self, before: Any, after: Any) -> str | None:
        """
            Proof of a change of comments only, which the unsafe documentation fixers run themselves before they
            propose an edit (JCCS only checks the health of an unsafe fix): the tokens the parser reads, the comment
            directives and the hashbang keep their kinds and texts, the parse keeps its shape (every node keeps its
            kind, its significant-token span and its terminator), every `//` comment still ends its line, and no error
            node is added. Comments and JSDoc may be added, removed, moved or rewritten.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when only comments changed, else the reason.
        """
        if before.source.text == after.source.text:
            return None
        reason: str | None = self._health_problem(before, after)
        if reason is not None:
            return reason
        old_code: tuple[tuple[str, str], ...] = _code_tokens(before)
        new_code: tuple[tuple[str, str], ...] = _code_tokens(after)
        if old_code != new_code:
            for position, (first, second) in enumerate(zip(old_code, new_code)):
                if first != second:
                    return f"code token {position + 1} changed from {first[1]!r} to {second[1]!r}"
            return f"the number of code tokens changed from {len(old_code)} to {len(new_code)}"
        reason = _line_comment_problem(after)
        if reason is not None:
            return reason
        if _code_shape(before) != _code_shape(after):
            return "the parse changed"
        return None

    def bindings_proof(self, before: Any, after: Any, renames: Mapping[str, str] | None = None, inserted: frozenset[str] = frozenset(),
                       members: bool = False) -> str | None:
        """
            Proof that a change of declarations keeps every name bound as it was, which the unsafe declaration and
            rename fixers run themselves before they propose an edit: no error node is added, every reference resolves
            to the same binding before and after (bindings identified by the position of their declaring name in
            significant tokens), the fix creates or changes no duplicate block-scoped declaration (a duplicate the file
            already had and the fix leaves alone does not count), and no reference reads a block-scoped binding before
            its declaration that did not before. What a `let` changes that the bindings do not show (a closure in a
            loop, a value kept from one iteration to the next) is the fixer's own refusal.

            Without `renames`, positions are compared one for one: the proof holds for edits that keep the number of
            significant tokens (a keyword replaced by another, `var_to_let`). With `renames` (plan 28, TS2), the tokens
            are aligned first (`align_tokens`): each one is kept or renamed by the mapping, a shorthand `{x}` may be
            written `{x: y}`, and the tokens of `inserted` may be added; a binding is renamed when its declaring name
            is, and then every reference to it must use the new name and still resolve to it, while every other
            reference keeps its name and its binding (a new name that captures or is captured fails), and the comments
            change only where a renamed name is written as `` `x` ``, `@param x` or `{@link x}`. Unless `members`,
            only declaring names and references may be renamed; a member rename (`this.x`, `Enum.x`) passes `members`
            and proves its own accesses.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.
            renames : Mapping[str, str] | None
                Old name -> new name; None: no rename, positions compared one for one.
            inserted : frozenset[str]
                Texts of tokens the fix may add (with `renames` only).
            members : bool
                Whether tokens other than declaring names and references may be renamed (member names).

            Returns
            ----------
            str | None
                None when the bindings are kept, else the reason.
        """
        if before.source.text == after.source.text:
            return None
        reason: str | None = self._health_problem(before, after)
        if reason is not None:
            return reason
        old: tuple[tuple[str, int, int], ...] = resolutions(before)
        new: tuple[tuple[str, int, int], ...] = resolutions(after)
        if renames is None:
            if len(old) != len(new):
                return f"the number of references changed from {len(old)} to {len(new)}"
            for first, second in zip(old, new):
                if first != second:
                    return f"the reference to '{first[0]}' no longer resolves to the same declaration"
            mapping: dict[int, int] = {}
            expanded: frozenset[int] = frozenset()
        else:
            aligned: tuple[dict[int, int], frozenset[int]] | str = align_tokens(before, after, renames, inserted)
            if isinstance(aligned, str):
                return aligned
            mapping, expanded = aligned
            reason = self._renamed_references(before, after, old, new, mapping, expanded, members)
            if reason is not None:
                return reason
            reason = renamed_comments_problem(before, after, renames) if renames else None
            if reason is not None:
                return reason

        def moved(place: int) -> int:
            """
                Position after the fix of a position before it.

                Parameters
                ----------
                place : int
                    Ordinal before (-1 for none).

                Returns
                ----------
                int
                    Ordinal after.
            """
            if renames is None or place < 0:
                return place
            return mapping.get(place, -2) + (2 if place in expanded else 0)

        old_duplicates: frozenset[tuple[Any, ...]] = frozenset(tuple((kind, moved(place)) for kind, place in key[1]) for key in duplicate_declarations(before))
        for key, problem in duplicate_declarations(after).items():
            if tuple(key[1]) not in old_duplicates:
                return problem
        early: set[tuple[str, int]] = {item for item in dead_zone_reads(after) if item[1] not in {moved(place) for _, place in dead_zone_reads(before)}}
        if early:
            name, _ = min(early, key=lambda item: item[1])
            return f"'{name}' would be used before its declaration"
        return None

    @staticmethod
    def _renamed_references(before: Any, after: Any, old: tuple[tuple[str, int, int], ...], new: tuple[tuple[str, int, int], ...], mapping: dict[int, int],
                            expanded: frozenset[int], members: bool) -> str | None:
        """
            The reference part of the rename proof: the references after the fix are those before, moved by the token
            alignment, named by the new name of their binding when it was renamed, resolving to the same binding; and
            (unless `members`) only names of bindings and references were renamed.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.
            old : tuple[tuple[str, int, int], ...]
                Resolutions before (`resolutions`).
            new : tuple[tuple[str, int, int], ...]
                Resolutions after.
            mapping : dict[int, int]
                Ordinal before -> ordinal after (`align_tokens`).
            expanded : frozenset[int]
                Ordinals before of the shorthands written out.
            members : bool
                Whether member names may be renamed too.

            Returns
            ----------
            str | None
                None when the references are kept, else the reason.
        """
        old_tokens: list[Any] = [token for token in before.tokens if token.is_significant]
        new_tokens: list[Any] = [token for token in after.tokens if token.is_significant]

        def moved(place: int) -> int:
            """
                Position after the fix of the name at a position before it (the new name of a shorthand written out).

                Parameters
                ----------
                place : int
                    Ordinal before (-1: a global).

                Returns
                ----------
                int
                    Ordinal after.
            """
            if place < 0:
                return place
            return mapping.get(place, -2) + (2 if place in expanded else 0)

        renamed: set[int] = {place for place, other in mapping.items() if old_tokens[place].text != new_tokens[other].text}
        if not members:
            allowed: frozenset[int] = _renamed_places(before)
            stray: set[int] = renamed - allowed
            if stray:
                token: Any = old_tokens[min(stray)]
                return f"'{token.text}' at line {token.line} was renamed but is not a name the rename covers"
        expected: list[tuple[str, int, int]] = []
        for name, place, declaration in old:
            target: int = moved(declaration)
            new_name: str = new_tokens[target].text if 0 <= target < len(new_tokens) and declaration >= 0 else name
            if declaration >= 0 and new_tokens[target].kind not in RENAMED_TOKEN_KINDS:
                new_name = name
            expected.append((new_name, moved(place), target))
        if len(expected) != len(new):
            return f"the number of references changed from {len(old)} to {len(new)}"
        for wanted, found in zip(expected, new):
            if wanted != found:
                if wanted[0] != found[0]:
                    return f"the reference to '{wanted[0]}' is written '{found[0]}'"
                return f"the reference to '{found[0]}' no longer resolves to the same declaration"
        return None

    def span_proof(self, before: Any, after: Any, start: int, end: int) -> str | None:
        """
            Proof that a change stays inside one span of the file (plan 28, TS4), which the unsafe code fixers run
            themselves before they propose an edit: no error node is added, the text before `start` and after `end`
            is the same, no token other than whitespace crosses an edge of the span, the tokens and comments outside
            the span keep their kinds and texts, every node that is not inside the span keeps its kind, its extent in
            significant tokens (counted from the span edges) and its terminator, and every `//` comment still ends its
            line. The nodes inside the span may change freely.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.
            start : int
                Offset of the start of the edited span in the text before the fix.
            end : int
                Offset of its end (exclusive) in the text before the fix.

            Returns
            ----------
            str | None
                None when only the span changed, else the reason.
        """
        old_text: str = before.source.text
        new_text: str = after.source.text
        if old_text == new_text:
            return None
        reason: str | None = self._health_problem(before, after)
        if reason is not None:
            return reason
        new_end: int = end + len(new_text) - len(old_text)
        if not 0 <= start <= end <= len(old_text) or new_end < start or old_text[:start] != new_text[:start] or old_text[end:] != new_text[new_end:]:
            return "the text changed outside the edited span"
        old_parts: tuple[Any, ...] | None = _span_parts(before, start, end)
        new_parts: tuple[Any, ...] | None = _span_parts(after, start, new_end)
        if old_parts is None or new_parts is None:
            return "a token crosses an edge of the edited span"
        if old_parts[0] != new_parts[0] or old_parts[1] != new_parts[1]:
            return "a token outside the edited span changed"
        reason = _line_comment_problem(after)
        if reason is not None:
            return reason
        old_shape: tuple[Any, ...] = _span_shape(before, old_parts[2], old_parts[3])
        new_shape: tuple[Any, ...] = _span_shape(after, new_parts[2], new_parts[3])
        if old_shape != new_shape:
            for first, second in zip(old_shape, new_shape):
                if first != second:
                    return f"the parse outside the edited span changed: {first[0]} became {second[0]}"
            return "the parse outside the edited span changed"
        return None

    def prove(self, before: Any, after: Any, proof: str) -> str | None:
        """
            One proof (with the health condition), as a fixer declares it.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.
            proof : str
                `whitespace` or `tree`.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.

            Raises
            ----------
            ValueError
                An unknown proof.
        """
        if proof not in PROOFS:
            raise ValueError(f"unknown proof {proof!r}: expected one of {sorted(PROOFS)}")
        if before.source.text == after.source.text:
            return None
        reason: str | None = self._health_problem(before, after)
        if reason is not None:
            return reason
        return self.whitespace_proof(before, after) if proof == PROOF_WHITESPACE else self.tree_proof(before, after)

    def same_program(self, before: Any, after: Any) -> str | None:
        """
            Whether a fix keeps the program: the whitespace proof, else the normalised-tree proof, and no new error
            node (JCCS does not say which fixers produced the change).

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.

            Returns
            ----------
            str | None
                None when equivalent, else the reasons of both proofs.
        """
        if before.source.text == after.source.text:
            return None
        reason: str | None = self._health_problem(before, after)
        if reason is not None:
            return reason
        whitespace: str | None = self.whitespace_proof(before, after)
        if whitespace is None:
            return None
        tree: str | None = self.tree_proof(before, after)
        if tree is None:
            return None
        return f"{whitespace}; {tree}"

    def health(self, unit: Any) -> Health:
        """
            Health of a unit: its error nodes, and its top-level items (comments and empty statements excluded).

            Parameters
            ----------
            unit : Any
                A TypeScriptUnit.

            Returns
            ----------
            Health
                Its health.
        """
        tree: Any = unit.tree
        if tree is None:
            return Health(0, 0)
        errors: Any = getattr(unit, "errors", None)
        count: int = len(errors) if isinstance(errors, tuple) else sum(1 for node in _walk(tree) if node.kind == "error")
        return Health(count, sum(1 for node in tree.children if node.kind not in NOT_ITEMS))


def _walk(tree: Any) -> Iterator[Any]:
    """
        Every node of a tree.

        Parameters
        ----------
        tree : Any
            The root.

        Returns
        ----------
        Iterator[Any]
            The nodes.
    """
    return tree.walk()
