"""
    Safe-fix verifier of C++ (plan 24, section 5.8, CPP-07). A safe fix changes whitespace and newlines only: the
    sequence of the other tokens (comments, line splices and directives included) keeps its kinds and texts, each
    token stays inside or outside directive lines and macro bodies as before (so `#define F(x)` never becomes
    `#define F (x)`), comments are compared without the spaces and tabs at the end of each of their lines and without
    their line ending style (as `verify.py:significant_stream` does for C), every `//` comment and every directive still ends at a newline, and the fix adds no error node.
    Text inside a raw string is part of one token: an edit there changes the token and is refused.
    `same_code` is the weaker proof of the comment fixers (unsafe): only comments, whitespace and newlines change.

    Named proofs (plan 28, CPP2) normalise the token stream before the comparison: `alternative_tokens` reads `and`,
    `not_eq`... as the punctuators they spell, `same_literal_values` reads a number literal as its exact value and type
    (`1.` and `1.0`, `1000` and `1'000` are the same) and a string or character literal as its encoding prefix and
    decoded value (a tab and `\t` are the same). `same_tree_except` compares two trees outside the nodes of some kinds. `CppVerifier.same_program` accepts them for "safe with proof"
    fixes; `token_changes` gives the code tokens an unsafe fix removed and inserted, for the proofs of its fixer.
`renamed_only` is the proof of the rename fixes (plan 28, C-38 to C-42): the same tokens but one spelling replaced by
another at given positions.
"""
import difflib
import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

from jccs_api.frontend import Health, Verifier
from jccs_cpp.constants import LAYOUT_KINDS
from jccs_cpp.lexer import ALTERNATIVE_TOKENS


__all__ = [
    "ALTERNATIVE_TOKENS_PROOF", "CppVerifier", "SAME_LITERAL_VALUES_PROOF", "STREAM_PROOFS", "code_tokens", "layout_tokens", "literal_value",
    "normalised_tokens", "renamed_only", "same_code", "same_tree_except", "string_value", "token_changes",
]


# Proof of a fix that writes an alternative token (`and`) as the punctuator it spells (`&&`).
ALTERNATIVE_TOKENS_PROOF: str = "alternative_tokens"

# Proof of a fix that rewrites a number literal without changing its value or its type (`1.` to `1.0`).
SAME_LITERAL_VALUES_PROOF: str = "same_literal_values"

# Named stream proofs `CppVerifier.same_program` accepts besides the whitespace-only default.
STREAM_PROOFS: frozenset[str] = frozenset({ALTERNATIVE_TOKENS_PROOF, SAME_LITERAL_VALUES_PROOF})

# Decimal floating-point literal: digits with a radix point or an exponent, then a standard suffix (`f`, `l`, `f16`...).
DECIMAL_FLOAT: re.Pattern[str] = re.compile(r"(?P<mantissa>[0-9]*\.[0-9]*|[0-9]+)(?P<exponent>[eE][+-]?[0-9]+)?(?P<suffix>[fFlL]|[fF](?:16|32|64|128)|[bB][fF]16)?")

# Integer literal: binary, hexadecimal, octal or decimal digits, then an integer suffix (`u`, `l`, `ll`, `z` in any order).
INTEGER: re.Pattern[str] = re.compile(r"(?P<digits>0[bB][01]+|0[xX][0-9A-Fa-f]+|0[0-7]*|[1-9][0-9]*)(?P<suffix>[uUlLzZ]*)")

# Radix prefixes of the integer literals: an unsuffixed decimal literal and a non-decimal one get different types.
INTEGER_BASES: dict[str, int] = {"0b": 2, "0x": 16}


# String or character literal (not raw): encoding prefix, quote, body, closing quote, no user-defined suffix.
QUOTED_LITERAL: re.Pattern[str] = re.compile(r"(?P<prefix>u8|u|U|L)?(?P<quote>[\"'])(?P<body>.*)(?P=quote)", re.DOTALL)

# Raw string literal: encoding prefix, `R"`, delimiter, `(`, body, `)`, delimiter, `"`.
RAW_LITERAL: re.Pattern[str] = re.compile(r'(?P<prefix>u8|u|U|L)?R"(?P<delimiter>[^()\\ ]{0,16})\((?P<body>.*)\)(?P=delimiter)"', re.DOTALL)

