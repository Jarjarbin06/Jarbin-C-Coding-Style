"""
    Expression and literal fixers of the C++ addon (plan 28, section 8.2). The unsafe ones rewrite a cast
    (`cpp:named_cast`), a redundant comparison (`cpp:simplify_condition`) and needless parentheses around a returned
    value (`cpp:return_parentheses`); the "safe with proof" ones write an alternative token as its punctuator
    (`cpp:punctuation_operator`) and give a floating-point literal digits on both sides of its radix point
    (`cpp:float_literal`), proven by `CppVerifier.same_program` with the `alternative_tokens` and `same_literal_values`
    proofs (CPP2). Each fixer proves its fix alone before JCCS proposes it (`ProvenFixer`), and leaves alone what it
    cannot change without guessing: macros, directives, comments inside the expression.
"""
import re
from collections.abc import Iterator
from typing import Any

from jccs_api.fixers import Edit, FixContext
from jccs_cpp.constants import ALTERNATIVE_TOKENS, ALTERNATIVE_TOKENS_PROOF, SAME_LITERAL_VALUES_PROOF
from jccs_cpp.fixers.common import ProvenFixer, analysed, diagnostic_position, is_header, line_tokens
from jccs_cpp.fixers.declarations import clean_range, closing
from jccs_cpp.lexer import CppToken
from jccs_cpp.nodes import CppNode
from jccs_cpp.primitives.layout import longest_digit_run, syntax_after, syntax_before
from jccs_cpp.unit import CppUnit
from jccs_cpp.verifier import CppVerifier, literal_value, token_changes


__all__ = ["DigitSeparators", "FloatLiteral", "NamedCast", "PunctuationOperator", "ReturnParentheses", "SimplifyCondition", "grouped_literal"]


# Node kinds `!` can be written in front of without parentheses (primary, postfix, unary and cast expressions).
PREFIX_SAFE_KINDS: frozenset[str] = frozenset({"identifier", "qualified_name", "template_id", "number", "string", "char", "call", "unary", "cast", "this"})

# Binary operators of postfix expressions (member access, subscript): `!` binds looser than them.
POSTFIX_OPERATORS: frozenset[str] = frozenset({".", "->", "[]"})

# Literals a redundant comparison compares with (`cpp:condition_form`).
COMPARED_LITERALS: frozenset[str] = frozenset({"true", "false", "nullptr"})

# Alternative tokens written without a space before their operand once replaced (`not x` becomes `!x`, CPPGOOGLE-L12).
UNARY_ALTERNATIVES: frozenset[str] = frozenset({"not", "compl"})

# A name written in capitals: a macro by convention, whose arguments may be stringified.
MACRO_NAME: re.Pattern[str] = re.compile(r"[A-Z][A-Z0-9_]*")

# Decimal floating-point literal with a radix point that lacks a digit on one side: (digits, `.`, rest).
BARE_RADIX: re.Pattern[str] = re.compile(r"(?P<before>[0-9']*)\.(?P<after>[0-9']*)(?P<rest>[eE][+-]?[0-9']+)?(?P<suffix>[fFlL]|[fF](?:16|32|64|128)|[bB][fF]16)?")

# Number literal split for digit separators: radix prefix, integer digits, fraction, exponent, suffix (no user-defined
# suffix: `literal_value` refuses those first).
NUMBER_PARTS: re.Pattern[str] = re.compile(r"(?P<prefix>0[xXbB])?(?P<integer>[0-9A-Fa-f']*)(?P<fraction>\.[0-9']*)?(?P<exponent>[eE][+-]?[0-9']+)?(?P<suffix>[A-Za-z]*)")

# Digits per group of a separated literal: 3 for decimal, 4 for hexadecimal and binary (`CPPCORE-NL11`).
GROUP_SIZES: dict[str, int] = {"": 3, "0x": 4, "0b": 4}

# Lowest C++ standard with digit separators.
SEPARATOR_STANDARD: int = 14

