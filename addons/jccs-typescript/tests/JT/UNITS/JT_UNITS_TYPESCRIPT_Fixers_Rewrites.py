from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.classes import InlineAccessors, MemberToLocal, MoveFieldInitializer
from jccs_typescript.fixers.code import ErrorCause, ForInToKeys, MoveDefaultLast, NumberParse
from jccs_typescript.fixers.declarations import PropertyKeys
from jccs_typescript.fixers.exports import ExportAfterDestructuring
from jccs_typescript.fixers.functions import PatternDefault, RestParameter
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import analyse, assert_fixed, fix_text, suite_exit_code, unsafe_fix_run


def _refused(fixer: Any, cases: tuple[tuple[str, int, int, str], ...], parameters: dict[str, Any] | None = None) -> None:
    """
        Assert that a fixer proposes nothing for each case.

        Parameters
        ----------
        fixer : Any
            The fixer.
        cases : tuple[tuple[str, int, int, str], ...]
            (text, line, column, label) of each refused case.
        parameters : dict[str, Any] | None
            Parameters of the check that reported it.

        Returns
        ----------
        None
            Nothing.
    """
    for text, line, column, label in cases:
        Assertion.eq(fix_text(fixer, text, line, column, parameters=parameters), text, f"refused: {label}")


def _checked(fixer: Any, before: str, line: int, column: int, expected: str, again: tuple[int, int], parameters: dict[str, Any] | None = None) -> None:
    """
        Assert the good case of a fixer: the expected text, then nothing more at the same place (idempotence).

        Parameters
        ----------
        fixer : Any
            The fixer.
        before : str
            Text before.
        line : int
            Line of the diagnostic.
        column : int
            Column of the diagnostic.
        expected : str
            Text after.
        again : tuple[int, int]
            Position of the second pass.
        parameters : dict[str, Any] | None
            Parameters of the check.

        Returns
        ----------
        None
            Nothing.
    """
    after: str = fix_text(fixer, before, line, column, parameters=parameters)
    Assertion.eq(after, expected, f"{fixer.kind}: fixed")
    Assertion.eq(fix_text(fixer, after, again[0], again[1], parameters=parameters), after, f"{fixer.kind}: idempotent")


def JT_property_keys_member() -> None:
    """
        `property_keys` for TSGOOGLE-C23 (T-09, safe, tree proof): a quoted or computed string class member name becomes
        an identifier, with a space after a glued modifier; refused for an invalid identifier, `constructor`, a
        computed non-string key and a comment in the brackets.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: PropertyKeys = PropertyKeys()
    member: dict[str, str] = {"check": "class_member_names"}
    Assertion.eq(proof_of(fixer), "tree", "declared proof")
    before: str = "/** A. */\nexport class A {\n  /** Bar. */\n  'bar'(): number {\n    return 1;\n  }\n}\n"
    after: str = "/** A. */\nexport class A {\n  /** Bar. */\n  bar(): number {\n    return 1;\n  }\n}\n"
    _checked(fixer, before, 4, 3, after, (4, 3), member)
    Assertion(TypeScriptVerifier().prove(analyse(before), analyse(after), "tree") is None, "tree proof")
    assert_fixed(before, after, "TSGOOGLE-C23")
    Assertion.eq(fix_text(fixer, "class A {\n  ['baz'] = 2;\n}\n", 2, 4, parameters=member), "class A {\n  baz = 2;\n}\n", "computed string")
    Assertion.eq(fix_text(fixer, "class A {\n  get'q'() { return 1; }\n}\n", 2, 6, parameters=member), "class A {\n  get q() { return 1; }\n}\n", "glued modifier")
    _refused(fixer, (("class A {\n  'a-b' = 1;\n}\n", 2, 3, "not an identifier"), ("class A {\n  '1' = 1;\n}\n", 2, 3, "number"),
                     ("class A {\n  'constructor'() {}\n}\n", 2, 3, "constructor"), ("class A {\n  [key] = 1;\n}\n", 2, 4, "computed name"),
                     ("class A {\n  [/* k */ 'a'] = 1;\n}\n", 2, 12, "comment in the brackets")), member)


def JT_property_keys_object() -> None:
    """
        `property_keys` for TSGOOGLE-V13 (T-35) unquotes every key when all are identifiers, else quotes the identifier
        keys; refused for `__proto__` and a shorthand property to quote. For TSGOOGLE-V16 (T-34) `{a: a}` and
        `{'b': b = 1}` become shorthand; refused for a rename and a computed key.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: PropertyKeys = PropertyKeys()
    mixed: dict[str, str] = {"check": "mixed_quoting"}
    _checked(fixer, "const o = {a: 1, 'b': 2, c};\n", 1, 18, "const o = {a: 1, b: 2, c};\n", (1, 18), mixed)
    _checked(fixer, "const o = {a: 1, 'b-c': 2, d: 3};\n", 1, 12, "const o = {'a': 1, 'b-c': 2, 'd': 3};\n", (1, 12), mixed)
    assert_fixed("/** O. */\nexport const o = {a: 1, 'b': 2};\n", "/** O. */\nexport const o = {a: 1, b: 2};\n", "TSGOOGLE-V13")
    _refused(fixer, (("const o = {a: 1, 'b-c': 2, c};\n", 1, 12, "shorthand to quote"), ("const o = {a: 1, '__proto__': null};\n", 1, 18, "__proto__")), mixed)
    shorthand: dict[str, str] = {"check": "parameter_shorthand"}
    text: str = "function f({a: a, 'b': b = 1, c: d}: T) {}\n"
    _checked(fixer, text, 1, 13, "function f({a, 'b': b = 1, c: d}: T) {}\n", (1, 13), shorthand)
    Assertion.eq(fix_text(fixer, text, 1, 19, parameters=shorthand), "function f({a: a, b = 1, c: d}: T) {}\n", "quoted key with a default")
    _refused(fixer, ((text, 1, 31, "rename"), ("function f({['a']: a}: T) {}\n", 1, 13, "computed key")), shorthand)


