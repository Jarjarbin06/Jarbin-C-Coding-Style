from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.constants import ALTERNATIVE_TOKENS
from jccs_cpp.lexer import CppToken, keywords_of, tokenize

from ..helpers import suite_exit_code


def _texts(text: str, standard: int = 20) -> list[str]:
    """
        Texts of the tokens of a text that are not whitespace or newlines.

        Parameters
        ----------
        text : str
            The text.
        standard : int
            C++ standard.

        Returns
        ----------
        list[str]
            The texts.
    """
    return [token.text for token in tokenize(text, standard) if token.kind not in ("whitespace", "newline")]


def _kinds(text: str, standard: int = 20) -> list[tuple[str, str]]:
    """
        (kind, text) of the tokens of a text that are not whitespace or newlines.

        Parameters
        ----------
        text : str
            The text.
        standard : int
            C++ standard.

        Returns
        ----------
        list[tuple[str, str]]
            The pairs.
    """
    return [(token.kind, token.text) for token in tokenize(text, standard) if token.kind not in ("whitespace", "newline")]


def JT_raw_strings() -> None:
    """
        A raw string is one `string` token up to `)` + delimiter + `"`, with no escape or splice inside, prefixes and
        user-defined suffixes included; an unterminated raw string runs to the end of the file.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_texts('x = R"sql(SELECT ")";)sql";'), ["x", "=", 'R"sql(SELECT ")";)sql"', ";"], "delimiter")
    Assertion.eq(_texts('u8R"(a\\\nb)" LR"(\\)" uR"x()x"_s'), ['u8R"(a\\\nb)"', 'LR"(\\)"', 'uR"x()x"_s'], "prefixes, splice, suffix")
    tokens: tuple[CppToken, ...] = tokenize('R"(open\nend')
    Assertion.eq([(token.kind, token.terminated) for token in tokens], [("string", False)], "unterminated")
    Assertion.eq(_texts("R(x) Rx"), ["R", "(", "x", ")", "Rx"], "R alone is an identifier")


def JT_literals() -> None:
    """
        Encoding prefixes, digit separators (C++14), binary and hex-float literals, user-defined literals and the
        literal operator `operator""_km`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_kinds("u8\"a\" u'a' U\"a\" L\"a\""), [("string", 'u8"a"'), ("char", "u'a'"), ("string", 'U"a"'), ("string", 'L"a"')], "prefixes")
    Assertion.eq(_kinds("1'000'000 0b1010'0101 0x1.8p3 1e+5 .5f"), [("number", "1'000'000"), ("number", "0b1010'0101"), ("number", "0x1.8p3"),
                                                                    ("number", "1e+5"), ("number", ".5f")], "numbers")
    Assertion.eq(_kinds("12_km \"abc\"s 1.5_f 'x'_c"), [("number", "12_km"), ("string", '"abc"s'), ("number", "1.5_f"), ("char", "'x'_c")], "UDL")
    Assertion.eq(_kinds('operator""_km operator"" _km'), [("keyword", "operator"), ("string", '""'), ("identifier", "_km"),
                                                         ("keyword", "operator"), ("string", '""'), ("identifier", "_km")], "literal operator")
    Assertion.eq(_texts("1'000", standard=11)[:1], ["1"], "no separator in C++11")
    Assertion.eq([token.terminated for token in tokenize("\"open\n'c")] [:1], [False], "unterminated string")


