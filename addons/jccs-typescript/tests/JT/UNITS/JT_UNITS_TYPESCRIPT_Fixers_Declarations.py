from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.declarations import (AddReadonly, ExportType, FIXERS, LetToConst, NewParens, RemoveConstructor, RemovePublic, SplitDeclarations,
                                                 VarToLet)
from jccs_typescript.verifier import TypeScriptVerifier, proof_of

from ..helpers import assert_fixed, fix_text, suite_exit_code
from .run_primitive import apply_fix, unit_of


# The verifier of the frontend.
VERIFIER: TypeScriptVerifier = TypeScriptVerifier()


def _fixed_twice(fixer: object, text: str, line: int, column: int) -> tuple[str, str]:
    """
        Text after one application of a fixer, and after a second one at the same place (idempotence).

        Parameters
        ----------
        fixer : object
            The fixer.
        text : str
            The content.
        line : int
            1-based line.
        column : int
            1-based column.

        Returns
        ----------
        tuple[str, str]
            (once, twice).
    """
    once: str = apply_fix(fixer, text, line, column)
    return once, apply_fix(fixer, once, line, column)


def JT_fixers_declared() -> None:
    """
        Kinds, languages and proofs: `new_parens` and `namespace_keyword` are the safe fixers of the family (tree proof).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["new_parens", "split_declarations", "var_to_let", "let_to_const", "remove_public", "export_type", "add_readonly",
                                                    "remove_constructor", "namespace_keyword", "property_keys"], "kinds")
    Assertion.eq(proof_of(NewParens()), "tree", "new_parens proof")
    for fixer in FIXERS:
        Assertion.eq(fixer.languages, ("typescript",), f"{fixer.kind}: language")


def JT_new_parens() -> None:
    """
        `new_parens` inserts `()` (after type arguments too), is idempotent and proven by the tree proof only.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "const a = new Date;\nconst b = new Map<string, number>;\n"
    once, twice = _fixed_twice(NewParens(), text, 1, 11)
    Assertion.eq(once, "const a = new Date();\nconst b = new Map<string, number>;\n", "first")
    Assertion.eq(twice, once, "idempotent")
    Assertion.eq(apply_fix(NewParens(), text, 2, 11), "const a = new Date;\nconst b = new Map<string, number>();\n", "type arguments")
    Assertion.eq(VERIFIER.prove(unit_of(text), unit_of(once), "tree"), None, "tree proof")
    Assertion(VERIFIER.prove(unit_of(text), unit_of(once), "whitespace") is not None, "not a whitespace edit")
    Assertion.eq(apply_fix(NewParens(), text, 1, 1), text, "nothing at another position")


def JT_keyword_fixers() -> None:
    """
        `var_to_let`, `let_to_const` (only when every declarator qualifies) and `remove_public`.

        Returns
        ----------
        None
            Nothing.
    """
    once, twice = _fixed_twice(VarToLet(), "export {};\nvar a = 1;\na++;\n", 2, 1)
    Assertion.eq((once, twice), ("export {};\nlet a = 1;\na++;\n", "export {};\nlet a = 1;\na++;\n"), "var to let")
    once, twice = _fixed_twice(LetToConst(), "let a = 1;\nconsole.log(a);\n", 1, 5)
    Assertion.eq((once, twice), ("const a = 1;\nconsole.log(a);\n", "const a = 1;\nconsole.log(a);\n"), "let to const")
    Assertion.eq(apply_fix(LetToConst(), "let a = 1, b = 2;\nb++;\n", 1, 5), "let a = 1, b = 2;\nb++;\n", "one declarator written")
    text: str = "class A {\n  public a = 1;\n  constructor(public readonly b: number) {}\n}\n"
    once, twice = _fixed_twice(RemovePublic(), text, 2, 3)
    Assertion.eq((once, twice), ("class A {\n  a = 1;\n  constructor(public readonly b: number) {}\n}\n",) * 2, "member")
    Assertion.eq(apply_fix(RemovePublic(), text, 3, 15), "class A {\n  public a = 1;\n  constructor(readonly b: number) {}\n}\n", "parameter property")


