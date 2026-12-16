from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import NativeScope, NativeSuppression

from sources.analysis.lexer import tokenize
from sources.analysis.source import SourceFile, build_source_file
from sources.analysis.tokens import TRIVIA_KINDS
from sources.diagnostics.directives import DirectiveFile, has_candidate, read_directives
from sources.enums import DirectiveVerb, SuppressionScope
from tests.JT.helpers import suite_exit_code


# Token kinds of the C lexer that carry no code.
C_TRIVIA: frozenset[str] = frozenset(str(kind) for kind in TRIVIA_KINDS)


# Native forms of the test tool `lint`: `lint(<names>)` for its line, `lint-next(<names>)` for the next line; the names
# are separated by commas or spaces.
LINT_FORMS: tuple[NativeSuppression, ...] = (
    NativeSuppression("lint", "lint-next", r"\blint-next\((?P<names>[^()]*)\)", scope=NativeScope.NEXT_LINE, separator=r"[ \t]*,[ \t]*|\s+"),
    NativeSuppression("lint", "lint", r"\blint(?!-)\((?P<names>[^()]*)\)", separator=r"[ \t]*,[ \t]*|\s+"),
)


def _c(text: str, native: tuple[NativeSuppression, ...] = ()) -> DirectiveFile:
    """
        Directives of a C text, read from its comment tokens.

        Parameters
        ----------
        text : str
            C source.
        native : tuple[NativeSuppression, ...]
            Native forms of the language.

        Returns
        ----------
        DirectiveFile
            The directives and problems.
    """
    source: SourceFile = build_source_file("a.c", text.encode(), language="c")
    return read_directives(source, tokenize(source.text), frozenset({"comment"}), C_TRIVIA, ("//",), native)


def _make(text: str) -> DirectiveFile:
    """
        Directives of a Makefile, read with the text fallback.

        Parameters
        ----------
        text : str
            Makefile text.

        Returns
        ----------
        DirectiveFile
            The directives and problems.
    """
    source: SourceFile = build_source_file("Makefile", text.encode(), language="make")
    return read_directives(source, None, frozenset(), frozenset(), ("#",))


def _messages(found: DirectiveFile) -> list[str]:
    """
        Messages of the problems of a file.

        Parameters
        ----------
        found : DirectiveFile
            The result of `read_directives`.

        Returns
        ----------
        list[str]
            The messages, in file order.
    """
    return [problem.message for problem in found.problems]


# ---------------------------------------------------------------------------
# Grammar
# ---------------------------------------------------------------------------

def JT_directive_line_with_reason() -> None:
    """
        A trailing line directive covers its line, keeps its selectors in order with their columns, and its reason.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("int a = 1;  // jccs: ignore[C-L3, C-V1] -- table\n")
    Assertion.eq(len(found.directives), 1, "one directive expected")
    directive = found.directives[0]
    Assertion.eq(directive.verb, DirectiveVerb.IGNORE, "invalid verb")
    Assertion.eq(directive.scope, SuppressionScope.LINE, "invalid scope")
    Assertion.eq((directive.first, directive.last), (1, 1), "a line directive covers its line")
    Assertion.eq([item.text for item in directive.selectors], ["C-L3", "C-V1"], "invalid selectors")
    Assertion.eq([item.column for item in directive.selectors], [29, 35], "invalid selector columns")
    Assertion.eq(directive.reason, "table", "invalid reason")
    Assertion(directive.comment.alone and not directive.comment.own_line, "a trailing comment holding only the directive is alone, not own-line")


def JT_directive_case_and_spacing() -> None:
    """
        `jccs` and the verbs match without regard to case; spaces are allowed after `jccs:` and around selectors.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("x;  /* JCCS :  Ignore[ C-F4 ,C-L3 ] */\n")
    Assertion.eq(_messages(found), [], "a valid directive was refused")
    Assertion.eq([item.text for item in found.directives[0].selectors], ["C-F4", "C-L3"], "spaces were kept in the selectors")


