from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.directives import collect_directives, collect_includes, collect_macros
from sources.analysis.lexer import tokenize
from sources.analysis.tokens import Token
from sources.enums import TokenKind
from tests.JT.helpers import suite_exit_code


# Source covering every token kind, used by several tests.
SAMPLE: str = (
    "#include <stdio.h>\n"
    "#define MAX(a, b) ((a) > (b) ? \\\n (a) : (b))\n"
    "/* block */ int main(void) // line\n"
    "{\n"
    "\tchar *s = u8\"a\\\"b\";\n"
    "    return L'x' + 0x1Fu + 1.5e-3 + .5;\n"
    "}\n"
)


def _significant(text: str) -> list[Token]:
    """
        Tokens of a text that are not trivia.

        Parameters
        ----------
        text : str
            Source text.

        Returns
        ----------
        list[Token]
            The tokens.
    """
    return [token for token in tokenize(text) if not token.is_trivia]


# ---------------------------------------------------------------------------
# Losslessness
# ---------------------------------------------------------------------------

def JT_lexer_lossless() -> None:
    """
        Concatenating the tokens gives the source back exactly, even for broken input.

        Returns
        ----------
        None
            Nothing.
    """
    sources: list[str] = [SAMPLE, "", "\"open\n/* open", "a\r\nb\rc\f@`$\\\n", "#\n# 12\n%:define X 1\n"]
    for source in sources:
        Assertion.eq("".join(token.text for token in tokenize(source)), source, f"lexer lost text of {source!r}")


def JT_lexer_positions() -> None:
    """
        Lines and columns are 1-based, and columns count code points.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = _significant("int  é = 1;\n  x;\n")
    Assertion.eq((tokens[1].text, tokens[1].line, tokens[1].column), ("é", 1, 6), "invalid identifier position")
    Assertion.eq((tokens[2].column, tokens[2].end_column), (8, 9), "invalid punctuator span")
    Assertion.eq((tokens[5].line, tokens[5].column), (2, 3), "invalid position on second line")


# ---------------------------------------------------------------------------
# Token kinds
# ---------------------------------------------------------------------------

def JT_lexer_kinds() -> None:
    """
        Keywords, identifiers, numbers, literals and punctuators get their kinds.

        Returns
        ----------
        None
            Nothing.
    """
    kinds = {token.text: token.kind for token in _significant(SAMPLE)}
    Assertion(kinds["int"] is TokenKind.KEYWORD, "int is not a keyword")
    Assertion(kinds["main"] is TokenKind.IDENTIFIER, "main is not an identifier")
    Assertion(kinds["0x1Fu"] is TokenKind.NUMBER, "hexadecimal number not recognised")
    Assertion(kinds["1.5e-3"] is TokenKind.NUMBER, "exponent number not recognised")
    Assertion(kinds[".5"] is TokenKind.NUMBER, "leading-dot number not recognised")
    Assertion(kinds["u8\"a\\\"b\""] is TokenKind.STRING, "prefixed string with escaped quote not recognised")
    Assertion(kinds["L'x'"] is TokenKind.CHAR, "wide character not recognised")


def JT_lexer_comments() -> None:
    """
        Line and block comments are COMMENT tokens; a block comment spans lines.

        Returns
        ----------
        None
            Nothing.
    """
    comments = [token for token in tokenize("/* a\nb */ x // c\n") if token.kind is TokenKind.COMMENT]
    Assertion.eq(len(comments), 2, "invalid comment count")
    Assertion(comments[0].is_block_comment and comments[0].end_line == 2, "invalid block comment span")
    Assertion(not comments[1].is_block_comment, "line comment seen as block")


def JT_lexer_unterminated() -> None:
    """
        Unterminated literals and comments are flagged, never raised.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize("\"abc\n'x\n/* end")
    flags = [(token.kind, token.terminated) for token in tokens if not token.is_trivia or token.kind is TokenKind.COMMENT]
    Assertion.eq(flags, [(TokenKind.STRING, False), (TokenKind.CHAR, False), (TokenKind.COMMENT, False)], "invalid unterminated flags")
    Assertion(all(token.terminated for token in tokenize("\"a\\\\\" '\\'' /**/")), "terminated literals flagged")


def JT_lexer_multi_char_punctuators() -> None:
    """
        The longest punctuator wins.

        Returns
        ----------
        None
            Nothing.
    """
    texts = [token.text for token in _significant("a <<= b->c ... d++ && e")]
    Assertion.eq(texts, ["a", "<<=", "b", "->", "c", "...", "d", "++", "&&", "e"], "invalid punctuator split")


# ---------------------------------------------------------------------------
# Directives
# ---------------------------------------------------------------------------

def JT_lexer_directive_flags() -> None:
    """
        Directive lines (with their continuations) are flagged; macro bodies are flagged separately.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize(SAMPLE)
    directive_texts = [token.text for token in tokens if token.kind is TokenKind.DIRECTIVE]
    Assertion.eq(directive_texts, ["#include", "#define"], "invalid directive tokens")
    headers = [token.text for token in tokens if token.kind is TokenKind.HEADER_NAME]
    Assertion.eq(headers, ["<stdio.h>"], "invalid header name")
    body = [token.text for token in tokens if token.in_macro_body and not token.is_trivia]
    Assertion.eq(body[0], "(", "macro body does not start after the parameters")
    Assertion.eq(body[-1], ")", "macro body lost its continuation line")
    main = next(token for token in tokens if token.text == "main")
    Assertion(not main.in_directive and main.is_significant, "code after a directive flagged")


def JT_lexer_hash_not_directive() -> None:
    """
        A `#` that does not start a line (after code) is a punctuator, not a directive.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = _significant("x # y\n  #define Z\n")
    Assertion(tokens[1].kind is TokenKind.PUNCTUATOR, "mid-line # read as directive")
    Assertion(any(token.kind is TokenKind.DIRECTIVE for token in tokenize("x # y\n  #define Z\n")), "indented directive missed")


def JT_directives_depth_and_parts() -> None:
    """
        Directives know their conditional depth; macros and includes are split into their parts.

        Returns
        ----------
        None
            Nothing.
    """
    tokens = tokenize("#ifndef A\n#define A\n#if B\n#include \"x.h\"\n#else\n#endif\n#endif\n#define F(x, y) x\n")
    directives = collect_directives(tokens)
    Assertion.eq([(item.name, item.depth) for item in directives], [
        ("ifndef", 0), ("define", 1), ("if", 1), ("include", 2), ("else", 1), ("endif", 1), ("endif", 0), ("define", 0),
    ], "invalid directive depths")
    macros = collect_macros(directives)
    Assertion.eq([(macro.name, macro.parameters) for macro in macros], [("A", None), ("F", ("x", "y"))], "invalid macros")
    includes = collect_includes(directives)
    Assertion.eq([(item.target, item.system) for item in includes], [("x.h", False)], "invalid includes")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/lexer.py and sources/analysis/directives.py.
JTT_JCCS_ANALYSIS_Lexer: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Lexer.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Lexer.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Lexer))
