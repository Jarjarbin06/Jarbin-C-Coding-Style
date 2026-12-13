from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.frontend import Health
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.verifier import TypeScriptVerifier, jsdoc_content, proof_of

from ..helpers import analyse, suite_exit_code


# The verifier under test.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()

# Layout-only edits: both `same_program` and the whitespace proof accept them.
WHITESPACE_EDITS: tuple[tuple[str, str, str], ...] = (
    ("if (a) {\n  b();\n}\n", "if (a) {\n    b();\n}\n", "reindent"),
    ("function f()\n{\n  return 1;\n}\n", "function f() {\n  return 1;\n}\n", "brace joined"),
    ("f( a,b );\n", "f(a, b);\n", "spacing"),
    ("class A {\n  a() {}\n  b() {}\n}\n", "class A {\n  a() {}\n\n  b() {}\n}\n", "blank line"),
    ("let x = 1 // c\n", "let x = 1  // c\n", "space before a comment"),
    ("const v = <p>{a}</p>;\n", "const v = <p>{ a }</p>;\n", "space inside a JSX expression"),
)

# Token edits the normalised tree proves equal: the whitespace proof refuses them, the tree proof accepts them.
TREE_EDITS: tuple[tuple[str, str, str], ...] = (
    ("let s = \"a'b\";\n", "let s = 'a\\'b';\n", "requote"),
    ("let s = '\\x0a\\u000A';\n", "let s = '\\n\\n';\n", "escapes"),
    ("let t = `a\\x41${b}`;\n", "let t = `aA${b}`;\n", "template escapes"),
    ("let n = 0X1F + 0B1 + 0O7;\n", "let n = 0x1F + 0b1 + 0o7;\n", "number prefixes"),
    ("let a = 1\nlet b = 2\n", "let a = 1;\nlet b = 2;\n", "ASI to explicit"),
    ("class K {}\n;\nclass L { a() {}; b() {} }\n", "class K {}\nclass L { a() {} b() {} }\n", "empty statements and class elements"),
    ("const k = class {}\n", "const k = class {};\n", "class expression semicolon"),
    ("let a = new X;\n", "let a = new X();\n", "new parentheses"),
    ("let c = (a) => a;\n", "let c = a => a;\n", "arrow parameter"),
    ("let a = <T>x;\n", "let a = x as T;\n", "type assertion"),
    ("let a = <T>['x'];\n", "let a = ['x'] as T;\n", "type assertion of an array"),
    ("let a = ((b)) + (c * d);\n", "let a = b + c * d;\n", "redundant parentheses"),
    ("type T = (string | number)[];\nlet u: (A);\n", "type T = (string | number)[];\nlet u: A;\n", "type parentheses"),
    ("if ((a = b)) {}\n", "if (a = b) {}\n", "condition parentheses"),
    ("/** Doc. */\nlet x;\n", "/**\n * Doc.\n */\nlet x;\n", "JSDoc form"),
    ("/**\n * @param a the first\n *  value\n */\nfunction f(a) {}\n", "/**\n * @param a the first\n *     value\n */\nfunction f(a) {}\n", "JSDoc wrap indent"),
    ("interface I { a: 1, b: 2 }\n", "interface I { a: 1; b: 2 }\n", "member separators"),
    ("switch (x) {\n  case 1:\n    f();\n    break;\n}\n", "switch (x) {\n  case 1:\n    f();\n    break;\n  default:\n}\n", "empty trailing default (TS3)"),
    ("switch (x) {\n  case 1:\n}\n", "switch (x) {\n  case 1:\n  default: ;\n}\n", "default with an empty statement (TS3)"),
    ("if (typeof x == 'string' || typeof y != typeof z) {}\n", "if (typeof x === 'string' || typeof y !== typeof z) {}\n", "typeof equality (TS3)"),
    ("let a = 'a' == ('b') && 1 != -2 && 1n == 2n && true != false && null == null && `x${y}` == 'z';\n",
     "let a = 'a' === ('b') && 1 !== -2 && 1n === 2n && true !== false && null === null && `x${y}` === 'z';\n", "literals of one type (TS3)"),
    ("class A {\n  'foo'() {}\n  ['bar']() {}\n  'b' = 1;\n  get [ 'c' ]() { return 1; }\n}\n", "class A {\n  foo() {}\n  bar() {}\n  b = 1;\n  get c() { return 1; }\n}\n",
     "class member names by value (TS3)"),
    ("const o = {'x': 1, ['y']: 2, '__proto__': p, 'm'() {}};\nconst {'k': v} = o;\n", "const o = {x: 1, y: 2, __proto__: p, m() {}};\nconst {k: v} = o;\n",
     "object and pattern names by value (TS3)"),
    ("interface I {\n  'p'?: string;\n  ['q'](): void;\n}\nenum E { 'a' = 1 }\n", "interface I {\n  p?: string;\n  q(): void;\n}\nenum E { a = 1 }\n",
     "signature and enum member names by value (TS3)"),
)

