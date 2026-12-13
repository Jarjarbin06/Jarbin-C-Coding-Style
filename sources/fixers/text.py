from sources.analysis.directives import Directive
from sources.analysis.lexer import tokenize
from sources.analysis.source import Line, visual_width
from sources.analysis.tokens import Token
from sources.analysis.unit import CUnit
from sources.enums import CodeContext, TokenKind
from sources.fixers.base import Fixer, delete_line, leading_whitespace
from sources.fixers.model import Edit, FixContext
from sources.fixers.verify import SPLICE_GAP_KINDS, SPLICE_PROOF
from sources.rules.primitives.indentation import _Layout
from sources.rules.primitives.layout import first_code_of_line
from sources.rules.primitives.tabs import _label_lines, _TabLayout


# Line endings rewritten by `normalize_line_endings` (C-G6: UNIX style only).
CARRIAGE_RETURN_ENDINGS: frozenset[str] = frozenset({"\r\n", "\r"})

# UNIX end of line.
UNIX_EOL: str = "\n"

# Check of CGNU-G2 that wants a form feed alone on its line (`place_form_feed` removes the other check's form feeds).
FORM_FEED_OUTSIDE: str = "alone_on_line"

# Tokens that end the statement a continuation line belongs to, when looking back for its open parenthesis.
STATEMENT_ENDS: frozenset[str] = frozenset({";", "{", "}"})