def JT_number_parse() -> None:
    """
        `number_parse` (T-23) writes `Number(s)` for `parseFloat(s)`, `Number.parseFloat(s)` and `parseInt(s, 10)`;
        refused for another radix, no radix, a shadowed `Number` and a spread.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: NumberParse = NumberParse()
    _checked(fixer, "const a = parseFloat(s);\n", 1, 11, "const a = Number(s);\n", (1, 11))
    Assertion.eq(fix_text(fixer, "const a = parseInt(s, 10);\n", 1, 11), "const a = Number(s);\n", "parseInt with radix 10")
    Assertion.eq(fix_text(fixer, "const a = Number.parseFloat(s);\n", 1, 11), "const a = Number(s);\n", "Number.parseFloat")
    assert_fixed("/** P. */\nexport function p(s: string): number {\n  return parseFloat(s);\n}\n",
                 "/** P. */\nexport function p(s: string): number {\n  return Number(s);\n}\n", "TSGOOGLE-P10")
    _refused(fixer, (("const a = parseInt(s, 16);\n", 1, 11, "radix 16"), ("const a = parseInt(s);\n", 1, 11, "no radix"),
                     ("const Number = 1;\nconst a = parseFloat(s);\n", 2, 11, "shadowed Number"), ("const a = parseFloat(...s);\n", 1, 11, "spread")))


def JT_error_cause() -> None:
    """
        `error_cause` (T-25) wraps a caught or `Error`-typed identifier in `{cause: e}`; refused for a value not known
        to be an error, a member expression and a project error class.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: ErrorCause = ErrorCause()
    _checked(fixer, "try { f(); } catch (err) { throw new Error('m', err); }\n", 1, 49, "try { f(); } catch (err) { throw new Error('m', {cause: err}); }\n", (1, 49))
    Assertion.eq(fix_text(fixer, "function g(e: TypeError) { return new Error('a', e); }\n", 1, 50),
                 "function g(e: TypeError) { return new Error('a', {cause: e}); }\n", "typed parameter")
    _refused(fixer, (("function g(x: string) { return new Error('a', x); }\n", 1, 47, "not an error"), ("function g(o) { return new Error('a', o.e); }\n", 1, 39, "member"),
                     ("class MyError extends Error {}\ntry {} catch (e) { throw new MyError('m', e); }\n", 2, 43, "project class")))


