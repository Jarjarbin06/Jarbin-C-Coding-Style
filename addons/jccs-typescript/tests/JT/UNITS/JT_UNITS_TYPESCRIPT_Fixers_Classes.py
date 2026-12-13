from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.classes import FIXERS, MoveFieldInitializer, ParameterProperty, StaticReceiver

from ..helpers import assert_fixed, fix_text, suite_exit_code


# The fixers under test (plan 28, T-49, T-50, T-54).
PROPERTY: ParameterProperty = ParameterProperty()
INITIALIZER: MoveFieldInitializer = MoveFieldInitializer()
RECEIVER: StaticReceiver = StaticReceiver()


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


def JT_fixers_declared() -> None:
    """
        The family declares `parameter_property`, `move_field_initializer` and `static_receiver` for `typescript`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["parameter_property", "move_field_initializer", "static_receiver", "inline_accessors",
                                                    "member_to_local"], "kinds")
    Assertion(all(fixer.languages == ("typescript",) for fixer in FIXERS), "language")


def JT_parameter_property() -> None:
    """
        A field copied from a constructor parameter becomes a parameter property with the visibility and `readonly` of
        the field, the body `{}` when it is left empty (TSGOOGLE-C14, plan 28 T-49); idempotent; refused for a field
        with a JSDoc, a different parameter name or type, a written parameter, and an assignment after other code.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "class A {\n  private readonly x: number;\n\n  constructor(x: number) {\n    this.x = x;\n  }\n}\n"
    after: str = fix_text(PROPERTY, before, 5, 5)
    Assertion.eq(after, "class A {\n  constructor(private readonly x: number) {}\n}\n", "parameter property")
    Assertion.eq(fix_text(PROPERTY, after, 2, 3), after, "idempotent")
    assert_fixed("/** A. */\nexport " + before, "/** A. */\nexport " + after, "TSGOOGLE-C14")
    Assertion.eq(fix_text(PROPERTY, "class A extends B {\n  x: number;\n  y = 1;\n\n  constructor(x: number) {\n    super();\n    this.x = x;\n    f();\n  }\n}\n", 7, 5),
                 "class A extends B {\n  y = 1;\n\n  constructor(public x: number) {\n    super();\n    f();\n  }\n}\n", "after super, public")
    _refused(PROPERTY, [
        ("class A {\n  /** X. */\n  x: number;\n\n  constructor(x: number) {\n    this.x = x;\n  }\n}\n", 6, 5, "JSDoc"),
        ("class A {\n  x: number;\n\n  constructor(y: number) {\n    this.x = y;\n  }\n}\n", 5, 5, "other name"),
        ("class A {\n  x: number;\n\n  constructor(x: 1) {\n    this.x = x;\n  }\n}\n", 5, 5, "other type"),
        ("class A {\n  x: number;\n\n  constructor(x: number) {\n    x++;\n    this.x = x;\n  }\n}\n", 6, 5, "written, after code"),
    ])


def JT_move_field_initializer() -> None:
    """
        A literal assigned at the top of the constructor moves to its field (TSGOOGLE-C16, plan 28 T-50); a
        constructor left empty without parameters goes, one with parameters gets `{}`; idempotent; refused for a value
        that is not a literal, a field read by another initializer and an assignment after other code.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "class A {\n  y: string;\n\n  constructor() {\n    this.y = 'a';\n  }\n}\n"
    after: str = fix_text(INITIALIZER, before, 5, 5)
    Assertion.eq(after, "class A {\n  y: string = 'a';\n}\n", "moved, constructor removed")
    Assertion.eq(fix_text(INITIALIZER, after, 2, 3), after, "idempotent")
    Assertion.eq(fix_text(INITIALIZER, "class A {\n  y: string;\n\n  constructor(private z: number) {\n    this.y = 'a';\n  }\n}\n", 5, 5),
                 "class A {\n  y: string = 'a';\n\n  constructor(private z: number) {}\n}\n", "body emptied")
    _refused(INITIALIZER, [
        ("class A {\n  y: number;\n\n  constructor(v: number) {\n    this.y = v;\n  }\n}\n", 5, 5, "parameter"),
        ("class A {\n  y: number[];\n\n  constructor() {\n    this.y = [];\n  }\n}\n", 5, 5, "allocation"),
        ("class A {\n  y: number;\n  z = this.y;\n\n  constructor() {\n    this.y = 1;\n  }\n}\n", 6, 5, "read by an initializer"),
        ("class A {\n  y: number;\n\n  constructor() {\n    f(this);\n    this.y = 1;\n  }\n}\n", 6, 5, "after other code"),
    ])


def JT_static_receiver() -> None:
    """
        `this` in a static method becomes the class name (TSGOOGLE-C9, plan 28 T-54); idempotent; refused for an
        anonymous class expression and a class name hidden where `this` stands.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "class A {\n  static n = 1;\n\n  static f(): number {\n    return this.n;\n  }\n}\n"
    after: str = fix_text(RECEIVER, before, 5, 12)
    Assertion.eq(after, before.replace("this.n", "A.n"), "named")
    Assertion.eq(fix_text(RECEIVER, after, 5, 12), after, "idempotent")
    assert_fixed("/** A. */\nexport " + before.replace("static n", "/** N. */\n  static n").replace("static f", "/** F. */\n  static f"),
                 "/** A. */\nexport " + after.replace("static n", "/** N. */\n  static n").replace("static f", "/** F. */\n  static f"), "TSGOOGLE-C9")
    _refused(RECEIVER, [
        ("const A = class {\n  static n = 1;\n\n  static f(): number {\n    return this.n;\n  }\n};\n", 5, 12, "anonymous"),
        ("class A {\n  static n = 1;\n\n  static f(): number {\n    const A = 2;\n    return this.n + A;\n  }\n}\n", 6, 12, "hidden name"),
        ("class A {\n  n = 1;\n\n  f(): number {\n    return this.n;\n  }\n}\n", 5, 12, "not static"),
    ])


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.classes (plan 28, T-49, T-50, T-54).
JTT_TYPESCRIPT_UNITS_Fixers_Classes: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Classes.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Classes.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Classes))