# Edits both proofs refuse.
REFUSED_EDITS: tuple[tuple[str, str, str], ...] = (
    ("function f() {\n  return x;\n}\n", "function f() {\n  return\n  x;\n}\n", "line break after return"),
    ("x\n++y\n", "x++\ny\n", "line break moving ++"),
    ("a = b\n(c)\n", "a = b;\n(c)\n", "semicolon that splits a call"),
    ("let a = 1 + 2;\n", "let a = 1 - 2;\n", "operator"),
    ("let s = 'a';\n", "let s = 'b';\n", "string value"),
    ("let n = 1;\n", "let n = 2;\n", "number value"),
    ("let a = (1 + 2) * 3;\n", "let a = 1 + 2 * 3;\n", "meaningful parentheses"),
    ("(a?.b).c;\n", "a?.b.c;\n", "parentheses ending an optional chain"),
    ("('use strict');\n", "'use strict';\n", "parenthesised string statement"),
    ("let r = String.raw`\\x41`;\n", "let r = String.raw`A`;\n", "raw text of a tagged template"),
    ("// note\nx;\n", "// note x;\n", "code moved into a line comment"),
    ("/* a */ x;\n", "/* b */ x;\n", "comment text"),
    ("/** a */ x;\n", "/** b */ x;\n", "JSDoc content"),
    ("while (x);\n", "while (x) {}\n", "empty statement that is a body"),
    ("switch (x) {\n  case 1:\n    f();\n}\n", "switch (x) {\n  case 1:\n    f();\n  default:\n    g();\n}\n", "a default that runs code"),
    ("switch (x) {\n  case 1:\n    f();\n}\n", "switch (x) {\n  default:\n  case 1:\n    f();\n}\n", "an empty default that is not last"),
    ("let a = x == 'a';\n", "let a = x === 'a';\n", "an operand of unknown type"),
    ("let a = 1 == '1' || typeof x == 1;\n", "let a = 1 === '1' || typeof x === 1;\n", "operands of two types"),
    ("let a = null == undefined;\n", "let a = null === undefined;\n", "null against undefined"),
    ("let a = tag`x` == 'x';\n", "let a = tag`x` === 'x';\n", "a tagged template"),
    ("class A {\n  ['constructor']() {}\n}\n", "class A {\n  constructor() {}\n}\n", "a computed constructor name (TS3)"),
    ("const o = {['__proto__']: p};\n", "const o = {__proto__: p};\n", "a computed __proto__ name (TS3)"),
    ("const o = {'a-b': 1, '1': 2, [k]: 3};\n", "const o = {a: 1, 1: 2, k: 3};\n", "names of other values (TS3)"),
    ("const o = {'a': 1};\n", "const o = {b: 1};\n", "another property name"),
)


def _units(before: str, after: str, path: str = "sample.ts") -> tuple[Any, Any]:
    """
        Units of the text before and after an edit.

        Parameters
        ----------
        before : str
            Original text.
        after : str
            Edited text.
        path : str
            Relative path.

        Returns
        ----------
        tuple[Any, Any]
            The units.
    """
    return analyse(before, path), analyse(after, path)


def JT_whitespace_edits_accepted() -> None:
    """
        Layout-only edits pass the whitespace proof, the tree proof and `same_program`.

        Returns
        ----------
        None
            Nothing.
    """
    for before, after, label in WHITESPACE_EDITS:
        old, new = _units(before, after, "sample.tsx")
        Assertion.eq((VERIFIER.prove(old, new, "whitespace"), VERIFIER.prove(old, new, "tree"), VERIFIER.same_program(old, new)), (None, None, None), label)


def JT_tree_edits_accepted() -> None:
    """
        Each normalisation of the tree proof accepts its edit, which the whitespace proof refuses; `same_program`
        accepts them through the tree proof.

        Returns
        ----------
        None
            Nothing.
    """
    for before, after, label in TREE_EDITS:
        old, new = _units(before, after)
        Assertion.eq(len(old.errors) + len(new.errors), 0, f"{label}: parses")
        Assertion(VERIFIER.prove(old, new, "whitespace") is not None, f"{label}: whitespace proof refuses")
        Assertion.eq(VERIFIER.prove(old, new, "tree"), None, f"{label}: tree proof accepts")
        Assertion.eq(VERIFIER.same_program(old, new), None, f"{label}: same program")