def JT_directive_reason_needs_space() -> None:
    """
        A reason follows `--` after at least one space; other text after `]` is invalid; an `ignore-end` drops its
        reason.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_messages(_c("x; // jccs: ignore[C-L3]-- no\n")), ["unexpected text after the directive"], "text glued to ] accepted")
    Assertion.eq(_messages(_c("x; // jccs: ignore[C-L3] because\n")), ["unexpected text after the directive"], "prose after ] accepted")
    Assertion.eq(_c("x; // jccs: ignore[C-L3] --  spaced  \n").directives[0].reason, "spaced", "the reason is trimmed")
    found: DirectiveFile = _c("/* jccs: ignore-begin[C-L3] -- why */\nx;\n/* jccs: ignore-end[C-L3] -- ignored */\n")
    Assertion.eq(found.directives[0].end.reason if found.directives[0].end else None, "", "an ignore-end keeps no reason")


def JT_directive_malformed_is_reported() -> None:
    """
        A comment that starts with `jccs:` or `jccs ` and does not parse is invalid, never prose: space before `[`,
        unknown verb, empty selector, wildcards.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_messages(_c("x; // jccs: ignore [C-F4]\n")), ["malformed jccs directive"], "a space before [ was accepted")
    Assertion.eq(_messages(_c("x; // jccs: skip[C-F4]\n")), ["unknown directive verb 'skip'"], "an unknown verb was accepted")
    Assertion.eq(_messages(_c("x; // jccs: ignore[C-F4,]\n")), ["empty selector"], "an empty selector was accepted")
    Assertion.eq(_messages(_c("x; // jccs: ignore[C-F*]\n")), ["selector 'C-F*' uses a wildcard"], "a glob was accepted")
    Assertion.eq(_messages(_c("x; // jccs: ignore[*]\n")), ["selector '*' uses a wildcard"], "a blanket selector was accepted")
    Assertion.eq(_c("x; // jccs: ignore [C-F4]\n").directives, (), "a malformed directive applies")


def JT_directive_prose_is_not_a_directive() -> None:
    """
        A comment where `jccs` is not at the start of the body, or is followed by another word, is prose, also when
        the body starts with the word `JCCS` and a sentence; `jccs ignore[...]` without its colon is a malformed
        directive.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("x; // see jccs: ignore[C-F4]\ny; // jccsfoo\nz; // the jccs tool\n// JCCS modules the forkserver imports [once]\n"
                              "/* JCCS reads the file */\n")
    Assertion.eq((found.directives, found.problems), ((), ()), "prose was read as a directive")
    typo: DirectiveFile = _c("int a; // jccs ignore[C-F4] -- legacy\n")
    Assertion.eq(_messages(typo), ["malformed jccs directive"], "a directive without its colon was not reported")


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def JT_directive_never_in_strings() -> None:
    """
        Text in a string or a character literal is never read as a directive (INVARIANT of plan 25, section 18).

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c('char *s = "// jccs: ignore[C-L3]";\nchar *t = "/* jccs: ignore[C-L3] */";\n')
    Assertion.eq((found.directives, found.problems), ((), ()), "a string was read as a directive")


def JT_directive_second_segment_of_line_comment() -> None:
    """
        A directive after another line comment marker inside the same comment is read; it is not alone in its
        comment.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("x; // other note  // jccs: ignore[C-L1]\n")
    Assertion.eq(len(found.directives), 1, "the second segment was not read")
    Assertion(not found.directives[0].comment.alone, "a directive after other text is not alone")


def JT_directive_block_continuation_lines() -> None:
    """
        Each line of a block comment is a segment; a leading `*` of a continuation line is skipped.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("/*\n * jccs: ignore-next[C-F4] -- generated\n */\nint f(void);\n")
    Assertion.eq(len(found.directives), 1, "a directive on a continuation line was not read")
    Assertion.eq((found.directives[0].line, found.directives[0].first), (2, 4), "invalid line or next line")


def JT_directive_pre_scan() -> None:
    """
        The pre-scan finds a directive start (`jccs:`, or `jccs <verb>[`) without regard to case and the literal
        markers of native forms; a file that only names `jccs` elsewhere is skipped.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(has_candidate("x; // JCCS: ignore[C-F4]"), "an upper-case directive was missed")
    Assertion(not has_candidate("int main(void);"), "a file without directive was flagged")
    Assertion(has_candidate("x = 1  # noqa: E501", ("noqa",)), "a native marker was missed")
    Assertion(has_candidate("x; // jccs ignore[C-F4]"), "a directive without its colon was missed")
    Assertion(not has_candidate("import jccs_api\npath = '.JCCS/jccs.ini'  # JCCS reads it\n"), "a file that only names jccs was flagged")


def JT_directive_text_fallback() -> None:
    """
        A language without tokens (Make) reads own-line comments and trailing markers followed by `jccs`.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _make("# jccs: ignore-file[C-G1] -- generated\nall:\n\techo hi  # jccs: ignore[C-F3]\n\techo 'a#jccs'\n")
    Assertion.eq([(item.verb, item.line, item.first, item.last) for item in found.directives],
                 [(DirectiveVerb.IGNORE_FILE, 1, 1, 4), (DirectiveVerb.IGNORE, 3, 3, 3)], "invalid Makefile directives")
    Assertion.eq(found.problems, (), "a marker without a space before it was read")