def expand_tabs(whitespace: str, width: int) -> str:
    """
        Replace the tabulations of leading whitespace by spaces, up to the next tab stop.

        Parameters
        ----------
        whitespace : str
            Spaces and tabs.
        width : int
            Columns between two tab stops.

        Returns
        ----------
        str
            The same visual width, in spaces only.
    """
    column: int = 0
    for character in whitespace:
        column = (column // width + 1) * width if character == "\t" else column + 1
    return " " * column


def nearest_multiple(value: int, width: int, low: int = 0, high: int | None = None) -> int:
    """
        Multiple of `width` nearest to `value` within [low, high] (ties go to the deeper level).

        Parameters
        ----------
        value : int
            Current indentation, in spaces.
        width : int
            Spaces per level.
        low : int
            Smallest accepted indentation, in spaces.
        high : int | None
            Largest accepted indentation, or None for no limit.

        Returns
        ----------
        int
            The indentation to use.
    """
    lower: int = max(value // width * width, low)
    upper: int = max(lower + width if value % width else lower, low)
    if high is not None:
        lower, upper = min(lower, high), min(upper, high)
    return upper if value - lower >= upper - value else lower


class StripTrailingWhitespace(Fixer):
    """
        C-G7: remove the spaces and tabs at the end of the line.
        (Fixer)
    """

    kind = "strip_trailing_whitespace"
    languages = ("*",)
    description = "remove trailing whitespace"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        kept: int = len(line.text.rstrip(" \t"))
        return (Edit(line.start + kept, line.end, ""),) if kept != len(line.text) else ()


class RemoveLeadingBlankLines(Fixer):
    """
        C-G8: remove the empty lines at the start of the file.
        (Fixer)
    """

    kind = "remove_leading_blank_lines"
    languages = ("*",)
    description = "remove leading empty lines"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        lines: tuple[Line, ...] = context.source.lines
        count: int = 0
        while count < len(lines) and lines[count].is_blank:
            count += 1
        if count == 0:
            return ()
        end: int = lines[count].start if count < len(lines) else len(context.source.text)
        return (Edit(0, end, ""),)


class TrimTrailingBlankLines(Fixer):
    """
        C-G8: keep at most the tolerated number of empty lines at the end of the file (the line break of the
        last line of content is kept, C-A3).
        (Fixer)
    """

    kind = "trim_trailing_blank_lines"
    languages = ("*",)
    description = "remove extra trailing empty lines"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        lines: tuple[Line, ...] = context.source.lines
        limit: int = int(context.diagnostic.data.get("limit", context.parameters.get("max") or 0))
        content: int = len(lines)
        while content > 0 and lines[content - 1].is_blank:
            content -= 1
        first_removed: int = content + limit
        if first_removed >= len(lines):
            return ()
        return (Edit(lines[first_removed].start, len(context.source.text), ""),)


class EnsureFinalNewline(Fixer):
    """
        C-A3: add a line break at the end of the file.
        (Fixer)
    """

    kind = "ensure_final_newline"
    languages = ("*",)
    description = "add the final line break"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        text: str = context.source.text
        if not text or text.endswith(("\n", "\r")):
            return ()
        return (Edit(len(text), len(text), context.eol),)


class NormalizeLineEndings(Fixer):
    """
        C-G6: turn the `\\r\\n` or `\\r` ending of the line into `\\n`. A `\\r` that is not part of a line ending
        is left alone (it may be inside a string).
        (Fixer)
    """

    kind = "normalize_line_endings"
    languages = ("*",)
    description = "use UNIX line endings"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None or line.eol not in CARRIAGE_RETURN_ENDINGS:
            return ()
        return (Edit(line.end, line.end + len(line.eol), UNIX_EOL),)


class LeadingLayoutFixer(Fixer):
    """
        Base of the fixers that rewrite the leading whitespace of a line (`indent_with_spaces`, `indent_with_tabs`). A
        line inside a block comment is fixed too: its indentation is not significant (`comment_layout_only`, plan 28 C2
        and V-55); a line that continues a string or a character constant is not, so the proof refuses it.
        (ABC -> Fixer)
    """

    proofs = ("comment_layout_only",)

    def proof(self, context: FixContext, after: str) -> bool:
        """
            Proof of the fix (plan 28, C2): a line whose indentation is a whitespace token needs none (the verifier
            proves it); a line that starts inside a multi-line token (a comment, a continued string) must pass
            `comment_layout_only`.

            Parameters
            ----------
            context : FixContext
                File (text before the fix), diagnostic and check parameters.
            after : str
                Text of the file with the fix applied.

            Returns
            ----------
            bool
                True when the proof holds.
        """
        if context.unit is None:
            return True
        tokens: list[Token] = list(context.unit.tokens_on_line(context.diagnostic.location.line))
        if tokens and tokens[0].column == 1 and tokens[0].kind is TokenKind.WHITESPACE:
            return True
        return super().proof(context, after)


class IndentWithSpaces(LeadingLayoutFixer):
    """
        C-L2: replace the tabulations of the indentation by spaces, a tab going to the next tab stop of the ruleset
        indentation (`FixContext.indent`: every `indent_unit` columns for Epitech; plan 28, C8 and V-56). A line inside
        a block comment is fixed too (`LeadingLayoutFixer`).
        (LeadingLayoutFixer)
    """

    kind = "indent_with_spaces"
    languages = ("*",)
    description = "indent with spaces"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        leading: str = leading_whitespace(line)
        if "\t" not in leading:
            return ()
        return (Edit(line.start, line.start + len(leading), expand_tabs(leading, context.indent.tab_width)),)


def _aligned_on_parenthesis(unit: CUnit, token: Token, width: int, tab_width: int) -> bool:
    """
        Whether the first token of a continuation line starts right after an open parenthesis of its statement on an
        earlier line (`foo(a,` then `    b)` aligned under `a`).

        Parameters
        ----------
        unit : CUnit
            The file.
        token : Token
            First code token of the line.
        width : int
            Visual width of the indentation of the line.
        tab_width : int
            Columns between two tab stops.

        Returns
        ----------
        bool
            True when the line is aligned on an open parenthesis.
    """
    depth: int = 0
    for previous in reversed(unit.tokens[:token.index]):
        if previous.kind is not TokenKind.PUNCTUATOR:
            continue
        if previous.text == ")":
            depth += 1
        elif previous.text == "(":
            if depth == 0:
                line: Line = unit.source.line(previous.line)
                return visual_width(line.text[:previous.column], tab_width) == width
            depth -= 1
        elif depth == 0 and previous.text in STATEMENT_ENDS:
            return False
    return False


class IndentWithTabs(LeadingLayoutFixer):
    """
        CLINUX-L1 `spaces`: indent with tabs (plan 28, V-03). The leading whitespace is rewritten as tabs then fewer than
        `tab_width` spaces of the same visual width: each run of `tab_width` spaces becomes a tab, a space before a tab
        is removed, and alignment spaces stay. A continuation line aligned on an open parenthesis is left alone; a
        line inside a block comment is proven by `comment_layout_only` (`LeadingLayoutFixer`).
        (LeadingLayoutFixer)
    """

    kind = "indent_with_tabs"
    languages = ("c",)
    description = "indent with tabs"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        tab_width: int = int(context.parameters.get("tab_width") or context.indent.tab_width)
        leading: str = leading_whitespace(line)
        width: int = visual_width(leading, tab_width)
        wanted: str = "\t" * (width // tab_width) + " " * (width % tab_width)
        if wanted == leading:
            return ()
        if context.unit is not None:
            token: Token | None = first_code_of_line(context.unit, line.number)
            if token is not None and token.line == line.number and _aligned_on_parenthesis(context.unit, token, width, tab_width):
                return ()
        return (Edit(line.start, line.start + len(leading), wanted),)


class RoundIndentation(Fixer):
    """
        C-L2: make the indentation a whole number of levels, choosing the nearest level the syntax tree
        accepts for the line (the deeper one on a tie).
        (Fixer)
    """

    kind = "round_indentation"
    languages = ("*",)
    description = "indent by whole levels"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None:
            return ()
        leading: str = leading_whitespace(line)
        width: int = int(context.diagnostic.data.get("limit") or context.parameters.get("unit") or context.indent.unit)
        if "\t" in leading or len(leading) % width == 0:
            return ()
        low: int = 0
        high: int | None = None
        if context.unit is not None:
            token: Token | None = first_code_of_line(context.unit, line.number)
            if token is not None:
                level_low, level_high, _ = _Layout(context.unit, width).expected(token)
                low, high = level_low * width, None if level_high is None else level_high * width
        return (Edit(line.start, line.start + len(leading), " " * nearest_multiple(len(leading), width, low, high)),)


class ReindentLine(RoundIndentation):
    """
        C-L2, CGNU-L2 and CLINUX-L1 `level` (heuristic checks, so a review item fix; plan 28 V-02): rewrite the leading
        whitespace of a line that starts a statement or a declaration to the level the syntax tree expects. It extends
        `round_indentation` (which keeps C-L2 `unit`) from a whole number of levels to the expected level. Spaces come
        from the bound `unit` and `brace_levels` of the check (`_Layout`, GNU brackets one level in), tabs from
        `tab_width` (`_TabLayout`, one tab per level). A line accepted at several levels (`switch` labels), a
        continuation line, a goto label and a line that is not code (comment, string, directive) are left alone.
        (RoundIndentation)
    """

    kind = "reindent_line"
    languages = ("c",)
    description = "re-indent the line"

    def _wanted(self, context: FixContext, unit: CUnit, token: Token, leading: str) -> str | None:
        """
            Indentation the line must have.

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.
            unit : CUnit
                The file.
            token : Token
                First code token of the line.
            leading : str
                Current indentation.

            Returns
            ----------
            str | None
                The whitespace, or None when the level is not exact.
        """
        if context.parameters.get("tab_width") is not None:
            if token.line in _label_lines(unit):
                return None
            low, _, exact = _TabLayout(unit).expected(token)
            return "\t" * low if exact else None
        width: int = int(context.parameters.get("unit") or context.indent.unit)
        if "\t" in leading:
            return None
        layout: _Layout = _Layout(unit, width, int(context.parameters.get("brace_levels") or 0), bool(context.parameters.get("split_heads")))
        low, high, exact = layout.expected(token)
        return " " * (low * width) if exact and high == low else None

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        line: Line | None = context.line(context.diagnostic.location.line)
        if unit is None or line is None:
            return ()
        token: Token | None = first_code_of_line(unit, line.number)
        if token is None or token.line != line.number or token.kind is TokenKind.COMMENT or token.in_directive or unit.in_error(token.offset):
            return ()
        leading: str = leading_whitespace(line)
        wanted: str | None = self._wanted(context, unit, token, leading)
        if wanted is None or wanted == leading:
            return ()
        return (Edit(line.start, line.start + len(leading), wanted),)


class IndentDirective(Fixer):
    """
        C-G3: indent a preprocessor directive by its conditional nesting depth (4 spaces per level).
        (Fixer)
    """

    kind = "indent_directive"
    languages = ("c",)
    description = "indent the preprocessor directive"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        expected: object = context.diagnostic.data.get("limit")
        if line is None or not isinstance(expected, int):
            return ()
        leading: str = leading_whitespace(line)
        wanted: str = " " * expected
        return (Edit(line.start, line.start + len(leading), wanted),) if leading != wanted else ()


class RemoveBlankLine(Fixer):
    """
        C-L6: remove a blank line inside a function.
        (Fixer)
    """

    kind = "remove_blank_line"
    languages = ("*",)
    description = "remove the blank line"

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        line: Line | None = context.line(context.diagnostic.location.line)
        if line is None or not line.is_blank or not line.eol:
            return ()
        return (delete_line(line),)


class JoinContinuedLines(Fixer):
    """
        C-G6 `backslash_end` and C-H3 `single_line` (plan 28, V-10): join a line continued with a backslash to the next
        one. The run of spaces, tabs and line splices around the backslash becomes one space when it holds whitespace,
        and nothing otherwise, so that the space before a token of a directive is kept (`#define F\\` then `(x)` stays
        a function-like macro); at the end of a directive or of a line it is removed. A diagnostic on a backslash
        (C-G6) joins the splice of its line, a diagnostic on a directive (C-H3) every splice of the directive.
        Refused: a backslash that is not a line splice token (inside a string, a character constant or a comment, or a
        `//` comment ending with a backslash) and a splice inside a token (`ab\\` then `cd`, or `+\\` then `+`). The
        fix is safe with the proof `splice_only` (`verify.py`); a joined line longer than the column limit (C-F3) is
        rejected by the regression check of the engine.
        (Fixer)
    """

    kind = "join_continued_lines"
    languages = ("c",)
    description = "join the continued line"
    proofs = (SPLICE_PROOF,)

    @staticmethod
    def _run(unit: CUnit, splice: Token) -> Edit | None:
        """
            Edit replacing the run of whitespace and line splices around a splice.

            Parameters
            ----------
            unit : CUnit
                The file.
            splice : Token
                A line splice.

            Returns
            ----------
            Edit | None
                The edit, or None when the splice is inside a token.
        """
        tokens: tuple[Token, ...] = unit.tokens
        first: int = splice.index
        while first > 0 and tokens[first - 1].kind in SPLICE_GAP_KINDS:
            first -= 1
        last: int = splice.index
        while last + 1 < len(tokens) and tokens[last + 1].kind in SPLICE_GAP_KINDS:
            last += 1
        run: tuple[Token, ...] = tokens[first:last + 1]
        before: Token | None = tokens[first - 1] if first > 0 else None
        after: Token | None = tokens[last + 1] if last + 1 < len(tokens) else None
        start: int = run[0].offset
        end: int = run[-1].offset + len(run[-1].text)
        if after is None or after.kind is TokenKind.NEWLINE or before is None or before.kind is TokenKind.NEWLINE:
            return Edit(start, end, "")
        if any(token.kind is TokenKind.WHITESPACE for token in run):
            return Edit(start, end, " ")
        glued: tuple[Token, ...] = tokenize(before.text + after.text)
        if tuple(token.text for token in glued) != (before.text, after.text):
            return None
        return Edit(start, end, "")

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        location = context.diagnostic.location
        if unit is None:
            return ()
        directive: Directive | None = next((item for item in unit.directives if item.line == location.line and item.column == location.column), None)
        splices: list[Token] = [token for token in unit.tokens_on_line(location.line) if token.kind is TokenKind.LINE_SPLICE]
        if directive is not None:
            splices = [token for token in directive.tokens if token.kind is TokenKind.LINE_SPLICE]
        edits: list[Edit] = []
        for splice in splices:
            edit: Edit | None = self._run(unit, splice)
            if edit is None:
                return ()
            if edit not in edits:
                edits.append(edit)
        return tuple(sorted(edits))


class PlaceFormFeed(Fixer):
    """
        CGNU-G2 `alone_on_line` and `inside_function` (plan 28, V-09). Outside a function, a form feed that shares its
        line is put alone on its line: the text before it stays on its line, the text after it goes to the next line at
        the indentation of the line, and spaces and tabs around it are removed (`\\f/* Page two.  */` becomes `\\f`
        then the comment). Inside a function body, a form feed is removed: a line that holds only layout becomes empty,
        or goes away when a line next to it is blank; a form feed between two tokens becomes a space. Left alone: a form
        feed inside a string, a character constant or a comment, a line with several form feeds, a line in a directive
        or with a line splice, a line that starts inside a token, an unparsed region; `alone_on_line` inside a
        function, which `inside_function` fixes. Safe: only whitespace changes (`whitespace_only`).
        (Fixer)
    """

    kind = "place_form_feed"
    languages = ("c",)
    description = "put the form feed alone on its line, or remove it from the function"

    @staticmethod
    def _feed(unit: CUnit, line: Line) -> Token | None:
        """
            The one form feed of a line, in a whitespace token outside directives, on a line without a splice that
            starts at a token.

            Parameters
            ----------
            unit : CUnit
                The file.
            line : Line
                The line.

            Returns
            ----------
            Token | None
                The whitespace token that holds it, or None when refused.
        """
        tokens: list[Token] = unit.tokens_on_line(line.number)
        if not tokens or tokens[0].offset != line.start or line.text.count("\f") != 1 or tokens[0].index and unit.tokens[tokens[0].index - 1].kind is TokenKind.LINE_SPLICE:
            return None
        if any(token.kind is TokenKind.LINE_SPLICE or token.in_directive for token in tokens):
            return None
        holders: list[Token] = [token for token in tokens if token.kind is TokenKind.WHITESPACE and "\f" in token.text]
        if len(holders) != 1 or unit.in_error(holders[0].offset):
            return None
        return holders[0]

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Compute the edits (see class description).

            Parameters
            ----------
            context : FixContext
                File, diagnostic and check parameters.

            Returns
            ----------
            tuple[Edit, ...]
                The edits.
        """
        unit: CUnit | None = context.unit
        line: Line | None = context.line(context.diagnostic.location.line)
        feed: Token | None = self._feed(unit, line) if unit is not None and line is not None else None
        if unit is None or line is None or feed is None:
            return ()
        inside: bool = CodeContext.FUNCTION_BODY in unit.offset_contexts(feed.offset)
        position: int = line.text.index("\f")
        before: str = line.text[:position].rstrip(" \t")
        after: str = line.text[position + 1:].lstrip(" \t")
        if context.diagnostic.check_id == FORM_FEED_OUTSIDE:
            if inside:
                return ()
            parts: list[str] = [before] if before.strip() else []
            parts.append("\f")
            if after:
                parts.append((leading_whitespace(line) if before.strip() else line.text[:position]) + after)
            return (Edit(line.start, line.end, context.eol.join(parts)),)
        if not inside:
            return ()
        if not line.text.strip(" \t\f"):
            if any(other is not None and other.is_blank for other in (context.line(line.number - 1), context.line(line.number + 1))):
                return (delete_line(line),) if line.eol else ()
            return (Edit(line.start, line.end, ""),)
        gap: str = feed.text.replace("\f", "")
        between: bool = feed.offset != line.start and feed.end_offset != line.end
        return (Edit(feed.offset, feed.end_offset, gap or (" " if between else "")),)
