import random

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.unit import TypeScriptUnit

from ..helpers import analyse, assert_lossless, corpus, suite_exit_code


# Seed of the random inputs (the corpus must be the same on every run).
SEED: int = 20261213

# Number of random byte strings analysed.
RANDOM_INPUTS: int = 150

# Depth of the deep-nesting inputs (plan 27, section 13.2).
DEEP: int = 10000

# Committed hostile snippets (plan 27, section 13.2): lexing traps, ASI traps, `<` ambiguities, JSX edge cases,
# unbalanced code.
HOSTILE: tuple[str, ...] = (
    "x = /[/]/; y = a / b / c; z = /=/g; if (a) /re/.test(b) // comment /",
    "t = `${`${`${`${a}`}`}`}` + `${ {a: `}`}.a }`; u = `unterminated ${ x",
    "let m: Map<A, B<C<D>>>= x; a >>>= b >> c >= d; f<<T>(x: T) => T>();",
    "a < b > c; f<T>(x); g<T>; h < i, j > (k); new X<Y>; l<m>`n`;",
    "<T>x; <T,>(y) => y; (a) => b; (a, b); async (x) => x; async(x); async\nx => x;",
    "type = 1; declare = 2; namespace = 3; module.exports = 4; let = 5; let\n[a] = b; abstract\nclass X {}",
    "class A { get; set; static; async; get get() {} set set(v) {} static static() {} readonly readonly = 1; declare declare: 1 }",
    "return\nx; a\n++b; c\n(d); e\n[f]; g\n`h`; do x; while (y) z",
    "class { method(: void {} } function ok() {} interface { x: } type = ; enum { , }",
    "{{{{ }}}} ))) ]]] >>> ;;; :: => ?. ?? @@ ## ...",
    "@ class @1 x @(a b) class Y {}",
    "import { from 'x'; export { as } from; import = require(; export default default;",
    "for (;;;) while () do switch case default: try catch finally if else",
    "\r\n\r\r\n\t\f\v // only layout\r\n  ",
    "﻿const bom = 1;",
    "/* unterminated comment",
    "'unterminated string\nconst x = \"also",
    "/** jsdoc */ /**/ /*/ */ // @ts-ignore\n/// <reference path='x' />",
    "x = 0x; y = 1e; z = 1_; w = 0b2; v = 08.5; u = 1n.toString(); 3in[1]",
    "\\u0061 = 1; \\u{62} = 2; \\ = 3; # = 4; #! = 5",
    "f(" * 100 + ")" * 99,
    "a = " * 500 + "1;",
    "x = " + "!" * 3000 + "y;",
    "if (a) " * 300 + "x;",
    "a ? b : " * 300 + "c;",
    "type T = " + "Array<" * 200 + "string" + ">" * 200 + ";",
    "x = 2 " + "** 2 " * 2000 + ";",
    "x = a" + ".b" * 5000 + ";",
)

# Committed hostile TSX snippets.
HOSTILE_TSX: tuple[str, ...] = (
    "const v = <div className=\"a\\\" b={x > 1 ? 'y' : \"z\"}>{items.map((i) => <span key={i}>{i}</span>)} text's</div>;",
    "const v = <div><span>{y</div>; const w = <a></b>; const u = <>",
    "const v = <a>{/* only comment */}{}</a>; <T,>(x: T) => x; <T extends U>(x) => x;",
    "const v = <a b=<c /> {...d} e-f g:h=\"i\" />; <svg:rect />; <A.B.C></A.B.C>",
    "const v = <p>// not a comment /* nor this */ ` backtick ' quote</p>;",
    "<" * 2000,
    "<a>" * 300 + "x" + "</a>" * 300,
)


def _check(text: str | bytes, path: str, label: str) -> TypeScriptUnit:
    """
        Analyse a hostile input: no raise, lossless, exact positions, no internal fallback.

        Parameters
        ----------
        text : str | bytes
            The input.
        path : str
            Its path (the kind).
        label : str
            Label for messages.

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    unit: TypeScriptUnit = analyse(text, path)
    assert_lossless(unit, label)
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
        _check(text, "hostile.ts", f"hostile {index}")
    for index, text in enumerate(HOSTILE_TSX):
        _check(text, "hostile.tsx", f"hostile tsx {index}")


def JT_deep_nesting() -> None:
    """
        10 000 levels of nesting (parentheses, brackets, braces, arrays, objects, JSX, templates, types) become error
        nodes instead of a recursion error.

        Returns
        ----------
        None
            Nothing.
    """
    inputs: dict[str, str] = {
        "parentheses": "x = " + "(" * DEEP + "1" + ")" * DEEP + ";",
        "braces": "{" * DEEP + "}" * DEEP,
        "arrays": "x = " + "[" * DEEP + "]" * DEEP + ";",
        "objects": "x = " + "{a: " * DEEP + "1" + "}" * DEEP + ";",
        "functions": "function f() {" * DEEP + "}" * DEEP,
        "templates": "x = " + "`${" * DEEP + "1" + "}`" * DEEP + ";",
        "types": "type T = " + "{a: " * DEEP + "1" + "}" * DEEP + ";",
        "unclosed": "(" * DEEP + "[" * DEEP + "{" * DEEP,
    }
    for label, text in inputs.items():
        unit: TypeScriptUnit = _check(text, "deep.ts", label)
        Assertion(len(unit.errors) >= 1, f"{label}: the nesting limit gives an error node")
    _check("const v = " + "<a>" * DEEP + "</a>" * DEEP + ";", "deep.tsx", "jsx")


def JT_broken_files() -> None:
    """
        Truncated copies of every corpus file, an empty file, CRLF, a BOM, U+2028 line separators and a minified
        single long line are analysed without raising and losslessly.

        Returns
        ----------
        None
            Nothing.
    """
    for name, content in corpus().items():
        for cut in (1, 3, 7):
            _check(content[:len(content) * cut // 8], name, f"{name} cut {cut}/8")
        _check(content.replace(b"\n", b"\r\n"), name, f"{name} CRLF")
        _check(b"\xef\xbb\xbf" + content, name, f"{name} BOM")
        _check(content.replace(b";\n", b";\xe2\x80\xa8"), name, f"{name} U+2028")
    _check(b"", "empty.ts", "empty file")
    minified: bytes = b";".join(line.strip() for line in corpus()["statements.ts"].splitlines() if line.strip() and not line.strip().startswith(b"//")) * 20
    _check(minified, "bundle.ts", "minified bundle")


def JT_random_bytes() -> None:
    """
        Random byte strings (TypeScript-heavy alphabet and raw bytes) never raise and stay lossless.

        Returns
        ----------
        None
            Nothing.
    """
    generator: random.Random = random.Random(SEED)
    alphabet: bytes = b"abcxyz019_$#@ \t\n\r{}()[]<>/\\*+-=!?:;,.`'\"&|^~%" + "é€ ".encode("utf-8")
    for index in range(RANDOM_INPUTS):
        size: int = generator.randint(0, 300)
        if index % 3 == 0:
            data: bytes = bytes(generator.randrange(256) for _ in range(size))
        else:
            data = bytes(generator.choice(alphabet) for _ in range(size))
        _check(data, "random.tsx" if index % 2 else "random.ts", f"random {index}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Hostile corpus of plan 27 section 13.2: the frontend never raises, stays lossless, and turns deep nesting into
# error nodes.
JTT_TYPESCRIPT_UNITS_Robustness: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Robustness.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Robustness.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Robustness))