def JT_var_to_let_keywords() -> None:
    """
        `var_to_let` writes `const` when no name of the statement is written again, `let` otherwise, in a module, a
        function, a `for` head and a `for...of` head without closure; the result is idempotent and keeps the bindings.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str, str], ...] = (
        ("export {};\nvar a = 1;\nconsole.log(a);\n", 2, 1, "export {};\nconst a = 1;\nconsole.log(a);\n", "never written: const"),
        ("function f(): void {\n  var a = 1, b = 2;\n  b++;\n  console.log(a, b);\n}\n", 2, 3,
         "function f(): void {\n  let a = 1, b = 2;\n  b++;\n  console.log(a, b);\n}\n", "one name written: let"),
        ("function f(): void {\n  for (var i = 0; i < 3; i++) {\n    console.log(i);\n  }\n}\n", 2, 8,
         "function f(): void {\n  for (let i = 0; i < 3; i++) {\n    console.log(i);\n  }\n}\n", "for head"),
        ("function f(xs: number[]): void {\n  for (var x of xs) {\n    console.log(x);\n  }\n}\n", 2, 8,
         "function f(xs: number[]): void {\n  for (const x of xs) {\n    console.log(x);\n  }\n}\n", "for...of head"),
        ("export var count = 0;\ncount += 1;\n", 1, 8, "export let count = 0;\ncount += 1;\n", "exported"),
    )
    for text, line, column, expected, label in cases:
        once, twice = _fixed_twice(VarToLet(), text, line, column)
        Assertion.eq((once, twice), (expected, expected), label)
        Assertion.eq(VERIFIER.bindings_proof(unit_of(text), unit_of(once)), None, f"{label}: bindings proof")


def JT_var_to_let_refusals() -> None:
    """
        `var_to_let` refuses what ESLint `no-var` refuses: a name declared twice in its function scope, used outside the
        block that declares it, used before its declaration, captured by a closure in a loop, declared without a value
        in a loop, a global of a script, a `switch` case, a body that is not a statement list, a variable named `let`,
        an ambient `var`, and a `var` that redeclares a parameter.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int, int, str], ...] = (
        ("export {};\nvar c = 1;\nvar c = 2;\nconsole.log(c);\n", 2, 1, "redeclared (first)"),
        ("export {};\nvar c = 1;\nvar c = 2;\nconsole.log(c);\n", 3, 1, "redeclared (second)"),
        ("export {};\n{ var k = 2; }\nconsole.log(k);\n", 2, 3, "used outside the block"),
        ("export {};\nfunction f(a: boolean): number {\n  if (a) {\n    var v = 1;\n  }\n  return v;\n}\n", 4, 5, "used after the if block"),
        ("export {};\nconsole.log(t);\nvar t = 1;\n", 3, 1, "used before its declaration"),
        ("export {};\nvar s = s || 1;\n", 2, 1, "self reference in the initializer"),
        ("export {};\nfor (var i = 0; i < 3; i++) {\n  setTimeout(() => console.log(i));\n}\n", 2, 6, "closure in a loop head"),
        ("export {};\nwhile (true) {\n  var w = 1;\n  setTimeout(() => console.log(w));\n}\n", 3, 3, "closure in a loop body"),
        ("export {};\nfor (const x of [1, 2]) {\n  var seen;\n  if (x > 1) seen = x;\n  console.log(seen);\n}\n", 3, 3,
         "no value in a loop"),
        ("var g = 1;\nconsole.log(g);\n", 1, 1, "global of a script"),
        ("export {};\nswitch (1) {\n  case 1:\n    var s = 1;\n    console.log(s);\n}\n", 4, 5, "switch case"),
        ("export {};\nif (Math.random()) var z = 1;\n", 2, 20, "not a statement list"),
        ("export {};\nfunction f(a: number): void {\n  var a = 2;\n  console.log(a);\n}\n", 3, 3, "redeclares a parameter"),
        ("export {};\ndeclare global {\n  var flag: boolean;\n}\n", 3, 3, "ambient"),
    )
    for text, line, column, label in cases:
        Assertion.eq(apply_fix(VarToLet(), text, line, column), text, label)


