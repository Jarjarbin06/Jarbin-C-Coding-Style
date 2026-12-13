from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import run_check
from jccs_typescript.addon import ADDON
from jccs_typescript.fixers.code import (AssertionToAnnotation, ConcatToTemplate, ConstructorToLiteral, DropNew, ErrorNew, ExplicitCoercion, OmitDestructured,
                                         PlainEnum, SpreadCall)

from ..helpers import assert_fixed, fix_text, preset_config, rule_findings, suite_exit_code


# The fixers under test (plan 28, M4).
SPREAD: SpreadCall = SpreadCall()
COERCION: ExplicitCoercion = ExplicitCoercion()
TEMPLATE: ConcatToTemplate = ConcatToTemplate()
ENUM: PlainEnum = PlainEnum()
ANNOTATION: AssertionToAnnotation = AssertionToAnnotation()
DROP_NEW: DropNew = DropNew()
LITERAL: ConstructorToLiteral = ConstructorToLiteral()
OMIT: OmitDestructured = OmitDestructured()


def _refused(fixer: Any, cases: list[tuple[str, int, int, str]]) -> None:
    """
        Assert that a fixer proposes nothing for each case.

        Parameters
        ----------
        fixer : Any
            The fixer.
        cases : list[tuple[str, int, int, str]]
            (text, line, column, label) of each case.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, column, label in cases:
        Assertion.eq(fix_text(fixer, text, line, column), text, label)


def JT_spread_call() -> None:
    """
        `f.apply(null, [..])`, `f.apply(undefined, arguments)` and `obj.m.apply(obj, [..])` become spread calls
        (TSGOOGLE-F15, plan 28 T-18); idempotent; refused for another receiver, an `args` that is not an array literal
        or `arguments`, an optional call and a comment.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "export const max = Math.max.apply(null, [1, 2]);\n"
    after: str = fix_text(SPREAD, before, 1, 20)
    Assertion.eq(after, "export const max = Math.max(...[1, 2]);\n", "null receiver")
    Assertion.eq(fix_text(SPREAD, after, 1, 20), after, "idempotent")
    assert_fixed("/** Max. */\n" + before, "/** Max. */\n" + after, "TSGOOGLE-F15")
    Assertion.eq(fix_text(SPREAD, "function f(): void {\n  g.apply(undefined, arguments);\n}\n", 2, 3), "function f(): void {\n  g(...arguments);\n}\n", "arguments")
    Assertion.eq(fix_text(SPREAD, "obj.m.apply(obj, [1]);\n", 1, 1), "obj.m(...[1]);\n", "same receiver")
    _refused(SPREAD, [
        ("obj.m.apply(other, [1]);\n", 1, 1, "other receiver"),
        ("f.apply(null, values);\n", 1, 1, "values not known to be an array"),
        ("f?.apply(null, [1]);\n", 1, 1, "optional call"),
        ("f.apply(null, /* why */ [1]);\n", 1, 1, "comment"),
    ])


def JT_explicit_coercion() -> None:
    """
        `'' + x`, `x + ''`, `x += ''` and `+x` become `String(x)`, `x = String(x)` and `Number(x)` (TSGOOGLE-P7,
        TSGOOGLE-P9, plan 28 T-21); idempotent; refused for a shadowed `String` or `Number` and a comment.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const count = 3;\nexport const text = '' + count;\n"
    after: str = fix_text(COERCION, before, 2, 21)
    Assertion.eq(after, "const count = 3;\nexport const text = String(count);\n", "empty string on the left")
    Assertion.eq(fix_text(COERCION, after, 2, 21), after, "idempotent")
    assert_fixed("/** C. */\n" + before.replace("export const text", "/** T. */\nexport const text"),
                 "/** C. */\n" + after.replace("export const text", "/** T. */\nexport const text"), "TSGOOGLE-P7")
    Assertion.eq(fix_text(COERCION, "let o = c + \"\";\n", 1, 9), "let o = String(c);\n", "empty string on the right")
    Assertion.eq(fix_text(COERCION, "o += '';\n", 1, 1), "o = String(o);\n", "compound assignment")
    Assertion.eq(fix_text(COERCION, "const v = +text;\n", 1, 11), "const v = Number(text);\n", "unary plus")
    _refused(COERCION, [
        ("function String(): void {}\nconst v = '' + 1;\n", 2, 11, "shadowed String"),
        ("const Number = 1;\nconst v = +x;\n", 2, 11, "shadowed Number"),
        ("o.p += '';\n", 1, 1, "member target"),
        ("const v = '' + /* why */ x;\n", 1, 11, "comment"),
    ])


def JT_concat_to_template() -> None:
    """
        A `+` chain of string literals and values becomes a template literal (TSGOOGLE-P3, plan 28 T-22): escapes kept,
        backticks and `${` escaped, templates merged, a value in parentheses written bare; idempotent; refused when the
        chain adds numbers first, spans lines or holds a comment.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const name = 'Ada';\nconst count = 3;\nexport const text = 'Hello ' + name + ', you have ' + count + ' messages';\n"
    after: str = fix_text(TEMPLATE, before, 3, 21)
    Assertion.eq(after, "const name = 'Ada';\nconst count = 3;\nexport const text = `Hello ${name}, you have ${count} messages`;\n", "template")
    Assertion.eq(fix_text(TEMPLATE, after, 3, 21), after, "idempotent")
    assert_fixed(before.replace("export const", "/** T. */\nexport const"), after.replace("export const", "/** T. */\nexport const"), "TSGOOGLE-P3")
    Assertion.eq(fix_text(TEMPLATE, "const t = x + 'a`${b}\\'' + `c${d}` + (e + f);\n", 1, 11), "const t = `${x}a\\`\\${b}\\'c${d}${e + f}`;\n", "escapes")
    _refused(TEMPLATE, [
        ("const t = 1 + 2 + 'a' + 'b';\n", 1, 11, "numbers added first"),
        ("const t = 'a' + x +\n    'b';\n", 1, 11, "multi-line"),
        ("const t = 'a' + /* why */ x + 'b';\n", 1, 11, "comment"),
    ])