# Parameter of `cpp:literal_form` that holds the longest run of digits without a separator.
MAX_DIGITS_KEY: str = "max_digits_without_separator"

# Default of `MAX_DIGITS_KEY` (`LiteralForm.parameters`).
DEFAULT_MAX_DIGITS: int = 7

# Token values next to which a token is pasted or stringified in a macro body.
PREPROCESSOR_OPERATORS: frozenset[str] = frozenset({"#", "##"})


def _pasted(unit: CppUnit, token: CppToken) -> bool:
    """
        Whether a macro body token is next to `#` or `##` (stringified or pasted: its spelling matters).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        bool
            True next to a preprocessor operator.
    """
    for step in (-1, 1):
        index: int = token.index + step
        while 0 <= index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
            index += step
        if 0 <= index < len(unit.tokens) and unit.tokens[index].in_macro_body and unit.tokens[index].value in PREPROCESSOR_OPERATORS:
            return True
    return False


def _stringifying_macros(unit: CppUnit) -> tuple[frozenset[str], frozenset[str]]:
    """
        Function-like macros the file defines: those whose body uses `#` or `##`, and the others.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        tuple[frozenset[str], frozenset[str]]
            (stringifying or pasting macros, other function-like macros).
    """
    stringifying: set[str] = set()
    plain: set[str] = set()
    for node in unit.nodes("macro_definition"):
        if not node.fields.get("function_like") or node.first is None or node.last is None:
            continue
        body: list[CppToken] = unit.tokens[node.first.index:node.last.index + 1]
        (stringifying if any(token.in_macro_body and token.value in PREPROCESSOR_OPERATORS for token in body) else plain).add(str(node.name))
    return frozenset(stringifying), frozenset(plain)


def _in_macro_argument(unit: CppUnit, token: CppToken) -> bool:
    """
        Whether a token is in the argument of a call that may stringify it: a macro of the file that uses `#` or `##`,
        or a name in capitals the file does not define as a plain function-like macro (`CHECK(a and b)`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        token : CppToken
            The token.

        Returns
        ----------
        bool
            True in such an argument.
    """
    stringifying, plain = _stringifying_macros(unit)
    for call in unit.nodes("call"):
        callee: Any = call.fields.get("callee")
        if not call.contains_offset(token.offset) or not isinstance(callee, CppNode) or callee.contains_offset(token.offset):
            continue
        name: str = str(call.fields.get("name") or "").rsplit("::", 1)[-1]
        if name in stringifying or (MACRO_NAME.fullmatch(name) and name not in plain):
            return True
    return False


def _token_at(unit: CppUnit, context: FixContext, kind: str) -> CppToken | None:
    """
        Token of a kind that starts exactly at the diagnostic.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.
        kind : str
            Token kind.

        Returns
        ----------
        CppToken | None
            The token.
    """
    line, column = diagnostic_position(context)
    return next((token for token in line_tokens(unit, line, column) if token.column == column and token.kind == kind), None)


def _same_program(before: CppUnit, after: CppUnit, proof: str) -> str | None:
    """
        `CppVerifier.same_program` with one named stream proof.

        Parameters
        ----------
        before : CppUnit
            Unit before the fix.
        after : CppUnit
            Unit after the fix.
        proof : str
            The proof name.

        Returns
        ----------
        str | None
            None when accepted, else the reason.
    """
    return CppVerifier().same_program(before, after, proofs=(proof,))