def JT_refused_edits() -> None:
    """
        Edits that change the program are refused by both proofs, with the reasons of both in `same_program`.

        Returns
        ----------
        None
            Nothing.
    """
    for before, after, label in REFUSED_EDITS:
        old, new = _units(before, after)
        Assertion(VERIFIER.prove(old, new, "whitespace") is not None, f"{label}: whitespace proof refuses")
        Assertion(VERIFIER.prove(old, new, "tree") is not None, f"{label}: tree proof refuses")
        Assertion(VERIFIER.same_program(old, new) is not None and "; " in VERIFIER.same_program(old, new), f"{label}: refused with both reasons")


def JT_asi_and_jsx_reasons() -> None:
    """
        The whitespace proof names the cause: a semicolon insertion change, a JSX text change (JSX text is compared
        with its whitespace), a `//` comment that no longer ends its line.

        Returns
        ----------
        None
            Nothing.
    """
    old, new = _units("function f() {\n  return x;\n}\n", "function f() {\n  return\n  x;\n}\n")
    Assertion("semicolon insertion" in VERIFIER.whitespace_proof(old, new), "ASI reason")
    old, new = _units("const v = <p>\n  hi</p>;\n", "const v = <p>\n    hi</p>;\n", "sample.tsx")
    Assertion(VERIFIER.whitespace_proof(old, new).startswith("JSX text changed"), "JSX reason")
    Assertion(VERIFIER.tree_proof(old, new) is not None, "JSX text in the tree proof")
    old, new = _units("let a = 1; // c\nlet b;\n", "let a = 1; // c\nlet b;\n")
    Assertion.eq(VERIFIER.same_program(old, new), None, "same text")