def JT_move_default_last() -> None:
    """
        `move_default_last` (T-26) moves the default clause with its comment before the closing brace; refused when the
        default shares a group, falls through, follows a group that falls into it, or the last clause falls through.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: MoveDefaultLast = MoveDefaultLast()
    before: str = "switch (x) {\n  case 0:\n    a();\n    break;\n  // Fallback.\n  default:\n    b();\n    break;\n  case 1:\n    c();\n    break;\n}\n"
    after: str = "switch (x) {\n  case 0:\n    a();\n    break;\n  case 1:\n    c();\n    break;\n  // Fallback.\n  default:\n    b();\n    break;\n}\n"
    _checked(fixer, before, 6, 3, after, (9, 3))
    _refused(fixer, (("switch (x) {\n  case 0:\n  default:\n    b();\n    break;\n  case 1:\n    c();\n    break;\n}\n", 3, 3, "shares a group"),
                     ("switch (x) {\n  default:\n    b();\n  case 1:\n    c();\n    break;\n}\n", 2, 3, "falls through"),
                     ("switch (x) {\n  case 0:\n    a();\n  default:\n    b();\n    break;\n  case 1:\n    c();\n    break;\n}\n", 4, 3, "previous falls in"),
                     ("switch (x) {\n  default:\n    b();\n    break;\n  case 1:\n    c();\n}\n", 2, 3, "last falls through")))


def JT_for_in_to_keys() -> None:
    """
        `for_in_to_keys` (T-36) iterates `Object.keys(obj)`; refused for `let` heads, arrays and a shadowed `Object`.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: ForInToKeys = ForInToKeys()
    _checked(fixer, "for (const k in obj) {\n  f(k);\n}\n", 1, 1, "for (const k of Object.keys(obj)) {\n  f(k);\n}\n", (1, 1))
    _refused(fixer, (("for (let k in obj) {}\n", 1, 1, "let head"), ("const arr = [1];\nfor (const i in arr) {}\n", 2, 1, "array"),
                     ("function g(xs: number[]) {\n  for (const i in xs) {}\n}\n", 2, 3, "array type"),
                     ("const Object = 1;\nfor (const k in o) {}\n", 2, 1, "shadowed Object")))


def JT_rest_parameter() -> None:
    """
        `rest_parameter` (T-19) adds `...args: unknown[]` and rewrites every `arguments` (arrows inside included);
        refused with parameters, an escaping or written `arguments`, an `args` name and an accessor.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: RestParameter = RestParameter()
    before: str = "function sum(): number {\n  let t = 0;\n  for (let i = 0; i < arguments.length; i++) {\n    t += Number(arguments[i]);\n  }\n  return t;\n}\n"
    after: str = "function sum(...args: unknown[]): number {\n  let t = 0;\n  for (let i = 0; i < args.length; i++) {\n    t += Number(args[i]);\n  }\n  return t;\n}\n"
    _checked(fixer, before, 3, 23, after, (3, 23))
    Assertion.eq(fix_text(fixer, "class A { m(): void { f(...arguments); } }\n", 1, 28), "class A { m(...args: unknown[]): void { f(...args); } }\n", "method and spread")
    _refused(fixer, (("function g() { return arguments; }\n", 1, 23, "escaping"), ("function g(a) { return arguments[0]; }\n", 1, 25, "parameters"),
                     ("function g() { const args = 1; return arguments[0]; }\n", 1, 39, "args collision"), ("function g() { arguments[0] = 1; }\n", 1, 16, "written"),
                     ("class A { get x() { return arguments.length; } }\n", 1, 28, "accessor")))


def JT_pattern_default() -> None:
    """
        `pattern_default` (T-33) moves the values of the default into the pattern and defaults the parameter to `[]` or
        `{}`; refused for a value reading another parameter, a hole, a key the pattern does not name.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: PatternDefault = PatternDefault()
    _checked(fixer, "function d([a, b]: number[] = [1, 2]) {}\n", 1, 31, "function d([a = 1, b = 2]: number[] = []) {}\n", (1, 31))
    Assertion.eq(fix_text(fixer, "function d({a, b: c}: T = {a: 1, b: x}) {}\n", 1, 27), "function d({a = 1, b: c = x}: T = {}) {}\n", "object pattern")
    assert_fixed("/** D. */\nexport function d([a, b]: number[] = [1, 2]): number {\n  return a + b;\n}\n",
                 "/** D. */\nexport function d([a = 1, b = 2]: number[] = []): number {\n  return a + b;\n}\n", "TSGOOGLE-V8")
    _refused(fixer, (("function d(x: number, {a}: T = {a: x}) {}\n", 1, 32, "reads a parameter"), ("function d([a, , b]: number[] = [1, 2]) {}\n", 1, 33, "hole"),
                     ("function d({a}: T = {a: 1, c: 2}) {}\n", 1, 21, "key not in the pattern")))


