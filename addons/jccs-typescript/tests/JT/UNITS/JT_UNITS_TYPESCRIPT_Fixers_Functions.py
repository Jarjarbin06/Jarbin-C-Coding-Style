from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.functions import FIXERS, ArrowToDeclaration, BlockBody, FunctionToArrow, RemoveTrailingParameters

from ..helpers import assert_fixed, fix_text, preset_codes, suite_exit_code, unsafe_fix_run


# The fixer under test.
FIXER: FunctionToArrow = FunctionToArrow()


def JT_fixers_declared() -> None:
    """
        The family declares `function_to_arrow`, `arrow_to_declaration`, `block_body` and `remove_trailing_parameters`
        for `typescript`, unsafe (no verifier proof of their own).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["function_to_arrow", "arrow_to_declaration", "block_body", "remove_trailing_parameters",
                                                    "rest_parameter", "pattern_default"], "kinds")
    Assertion.eq(FIXER.languages, ("typescript",), "language")
    Assertion(not hasattr(FIXER, "proof") or not isinstance(FIXER.proof, str), "no safe proof declared")


def JT_function_to_arrow() -> None:
    """
        `function (x: T): R { ... }` becomes `(x: T): R => { ... }`, `async`, type parameters and return type kept, a
        name never referred to dropped, and a second pass proposes nothing (idempotence); the `google` preset loses
        the finding and gains none, and a `--fix --unsafe-fixes` run of the `core` preset leaves no finding (the new
        `(x) =>` gets its safe `arrow_parens` fix in the next pass).

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "export const doubled = [1, 2].map(function (x: number): number {\n  return x * 2;\n});\n"
    after: str = fix_text(FIXER, before, 1, 35)
    Assertion.eq(after, "export const doubled = [1, 2].map((x: number): number => {\n  return x * 2;\n});\n", "converted")
    Assertion.eq(fix_text(FIXER, after, 1, 35), after, "idempotent")
    assert_fixed("/** Doubles. */\n" + before, "/** Doubles. */\n" + after, "TSGOOGLE-F3")
    core: str = "const doubled = [1, 2].map(function (x) {\n    return x * 2;\n});\nconsole.log(doubled);\n"
    found: dict[str, int] = preset_codes(core, "core")
    fixed, kinds, left = unsafe_fix_run(core, "core")
    Assertion.eq((fixed, kinds), ("const doubled = [1, 2].map(x => {\n    return x * 2;\n});\nconsole.log(doubled);\n", ["function_to_arrow", "arrow_parens"]), "core run")
    Assertion.eq((found.get("TSCORE-S1"), left.get("TSCORE-S1")), (1, None), "core run fixes TSCORE-S1")
    Assertion.eq({code: count for code, count in left.items() if count > found.get(code, 0)}, {}, "core run: no new finding")
    named: str = "const load = async function loader<T>(value: T): Promise<T> {\n  return value;\n};\n"
    Assertion.eq(fix_text(FIXER, named, 1, 14), "const load = async <T>(value: T): Promise<T> => {\n  return value;\n};\n", "async, named, generic")
    Assertion.eq(fix_text(FIXER, "const id = function <T>(value: T): T {\n  return value;\n};\n", 1, 12, "view.tsx"),
                 "const id = <T,>(value: T): T => {\n  return value;\n};\n", "<T,> in a .tsx file")
    Assertion.eq(fix_text(FIXER, "const f = function (a)\n{\n  return a;\n};\n", 1, 11), "const f = (a) => {\n  return a;\n};\n", "no line break before =>")


