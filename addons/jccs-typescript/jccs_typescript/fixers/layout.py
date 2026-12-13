"""
    Layout fixers (plan 27, section 8): whitespace-proven and tree-proven fixes of layout, quotes, escapes, numbers and
    semicolons. Each fixer runs the issue function of the primitive whose diagnostic it fixes
    (`jccs_typescript.primitives.layout`) on the text it receives, with the parameters of the check, and returns the
    edits of the issue at the position of the diagnostic. Each one declares the proof of the verifier it needs
    (`proof`, plan 27, section 5.9): `whitespace` fixers change spaces and line breaks only, `tree` fixers change tokens
    that the normalised syntax tree proves equal.
"""
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_api.primitives import ArgumentSpec
from jccs_typescript.constants import LANGUAGES, PROOF_TREE, PROOF_WHITESPACE, TEMPLATE_KINDS
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import JSX_KINDS
from jccs_typescript.primitives.comments import TsCommentForm
from jccs_typescript.primitives.layout import (
    OTHER_WHITESPACE, ArrowParens, BlankLines, BracePlacement, Characters, Indentation, Issue, NumberLiterals, Quotes, Semicolons, Spacing,
    StringEscapes, _character_name, _choices, _comment_lines, _tagged_tokens, arrow_paren_issues, blank_line_issues, brace_placement_issues,
    code_after, comment_indent_edits, in_error, indentation_issues, issues_at, leading, line_firsts, line_start, merged, number_issues,
    quote_issues, semicolon_issues, spacing_issues, string_escape_issues,
)
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = [
    "AddClassSemicolon", "ArrowParensFixer", "FIXERS", "FixBlankLines", "FixSpacing", "InsertSemicolons", "JoinContinuations", "NormalizeEscapes",
    "NormalizeWhitespace", "NumberPrefix", "PlaceBraces", "Reindent", "ReindentComment", "RemoveSemicolons", "Requote", "analysed",
]


# Characters a whitespace edit may remove or insert.
WHITESPACE: frozenset[str] = frozenset(" \t\r\n\f\v")

# Spaces that replace a tab of the indentation (the Google guide indents by two spaces; plan 28, T-01).
TAB_SPACES: str = "  "

# Token kinds of comments, whose whitespace characters the unsafe fallback of `normalize_whitespace` replaces.
COMMENT_TOKENS: frozenset[str] = frozenset({"comment", "jsdoc"})

# Escape sequence of the whitespace characters that have a short one; the others are written `\\uXXXX`.
SHORT_ESCAPES: dict[str, str] = {"\t": "\\t", "\v": "\\v", "\f": "\\f"}

# First code point the `TSGOOGLE-B6` check wants a comment for when it is escaped (non-ASCII, non-printable).
NON_ASCII: int = 0x80

# Issue function of a primitive: `(unit, parameters) -> list[Issue]`.
IssueFunction = Callable[[TypeScriptUnit, Mapping[str, Any]], list[Issue]]

# The last text analysed for a fix, as (path, text, unit): a fix pass asks the fixers once per diagnostic of the same
# text. One slot only, so no unit outlives the next analysis (plan 27, section 5.10).
_LAST: list[Any] = [None, None, None]