def JT_export_after_destructuring() -> None:
    """
        `export_after_destructuring` (T-37) declares the names then exports them in a list after a trailing comment;
        refused for a statement not at the top level.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: ExportAfterDestructuring = ExportAfterDestructuring()
    before: str = "const s = {x: 1, y: 2};\n\n/** D. */\nexport const {x, y: z} = s; // values\n"
    after: str = "const s = {x: 1, y: 2};\n\n/** D. */\nconst {x, y: z} = s; // values\nexport {x, z};\n"
    _checked(fixer, before, 4, 14, after, (4, 7))
    _refused(fixer, (("namespace N {\n  export const {a} = o;\n}\n", 2, 16, "nested"),))


def JT_class_rewrites() -> None:
    """
        T-51 moves a field initializer reading a parameter property into the constructor, T-56 inlines trivial
        accessors, T-57 makes a member used only in the constructor local; each with its refusals, and the `google`
        preset fix run gains no finding and is idempotent.

        Returns
        ----------
        None
            Nothing.
    """
    initializer: dict[str, str] = {"check": "initializer_reads_parameter_property"}
    mover: MoveFieldInitializer = MoveFieldInitializer()
    before: str = "class A {\n  y: number = this.p * 2;\n\n  constructor(private readonly p: number) {}\n}\n"
    after: str = "class A {\n  y: number;\n\n  constructor(private readonly p: number) {\n    this.y = this.p * 2;\n  }\n}\n"
    Assertion.eq(fix_text(mover, before, 2, 15, parameters=initializer), after, "T-51 moved")
    _refused(mover, (("class A {\n  y = this.p * 2;\n\n  constructor(private p: number) {}\n}\n", 2, 7, "no type"),
                     ("class A {\n  y: number = this.p;\n  z: number = this.y;\n\n  constructor(private p: number) {}\n}\n", 2, 15, "read by another field")), initializer)
    accessors: str = ("class A {\n  private _x = 0;\n\n  /** The x. */\n  get x(): number {\n    return this._x;\n  }\n\n  set x(v: number) {\n    this._x = v;\n  }\n\n"
                      "  bump(): void {\n    this._x++;\n  }\n}\n")
    inlined: str = "class A {\n  /** The x. */\n  x = 0;\n\n  bump(): void {\n    this.x++;\n  }\n}\n"
    Assertion.eq(fix_text(InlineAccessors(), accessors, 5, 7), inlined, "T-56 inlined")
    _refused(InlineAccessors(), ((accessors.replace("class A {", "class A extends B {"), 5, 7, "extends"),
                                 (accessors + "class C extends A {}\n", 5, 7, "subclassed"), (accessors.replace("private _x", "private readonly _x"), 5, 7, "readonly")))
    local: str = "class A {\n  private total: number;\n\n  constructor(start: number) {\n    this.total = start * 2;\n    f(this.total);\n  }\n}\n"
    Assertion.eq(fix_text(MemberToLocal(), local, 2, 11), "class A {\n  constructor(start: number) {\n    const total: number = start * 2;\n    f(total);\n  }\n}\n", "T-57 field")
    Assertion.eq(fix_text(MemberToLocal(), "class A {\n  constructor(private p: number) {\n    f(this.p);\n  }\n}\n", 2, 23),
                 "class A {\n  constructor(p: number) {\n    f(p);\n  }\n}\n", "T-57 parameter property")
    _refused(MemberToLocal(), ((local.replace("f(this.total)", "this.total = 1"), 2, 11, "written twice"), (local.replace("f(this.total)", "this.total()"), 2, 11, "called"),
                               (local.replace("start * 2", "total"), 2, 11, "name read in the constructor")))
    for text in (before.replace("class A", "/** A. */\nexport class A"), accessors.replace("class A", "/** A. */\nexport class A")):
        fixed, kinds, _ = unsafe_fix_run(text)
        Assertion(fixed != text and kinds, "fix run applies")
        assert_fixed(text, fixed, "TSGOOGLE-C17" if "this.p" in text else "TSGOOGLE-C21")
        Assertion.eq(unsafe_fix_run(fixed)[1], [], "second run idle")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the priority-3 rewrite fixers of plan 28 (milestone M6): keys, numbers, errors, switch order, loops,
# parameters, destructured exports and class members.
JTT_TYPESCRIPT_UNITS_Fixers_Rewrites: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Rewrites.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Rewrites.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Rewrites))