def JT_plain_enum() -> None:
    """
        `const enum` becomes `enum`, exported or not (TSGOOGLE-X9, plan 28 T-27); idempotent; refused for
        `declare const enum`.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const enum Color {\n  RED,\n}\nconsole.log(Color.RED);\n"
    after: str = fix_text(ENUM, before, 1, 1)
    Assertion.eq(after, "enum Color {\n  RED,\n}\nconsole.log(Color.RED);\n", "plain")
    Assertion.eq(fix_text(ENUM, after, 1, 1), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-X9")
    Assertion.eq(fix_text(ENUM, "export const enum Color {\n  RED,\n}\n", 1, 8), "export enum Color {\n  RED,\n}\n", "exported")
    _refused(ENUM, [("declare const enum Color {\n  RED,\n}\n", 1, 1, "ambient"), ("const /* why */ enum Color {\n  RED,\n}\n", 1, 1, "comment")])


def JT_assertion_to_annotation() -> None:
    """
        `const x = {...} as Foo;` and `const x = <Foo>{...};` become `const x: Foo = {...};` (TSGOOGLE-X4, plan 28
        T-29); idempotent; refused for an argument, an annotated variable, `as const` and a destructuring.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "interface Foo {\n  bar: number;\n}\nconst foo = {bar: 123} as Foo;\nconsole.log(foo);\n"
    after: str = fix_text(ANNOTATION, before, 4, 13)
    Assertion.eq(after, "interface Foo {\n  bar: number;\n}\nconst foo: Foo = {bar: 123};\nconsole.log(foo);\n", "as")
    Assertion.eq(fix_text(ANNOTATION, after, 4, 18), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-X4")
    Assertion.eq(fix_text(ANNOTATION, "const foo = <Foo>{bar: 123};\n", 1, 18), "const foo: Foo = {bar: 123};\n", "angle brackets")
    _refused(ANNOTATION, [
        ("f({bar: 123} as Foo);\n", 1, 3, "argument"),
        ("const foo: Bar = {bar: 123} as Foo;\n", 1, 18, "annotated"),
        ("const foo = {bar: 123} as const;\n", 1, 13, "as const"),
        ("const {bar} = {bar: 123} as Foo;\n", 1, 15, "pattern"),
    ])


def JT_drop_new() -> None:
    """
        `new String(x)`, `new Number(x)` and `new Boolean(x)` lose `new` (TSGOOGLE-X7, plan 28 T-30); idempotent;
        refused without parentheses, for a shadowed name and for another constructor.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const value = new Number(1).toFixed();\nconsole.log(value);\n"
    after: str = fix_text(DROP_NEW, before, 1, 15)
    Assertion.eq(after, "const value = Number(1).toFixed();\nconsole.log(value);\n", "dropped")
    Assertion.eq(fix_text(DROP_NEW, after, 1, 15), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-X7")
    _refused(DROP_NEW, [
        ("const t = new String;\n", 1, 11, "no parentheses"),
        ("class String {}\nconst t = new String('a');\n", 2, 11, "shadowed"),
        ("const t = new Date(1);\n", 1, 11, "other constructor"),
    ])


def JT_constructor_to_literal() -> None:
    """
        `new Array<T>()` in an initializer becomes `const x: T[] = []` (in parentheses for a union), `Array(a, b)`
        becomes `[a, b]`, `new Object()` and `Object()` become `{}` (`({})` as a statement or an arrow body)
        (TSGOOGLE-V5, TSGOOGLE-V10, plan 28 T-31); idempotent; refused for `Array(n)`, a spread, `Object(x)`, type
        arguments outside an initializer and a shadowed name.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const empty = new Array<number>();\nconsole.log(empty);\n"
    after: str = fix_text(LITERAL, before, 1, 15)
    Assertion.eq(after, "const empty: number[] = [];\nconsole.log(empty);\n", "typed array")
    Assertion.eq(fix_text(LITERAL, after, 1, 15), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-V5")
    assert_fixed("const o = new Object();\nconsole.log(o);\n", fix_text(LITERAL, "const o = new Object();\nconsole.log(o);\n", 1, 11), "TSGOOGLE-V10")
    Assertion.eq(fix_text(LITERAL, "const e = new Array<number | string>();\n", 1, 11), "const e: (number | string)[] = [];\n", "union element")
    Assertion.eq(fix_text(LITERAL, "const p = Array(1, 2);\n", 1, 11), "const p = [1, 2];\n", "elements")
    Assertion.eq(fix_text(LITERAL, "Object();\n", 1, 1), "({});\n", "statement")
    Assertion.eq(fix_text(LITERAL, "const f = () => new Object();\n", 1, 17), "const f = () => ({});\n", "arrow body")
    _refused(LITERAL, [
        ("const s = Array(3);\n", 1, 11, "sized array"),
        ("const s = Array(...xs);\n", 1, 11, "spread"),
        ("const o = Object(x);\n", 1, 11, "Object with an argument"),
        ("f(new Array<number>());\n", 1, 3, "type arguments outside an initializer"),
        ("function g(Array: any): void {\n  const a = new Array();\n}\n", 2, 13, "shadowed"),
    ])


def JT_omit_destructured() -> None:
    """
        An unused element of an array destructuring becomes a hole, an unused last element is dropped with its comma
        and the holes before it (TSGOOGLE-V6, plan 28 T-32); idempotent; refused for a written binding, a default, a
        rest element, a nested pattern and a pattern that would be empty.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "export function f(): void {\n  const [first, second, third] = [1, 2, 3];\n  console.log(first, third);\n}\n"
    after: str = fix_text(OMIT, before, 2, 17)
    Assertion.eq(after, "export function f(): void {\n  const [first, , third] = [1, 2, 3];\n  console.log(first, third);\n}\n", "hole")
    Assertion.eq(fix_text(OMIT, after, 2, 17), after, "idempotent")
    assert_fixed("/** F. */\n" + before, "/** F. */\n" + after, "TSGOOGLE-V6")
    Assertion.eq(fix_text(OMIT, "const [first, second] = [1, 2];\nconsole.log(first);\n", 1, 15), "const [first] = [1, 2];\nconsole.log(first);\n", "last")
    Assertion.eq(fix_text(OMIT, "const [first, , second,] = [1, 2];\nconsole.log(first);\n", 1, 17), "const [first] = [1, 2];\nconsole.log(first);\n",
                 "last with holes and a trailing comma")
    _refused(OMIT, [
        ("let [a, b] = [1, 2];\na++;\nconsole.log(b);\n", 1, 6, "written"),
        ("const [a = f(), b] = [1, 2];\nconsole.log(b);\n", 1, 8, "default"),
        ("const [a, ...b] = [1, 2];\nconsole.log(a);\n", 1, 11, "rest"),
        ("const [first] = [1, 2];\n", 1, 8, "empty pattern"),
    ])


def JT_error_new_member() -> None:
    """
        TSGOOGLE-K10 reports a class reached through a namespace import that extends Error in another file of the
        project (plan 28, T-81), and `error_new` writes `new errors.MyError(...)`; an optional call is refused.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {
        "src/errors.ts": "/** An error. */\nexport class MyError extends Error {}\n\n/** Not an error. */\nexport class Plain {}\n",
        "src/main.ts": "import * as errors from './errors';\n\n/** E. */\nexport const e = errors.MyError('m');\n/** P. */\nexport const p = errors.Plain();\n",
    }
    found: list[tuple[str, int, str]] = [item for item in rule_findings(run_check(files, preset_config("google"), addons=(ADDON,))) if item[2] == "TSGOOGLE-K10"]
    Assertion.eq(found, [("src/main.ts", 4, "TSGOOGLE-K10")], "member error class reported, plain class not")
    text: str = files["src/main.ts"]
    Assertion.eq(fix_text(ErrorNew(), text, 4, 18), text.replace("= errors.MyError", "= new errors.MyError"), "new inserted")
    Assertion.eq(fix_text(ErrorNew(), "const e = errors?.MyError('m');\n", 1, 11), "const e = errors?.MyError('m');\n", "optional call refused")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the expression and declaration fixers of jccs_typescript.fixers.code (plan 28, T-18 to T-32 and T-81).
JTT_TYPESCRIPT_UNITS_Fixers_Expressions: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Expressions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Expressions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Expressions))