def analysed(context: FixContext) -> TypeScriptUnit:
    """
        Unit of the file of a fix context (a `FixContext` carries no unit for the files of an addon language).

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    source: Any = context.source
    if _LAST[0] == source.path and _LAST[1] == source.text and isinstance(_LAST[2], TypeScriptUnit):
        return _LAST[2]
    unit: TypeScriptUnit = analyse_source(source)
    _LAST[0], _LAST[1], _LAST[2] = source.path, source.text, unit
    return unit


def _issue(context: FixContext, function: IssueFunction, specs: Sequence[ArgumentSpec]) -> Issue | None:
    """
        Issue at the position of the diagnostic of a fix context.

        Parameters
        ----------
        context : FixContext
            The context.
        function : IssueFunction
            Issue function of the primitive of the check.
        specs : Sequence[ArgumentSpec]
            Parameters of that primitive.

        Returns
        ----------
        Issue | None
            The issue, or None.
    """
    unit: TypeScriptUnit = analysed(context)
    location: Any = context.diagnostic.location
    data: Any = getattr(context.diagnostic, "data", None) or {}
    value: Any = data.get("value") if hasattr(data, "get") else None
    return issues_at(function(unit, merged(specs, context.parameters)), int(location.line), int(location.column), value)


def _edits(text: str, raw: Sequence[tuple[int, int, str]], whitespace_only: bool) -> tuple[Edit, ...]:
    """
        Edits of a fix, sorted; none when one is out of the text, or, for a whitespace fixer, not whitespace-only.

        Parameters
        ----------
        text : str
            Text of the file.
        raw : Sequence[tuple[int, int, str]]
            (start, end, replacement) offsets.
        whitespace_only : bool
            Whether every edit must replace whitespace by whitespace.

        Returns
        ----------
        tuple[Edit, ...]
            The edits.
    """
    result: list[Edit] = []
    for start, end, replacement in raw:
        if not 0 <= start <= end <= len(text):
            return ()
        if whitespace_only and (not set(text[start:end]) <= WHITESPACE or not set(replacement) <= WHITESPACE):
            return ()
        if text[start:end] != replacement:
            result.append(Edit(start, end, replacement))
    return tuple(sorted(result))


class _IssueFixer(Fixer):
    """
        Base of the layout fixers: the edits of the issue of one primitive at the diagnostic, filtered by kind of issue.
        (Fixer)

        Attributes
        ----------
        proof : str
            Proof of the verifier the fixer needs (`whitespace` or `tree`).
        function : IssueFunction
            Issue function of the primitive.
        specs : Sequence[ArgumentSpec]
            Parameters of the primitive.
        values : frozenset[str]
            Kinds of issue the fixer resolves (empty: every kind).
        whitespace_edits : bool
            Whether every edit must replace whitespace by whitespace even under the tree proof.
    """

    proof: str = PROOF_WHITESPACE
    whitespace_edits: bool = False
    languages = LANGUAGES
    function: Any = None
    specs: Sequence[ArgumentSpec] = ()
    values: frozenset[str] = frozenset()

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of the issue at the position of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        issue: Issue | None = _issue(context, type(self).function, self.specs)
        if issue is None or (self.values and issue.value not in self.values):
            return ()
        return _edits(context.source.text, issue.edits, self.proof == PROOF_WHITESPACE or self.whitespace_edits)


class Reindent(_IssueFixer):
    """
        Set the leading whitespace of a statement, member or own-line comment to the indentation
        `typescript:indentation` expects (`TSCORE-S9`). Its edits are whitespace only; a multi-line JSDoc moves as a
        whole, which changes the leading spaces inside the JSDoc token: the tree proof (JSDoc by content) covers it.
        (Fixer)

        Attributes
        ----------
        kind : str
            `reindent`.
    """

    kind = "reindent"
    description = "Reindent the first line of the statement, member or comment."
    proof = PROOF_TREE
    whitespace_edits = True
    function = staticmethod(indentation_issues)
    specs = Indentation.parameters


class PlaceBraces(_IssueFixer):
    """
        Join an opening brace to its header line, or move it or `else` to its own line (`TSCORE-S4`, `TSCORE-S8`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `place_braces`.
    """

    kind = "place_braces"
    description = "Move the brace or 'else' to the expected line."
    proof = PROOF_WHITESPACE
    function = staticmethod(brace_placement_issues)
    specs = BracePlacement.parameters


class FixSpacing(_IssueFixer):
    """
        Spaces inside parentheses, after separators, after `...` and around generator `*` (`TSCORE-S5`, `TSCORE-S6`,
        `TSGOOGLE-F17`, `TSGOOGLE-F18`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_spacing`.
    """

    kind = "fix_spacing"
    description = "Fix the spaces around the token."
    proof = PROOF_WHITESPACE
    function = staticmethod(spacing_issues)
    specs = Spacing.parameters


class FixBlankLines(_IssueFixer):
    """
        Blank lines between file sections, around methods and constructors, in function bodies and after decorators
        (`TSGOOGLE-S2`, `TSGOOGLE-C5`, `TSGOOGLE-F16`, `TSGOOGLE-X6`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `fix_blank_lines`.
    """

    kind = "fix_blank_lines"
    description = "Add or remove blank lines."
    proof = PROOF_WHITESPACE
    function = staticmethod(blank_line_issues)
    specs = BlankLines.parameters


class Requote(_IssueFixer):
    """
        Change the quote of a string literal, re-escaping as needed (`TSGOOGLE-P1`, `TSCORE-Q1`); the cooked value does
        not change.
        (Fixer)

        Attributes
        ----------
        kind : str
            `requote`.
    """

    kind = "requote"
    description = "Change the quotes of the string literal."
    proof = PROOF_TREE
    function = staticmethod(quote_issues)
    specs = Quotes.parameters


class NormalizeEscapes(_IssueFixer):
    """
        Rewrite an escape sequence at the same cooked value: a numeric escape by the special escape of its character
        (`\\x0a` becomes `\\n`, `TSGOOGLE-B3`), a legacy octal escape by the special escape or `\\xHH` (`\\012`
        becomes `\\n`, `\\101` becomes `\\x41`, `\\8` becomes `8`, `TSGOOGLE-B4`, plan 28 T-05), and the escape of a
        printable non-ASCII character by the character itself (`\\u03bc` becomes the letter mu, a surrogate pair
        `\\ud83d\\ude00` one emoji, `TSGOOGLE-B5`, plan 28 T-06). Refused: tagged templates, a `\\4xx` to `\\7xx`
        escape, a digit that would follow `\\0`, combining marks, format characters, variation selectors, and a file
        that is not valid UTF-8.
        (Fixer)

        Attributes
        ----------
        kind : str
            `normalize_escapes`.
    """

    kind = "normalize_escapes"
    description = "Rewrite the escape sequence at the same value: special escape, hexadecimal escape or the character itself."
    proof = PROOF_TREE
    function = staticmethod(string_escape_issues)
    specs = StringEscapes.parameters
    values = frozenset({"special", "legacy_octal", "printable_non_ascii"})


class JoinContinuations(_IssueFixer):
    """
        Remove the backslash and the line break of a line continuation inside a string or an untagged template
        (`TSGOOGLE-P2`, plan 28 T-07): the cooked value does not change. A tagged template is refused (its tag reads
        the raw text).
        (Fixer)

        Attributes
        ----------
        kind : str
            `join_continuations`.
    """

    kind = "join_continuations"
    description = "Remove the line continuation (the backslash and the line break) from the string."
    proof = PROOF_TREE
    function = staticmethod(string_escape_issues)
    specs = StringEscapes.parameters
    values = frozenset({"line_continuation"})


class NumberPrefix(_IssueFixer):
    """
        Write the radix prefix of a number literal in lower case (`0X` becomes `0x`, `TSGOOGLE-P4`), and a literal with
        a leading zero without it (`010` becomes `0o10`, `08` becomes `8`, `00` becomes `0`, `TSGOOGLE-P5`, plan 28
        T-04). Refused: BigInt literals, a numeric separator next to the leading zeros, and error regions.
        (Fixer)

        Attributes
        ----------
        kind : str
            `number_prefix`.
    """

    kind = "number_prefix"
    description = "Write the radix prefix in lower case, or remove the leading zero."
    proof = PROOF_TREE
    function = staticmethod(number_issues)
    specs = NumberLiterals.parameters
    values = frozenset({"prefix_case", "leading_zero"})


class InsertSemicolons(_IssueFixer):
    """
        Insert `;` at the point where automatic semicolon insertion applied (`TSGOOGLE-X8`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `insert_semicolons`.
    """

    kind = "insert_semicolons"
    description = "End the statement with ';'."
    proof = PROOF_TREE
    function = staticmethod(semicolon_issues)
    specs = Semicolons.parameters
    values = frozenset({"asi", "class_expression"})


class RemoveSemicolons(_IssueFixer):
    """
        Remove a `;` after a class declaration or between methods (`TSGOOGLE-C1`, `TSGOOGLE-C4`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `remove_semicolons`.
    """

    kind = "remove_semicolons"
    description = "Remove the semicolon."
    proof = PROOF_TREE
    function = staticmethod(semicolon_issues)
    specs = Semicolons.parameters
    values = frozenset({"class_declaration", "between_methods"})


class AddClassSemicolon(_IssueFixer):
    """
        Insert `;` after a statement that ends with a class expression (`TSGOOGLE-C2`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `add_class_semicolon`.
    """

    kind = "add_class_semicolon"
    description = "End the statement that holds the class expression with ';'."
    proof = PROOF_TREE
    function = staticmethod(semicolon_issues)
    specs = Semicolons.parameters
    values = frozenset({"class_expression"})


class ArrowParensFixer(_IssueFixer):
    """
        Remove the parentheses around the single plain parameter of an arrow function, or add them (`TSCORE-S2`).
        (Fixer)

        Attributes
        ----------
        kind : str
            `arrow_parens`.
    """

    kind = "arrow_parens"
    description = "Remove or add the parentheses around the arrow parameter."
    proof = PROOF_TREE
    function = staticmethod(arrow_paren_issues)
    specs = ArrowParens.parameters


def _escape(char: str) -> str:
    """
        Escape sequence of a whitespace character inside a string or template.

        Parameters
        ----------
        char : str
            The character.

        Returns
        ----------
        str
            `\\t`, `\\v`, `\\f`, else `\\uXXXX` in lower case.
    """
    return SHORT_ESCAPES.get(char) or f"\\u{ord(char):04x}"


def _token_at(unit: TypeScriptUnit, offset: int) -> TsToken | None:
    """
        Token that holds a character offset.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        offset : int
            0-based offset.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    for token in unit.tokens:
        if token.offset <= offset < token.end_offset:
            return token
        if token.offset > offset:
            break
    return None


class NormalizeWhitespace(Fixer):
    """
        Replace every forbidden whitespace character of the line of a diagnostic (`TSGOOGLE-B2`): by spaces in code
        (a tab of the indentation by two spaces), by its escape sequence in a string or an untagged template (`\\t`,
        `\\u00a0`). The whole line or nothing: a character in a comment, JSX text or a JSX attribute, a regular
        expression, a tagged template or an error region refuses the fix, and so does a non-ASCII character in a string
        without a comment near it (its escape would need one, `TSGOOGLE-B6`). A line whose characters sit in comments
        and in code whitespace only gets an unsafe fallback (plan 28, C4 and T-01): the characters of the comments
        become spaces too, applied with `--unsafe-fixes` once `TypeScriptVerifier.comments_proof` shows that only
        comments and layout changed.
        (Fixer)

        Attributes
        ----------
        kind : str
            `normalize_whitespace`.
        proof : str
            `tree`: spaces in code keep the tokens, escapes keep the cooked value.
    """

    kind = "normalize_whitespace"
    description = "Replace the whitespace characters by spaces, or by escape sequences in strings."
    languages = LANGUAGES
    proof = PROOF_TREE

    @staticmethod
    def _replacements(context: FixContext, comments: bool) -> list[tuple[int, int, str]] | None:
        """
            Replacements of the forbidden whitespace characters of the line of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            comments : bool
                Whether a character in a comment becomes a space (the unsafe fallback, which then refuses strings and
                templates) instead of refusing the line.

            Returns
            ----------
            list[tuple[int, int, str]] | None
                (start, end, replacement) of each character, or None when the line is refused.
        """
        parameters: dict[str, Any] = merged(Characters.parameters, context.parameters)
        source: Any = context.source
        if "whitespace" not in _choices(parameters["check"]) or source.decode_error:
            return None
        allowed: frozenset[str] = _choices(parameters["allowed_whitespace"])
        unit: TypeScriptUnit = analysed(context)
        number: int = int(context.diagnostic.location.line)
        if not 1 <= number <= len(source.lines):
            return None
        text: str = source.lines[number - 1].text
        start: int = line_start(unit, number)
        tagged: frozenset[int] = _tagged_tokens(unit)
        raw: list[tuple[int, int, str]] = []
        for match in OTHER_WHITESPACE.finditer(text):
            char: str = match.group()
            if _character_name(char) in allowed:
                continue
            offset: int = start + match.start()
            token: TsToken | None = _token_at(unit, offset)
            if token is None or in_error(unit, offset):
                return None
            if token.kind == "whitespace":
                indentation: bool = not OTHER_WHITESPACE.sub("", text[:match.start()]).strip(" ")
                raw.append((offset, offset + 1, TAB_SPACES if char == "\t" and indentation else " "))
            elif comments and token.kind in COMMENT_TOKENS:
                raw.append((offset, offset + 1, " "))
            elif not comments and ((token.kind == "string" and not (token.data is not None and token.data.get("jsx")))
                                   or (token.kind in TEMPLATE_KINDS and token.index not in tagged)):
                if ord(char) >= NON_ASCII and not any(line in _comment_lines(unit) for line in range(token.line - 1, token.end_line + 1)):
                    return None
                raw.append((offset, offset + 1, _escape(char)))
            else:
                return None
        return raw

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits of every forbidden whitespace character of the line of the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        raw: list[tuple[int, int, str]] | None = self._replacements(context, False)
        return _edits(context.source.text, raw, False) if raw else ()

    def fallback(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Unsafe fallback: the same edits when the characters sit in comments and in code whitespace only, those of
            the comments replaced by spaces.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        raw: list[tuple[int, int, str]] | None = self._replacements(context, True)
        return _edits(context.source.text, raw, False) if raw else ()

    def fallback_proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the fallback: only comments and layout changed (`TypeScriptVerifier.comments_proof`).

            Parameters
            ----------
            context : FixContext
                File (text before the fix) and diagnostic.
            after : str
                Text with the fallback edits applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        original: Any = context.source
        raw: bytes = (("\ufeff" if original.has_bom else "") + after).encode("utf-8", "surrogateescape")
        fixed: TypeScriptUnit = analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))
        return TypeScriptVerifier().comments_proof(analysed(context), fixed) is None


class ReindentComment(Fixer):
    """
        Indent an own-line comment like the code line that follows it (`TSGOOGLE-J2`), shifting the continuation lines
        of a multi-line JSDoc by the same number of columns. Refused for a multi-line `/* */` comment, a comment inside
        JSX, a comment before code that does not start its line, and a JSDoc whose continuation lines cannot shift
        (tabs, too few spaces).
        (Fixer)

        Attributes
        ----------
        kind : str
            `reindent_comment`.
        proof : str
            `tree`: whitespace edits only, inside a JSDoc too (compared by content).
    """

    kind = "reindent_comment"
    description = "Indent the comment like the code that follows it."
    languages = LANGUAGES
    proof = PROOF_TREE

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Edits that indent the comment at the diagnostic.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        if str(context.parameters.get("check", "")) != "indent":
            return ()
        unit: TypeScriptUnit = analysed(context)
        location: Any = context.diagnostic.location
        line: int = int(location.line)
        column: int = int(location.column)
        token: TsToken | None = next((item for item in unit.tokens if item.line == line and item.column == column and item.kind in ("comment", "jsdoc")), None)
        if token is None or in_error(unit, token.offset) or TsCommentForm._indent_issue(unit.tokens, token) is None:
            return ()
        following: TsToken | None = code_after(unit, token)
        if following is None or line_firsts(unit).get(following.line) is not following:
            return ()
        if any(node.start_offset <= token.offset < node.end_offset for node in unit.nodes(*JSX_KINDS)):
            return ()
        raw: tuple[tuple[int, int, str], ...] | None = comment_indent_edits(unit, token, leading(unit, following.line))
        return _edits(context.source.text, raw or (), True)


# Fixer instances of this family: whitespace-proven ones first, then tree-proven ones, then the plan 28 additions.
FIXERS: tuple[Fixer, ...] = (
    Reindent(), PlaceBraces(), FixSpacing(), FixBlankLines(), Requote(), NormalizeEscapes(), NumberPrefix(), InsertSemicolons(),
    RemoveSemicolons(), AddClassSemicolon(), ArrowParensFixer(), NormalizeWhitespace(), ReindentComment(), JoinContinuations(),
)
