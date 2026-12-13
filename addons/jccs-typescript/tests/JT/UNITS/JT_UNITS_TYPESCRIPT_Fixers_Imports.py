from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.fixers.imports import FIXERS, ValueImport, import_table
from jccs_typescript.scopes import scopes

from ..helpers import analyse, assert_fixed, fix_text, suite_exit_code


# The fixer under test.
FIXER: ValueImport = ValueImport()


def JT_fixers_declared() -> None:
    """
        The family declares `value_import`, `export_declaration`, `require_to_import`, `hoist_import_type` and
        `relative_specifier` for `typescript`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["value_import", "export_declaration", "require_to_import", "hoist_import_type", "relative_specifier"], "kinds")
    Assertion.eq(FIXER.languages, ("typescript",), "language")


def JT_import_table() -> None:
    """
        `import_table` lists every imported name with its module, imported name or form, and whether it is type-only.

        Returns
        ----------
        None
            Nothing.
    """
    unit = analyse("import type D from './d';\nimport {type A, B as C} from './m';\nimport * as N from './n';\n")
    Assertion.eq(import_table(scopes(unit)), {"D": ("./d", "default", True), "A": ("./m", "A", True), "C": ("./m", "B", False), "N": ("./n", "namespace", False)},
                 "table")


def JT_value_import() -> None:
    """
        `value_import` (TSGOOGLE-S17, plan 28 T-39) drops `type` from a declaration with one name, a default import
        and an inline specifier, moves one specifier of `import type {...}` to the value import of the same module or
        to a new import line, keeps the other names type-only, and a second pass proposes nothing; the `google`
        preset loses the finding and gains none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "import type {Foo} from './foo';\n\n/** The foo. */\nexport const f = new Foo();\n"
    after: str = fix_text(FIXER, before, 4, 22)
    Assertion.eq(after, "import {Foo} from './foo';\n\n/** The foo. */\nexport const f = new Foo();\n", "single name")
    Assertion.eq(fix_text(FIXER, after, 4, 22), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-S17")
    Assertion.eq(fix_text(FIXER, "import type D from './d';\nnew D();\n", 2, 5), "import D from './d';\nnew D();\n", "default import")
    Assertion.eq(fix_text(FIXER, "import {type Foo, B} from './foo';\nnew Foo(B);\n", 2, 5), "import {Foo, B} from './foo';\nnew Foo(B);\n", "inline type")
    split: str = "import type {A, Foo} from './foo';\n\nnew Foo();\nlet a: A;\n"
    Assertion.eq(fix_text(FIXER, split, 3, 5), "import type {A} from './foo';\nimport {Foo} from './foo';\n\nnew Foo();\nlet a: A;\n", "new line")
    merged: str = "import type {Foo, A} from './foo';\nimport {B} from './foo';\n\nnew Foo(B);\nlet a: A;\n"
    Assertion.eq(fix_text(FIXER, merged, 4, 5), "import type {A} from './foo';\nimport {B, Foo} from './foo';\n\nnew Foo(B);\nlet a: A;\n", "merged")


def JT_value_import_refusals() -> None:
    """
        `value_import` leaves alone a declaration with a comment, a name already imported as a value, and a position
        that is not a value use of a type-only import.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, int, int, str]] = [
        ("import type {Foo /* why */} from './foo';\nnew Foo();\n", 2, 5, "comment"),
        ("import {Foo} from './foo';\nnew Foo();\n", 2, 5, "value import"),
        ("import type {Foo} from './foo';\nlet f: Foo;\n", 2, 8, "type use"),
    ]
    for text, line, column, label in cases:
        Assertion.eq(fix_text(FIXER, text, line, column), text, label)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.fixers.imports: the import editor and value_import (plan 28, T-39 and TS5).
JTT_TYPESCRIPT_UNITS_Fixers_Imports: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Imports.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Imports.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Imports))