def JT_function_to_arrow_parentheses() -> None:
    """
        An arrow gets parentheses where a function expression needed none (operand, callee, object of a member
        access), and none where an assignment expression stands (argument, initializer, conditional branch).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(fix_text(FIXER, "const f = a || function () {};\n", 1, 16), "const f = a || (() => {});\n", "operand")
    Assertion.eq(fix_text(FIXER, "const v = function () { return 1; }();\n", 1, 11), "const v = (() => { return 1; })();\n", "callee")
    Assertion.eq(fix_text(FIXER, "const g = c ? function () {} : null;\n", 1, 15), "const g = c ? () => {} : null;\n", "conditional branch")
    Assertion.eq(fix_text(FIXER, "x = function () {}\n(y);\n", 1, 5), "x = (() => {})\n(y);\n", "a call on the next line stays a call")


def JT_function_to_arrow_refusals() -> None:
    """
        No edit for a generator, a function using `this`, `arguments` (also in a nested arrow), `new.target` or
        `super`, a named expression that calls itself, a `this` parameter, a function called with `new` or whose
        `.prototype` is read (directly or through its variable), an exported variable, and a comment where tokens are
        removed.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, int, int, str]] = [
        ("const g = function* () {\n  yield 1;\n};\n", 1, 11, "generator"),
        ("const f = function () {\n  return this;\n};\n", 1, 11, "this"),
        ("const f = function () {\n  return () => arguments;\n};\n", 1, 11, "arguments in a nested arrow"),
        ("const f = function () {\n  return new.target;\n};\n", 1, 11, "new.target"),
        ("const o = {m: function () {\n  return super.toString();\n}};\n", 1, 15, "super"),
        ("const f = function fact(n: number): number {\n  return n ? n * fact(n - 1) : 1;\n};\n", 1, 11, "own name"),
        ("const f = function (this: Window) {\n  return 1;\n};\n", 1, 11, "this parameter"),
        ("const F = function () {};\nnew F();\n", 1, 11, "called with new"),
        ("const F = function () {};\nF.prototype.x = 1;\n", 1, 11, "prototype"),
        ("const p = new (function () {})();\n", 1, 16, "new on the expression"),
        ("export const f = function () {};\n", 1, 18, "exported"),
        ("const f = function /* why */ () {};\n", 1, 11, "comment in the way"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(FIXER, text, line, column), text, label)
    Assertion.eq(fix_text(FIXER, "const f = 1;\n", 1, 11), "const f = 1;\n", "no function expression at the position")


def JT_function_to_arrow_bind() -> None:
    """
        `function () {...}.bind(this)` becomes an arrow function in the place of the call (TSGOOGLE-F6, plan 28 T-15):
        a use of `this` is kept (the bound `this` is the `this` of an arrow), parentheses are added where the call
        stood as a callee, a function already in parentheses keeps them; idempotent; the `google` preset loses the
        finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    bind: dict[str, str] = {"check": "bind_this"}
    before: str = "class A {\n  x = 1;\n\n  /** Starts. */\n  start(): void {\n    setTimeout(function() {\n      this.x++;\n    }.bind(this), 10);\n  }\n}\n"
    after: str = fix_text(FIXER, before, 6, 16, parameters=bind)
    Assertion.eq(after, "class A {\n  x = 1;\n\n  /** Starts. */\n  start(): void {\n    setTimeout(() => {\n      this.x++;\n    }, 10);\n  }\n}\n", "bound")
    Assertion.eq(fix_text(FIXER, after, 6, 16, parameters=bind), after, "idempotent")
    assert_fixed("/** A. */\nexport " + before, "/** A. */\nexport " + after, "TSGOOGLE-F6")
    Assertion.eq(fix_text(FIXER, "const f = function () { return this; }.bind(this)();\n", 1, 11, parameters=bind),
                 "const f = (() => { return this; })();\n", "callee")
    Assertion.eq(fix_text(FIXER, "const f = (function () { return 1; }).bind(this);\n", 1, 11, parameters=bind), "const f = (() => { return 1; });\n", "parenthesized")


def JT_function_to_arrow_bind_refusals() -> None:
    """
        No edit for `this.method.bind(this)`, `.bind(this, extra)`, `.bind(other)`, a bound function using
        `arguments`, one called with `new`, and a comment in `.bind(this)`; with the `bind_this` check, a function
        expression at the position that is not bound is left alone.

        Returns
        ----------
        None
            Nothing.
    """
    bind: dict[str, str] = {"check": "bind_this"}
    cases: list[tuple[str, int, int, str]] = [
        ("const f = this.m.bind(this);\n", 1, 11, "method reference"),
        ("const f = function () { return 1; }.bind(this, 1);\n", 1, 11, "extra argument"),
        ("const f = function () { return 1; }.bind(other);\n", 1, 11, "other receiver"),
        ("const f = function () { return arguments; }.bind(this);\n", 1, 11, "arguments"),
        ("const F = function () {}.bind(this);\nnew F();\n", 1, 11, "called with new"),
        ("const f = function () {}.bind(/* why */ this);\n", 1, 11, "comment"),
        ("const f = function () {};\n", 1, 11, "not bound"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(FIXER, text, line, column, parameters=bind), text, label)


# The fixers of plan 28 T-16, T-17 and T-20.
ARROW_DECLARATION: ArrowToDeclaration = ArrowToDeclaration()
BLOCK_BODY: BlockBody = BlockBody()
TRAILING: RemoveTrailingParameters = RemoveTrailingParameters()


def JT_arrow_to_declaration() -> None:
    """
        A module-level `const f = <arrow>;` becomes a function declaration (TSGOOGLE-F1, plan 28 T-16): a concise body
        becomes `return expr;` one level deeper, a block body is kept, `export`, `async`, type parameters and the
        return type are kept, a function expression loses `const` and `=`; idempotent; the `google` preset loses the
        finding (a heuristic item) and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "const double = (x: number): number => 2 * x;\n"
    after: str = fix_text(ARROW_DECLARATION, before, 1, 7)
    Assertion.eq(after, "function double(x: number): number {\n  return 2 * x;\n}\n", "concise")
    Assertion.eq(fix_text(ARROW_DECLARATION, after, 1, 10), after, "idempotent")
    used: str = "\nconsole.log(double(2));\n"
    Assertion.eq((preset_codes(before + used).get("TSGOOGLE-F1"), preset_codes(after + used).get("TSGOOGLE-F1")), (1, None), "TSGOOGLE-F1 fixed")
    old: dict[str, int] = preset_codes(before + used)
    Assertion.eq({code: count for code, count in preset_codes(after + used).items() if count > old.get(code, 0)}, {}, "no new finding")
    Assertion.eq(fix_text(ARROW_DECLARATION, "export const triple = function (x: number): number {\n  return 3 * x;\n};\n", 1, 14),
                 "export function triple(x: number): number {\n  return 3 * x;\n}\n", "function expression")
    Assertion.eq(fix_text(ARROW_DECLARATION, "export const f = async <T>(a: T): Promise<T> => {\n  return a;\n};\n", 1, 14),
                 "export async function f<T>(a: T): Promise<T> {\n  return a;\n}\n", "async, generic, block body")
    Assertion.eq(fix_text(ARROW_DECLARATION, "const g = x => ({x});\n", 1, 7), "function g(x) {\n  return {x};\n}\n", "parameter without parentheses")
    Assertion.eq(fix_text(ARROW_DECLARATION, "const g = function* () {\n    yield 1;\n};\n", 1, 7), "function* g() {\n    yield 1;\n}\n", "generator")


def JT_arrow_to_declaration_refusals() -> None:
    """
        No edit for `let`, a typed variable, several declarators, a nested statement, `this`, `arguments`, a named
        function expression, a use before the statement, a concise body over several lines, and a comment in the
        removed tokens.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, int, int, str]] = [
        ("let g = (x: number) => x;\n", 1, 5, "let"),
        ("const g: (x: number) => number = (x) => x;\n", 1, 7, "typed"),
        ("const g = () => 1, h = 2;\n", 1, 7, "two declarators"),
        ("function f(): void {\n  const g = () => 1;\n}\n", 2, 9, "nested"),
        ("const g = () => this;\n", 1, 7, "this"),
        ("const g = function h() {\n  return h;\n};\n", 1, 7, "named expression"),
        ("g();\nconst g = () => 1;\n", 2, 7, "used before"),
        ("const g = (x: number) => x *\n    2;\n", 1, 7, "multi-line body"),
        ("const g = /* why */ () => 1;\n", 1, 7, "comment"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(ARROW_DECLARATION, text, line, column), text, label)


def JT_block_body() -> None:
    """
        A concise arrow body written for its effect becomes a block body (TSGOOGLE-F4, plan 28 T-17), one level deeper
        than the line of the arrow; idempotent; the `google` preset loses the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "let last = 0;\n[1, 2].forEach((x) => last = x);\nconsole.log(last);\n"
    after: str = fix_text(BLOCK_BODY, before, 2, 23)
    Assertion.eq(after, "let last = 0;\n[1, 2].forEach((x) => {\n  last = x;\n});\nconsole.log(last);\n", "block body")
    Assertion.eq(fix_text(BLOCK_BODY, after, 3, 3), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-F4")
    Assertion.eq(fix_text(BLOCK_BODY, "let n = 0;\nconst bump = () => (n++);\n", 2, 21), "let n = 0;\nconst bump = () => {\n  n++;\n};\n", "parentheses dropped")


def JT_block_body_refusals() -> None:
    """
        No edit for an arrow passed to `map`, `then` or `filter` (their callback result is used), a body over several
        lines, and a comment in the body.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, int, int, str]] = [
        ("let last = 0;\n[1].map((x) => last = x);\n", 2, 16, "map"),
        ("let last = 0;\np.then((x) => last = x);\n", 2, 15, "then"),
        ("let last = 0;\n[1].filter((x) => last = x);\n", 2, 19, "filter"),
        ("let last = 0;\nf((x) => last =\n    x);\n", 2, 10, "multi-line"),
        ("let last = 0;\nf((x) => last = /* why */ x);\n", 2, 10, "comment"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(BLOCK_BODY, text, line, column), text, label)


def JT_remove_trailing_parameters() -> None:
    """
        The reported parameter and the ones after it are removed with their `@param` tags (TSGOOGLE-N16, plan 28
        T-20); a trailing comma on the line of the last kept parameter goes too, a multi-line list keeps its layout,
        all parameters can go; idempotent; the `google` preset loses the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = ("/**\n * Doubles.\n * @param value The value.\n * @param _unused Unused.\n *     More.\n * @return The double.\n */\n"
                   "function first(value: number, _unused: number, _more?: string,): number {\n  return value * 2;\n}\n\n/** Value. */\nexport const v = first(1);\n")
    after: str = fix_text(TRAILING, before, 8, 31)
    Assertion.eq(after, "/**\n * Doubles.\n * @param value The value.\n * @return The double.\n */\nfunction first(value: number): number {\n  return value * 2;\n}\n"
                        "\n/** Value. */\nexport const v = first(1);\n", "removed")
    Assertion.eq(fix_text(TRAILING, after, 6, 16), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-N16")
    Assertion.eq(fix_text(TRAILING, "function f(\n    value: number,\n    _unused: number,\n): number {\n  return value;\n}\nf(1);\n", 3, 5),
                 "function f(\n    value: number,\n): number {\n  return value;\n}\nf(1);\n", "multi-line")
    Assertion.eq(fix_text(TRAILING, "function f(_a: number, _b: number,): number {\n  return 1;\n}\nf();\n", 1, 12),
                 "function f(): number {\n  return 1;\n}\nf();\n", "every parameter")
    Assertion.eq(fix_text(TRAILING, "const f = (value: number, _b: number): number => value;\nf(1);\n", 1, 27),
                 "const f = (value: number): number => value;\nf(1);\n", "arrow in a variable")


def JT_remove_trailing_parameters_refusals() -> None:
    """
        No edit for an exported function, a call passing the argument, a function passed as a value, a method, an
        overloaded function, a parameter with a default, a parameter that is used, and a one-line JSDoc holding the
        tag.

        Returns
        ----------
        None
            Nothing.
    """
    body: str = "(value: number, _unused: number): number {\n  return value;\n}\n"
    cases: list[tuple[str, int, int, str]] = [
        ("export function first" + body, 1, 38, "exported"),
        ("function first" + body + "first(1, 2);\n", 1, 31, "argument passed"),
        ("function first" + body + "[1].map(first);\n", 1, 31, "passed as a value"),
        ("class A {\n  m(value: number, _unused: number): number {\n    return value;\n  }\n}\n", 2, 20, "method"),
        ("function first(value: number): number;\nfunction first(value: number, _unused?: number): number {\n  return value;\n}\n", 2, 31, "overload"),
        ("function first(value: number, _unused = g()): number {\n  return value;\n}\n", 1, 31, "default"),
        ("function first(value: number, _unused: number): number {\n  return value + _unused;\n}\n", 1, 31, "used"),
        ("/** @param _unused Unused. */\nfunction first" + body, 2, 31, "one-line JSDoc"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(TRAILING, text, line, column), text, label)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.functions: the function fixers (plan 28, T-14 to T-17, T-20 and TS7).
JTT_TYPESCRIPT_UNITS_Fixers_Functions: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Functions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Functions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Functions))