def JT_let_to_const_redeclared() -> None:
    """
        `let_to_const` refuses a redeclared `let` (the bindings proof finds the duplicate block-scoped declaration) and
        keeps a single `let` fix proven.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "export {};\nlet d = 1;\nlet d = 2;\nconsole.log(d);\n"
    Assertion.eq(apply_fix(LetToConst(), text, 2, 5), text, "first of two")
    Assertion.eq(apply_fix(LetToConst(), text, 3, 5), text, "second of two")
    single: str = "export {};\nlet d = 1;\nconsole.log(d);\n"
    once: str = apply_fix(LetToConst(), single, 2, 5)
    Assertion.eq(once, "export {};\nconst d = 1;\nconsole.log(d);\n", "single")
    Assertion.eq(VERIFIER.bindings_proof(unit_of(single), unit_of(once)), None, "single: bindings proof")


def JT_split_declarations() -> None:
    """
        `split_declarations` repeats the keyword and `export`, keeps the indentation, refuses `for` initialisers and
        statements with comments.

        Returns
        ----------
        None
            Nothing.
    """
    once, twice = _fixed_twice(SplitDeclarations(), "function f(): void {\n  let a = 1, b: number = 2\n}\n", 2, 3)
    Assertion.eq(once, "function f(): void {\n  let a = 1;\n  let b: number = 2;\n}\n", "split")
    Assertion.eq(twice, once, "idempotent")
    Assertion.eq(apply_fix(SplitDeclarations(), "export const a = 1, b = 2;\n", 1, 8), "export const a = 1;\nexport const b = 2;\n", "export")
    loop: str = "for (let i = 0, j = 1; i < j; i++) {}\n"
    Assertion.eq(apply_fix(SplitDeclarations(), loop, 1, 6), loop, "for initialiser")
    commented: str = "let a = 1, // first\n  b = 2;\n"
    Assertion.eq(apply_fix(SplitDeclarations(), commented, 1, 1), "let a = 1; // first\nlet b = 2;\n", "a comment stays with the declarator it follows")


def JT_export_type() -> None:
    """
        `export_type`: `export type` for a single specifier, an inline `type` with several, nothing when already
        type-only.

        Returns
        ----------
        None
            Nothing.
    """
    once, twice = _fixed_twice(ExportType(), "export {Shape} from './types';\n", 1, 9)
    Assertion.eq((once, twice), ("export type {Shape} from './types';\n",) * 2, "single")
    Assertion.eq(apply_fix(ExportType(), "export {Shape, Circle} from './types';\n", 1, 9), "export {type Shape, Circle} from './types';\n", "inline")
    Assertion.eq(apply_fix(ExportType(), "export {type Shape, Circle} from './types';\n", 1, 14), "export {type Shape, Circle} from './types';\n",
                 "already type-only")


def JT_let_to_const_mutable_exports() -> None:
    """
        `let_to_const` fixes a mutable export (TSGOOGLE-S15, plan 28 T-38): `export let x` at the `let`, and the `let`
        of a name exported by `export {x}` (also renamed), only when no name of the statement is written; a second
        pass proposes nothing; the `google` preset loses the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: LetToConst = LetToConst()
    before: str = "/** Count. */\nexport let count = 0;\n"
    once, twice = _fixed_twice(fixer, before, 2, 8)
    Assertion.eq((once, twice), ("/** Count. */\nexport const count = 0;\n",) * 2, "export let")
    assert_fixed(before, once, "TSGOOGLE-S15")
    listed: str = "let total = 0;\nexport {total as sum};\n"
    Assertion.eq(fix_text(fixer, listed, 2, 9), "const total = 0;\nexport {total as sum};\n", "export list")
    for text, label in (("let total = 0;\nexport {total};\ntotal++;\n", "written"), ("let total;\nexport {total};\n", "no initializer"),
                        ("let total = 0, other = 1;\nexport {total};\nother = 2;\n", "another name of the statement written")):
        Assertion.eq(fix_text(fixer, text, 2, 9), text, label)