def JT_health() -> None:
    """
        `health` counts the error nodes and the top-level items (comments and empty statements excluded); a fix that
        adds an error node is refused by both proofs, one in an already broken file is judged on its edit.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(VERIFIER.health(analyse("// c\na();\n;\nclass A {}\n")), Health(0, 2), "items")
    old, new = _units("let a = (1);\n", "let a = (1;\n")
    Assertion(VERIFIER.prove(old, new, "tree") is not None and "parse errors" in VERIFIER.same_program(old, new), "new error refused")
    old, new = _units("class B { m(: void {} }\nif (a) {\n  b();\n}\n", "class B { m(: void {} }\nif (a) {\n    b();\n}\n")
    Assertion.eq(VERIFIER.same_program(old, new), None, "broken file, layout edit")


def JT_proof_declaration() -> None:
    """
        A fixer declares its proof in `proof` (`whitespace` by default); `prove` checks one proof and refuses an
        unknown one; the frontend gives the verifier.

        Returns
        ----------
        None
            Nothing.
    """
    class Whitespace:
        """
            A fixer without proof declaration.
        """

    class Tree:
        """
            A fixer that needs the tree proof.

            Attributes
            ----------
            proof : str
                `tree`.
        """

        proof: str = "tree"

    Assertion.eq((proof_of(Whitespace), proof_of(Tree()), proof_of(type("Odd", (), {"proof": "magic"}))), ("whitespace", "tree", "whitespace"), "declared proofs")
    old, new = _units("let a = 1;\n", "let a = 2;\n")
    try:
        VERIFIER.prove(old, new, "magic")
    except ValueError:
        pass
    else:
        Assertion(False, "an unknown proof is accepted")
    Assertion(isinstance(TypeScriptFrontend().verifier(), TypeScriptVerifier), "frontend verifier")
    Assertion.eq((jsdoc_content("/** a */"), jsdoc_content("/**\n *  a\n   *b\n */"), jsdoc_content("/***/")), (("a",), ("a", "b"), ()), "JSDoc content")


def JT_bindings_proof() -> None:
    """
        `bindings_proof` accepts a keyword change that keeps every binding (next to a duplicate it leaves alone), and
        refuses a duplicate block-scoped declaration it creates or changes, a reference that no longer resolves to its declaration, a new temporal-dead-zone read and a parse
        error. A closure in a loop keeps its bindings: the fixer refuses it, not the proof.

        Returns
        ----------
        None
            Nothing.
    """
    accepted: tuple[tuple[str, str, str], ...] = (
        ("export {};\nlet a = 1;\nconsole.log(a);\n", "export {};\nconst a = 1;\nconsole.log(a);\n", "let to const"),
        ("function f(): void {\n  var a = 1;\n  a++;\n}\n", "function f(): void {\n  let a = 1;\n  a++;\n}\n", "var to let"),
        ("for (var i = 0; i < 3; i++) {\n  setTimeout(() => i);\n}\n", "for (let i = 0; i < 3; i++) {\n  setTimeout(() => i);\n}\n",
         "closure in a loop (bindings kept)"),
        ("let d = 1;\nlet d = 2;\n", "let d = 1;\nlet d = 2;\n", "same text"),
        ("let d = 1;\nlet d = 2;\nlet a = 1;\n", "let d = 1;\nlet d = 2;\nconst a = 1;\n", "a duplicate the fix leaves alone"),
    )
    for before, after, label in accepted:
        Assertion.eq(VERIFIER.bindings_proof(*_units(before, after)), None, label)
    refused: tuple[tuple[str, str, str, str], ...] = (
        ("var c = 1;\nvar c = 2;\n", "let c = 1;\nlet c = 2;\n", "declared twice", "redeclared let"),
        ("let d = 1;\nlet d = 2;\n", "const d = 1;\nlet d = 2;\n", "declared twice", "redeclared const"),
        ("function f(a: number): void {\n  var a = 2;\n}\n", "function f(a: number): void {\n  let a = 2;\n}\n", "declared twice", "parameter"),
        ("{\n  var x = 1;\n  {\n    var x = 2;\n  }\n}\n", "{\n  let x = 1;\n  {\n    var x = 2;\n  }\n}\n", "hoisted through",
         "var hoisted through a let"),
        ("{ var k = 2; }\nconsole.log(k);\n", "{ let k = 2; }\nconsole.log(k);\n", "no longer resolves", "used outside the block"),
        ("function f(): void {\n  console.log(t);\n  var t = 1;\n}\n", "function f(): void {\n  console.log(t);\n  let t = 1;\n}\n",
         "before its declaration", "dead zone"),
        ("let a = 1;\n", "let a = ;\n", "parse errors", "parse error"),
    )
    for before, after, reason, label in refused:
        result: str | None = VERIFIER.bindings_proof(*_units(before, after))
        Assertion(result is not None and reason in result, f"{label}: {result}")


def JT_span_proof() -> None:
    """
        `span_proof` (plan 28, TS4) accepts a change inside the span (a function written as an arrow, a statement
        removed with its line), and refuses a change of text outside the span, a token that crosses its edge, a change
        of the parse outside it (semicolon insertion, a call that stops being one) and a parse error.

        Returns
        ----------
        None
            Nothing.
    """
    arrow_before: str = "f(function (x) {\n  return x;\n});\n"
    arrow_after: str = "f((x) => {\n  return x;\n});\n"
    Assertion.eq(VERIFIER.span_proof(*_units(arrow_before, arrow_after), 2, 30), None, "function to arrow")
    removed_before: str = "a();\ndebugger;\nb();\n"
    Assertion.eq(VERIFIER.span_proof(*_units(removed_before, "a();\nb();\n"), 5, 15), None, "line removed")
    Assertion.eq(VERIFIER.span_proof(*_units(removed_before, removed_before), 5, 15), None, "same text")
    refused: tuple[tuple[str, str, int, int, str, str], ...] = (
        (removed_before, "a();\nc();\n", 5, 15, "outside the edited span", "text outside"),
        ("let a = 'xy';\n", "let a = 'x';\n", 9, 11, "crosses an edge", "token cut by the span"),
        ("a\ndebugger\n(x)\n", "a\n(x)\n", 2, 11, "parse outside", "semicolon insertion"),
        ("x = function () {}\n(y);\n", "x = () => {}\n(y);\n", 4, 18, "parse", "the call is gone"),
        ("let a = 1;\n", "let a = ;\n", 8, 9, "parse errors", "parse error"),
    )
    for before, after, start, end, reason, label in refused:
        result: str | None = VERIFIER.span_proof(*_units(before, after), start, end)
        Assertion(result is not None and reason in result, f"{label}: {result}")


def JT_deep_trees() -> None:
    """
        Deep trees are compared without recursion errors.

        Returns
        ----------
        None
            Nothing.
    """
    deep: str = "x = " + "[" * 90 + "1" + "]" * 90 + ";\n"
    old, new = _units(deep, deep.replace("1", " 1 "))
    Assertion.eq((VERIFIER.prove(old, new, "whitespace"), VERIFIER.prove(old, new, "tree")), (None, None), "deep arrays")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.verifier: the whitespace and normalised-tree proofs (plan 27, section 5.9).
JTT_TYPESCRIPT_UNITS_Verifier: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Verifier.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Verifier.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Verifier))