class PunctuationOperator(ProvenFixer):
    """
        An alternative token becomes the punctuator it spells (`CPPGOOGLE-L8`): `and` `&&`, `or` `||`, `not` `!`,
        `bitand` `&`, `bitor` `|`, `xor` `^`, `compl` `~`, `and_eq` `&=`, `or_eq` `|=`, `xor_eq` `^=`, `not_eq` `!=`;
        the space after `not` and `compl` goes (`CPPGOOGLE-L12`). Safe with proof: `CppVerifier.same_program` reads the
        alternative tokens as their punctuators (`alternative_tokens`). A word in a conditional directive (a header may
        be shared with C), next to `#` or `##` in a macro body, or in the argument of a macro that may stringify it is
        left alone.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `punctuation_operator`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `alternative_tokens`.
    """

    kind = "punctuation_operator"
    description = "Write the punctuation operator."
    proofs = (ALTERNATIVE_TOKENS_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Replace the alternative token at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        token: CppToken | None = _token_at(unit, context, "keyword")
        if token is None or token.text not in ALTERNATIVE_TOKENS:
            return ()
        if (token.in_directive and not token.in_macro_body) or _pasted(unit, token) or _in_macro_argument(unit, token):
            return ()
        end: int = token.end_offset
        if token.text in UNARY_ALTERNATIVES:
            index: int = token.index + 1
            while index < len(unit.tokens) and unit.tokens[index].kind == "whitespace":
                index += 1
            if index < len(unit.tokens) and unit.tokens[index].kind not in ("newline", "comment", "line_splice"):
                end = unit.tokens[index].offset
        return (Edit(token.offset, end, ALTERNATIVE_TOKENS[token.text]),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Same program once alternative tokens are read as their punctuators.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        return _same_program(before, after, ALTERNATIVE_TOKENS_PROOF)


class FloatLiteral(ProvenFixer):
    """
        A decimal floating-point literal gets digits on both sides of its radix point (`CPPGOOGLE-L15`): `1.` becomes
        `1.0`, `.5f` `0.5f`, `1.e3` `1.0e3`. Safe with proof: `CppVerifier.same_program` reads a number literal as its
        exact value and type (`same_literal_values`). Hexadecimal floats, user-defined literal suffixes (`1._km`) and
        literals next to `#` or `##` in a macro body are left alone.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `float_literal`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_literal_values`.
    """

    kind = "float_literal"
    description = "Write digits on both sides of the radix point."
    proofs = (SAME_LITERAL_VALUES_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Complete the literal at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        token: CppToken | None = _token_at(unit, context, "number")
        if token is None or token.text.lower().startswith(("0x", "0b")) or literal_value(token.text) is None or _pasted(unit, token):
            return ()
        match: re.Match[str] | None = BARE_RADIX.fullmatch(token.text)
        if match is None or (match.group("before") and match.group("after")) or not (match.group("before") or match.group("after")):
            return ()
        replacement: str = f"{match.group('before') or '0'}.{match.group('after') or '0'}{match.group('rest') or ''}{match.group('suffix') or ''}"
        return (Edit(token.offset, token.end_offset, replacement),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Same program once number literals are read as their values.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        return _same_program(before, after, SAME_LITERAL_VALUES_PROOF)


def _grouped_digits(digits: str, size: int, from_left: bool = False) -> str:
    """
        Digits with a separator `'` every `size` digits, counted from the right (an integer part) or from the left (a
        fraction).

        Parameters
        ----------
        digits : str
            The digits, without separators.
        size : int
            Digits per group.
        from_left : bool
            Whether groups are counted from the left.

        Returns
        ----------
        str
            The separated digits.
    """
    if from_left:
        return "'".join(digits[start:start + size] for start in range(0, len(digits), size))
    head: int = len(digits) % size or size
    return "'".join([digits[:head], *(digits[start:start + size] for start in range(head, len(digits), size))])


def grouped_literal(text: str) -> str | None:
    """
        A number literal written with digit separators (`CPPCORE-NL11`): groups of 3 digits for decimal, 4 for
        hexadecimal and binary, from the right of the integer part; the fraction of a decimal float without an exponent
        grouped from the left; the exponent and the suffix unchanged. Existing separators are placed again.

        Parameters
        ----------
        text : str
            Text of a `number` token.

        Returns
        ----------
        str | None
            The grouped literal, or None for an octal literal, a hexadecimal float, a user-defined suffix or a literal it
            cannot read.
    """
    if literal_value(text) is None:
        return None
    match: re.Match[str] | None = NUMBER_PARTS.fullmatch(text)
    if match is None:
        return None
    prefix: str = (match.group("prefix") or "").lower()
    integer: str = match.group("integer").replace("'", "")
    fraction: str = (match.group("fraction") or "").replace("'", "")
    exponent: str = match.group("exponent") or ""
    if not integer and not fraction:
        return None
    if not prefix and not fraction and not exponent and len(integer) > 1 and integer.startswith("0"):
        return None
    if prefix and (fraction or exponent and prefix == "0x"):
        return None
    result: str = (match.group("prefix") or "") + (_grouped_digits(integer, GROUP_SIZES[prefix]) if integer else "")
    if fraction:
        result += "." + (fraction[1:] if exponent else _grouped_digits(fraction[1:], GROUP_SIZES[prefix], from_left=True))
    return result + exponent + match.group("suffix")


class DigitSeparators(ProvenFixer):
    """
        Digit separators in a long number literal (`CPPCORE-NL11`): `1000000000` becomes `1'000'000'000`, `0xFFFFFFFF`
        `0xFFFF'FFFF` (`grouped_literal`). Safe with proof: `CppVerifier.same_program` reads a number literal as its
        exact value and type (`same_literal_values`). Only from C++14 (the standard of the project, plan 28 C5);
        octal literals, hexadecimal floats, user-defined suffixes, a literal next to `#` or `##` in a macro body, a
        literal in a directive of a header (it may be shared with C), and a literal whose grouping leaves a run longer
        than the limit (a float with a long fraction and an exponent) are left alone.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `digit_separators`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_literal_values`.
    """

    kind = "digit_separators"
    description = "Write digit separators in the literal."
    proofs = (SAME_LITERAL_VALUES_PROOF,)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Group the digits of the literal at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        token: CppToken | None = _token_at(unit, context, "number")
        if token is None or unit.standard < SEPARATOR_STANDARD or _pasted(unit, token):
            return ()
        if token.in_directive and is_header(context):
            return ()
        replacement: str | None = grouped_literal(token.text)
        try:
            limit: int = int(context.parameters.get(MAX_DIGITS_KEY, DEFAULT_MAX_DIGITS))
        except (TypeError, ValueError):
            return ()
        if replacement is None or replacement == token.text or (limit and longest_digit_run(replacement) > limit):
            return ()
        return (Edit(token.offset, token.end_offset, replacement),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Same program once number literals are read as their values.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        return _same_program(before, after, SAME_LITERAL_VALUES_PROOF)


def _node_starting(unit: CppUnit, context: FixContext, kinds: frozenset[str]) -> CppNode | None:
    """
        Node of some kinds that starts exactly at the diagnostic (the outermost one).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        context : FixContext
            The context.
        kinds : frozenset[str]
            Node kinds.

        Returns
        ----------
        CppNode | None
            The node.
    """
    line, column = diagnostic_position(context)
    return next((node for node in unit.tree.walk() if node.kind in kinds and node.first is not None and (node.line, node.column) == (line, column)), None)


def _casts(unit: CppUnit) -> list[tuple[str, str, tuple[str, ...]]]:
    """
        Every cast of a unit: style, target type without spaces, operand tokens.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[tuple[str, str, tuple[str, ...]]]
            One tuple per cast, in source order.
    """
    result: list[tuple[str, str, tuple[str, ...]]] = []
    for node in unit.tree.walk():
        if node.kind != "cast":
            continue
        operand: Any = node.fields.get("operand")
        tokens: tuple[str, ...] = tuple(_texts(unit, operand)) if isinstance(operand, CppNode) else ()
        result.append((str(node.fields.get("style")), re.sub(r"\s+", "", str(node.fields.get("type") or "")), tokens))
    return result


def _texts(unit: CppUnit, node: CppNode) -> Iterator[str]:
    """
        Texts of the syntax tokens of a node.

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The node.

        Returns
        ----------
        Iterator[str]
            The texts.
    """
    if node.first is None or node.last is None:
        return
    for token in unit.tokens[node.first.index:node.last.index + 1]:
        if not token.is_trivia and token.kind != "line_splice":
            yield token.text


class NamedCast(ProvenFixer):
    """
        A C-style cast `(T)expr` or a functional cast `int(x)` becomes `static_cast<T>(expr)`, the operand in
        parentheses (`CPPCORE-ES49`, `CPPGOOGLE-X3`). A cast that needed `const_cast`, `reinterpret_cast` or a private
        base no longer compiles (never a silent change). A cast in a macro body or a directive, a target type holding
        `(` (a function type), and a cast with a comment inside are left alone. The proof: the same casts but this one,
        now `static_cast` with the same type and the same operand tokens, and no other token changed.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `named_cast`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_cast`.
    """

    kind = "named_cast"
    description = "Write the cast as static_cast."
    proofs = ("same_cast",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Rewrite the cast at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: CppUnit = analysed(context)
        node: CppNode | None = _node_starting(unit, context, frozenset({"cast"}))
        operand: Any = node.fields.get("operand") if node is not None else None
        if node is None or node.first is None or node.last is None or not isinstance(operand, CppNode) or operand.first is None or operand.last is None:
            return ()
        if not clean_range(unit, node.first, node.last):
            return ()
        text: str = context.source.text
        style: str = str(node.fields.get("style"))
        if style == "c_style" and node.first.value == "(":
            close: CppToken | None = closing(unit, node.first)
            if close is None or close.index >= operand.first.index:
                return ()
            target: str = text[node.first.end_offset:close.offset].strip()
            if not target or "(" in target:
                return ()
            if operand.fields.get("parenthesised"):
                opening: CppToken | None = syntax_after(unit, close)
                if opening is None or opening.value != "(":
                    return ()
                return (Edit(node.first.offset, opening.offset, f"static_cast<{target}>"),)
            return (Edit(node.first.offset, operand.first.offset, f"static_cast<{target}>("), Edit(operand.last.end_offset, operand.last.end_offset, ")"))
        if style == "functional":
            opening = node.first
            while opening is not None and opening.value != "(" and opening.index < operand.first.index:
                opening = syntax_after(unit, opening)
            if opening is None or opening.value != "(" or opening is node.first or closing(unit, opening) is not node.last:
                return ()
            target = text[node.first.offset:opening.offset].strip()
            if not target or "(" in target:
                return ()
            return (Edit(node.first.offset, opening.offset, f"static_cast<{target}>"),)
        return ()

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            One cast became a `static_cast` of the same type and operand; the others and every other token are kept.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None:
            return "the fix adds a parse error"
        old: list[tuple[str, str, tuple[str, ...]]] = _casts(before)
        new: list[tuple[str, str, tuple[str, ...]]] = _casts(after)
        if len(old) != len(new):
            return "the number of casts changed"
        changed: list[int] = [index for index, (first, second) in enumerate(zip(old, new)) if first != second]
        if len(changed) != 1:
            return "not exactly one cast changed"
        first_cast, second_cast = old[changed[0]], new[changed[0]]
        if second_cast[0] != "named" or (first_cast[1], first_cast[2]) != (second_cast[1], second_cast[2]):
            return "the cast changed its type or its operand"
        allowed: set[str] = {"static_cast", "<", ">", ">>", "(", ")"} | set(re.findall(r"\w+|::|[<>*&,]", first_cast[1])) | set(first_cast[2])
        if not set(changes[0]) | set(changes[1]) <= allowed:
            return "the fix changes tokens outside the cast"
        return None


def _grouped(unit: CppUnit, node: CppNode) -> tuple[CppToken, CppToken] | None:
    """
        First and last token of an operand with the parentheses that enclose it alone (`(x)`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        node : CppNode
            The operand.

        Returns
        ----------
        tuple[CppToken, CppToken] | None
            The two tokens, or None.
    """
    if node.first is None or node.last is None:
        return None
    first: CppToken = node.first
    last: CppToken = node.last
    while True:
        before: CppToken | None = syntax_before(unit, first)
        after: CppToken | None = syntax_after(unit, last)
        if before is None or after is None or before.value != "(" or after.value != ")" or closing(unit, before) is not after:
            return first, last
        first, last = before, after


def _prefix_safe(node: CppNode, grouped: bool) -> bool:
    """
        Whether `!` can be written in front of an operand without parentheses.

        Parameters
        ----------
        node : CppNode
            The operand.
        grouped : bool
            Whether the operand is already in parentheses.

        Returns
        ----------
        bool
            True for a primary, postfix, unary or cast expression, or a parenthesised one.
    """
    return grouped or node.kind in PREFIX_SAFE_KINDS or (node.kind == "binary" and node.fields.get("operator") in POSTFIX_OPERATORS)


class SimplifyCondition(ProvenFixer):
    """
        A redundant comparison in a condition goes (`CPPCORE-ES87`): `x == true`, `x != false` and `p != nullptr`
        become `x`; `x == false`, `x != true` and `p == nullptr` become `!x` (`!(expr)` for an operand that is not a
        primary, postfix or unary expression). For an `int`, `x == true` means `x == 1` while `x` means `x != 0`, and a
        class with its own `operator==` (`std::optional<bool>`) may differ too: review each fix. An operand from a
        macro, a comparison in a directive and a comparison with a comment inside are left alone. The proof: only the
        operator and the literal are removed, only `!` and parentheses inserted, no parse error added.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `simplify_condition`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `removed_comparison_only`.
    """

    kind = "simplify_condition"
    description = "Remove the redundant comparison."
    proofs = ("removed_comparison_only",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Simplify the comparison at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                One edit, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        node: CppNode | None = next((item for item in unit.nodes("binary") if item.fields.get("operator") in ("==", "!=") and (item.line, item.column) == (line, column)), None)
        if node is None:
            return ()
        left: Any = node.fields.get("left")
        right: Any = node.fields.get("right")
        if not isinstance(left, CppNode) or not isinstance(right, CppNode):
            return ()
        literal, operand = (right, left) if _is_literal(right) else (left, right) if _is_literal(left) else (None, None)
        if literal is None or operand is None or _is_literal(operand):
            return ()
        sides: tuple[tuple[CppToken, CppToken] | None, ...] = (_grouped(unit, left), _grouped(unit, right))
        if sides[0] is None or sides[1] is None or not clean_range(unit, sides[0][0], sides[1][1]):
            return ()
        kept: tuple[CppToken, CppToken] = sides[0] if operand is left else sides[1]
        text: str = context.source.text
        value: str = text[kept[0].offset:kept[1].end_offset]
        operator: str = str(node.fields.get("operator"))
        if (operator == "==") == (literal.name == "true"):
            replacement: str = value
        else:
            replacement = "!" + (value if _prefix_safe(operand, kept[0] is not operand.first) else f"({value})")
        return (Edit(sides[0][0].offset, sides[1][1].end_offset, replacement),)

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            The operator and the literal removed, at most `!` and a pair of parentheses inserted.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None:
            return "the fix adds a parse error"
        removed, inserted = changes
        if len(removed) != 2 or not set(removed) <= {"==", "!="} | COMPARED_LITERALS or not set(inserted) <= {"!", "(", ")"}:
            return f"the fix removes {removed} and inserts {inserted}"
        return None


def _is_literal(node: CppNode) -> bool:
    """
        Whether an operand is `true`, `false` or `nullptr`.

        Parameters
        ----------
        node : CppNode
            The operand.

        Returns
        ----------
        bool
            True for one of the literals.
    """
    return node.kind == "identifier" and bool(node.fields.get("keyword")) and node.name in COMPARED_LITERALS and not node.fields.get("parenthesised")


class ReturnParentheses(ProvenFixer):
    """
        `return (x);` becomes `return x;` for the returned values `CPPGOOGLE-L9` reports (names, literals, calls), one
        space kept after `return`. A function or lambda whose return type uses `decltype` is left alone (with
        `decltype(auto)` the parentheses return a reference), and so are parentheses with a comment, a macro or a
        directive inside. The proof: only the two parentheses are removed, and every returned value keeps its kind and
        its tokens.
        (ProvenFixer)

        Attributes
        ----------
        kind : str
            `return_parentheses`.
        description : str
            What the fix does.
        proofs : tuple[str, ...]
            `same_returned_values`.
    """

    kind = "return_parentheses"
    description = "Remove the parentheses around the returned value."
    proofs = ("same_returned_values",)

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Remove the parentheses around the value at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File and diagnostic.

            Returns
            ----------
            tuple[Edit, ...]
                Two edits, or none.
        """
        unit: CppUnit = analysed(context)
        line, column = diagnostic_position(context)
        statement: CppNode | None = next((item for item in unit.nodes("return") if isinstance(item.fields.get("value"), CppNode)
                                          and (item.fields["value"].line, item.fields["value"].column) == (line, column)), None)
        if statement is None or statement.first is None:
            return ()
        value: CppNode = statement.fields["value"]
        if not value.fields.get("parenthesised") or value.first is None or value.last is None or _decltype_return(unit, statement):
            return ()
        opening: CppToken | None = syntax_before(unit, value.first)
        close: CppToken | None = syntax_after(unit, value.last)
        if opening is None or close is None or opening.value != "(" or close.value != ")" or closing(unit, opening) is not close:
            return ()
        if not clean_range(unit, opening, close):
            return ()
        glued: bool = opening.offset == statement.first.end_offset
        return (Edit(opening.offset, value.first.offset, " " if glued else ""), Edit(value.last.end_offset, close.end_offset, ""))

    def prove(self, context: FixContext, before: CppUnit, after: CppUnit) -> str | None:
        """
            Two parentheses removed, every returned value with the same kind and tokens.

            Parameters
            ----------
            context : FixContext
                The context.
            before : CppUnit
                Unit before the fix.
            after : CppUnit
                Unit after the fix.

            Returns
            ----------
            str | None
                None when the proof holds, else the reason.
        """
        changes: tuple[list[str], list[str]] | None = token_changes(before, after)
        if changes is None or sorted(changes[0]) != ["(", ")"] or changes[1]:
            return "the fix changes more than the two parentheses"
        if _returned(before) != _returned(after):
            return "a returned value changed"
        return None


def _returned(unit: CppUnit) -> list[tuple[str, tuple[str, ...]]]:
    """
        Kind and tokens of every returned value of a unit.

        Parameters
        ----------
        unit : CppUnit
            The unit.

        Returns
        ----------
        list[tuple[str, tuple[str, ...]]]
            One tuple per `return` with a value, in source order.
    """
    return [(item.fields["value"].kind, tuple(_texts(unit, item.fields["value"]))) for item in unit.nodes("return") if isinstance(item.fields.get("value"), CppNode)]


def _decltype_return(unit: CppUnit, statement: CppNode) -> bool:
    """
        Whether the function or lambda of a `return` writes `decltype` before its body (`decltype(auto)`).

        Parameters
        ----------
        unit : CppUnit
            The unit.
        statement : CppNode
            The `return`.

        Returns
        ----------
        bool
            True when its return type may depend on the parentheses.
    """
    function: CppNode | None = statement.nearest("function_definition", "lambda")
    body: Any = function.fields.get("body") if function is not None else None
    if function is None or function.first is None or not isinstance(body, CppNode) or body.first is None:
        return True
    return any(token.text == "decltype" for token in unit.tokens[function.first.index:body.first.index])