def JT_add_readonly() -> None:
    """
        `add_readonly` (TSGOOGLE-C13, plan 28 T-47) inserts `readonly` before the name of a property, a static private
        name and a parameter property; refuses decorated properties, a class that stores `this` or gives it to
        `Object.assign`, or writes a computed key of `this`; a second pass proposes nothing; the `google` preset loses
        the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: AddReadonly = AddReadonly()
    before: str = "class Store {\n  private items: string[] = [];\n\n  list(): string[] {\n    return this.items;\n  }\n}\n\nconsole.log(new Store());\n"
    once, twice = _fixed_twice(fixer, before, 2, 11)
    Assertion.eq(once, before.replace("private items", "private readonly items"), "property")
    Assertion.eq(twice, once, "idempotent")
    assert_fixed(before, once, "TSGOOGLE-C13")
    Assertion.eq(fix_text(fixer, "class A {\n  static #n = 1;\n}\n", 2, 10), "class A {\n  static readonly #n = 1;\n}\n", "static private name")
    Assertion.eq(fix_text(fixer, "class A {\n  constructor(private x: number) {}\n}\n", 2, 23), "class A {\n  constructor(private readonly x: number) {}\n}\n",
                 "parameter property")
    refused: list[tuple[str, str]] = [
        ("class A {\n  @Input() private a = 1;\n}\n", "decorated"),
        ("class A {\n  private a = 1;\n  m(): void { const self = this; }\n}\n", "this alias"),
        ("class A {\n  private a = 1;\n  m(): void { Object.assign(this, {a: 2}); }\n}\n", "Object.assign"),
        ("class A {\n  private a = 1;\n  m(k: string): void { this[k] = 2; }\n}\n", "computed key"),
    ]
    for text, label in refused:
        line: str = text.split("\n")[1]
        Assertion.eq(fix_text(fixer, text, 2, line.index("a =") + 1), text, label)


def JT_remove_constructor() -> None:
    """
        `remove_constructor` (TSGOOGLE-C11, plan 28 T-48) removes a constructor that only calls `super` with its
        parameters or does nothing, with its JSDoc and one of the blank lines that would meet, and writes `{}` for a
        class left without members; a second pass proposes nothing; the `google` preset loses the finding and gains
        none.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: RemoveConstructor = RemoveConstructor()
    before: str = "/** Base. */\nexport class Base {}\n\n/** Child. */\nexport class Child extends Base {\n  constructor() {\n    super();\n  }\n}\n"
    once, twice = _fixed_twice(fixer, before, 6, 3)
    Assertion.eq(once, "/** Base. */\nexport class Base {}\n\n/** Child. */\nexport class Child extends Base {}\n", "class left empty")
    Assertion.eq(twice, once, "idempotent")
    assert_fixed(before, once, "TSGOOGLE-C11")
    members: str = "class A {\n  x = 1;\n\n  /** Builds. */\n  constructor() {}\n\n  y = 2;\n}\n"
    Assertion.eq(fix_text(fixer, members, 5, 3), "class A {\n  x = 1;\n\n  y = 2;\n}\n", "JSDoc and one blank line removed")
    first: str = "class A {\n  constructor() {}\n\n  y = 2;\n}\n"
    Assertion.eq(fix_text(fixer, first, 2, 3), "class A {\n  y = 2;\n}\n", "no blank line after the brace")
    typed: str = "class B {\n  constructor(a: string) {}\n}\nclass C extends B {\n  constructor(a: string) {\n    super(a);\n  }\n}\n"
    Assertion.eq(fix_text(fixer, typed, 5, 3), "class B {\n  constructor(a: string) {}\n}\nclass C extends B {}\n", "same parameter types as the base")


def JT_remove_constructor_refusals() -> None:
    """
        `remove_constructor` leaves alone overloads, an accessibility modifier, parameter properties, decorated
        parameters, comments inside, and parameter types that may be narrower than the base class's.

        Returns
        ----------
        None
            Nothing.
    """
    fixer: RemoveConstructor = RemoveConstructor()
    cases: list[tuple[str, int, int, str]] = [
        ("class A {\n  constructor();\n  constructor() {}\n}\n", 3, 3, "overloads"),
        ("class A {\n  protected constructor() {}\n}\n", 2, 3, "accessibility"),
        ("class A {\n  constructor(private x: number) {}\n}\n", 2, 3, "parameter property"),
        ("class A extends B {\n  constructor(@Inject() x: number) {\n    super(x);\n  }\n}\n", 2, 3, "decorated parameter"),
        ("class A {\n  constructor() {\n    // nothing yet\n  }\n}\n", 2, 3, "comment inside"),
        ("class C extends B {\n  constructor(a: 'x') {\n    super(a);\n  }\n}\n", 2, 3, "base outside the file"),
        ("class B {\n  constructor(a: string) {}\n}\nclass C extends B {\n  constructor(a: 'x') {\n    super(a);\n  }\n}\n", 5, 3, "narrower type"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(fixer, text, line, column), text, label)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.declarations (plan 27, section 8): new_parens (tree proof) and the unsafe declaration,
# class and module fixers.
JTT_TYPESCRIPT_UNITS_Fixers_Declarations: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Declarations.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Declarations.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Declarations))