def JT_punctuators() -> None:
    """
        Longest-match punctuators, `>>` kept as one token, `<::` lexed as `<` then `::`, digraphs with their operator,
        and `<=>` from C++20 only.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_texts("a->*b .* ... <<= >>= :: ->"), ["a", "->*", "b", ".*", "...", "<<=", ">>=", "::", "->"], "longest match")
    Assertion.eq(_texts("vector<vector<int>> v;"), ["vector", "<", "vector", "<", "int", ">>", "v", ";"], ">> lexed")
    Assertion.eq(_texts("vector<::std::string> a<:: b <::> c <:::"), ["vector", "<", "::", "std", "::", "string", ">", "a", "<", "::", "b", "<:", ":>",
                                                                       "c", "<:", "::"], "<:: rule")
    Assertion.eq([(token.text, token.operator) for token in tokenize("<% %> <: :>") if token.kind == "punctuator"],
                 [("<%", "{"), ("%>", "}"), ("<:", "["), (":>", "]")], "digraphs")
    Assertion.eq(_texts("a <=> b"), ["a", "<=>", "b"], "three-way")
    Assertion.eq(_texts("a <=> b", standard=17), ["a", "<=", ">", "b"], "three-way before C++20")


def JT_keywords() -> None:
    """
        Keywords per standard: C++20 keywords are identifiers below C++20; alternative tokens are keywords with their
        operator; contextual keywords stay identifiers.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([token.kind for token in tokenize("concept requires co_await char8_t consteval constinit") if token.kind != "whitespace"],
                 ["keyword"] * 6, "C++20")
    Assertion.eq({token.kind for token in tokenize("concept requires co_await", 17) if token.kind != "whitespace"}, {"identifier"}, "C++17")
    Assertion.eq([(token.kind, token.operator) for token in tokenize("and not xor_eq") if token.kind != "whitespace"],
                 [("keyword", "&&"), ("keyword", "!"), ("keyword", "^=")], "alternative tokens")
    Assertion.eq({token.kind for token in tokenize("override final import module") if token.kind != "whitespace"}, {"identifier"}, "contextual")
    Assertion(set(ALTERNATIVE_TOKENS) <= keywords_of(11) and "concept" not in keywords_of(14), "keyword tables")


def JT_preprocessor_and_comments() -> None:
    """
        Directives with their header names (also inside `__has_include`), macro bodies, line splices, `//` comments
        continued by a splice, block comments, and an unterminated block comment.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "#include <map>\n#if __has_include(<x.h>)\n#define F(x) \\\n  (x)\n#endif\nint a; // c \\\n still comment\n/* b */ /* open"
    tokens: tuple[CppToken, ...] = tokenize(text)
    Assertion.eq([token.text for token in tokens if token.kind == "header_name"], ["<map>", "<x.h>"], "header names")
    Assertion.eq([token.text for token in tokens if token.kind == "directive"], ["#include", "#if", "#define", "#endif"], "directives")
    Assertion.eq([token.text for token in tokens if token.in_macro_body and token.kind not in ("whitespace", "line_splice")], ["(", "x", ")"], "macro body")
    Assertion.eq([token.text for token in tokens if token.kind == "comment"], ["// c \\\n still comment", "/* b */", "/* open"], "comments")
    Assertion.eq([token.terminated for token in tokens if token.kind == "comment"], [True, True, False], "terminated")
    Assertion.eq([token.kind for token in tokens if token.kind == "line_splice"], ["line_splice"], "splice")
    Assertion(all(token.in_directive for token in tokens if token.text in ("F", "<map>")), "directive flags")
    Assertion(not any(token.in_directive for token in tokens if token.text == "a"), "code after directives")
    Assertion.eq([token.text for token in tokenize("a # b\n %: define X\n") if token.kind == "directive"], ["%: define"], "# mid-line, digraph")


def JT_unicode_and_unknown() -> None:
    """
        Unicode identifiers and universal character names are identifiers; stray characters are `unknown` tokens.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_kinds("größe \\u00e9t $ @"), [("identifier", "größe"), ("identifier", "\\u00e9t"), ("unknown", "$"), ("unknown", "@")], "kinds")


def JT_positions_and_lossless() -> None:
    """
        Joining the tokens gives the text back with CRLF, lone CR and tabs; lines, columns and indexes follow the text.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "int a;\r\n\tb = R\"(x\ny)\";\rc"
    tokens: tuple[CppToken, ...] = tokenize(text)
    Assertion.eq("".join(token.text for token in tokens), text, "lossless")
    Assertion.eq([token.index for token in tokens], list(range(len(tokens))), "indexes")
    raw: CppToken = next(token for token in tokens if token.kind == "string")
    Assertion.eq((raw.line, raw.column, raw.end_line, raw.end_column), (2, 6, 3, 4), "raw string position")
    Assertion.eq([(token.line, token.column) for token in tokens if token.text == "c"], [(4, 1)], "lone CR")
    for sample in ("", "\n", "'", "\"", "R\"", "/*", "\\", "#", "u8", "0x", "'''", "\x00\xff"):
        Assertion.eq("".join(token.text for token in tokenize(sample)), sample, f"lossless {sample!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_cpp.lexer: every row of plan 24 section 5.3.
JTT_CPP_UNITS_Lexer: JarTest = JarTest()
JTT_CPP_UNITS_Lexer.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Lexer.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Lexer))