# One escape sequence of a string or character literal (C++ [lex.ccon]).
ESCAPE: re.Pattern[str] = re.compile(r"\\(?:(?P<simple>['\"?\\abfnrtv])|(?P<octal>[0-7]{1,3})|x(?P<hex>[0-9A-Fa-f]+)|u(?P<u4>[0-9A-Fa-f]{4})|U(?P<u8>[0-9A-Fa-f]{8}))")

# Characters of the simple escape sequences.
SIMPLE_ESCAPES: dict[str, str] = {"'": "'", '"': '"', "?": "?", "\\": "\\", "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}

# Marks around the value of an octal or hexadecimal escape in a decoded literal (a code unit, not a character).
CODE_UNIT: str = "\x00"

# Spaces and tabs at the end of a line of a comment, with the line ending: a safe fix may strip them (CPPGOOGLE-L13).
COMMENT_LAYOUT: re.Pattern[str] = re.compile(r"[ \t]*(\r\n|\r|\n|$)")

# Node kinds that are not top-level items (they come and go with layout-free edits of comments and directives).
NOT_ITEMS: frozenset[str] = frozenset({"comment", "directive", "include", "macro_definition"})


def _comment_text(text: str) -> str:
    """
        Text of a comment as a safe fix must keep it: the spaces and tabs at the end of each line removed, every line
        ending written `\\n`.

        Parameters
        ----------
        text : str
            Text of a comment token.

        Returns
        ----------
        str
            The normalised text.
    """
    return COMMENT_LAYOUT.sub(lambda match: "\n" if match.group(1) else "", text)


def layout_tokens(unit: Any) -> tuple[tuple[str, str, bool, bool], ...]:
    """
        What a safe fix must keep: (kind, text, in directive, in macro body) of every token that is not whitespace or a
        newline; the text of a comment without the trailing whitespace of its lines (`_comment_text`).

        Parameters
        ----------
        unit : Any
            A CppUnit.

        Returns
        ----------
        tuple[tuple[str, str, bool, bool], ...]
            The tokens.
    """
    return tuple((token.kind, _comment_text(token.text) if token.kind == "comment" else token.text, token.in_directive, token.in_macro_body)
                 for token in unit.tokens if token.kind not in LAYOUT_KINDS)


def code_tokens(unit: Any) -> tuple[tuple[str, str, bool, bool], ...]:
    """
        What a comment fix must keep: (kind, text, in directive, in macro body) of every token that is not whitespace,
        a newline or a comment.

        Parameters
        ----------
        unit : Any
            A CppUnit.

        Returns
        ----------
        tuple[tuple[str, str, bool, bool], ...]
            The tokens.
    """
    return tuple(item for item in layout_tokens(unit) if item[0] != "comment")


def literal_value(text: str) -> str | None:
    """
        Exact value and type of a number literal, the same for every spelling of one value (`1.`, `1.0` and `10e-1`;
        `1000000` and `1'000'000`): kind, value, radix class of an integer (an unsuffixed decimal literal and a
        non-decimal one get different types), suffix in lower case.

        Parameters
        ----------
        text : str
            Text of a `number` token.

        Returns
        ----------
        str | None
            The normalised value, or None for a literal it cannot read (hexadecimal float, user-defined suffix).
    """
    plain: str = text.replace("'", "")
    integer: re.Match[str] | None = INTEGER.fullmatch(plain)
    if integer is not None:
        digits: str = integer.group("digits")
        base: int = INTEGER_BASES.get(digits[:2].lower(), 8 if len(digits) > 1 and digits.startswith("0") else 10)
        value: int = int(digits[2:] if base in (2, 16) else digits, base)
        suffix: str = "".join(sorted(integer.group("suffix").lower()))
        return f"integer:{value}:{'decimal' if base == 10 else 'other'}:{suffix}"
    number: re.Match[str] | None = DECIMAL_FLOAT.fullmatch(plain)
    if number is None or number.group("mantissa") in (".", "") or not (number.group("exponent") or "." in number.group("mantissa")):
        return None
    try:
        exact: Decimal = Decimal(number.group("mantissa") + (number.group("exponent") or ""))
    except InvalidOperation:
        return None
    return f"float:{exact.normalize()!s}:{(number.group('suffix') or '').lower()}"


def string_value(text: str) -> str | None:
    """
        Encoding prefix, quote and decoded value of a string or character literal, the same for every spelling of one
        value (a tab and `\\t`, `\\'` and `'`): simple and universal-character escapes decoded, an octal or hexadecimal
        escape kept as the code unit it writes (`\\101` and `\\x41` are the same, `A` is not: the encoding decides), a
        raw string read as written.

        Parameters
        ----------
        text : str
            Text of a `string` or `char` token.

        Returns
        ----------
        str | None
            The normalised value, or None for a literal it cannot read (a user-defined suffix, an unknown escape, a
            backslash at the end of a line).
    """
    raw: re.Match[str] | None = RAW_LITERAL.fullmatch(text)
    if raw is not None:
        return f"{raw.group('prefix') or ''}\"{raw.group('body')}"
    quoted: re.Match[str] | None = QUOTED_LITERAL.fullmatch(text)
    if quoted is None:
        return None
    body: str = quoted.group("body")
    pieces: list[str] = []
    cursor: int = 0
    for escape in ESCAPE.finditer(body):
        if "\\" in body[cursor:escape.start()]:
            return None
        pieces.append(body[cursor:escape.start()])
        if escape.group("simple") is not None:
            pieces.append(SIMPLE_ESCAPES[escape.group("simple")])
        else:
            digits: str = escape.group("octal") or escape.group("hex") or escape.group("u4") or escape.group("u8")
            value: int = int(digits, 8 if escape.group("octal") else 16)
            if value > 0x10FFFF:
                return None
            pieces.append(f"{CODE_UNIT}{value:x}{CODE_UNIT}" if escape.group("octal") or escape.group("hex") else chr(value))
        cursor = escape.end()
    if "\\" in body[cursor:]:
        return None
    pieces.append(body[cursor:])
    return f"{quoted.group('prefix') or ''}{quoted.group('quote')}{''.join(pieces)}"


def normalised_tokens(unit: Any, proofs: Iterable[str] = ()) -> tuple[tuple[str, str, bool, bool], ...]:
    """
        `layout_tokens` of a unit, normalised by named proofs: `alternative_tokens` writes an alternative token as the
        punctuator it spells, `same_literal_values` writes a number literal as its value (`literal_value`) and a string
        or character literal as its decoded value (`string_value`). An unknown name normalises nothing.

        Parameters
        ----------
        unit : Any
            A CppUnit.
        proofs : Iterable[str]
            Names of the proofs.

        Returns
        ----------
        tuple[tuple[str, str, bool, bool], ...]
            The tokens.
    """
    names: frozenset[str] = frozenset(proofs)
    tokens: tuple[tuple[str, str, bool, bool], ...] = layout_tokens(unit)
    if not names & STREAM_PROOFS:
        return tokens
    result: list[tuple[str, str, bool, bool]] = []
    for kind, text, directive, macro in tokens:
        if ALTERNATIVE_TOKENS_PROOF in names and kind == "keyword" and text in ALTERNATIVE_TOKENS:
            kind, text = "punctuator", ALTERNATIVE_TOKENS[text]
        elif SAME_LITERAL_VALUES_PROOF in names and kind == "number":
            text = literal_value(text) or text
        elif SAME_LITERAL_VALUES_PROOF in names and kind in ("string", "char"):
            text = string_value(text) or text
        result.append((kind, text, directive, macro))
    return tuple(result)


def token_changes(before: Any, after: Any) -> tuple[list[str], list[str]] | None:
    """
        Code tokens (comments, whitespace and newlines aside) an edit removed and inserted, found by a diff of the two
        token sequences after their common start and end; a token that moved into or out of a directive line or a
        macro body counts as removed and inserted.

        Parameters
        ----------
        before : Any
            Unit before the edit.
        after : Any
            Unit after the edit.

        Returns
        ----------
        tuple[list[str], list[str]] | None
            (removed texts, inserted texts), in source order; None when the edit adds a parse error or leaves a `//`
            comment or a directive without its end of line.
    """
    old: tuple[tuple[str, str, bool, bool], ...] = code_tokens(before)
    new: tuple[tuple[str, str, bool, bool], ...] = code_tokens(after)
    start: int = 0
    while start < len(old) and start < len(new) and old[start] == new[start]:
        start += 1
    end: int = 0
    while end < len(old) - start and end < len(new) - start and old[len(old) - 1 - end] == new[len(new) - 1 - end]:
        end += 1
    middle_old: tuple[tuple[str, str, bool, bool], ...] = old[start:len(old) - end]
    middle_new: tuple[tuple[str, str, bool, bool], ...] = new[start:len(new) - end]
    removed: list[str] = []
    inserted: list[str] = []
    matcher: difflib.SequenceMatcher[tuple[str, str, bool, bool]] = difflib.SequenceMatcher(None, middle_old, middle_new, autojunk=False)
    for tag, first, last, other_first, other_last in matcher.get_opcodes():
        if tag != "equal":
            removed.extend(item[1] for item in middle_old[first:last])
            inserted.extend(item[1] for item in middle_new[other_first:other_last])
    if _line_ends(after) is not None:
        return None
    verifier: CppVerifier = CppVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return None
    return removed, inserted


def same_code(before: Any, after: Any) -> str | None:
    """
        Whether a fix changed nothing but comments, whitespace and newlines: same code tokens, every `//` comment and
        every directive still ending its line, no new error node.

        Parameters
        ----------
        before : Any
            Unit before the fix.
        after : Any
            Unit after the fix.

        Returns
        ----------
        str | None
            None when the code is the same, else the reason.
    """
    old: tuple[tuple[str, str, bool, bool], ...] = code_tokens(before)
    new: tuple[tuple[str, str, bool, bool], ...] = code_tokens(after)
    if old != new:
        return "the code tokens changed"
    reason: str | None = _line_ends(after)
    if reason is not None:
        return reason
    verifier: CppVerifier = CppVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return "the fix added a parse error"
    return None


def _shape(unit: Any, kinds: frozenset[str]) -> list[tuple[str, str]]:
    """
        Kinds and names of the nodes of a tree in walk order, with the nodes of some kinds standing for their whole
        subtree (their kind only).

        Parameters
        ----------
        unit : Any
            A CppUnit.
        kinds : frozenset[str]
            Kinds whose subtrees are not compared.

        Returns
        ----------
        list[tuple[str, str]]
            (kind, name) of each node.
    """
    result: list[tuple[str, str]] = []
    pending: list[Any] = [unit.tree] if unit.tree is not None else []
    while pending:
        node: Any = pending.pop()
        if node.kind in kinds:
            result.append((node.kind, ""))
            continue
        result.append((node.kind, str(node.name or "")))
        pending.extend(reversed(node.children))
    return result


def _outside(unit: Any, kinds: frozenset[str]) -> tuple[tuple[str, str, bool, bool], ...]:
    """
        `code_tokens` of a unit outside the nodes of some kinds.

        Parameters
        ----------
        unit : Any
            A CppUnit.
        kinds : frozenset[str]
            Kinds whose tokens are left out.

        Returns
        ----------
        tuple[tuple[str, str, bool, bool], ...]
            The tokens.
    """
    spans: list[tuple[int, int]] = [(node.start_offset, node.end_offset) for node in unit.tree.walk() if node.kind in kinds and node.first is not None] if unit.tree is not None else []
    return tuple((token.kind, token.text, token.in_directive, token.in_macro_body) for token in unit.tokens
                 if token.kind not in LAYOUT_KINDS and token.kind != "comment" and not any(start <= token.offset < end for start, end in spans))


def same_tree_except(before: Any, after: Any, kinds: Iterable[str]) -> str | None:
    """
        Whether two units have the same tree and the same code tokens outside the nodes of some kinds (plan 28, CPP2):
        the proof of a fix that rewrites those nodes only (enumerators, member initialisers). The fix adds no error node.

        Parameters
        ----------
        before : Any
            Unit before the fix.
        after : Any
            Unit after the fix.
        kinds : Iterable[str]
            Node kinds the fix may rewrite.

        Returns
        ----------
        str | None
            None when the trees are the same outside those nodes, else the reason.
    """
    wanted: frozenset[str] = frozenset(kinds)
    if before.tree is None or after.tree is None:
        return "a unit has no tree"
    if _shape(before, wanted) != _shape(after, wanted):
        return "the tree changed outside the rewritten nodes"
    if _outside(before, wanted) != _outside(after, wanted):
        return "a token changed outside the rewritten nodes"
    verifier: CppVerifier = CppVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return "the fix added a parse error"
    return None


def renamed_only(before: Any, after: Any, old: str, new: str, indexes: Iterable[int], comments: bool = False) -> str | None:
    """
        Whether a fix only renamed one identifier: every token keeps its kind, text and directive flags, except the
        identifiers at the given indexes, spelled `old` before and `new` after; with `comments`, a comment may also have
        its backticked mentions `` `old` `` written `` `new` ``. The fix adds no error node.

        Parameters
        ----------
        before : Any
            Unit before the fix.
        after : Any
            Unit after the fix.
        old : str
            The old spelling.
        new : str
            The new spelling.
        indexes : Iterable[int]
            Token indexes (in both units) of the renamed identifiers.
        comments : bool
            Whether comments may have their mentions of the name renamed.

        Returns
        ----------
        str | None
            None when the fix is that rename, else the reason.
    """
    renamed: frozenset[int] = frozenset(indexes)
    if not renamed or old == new or len(before.tokens) != len(after.tokens):
        return "the fix is not a rename of identifiers"
    for first, second in zip(before.tokens, after.tokens):
        if (first.kind, first.in_directive, first.in_macro_body) != (second.kind, second.in_directive, second.in_macro_body):
            return f"the token at line {first.line} changed kind"
        if first.index in renamed:
            if first.kind != "identifier" or first.text != old or second.text != new:
                return f"the token at line {first.line} is not {old!r} renamed {new!r}"
        elif first.text != second.text and not (comments and first.kind == "comment"
                                                and first.text.replace(f"`{old}`", f"`{new}`") == second.text):
            return f"the token at line {first.line} changed"
    verifier: CppVerifier = CppVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return "the fix added a parse error"
    return None


def _line_ends(unit: Any) -> str | None:
    """
        Whether every `//` comment and every directive line ends at a newline (or at the end of the file).

        Parameters
        ----------
        unit : Any
            A CppUnit.

        Returns
        ----------
        str | None
            None when they do, else the reason.
    """
    tokens: Any = unit.tokens
    for index, token in enumerate(tokens):
        if token.kind == "comment" and token.text.startswith("//"):
            following: Any = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and following.kind != "newline":
                return f"the // comment at line {token.line} no longer ends its line"
        if token.in_directive and index + 1 < len(tokens):
            following = tokens[index + 1]
            if not following.in_directive and following.kind != "newline":
                return f"the directive at line {token.line} no longer ends its line"
    return None


class CppVerifier(Verifier):
    """
        Safe-fix verification of C++ (plan 24, section 5.8).
        (Verifier)
    """

    def same_program(self, before: Any, after: Any, proofs: Iterable[str] = ()) -> str | None:
        """
            Whether a fix changed nothing but whitespace and newlines, or, with the named proofs of its fixers (plan 28,
            CPP2: "safe with proof"), nothing but what they normalise (`STREAM_PROOFS`); an unknown name accepts
            nothing more.

            Parameters
            ----------
            before : Any
                Unit before the fix.
            after : Any
                Unit after the fix.
            proofs : Iterable[str]
                Names of the stream proofs of the fixes.

            Returns
            ----------
            str | None
                None when equivalent, else the reason.
        """
        names: frozenset[str] = frozenset(proofs)
        old: tuple[tuple[str, str, bool, bool], ...] = normalised_tokens(before, names)
        new: tuple[tuple[str, str, bool, bool], ...] = normalised_tokens(after, names)
        if old != new:
            for position, (first, second) in enumerate(zip(old, new)):
                if first != second:
                    if first[:2] != second[:2]:
                        return f"token {position + 1} changed from {first[1]!r} to {second[1]!r}"
                    return f"token {position + 1} ({first[1]!r}) moved into or out of a directive line or a macro body"
            return f"the number of tokens changed from {len(old)} to {len(new)}"
        reason: str | None = _line_ends(after)
        if reason is not None:
            return reason
        old_health: Health = self.health(before)
        new_health: Health = self.health(after)
        if new_health.errors > old_health.errors:
            return f"parse errors went from {old_health.errors} to {new_health.errors}"
        return None

    def health(self, unit: Any) -> Health:
        """
            Health of a unit: its error nodes, and its top-level items (comments and directives excluded).

            Parameters
            ----------
            unit : Any
                A CppUnit.

            Returns
            ----------
            Health
                Its health.
        """
        tree: Any = unit.tree
        if tree is None:
            return Health(0, 0)
        errors: int = sum(1 for node in tree.walk() if node.kind == "error")
        items: int = sum(1 for node in tree.children if node.kind not in NOT_ITEMS)
        return Health(errors, items)
