import random

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_cpp.unit import CppUnit

from ..helpers import analyse, corpus, suite_exit_code


# Seed of the random inputs (the corpus must be the same on every run).
SEED: int = 20261211

# Number of random byte strings analysed.
RANDOM_INPUTS: int = 200

# Committed hostile snippets (plan 24, section 13.2): every lexing trap, unbalanced code, macros everywhere.
HOSTILE: tuple[str, ...] = (
    'auto s = R"delim(unterminated raw string',
    'auto s = R"(a)" R"x(b)x" u8R"(c)" LR"(d)";',
    "int x = 1'000'000 + 0b1010'0101 + 0x1.8p3 + 12_km + 'x'_c + \"s\"s;",
    "vector<vector<vector<int>>> v; a<b<c>>d; x = a >> b; y = a<b>>c;",
    "vector<::std::string> s; int a<:3:>; <% %>",
    "[[nodiscard]] [[using gnu: hot, cold]] [[deprecated(\"x\")]] int f();",
    "auto c = a <=> b; bool d = not a and b or compl c;",
    "class { class { class { void f( {",
    "}}}} ))) ]]] >>> ;;; :: ->",
    "template <template <template <class> class> class> struct X",
    "template <class T, class = std::enable_if_t<(sizeof(T) > 4)>> void f();",
    "a < b < c < d < e > f > g;",
    "#define A(x) x }\n#define B {\nA(B) A( int ) B }\n",
    "#if X\nvoid f() {\n#else\nvoid g() {\n#endif\n}\n",
    "FOO BAR(baz) QUX { MACRO(a, b) } ANOTHER;",
    "int main() { return 0 }",
    "struct S { int a; int b } s;",
    "namespace { namespace { namespace {",
    "operator operator operator() operator\"\" operator<",
    "if (x) else; for (;;;) while () do switch case default: goto;",
    "\r\n\r\r\n\t\f\v // only layout\r\n",
    "﻿int bom;",
    "/* unterminated comment",
    "\"unterminated string\nint x;",
    "'\\",
    "x = [&](auto&&... a) mutable -> decltype(auto) { return (a + ...); }();",
    "co_await co_yield co_return requires concept",
    "using namespace; using = ; typedef ; enum class : int { , };",
    "f(" * 100 + ")" * 99,
    "{" * 500,
    "if (a) " * 300 + "x;",
    "x = " + "a = " * 500 + "1;",
    "int a = " + "!" * 2000 + "b;",
    "void f() {" + " if (a) b(); else" * 400 + " c(); }",
)


def _check(text: str | bytes, label: str) -> CppUnit:
    """
        Analyse a hostile input: no raise, lossless, no internal fallback.

        Parameters
        ----------
        text : str | bytes
            The input.
        label : str
            Label for messages.

        Returns
        ----------
        CppUnit
            The unit.
    """
    unit: CppUnit = analyse(text, "hostile.cpp")
    Assertion.eq("".join(token.text for token in unit.tokens), unit.source.text, f"{label}: lossless")
    Assertion.eq(unit.fallback, "", f"{label}: internal fallback")
    return unit


def JT_hostile_snippets() -> None:
    """
        The committed hostile snippets are analysed without raising, losslessly and without the internal fallback.

        Returns
        ----------
        None
            Nothing.
    """
    for index, text in enumerate(HOSTILE):
        _check(text, f"snippet {index}")


def JT_deep_nesting() -> None:
    """
        10 000-level nesting of braces, parentheses, templates and namespaces gives error nodes, never a recursion
        error.

        Returns
        ----------
        None
            Nothing.
    """
    for opener, closer in (("{", "}"), ("(", ")"), ("a<", ">"), ("namespace n {", "}"), ("[", "]")):
        unit: CppUnit = _check("void f() { x = " + opener * 10000 + "1" + closer * 10000 + "; }\n", f"nesting {opener}")
        Assertion(unit.confidence in ("full", "partial"), "analysed")
    long_chain: CppUnit = _check("void f() {" + " if (a) b(); else" * 2000 + " c(); }", "else-if chain")
    Assertion.eq(long_chain.errors, (), "long else-if chains parse")


def JT_truncated_corpus() -> None:
    """
        Every prefix of every corpus file cut at 40 positions, and every corpus file with its braces removed, is
        analysed without raising and losslessly.

        Returns
        ----------
        None
            Nothing.
    """
    for name, content in corpus().items():
        text: str = content.decode("utf-8")
        for cut in range(0, len(text), max(len(text) // 40, 1)):
            _check(text[:cut], f"{name}[:{cut}]")
        _check(text.replace("{", ""), f"{name} without {{")
        _check(text.replace("}", ""), f"{name} without }}")
        _check(text.replace(";", ""), f"{name} without ;")


def JT_random_bytes() -> None:
    """
        Random byte strings (invalid UTF-8, NUL bytes, C++ punctuation soup) are analysed without raising.

        Returns
        ----------
        None
            Nothing.
    """
    generator: random.Random = random.Random(SEED)
    alphabet: bytes = b"{}()[]<>;:,.*&\"'#\\/ \n\tRu8xX0123456789_abcdefgABC=+-!~?|^%" + bytes(range(0x80, 0x100, 7))
    for index in range(RANDOM_INPUTS):
        size: int = generator.randint(0, 400)
        data: bytes = bytes(generator.choice(alphabet) for _ in range(size)) if index % 2 else generator.randbytes(size)
        _check(data, f"random {index}")


def JT_crlf_bom_empty() -> None:
    """
        CRLF files, files with a BOM, and empty files analyse like their LF equivalents.

        Returns
        ----------
        None
            Nothing.
    """
    for name, content in corpus().items():
        crlf: CppUnit = _check(content.replace(b"\n", b"\r\n"), f"{name} CRLF")
        Assertion.eq(len(crlf.errors), 0, f"{name} CRLF: no error")
        bom: CppUnit = _check(b"\xef\xbb\xbf" + content, f"{name} BOM")
        Assertion.eq(len(bom.errors), 0, f"{name} BOM: no error")
    empty: CppUnit = _check(b"", "empty")
    Assertion.eq((empty.tree.children, empty.tokens), ([], ()), "empty file")


def JT_real_world_corpus() -> None:
    """
        Real-world acceptance of plan 24 section 13.2 (CPP-23): open-source C++ projects pinned by commit, downloaded by
        `scripts/corpus.py`. Skipped: the corpus needs the network and is never committed, so it is not part of the
        test suite (see REAL_WORLD_SKIP_REASON).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(False, REAL_WORLD_SKIP_REASON)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Robustness corpus of plan 24 section 13.2: hostile snippets, deep nesting, truncated and broken corpus files, random
# bytes, CRLF, BOM, empty files.
JTT_CPP_UNITS_Robustness: JarTest = JarTest()
JTT_CPP_UNITS_Robustness.fetch()

# Why JT_real_world_corpus is skipped: it needs a network download that the test suite never does.
REAL_WORLD_SKIP_REASON: str = "real-world corpus (CPP-23) needs the network: run by `make corpus`, not by the test suite"
JTT_CPP_UNITS_Robustness.get_tests()["JT_real_world_corpus"].skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Robustness.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Robustness))