# ---------------------------------------------------------------------------
# Scopes
# ---------------------------------------------------------------------------

def JT_directive_next_skips_blank_and_comments() -> None:
    """
        `ignore-next` covers the next line that holds code, skipping blank lines and comment-only lines, so that
        directives stack.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("// jccs: ignore-next[C-F4]\n\n// jccs: ignore-next[C-L3] -- long\n// reason\nint f(void);\n")
    Assertion.eq([(item.first, item.last) for item in found.directives], [(5, 5), (5, 5)], "next-line scope does not skip blank and comment lines")


def JT_directive_line_covers_multiline_token() -> None:
    """
        An `ignore` on the last line of a multi-line token covers every line of that token.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c('char *s = "a\\\nb\\\nc"; // jccs: ignore[C-L3]\n')
    Assertion.eq((found.directives[0].first, found.directives[0].last), (1, 3), "the multi-line token was not covered")


def JT_directive_blocks_pair_and_nest() -> None:
    """
        A block covers the lines between its begin and its end; the end repeats the selectors in any order and
        case; blocks nest; an unpaired end and a never closed begin are invalid and cover nothing.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("/* jccs: ignore-begin[C-L3, C-V1] */\n/* jccs: ignore-begin[C-F4] */\nx;\n/* jccs: ignore-end[C-F4] */\n"
                              "y;\n/* jccs: ignore-end[c-v1, C-L3] */\n")
    Assertion.eq(_messages(found), [], "valid blocks were refused")
    Assertion.eq(sorted((item.first, item.last) for item in found.directives), [(2, 5), (3, 3)], "invalid block scopes")
    found = _c("/* jccs: ignore-begin[C-L3] */\nx;\n/* jccs: ignore-end[C-V1] */\n")
    Assertion.eq(_messages(found), ["ignore-begin is never closed", "ignore-end without a matching ignore-begin"], "unpaired blocks accepted")
    Assertion.eq(found.directives, (), "an unpaired block covers lines")


def JT_directive_file_position() -> None:
    """
        `ignore-file` stands before the first code token (under the header comment); later, it is invalid.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("/*\n** header\n*/\n// jccs: ignore-file[C-G1] -- generated\nint a;\n")
    Assertion.eq([(item.scope, item.first, item.last) for item in found.directives], [(SuppressionScope.FILE, 1, 5)], "invalid file scope")
    late: DirectiveFile = _c("int a;\n// jccs: ignore-file[C-G1]\n")
    Assertion.eq(_messages(late), ["ignore-file stands after the first line of code"], "a late ignore-file was accepted")


def JT_directive_native_separator_pattern() -> None:
    """
        The separator of a native form is a regular expression: commas and spaces both split the names, and each
        name keeps its own column.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("int a; // lint(A1 B2,C3 ,  D4)\n", LINT_FORMS)
    Assertion.eq([(item.text, item.line, item.column) for directive in found.directives for item in directive.selectors],
                 [("A1", 1, 16), ("B2", 1, 19), ("C3", 1, 22), ("D4", 1, 28)], "names or columns of a mixed list")


def JT_directive_native_wrapped_list() -> None:
    """
        A name list wrapped over several lines of one block comment is read whole, each name on its own line; the
        next lines are not read again, and a next-line form covers the line after the comment.

        Returns
        ----------
        None
            Nothing.
    """
    found: DirectiveFile = _c("int a; /* lint(A1,\n   B2\n   C3) */\n", LINT_FORMS)
    Assertion.eq([(item.text, item.line, item.column) for directive in found.directives for item in directive.selectors],
                 [("A1", 1, 16), ("B2", 2, 4), ("C3", 3, 4)], "names of a wrapped list")
    Assertion.eq([(item.form, item.first, item.last) for item in found.directives], [("lint", 1, 1)], "a wrapped list was read twice")
    following: DirectiveFile = _c("/*\n * lint-next(A1,\n *   B2)\n */\nint a;\n", LINT_FORMS)
    Assertion.eq([(item.first, [selector.text for selector in item.selectors]) for item in following.directives], [(5, ["A1", "B2"])], "next line of a wrapped form")
    prose: DirectiveFile = _c("int a; /* lint(A1)\n   more text */\n", LINT_FORMS)
    Assertion.eq([[selector.text for selector in item.selectors] for item in prose.directives], [["A1"]], "a closed list read the next line")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/diagnostics/directives.py.
JTT_JCCS_ANALYSIS_Directives: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Directives.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Directives.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Directives))
