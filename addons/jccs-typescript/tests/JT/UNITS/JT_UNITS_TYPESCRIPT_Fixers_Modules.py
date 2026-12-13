from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.fixers import FixContext
from jccs_typescript.fixers.imports import ExportDeclaration, HoistImportType, RelativeSpecifier, RequireToImport, add_import, relative_specifier
from jccs_typescript.fixers.proofs import reorder_proof
from jccs_typescript.fixers.structure import FIXERS, MoveItems

from ..helpers import analyse, assert_fixed, fix_text, preset_codes, source, suite_exit_code, unsafe_fix_run


# The fixers under test (plan 28, T-40, T-43 to T-46).
EXPORT: ExportDeclaration = ExportDeclaration()
REQUIRE: RequireToImport = RequireToImport()
HOIST: HoistImportType = HoistImportType()
RELATIVE: RelativeSpecifier = RelativeSpecifier()
MOVE: MoveItems = MoveItems()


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


def JT_structure_declared() -> None:
    """
        The structure family declares `move_items` for `typescript`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([fixer.kind for fixer in FIXERS], ["move_items"], "kinds")
    Assertion.eq(MOVE.languages, ("typescript",), "language")


def JT_add_import() -> None:
    """
        The import editor (TS5) adds a name to the braces of an import of the same module and form, else writes a new
        line after the import section, else before the first statement after the `@fileoverview` with a blank line.

        Returns
        ----------
        None
            Nothing.
    """
    def edited(text: str, type_only: bool) -> str:
        """
            Text after adding `Foo` from `'./a'`.

            Parameters
            ----------
            text : str
                The file.
            type_only : bool
                Whether the import is type-only.

            Returns
            ----------
            str
                The new text.
        """
        result: str = text
        for edit in sorted(add_import(analyse(text), "'./a'", "Foo", type_only, "\n"), key=lambda item: item.start, reverse=True):
            result = result[:edit.start] + edit.replacement + result[edit.end:]
        return result

    Assertion.eq(edited("import type {Bar} from './a';\n\nx;\n", True), "import type {Bar, Foo} from './a';\n\nx;\n", "merged")
    Assertion.eq(edited("import {Bar} from './a';\n\nx;\n", True), "import {Bar} from './a';\nimport type {Foo} from './a';\n\nx;\n", "other form")
    Assertion.eq(edited("/** @fileoverview F. */\n\n/** X. */\nx;\n", False), "/** @fileoverview F. */\n\nimport {Foo} from './a';\n\n/** X. */\nx;\n", "no section")


def JT_export_declaration() -> None:
    """
        A local type the exported API uses gets `export` (TSGOOGLE-S14, plan 28 T-40), an interface or a type alias;
        idempotent; refused for `declare`, a merged declaration and a name already exported.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/** Options. */\ninterface Options {\n  verbose: boolean;\n}\n\n/** Runs. */\nexport function run(options: Options): void {}\n"
    after: str = fix_text(EXPORT, before, 7, 30)
    Assertion.eq(after, before.replace("interface Options", "export interface Options"), "exported")
    Assertion.eq(fix_text(EXPORT, after, 7, 30), after, "idempotent")
    Assertion.eq(fix_text(EXPORT, "type O = {v: 1};\n\nexport function run(o: O): void {}\n", 3, 24), "export type O = {v: 1};\n\nexport function run(o: O): void {}\n", "type alias")
    _refused(EXPORT, [
        ("declare interface O {\n  v: boolean;\n}\n\nexport function run(o: O): void {}\n", 5, 24, "declare"),
        ("interface O {\n  v: boolean;\n}\ninterface O {\n  w: boolean;\n}\n\nexport function run(o: O): void {}\n", 8, 24, "merged"),
        ("interface O {\n  v: boolean;\n}\nexport {O as P};\nexport function run(o: O): void {}\n", 5, 24, "already exported"),
    ])


def JT_require_to_import() -> None:
    """
        `import x = require('m')` and `const x = require('m')` become `import * as x`, a destructuring becomes named
        imports (TSGOOGLE-S23, TSGOOGLE-S24, plan 28 T-43), in place after imports or moved to the import section;
        idempotent; refused for a called module, `export import`, a nested `require`, a script file and a default in
        the pattern.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "import b = require('b');\n\nexport const x = b.y;\n"
    after: str = fix_text(REQUIRE, before, 1, 1)
    Assertion.eq(after, "import * as b from 'b';\n\nexport const x = b.y;\n", "import equals")
    Assertion.eq(fix_text(REQUIRE, after, 1, 1), after, "idempotent")
    assert_fixed("/** @fileoverview F. */\n\n" + before.replace("export", "/** X. */\nexport"),
                 "/** @fileoverview F. */\n\n" + after.replace("export", "/** X. */\nexport"), "TSGOOGLE-S23")
    Assertion.eq(fix_text(REQUIRE, "import {a} from './a';\nconst {d, e: f} = require('d');\nexport const x = [a, d, f];\n", 2, 19),
                 "import {a} from './a';\nimport {d, e as f} from 'd';\nexport const x = [a, d, f];\n", "pattern")
    Assertion.eq(fix_text(REQUIRE, "import {a} from './a';\n\nexport const x = a;\nconst c = require('c');\nexport const y = c.z;\n", 4, 11),
                 "import {a} from './a';\nimport * as c from 'c';\n\nexport const x = a;\nexport const y = c.z;\n", "moved to the import section")
    _refused(REQUIRE, [
        ("import b = require('b');\nexport const x = b();\n", 1, 1, "called"),
        ("export import b = require('b');\n", 1, 8, "export import"),
        ("import {a} from './a';\nif (a) {\n  const c = require('c');\n}\n", 3, 13, "nested"),
        ("const c = require('c');\nconsole.log(c);\n", 1, 11, "script file"),
        ("import {a} from './a';\nconst {d = 1} = require('d');\n", 2, 17, "default in the pattern"),
    ])


def JT_hoist_import_type() -> None:
    """
        `import('./a').Foo<T>` becomes `Foo<T>` with `import type {Foo} from './a'` added, merged into an `import type`
        of the module, or an existing import of `Foo` reused (TSGOOGLE-S19, plan 28 T-44); idempotent; refused without
        a member, for `typeof import`, a dotted member and a name collision.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "/** X. */\nexport let x: import('./a').Foo<string>;\n"
    after: str = fix_text(HOIST, before, 2, 15)
    Assertion.eq(after, "import type {Foo} from './a';\n\n/** X. */\nexport let x: Foo<string>;\n", "added")
    Assertion.eq(fix_text(HOIST, after, 4, 15), after, "idempotent")
    assert_fixed(before, after, "TSGOOGLE-S19")
    Assertion.eq(fix_text(HOIST, "import type {Bar} from './a';\n\nlet x: import('./a').Foo;\nexport {x};\n", 3, 8),
                 "import type {Bar, Foo} from './a';\n\nlet x: Foo;\nexport {x};\n", "merged")
    Assertion.eq(fix_text(HOIST, "import type {Foo} from './a';\n\nlet x: import('./a').Foo;\nexport {x};\n", 3, 8),
                 "import type {Foo} from './a';\n\nlet x: Foo;\nexport {x};\n", "reused")
    _refused(HOIST, [
        ("let y: typeof import('./a');\n", 1, 15, "typeof"),
        ("let z: import('./a').ns.Bar;\n", 1, 8, "dotted member"),
        ("interface Foo {}\nlet x: import('./a').Foo;\nexport {x};\n", 2, 8, "collision"),
        ("import {Foo} from './b';\nlet x: import('./a').Foo;\nexport {x};\n", 2, 8, "import of another module"),
    ])


def JT_relative_specifier() -> None:
    """
        The relative specifier of a project file keeps the extension style of the original and drops `/index` for a
        folder import (plan 28, T-45); without a project index, or without the `target` data (TS9), the fixer refuses.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(relative_specifier("src/app/main.ts", "src/app/util.ts", "@app/util"), "./util", "same folder")
    Assertion.eq(relative_specifier("src/app/main.ts", "src/lib/util.ts", "@lib/util.js"), "../lib/util.js", "extension kept")
    Assertion.eq(relative_specifier("src/app/main.ts", "src/lib/index.ts", "@lib"), "../lib", "folder import")
    Assertion.eq(relative_specifier("src/main.ts", "src/lib/index.ts", "src/lib/index"), "./lib/index", "index named")
    text: str = "import {util} from '@app/util';\n"
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=1, column=20), data=MappingProxyType({"module": "@app/util", "target": "src/app/util.ts"}))
    context: FixContext = FixContext(source(text, "src/app/main.ts"), None, diagnostic, MappingProxyType({}))
    Assertion.eq(RELATIVE.propose(context), (), "no project index")


def JT_move_items() -> None:
    """
        A misplaced import moves after the last import before the code (or before the code with a blank line), the
        `@fileoverview` above what must follow it, attached comments move along, and (TSCORE-T2) a type alias or an
        interface goes above the code (plan 28, T-46); idempotent; a `--fix --unsafe-fixes` run of the `google`
        example leaves no TSGOOGLE-S1 finding and adds none.

        Returns
        ----------
        None
            Nothing.
    """
    before: str = "import {a} from './a';\n\nexport const x = a;\n// The b module.\nimport {b} from './b';\n\nexport const y = b;\n"
    after: str = fix_text(MOVE, before, 5, 1)
    Assertion.eq(after, "import {a} from './a';\n// The b module.\nimport {b} from './b';\n\nexport const x = a;\n\nexport const y = b;\n", "import moved")
    Assertion.eq(fix_text(MOVE, after, 3, 1), after, "idempotent")
    Assertion.eq(fix_text(MOVE, "export const greeting = 1;\nimport {join} from './join';\n", 2, 1),
                 "import {join} from './join';\n\nexport const greeting = 1;\n", "before the code")
    Assertion.eq(fix_text(MOVE, "export const origin = 0;\n\nexport interface Point {\n  x: number;\n}\n", 3, 18),
                 "export interface Point {\n  x: number;\n}\n\nexport const origin = 0;\n", "type first")
    example: str = "export const greeting = join('hello', 'world');\nimport {join} from './join';\n/** @fileoverview Greeting helpers. */\n"
    found: dict[str, int] = preset_codes(example)
    fixed, kinds, left = unsafe_fix_run(example)
    Assertion(fixed.startswith("/** @fileoverview Greeting helpers. */\n\nimport {join} from './join';\n\n"), "google run order")
    Assertion.eq((found.get("TSGOOGLE-S1"), left.get("TSGOOGLE-S1")), (2, None), "TSGOOGLE-S1 fixed")
    Assertion("move_items" in kinds, "move_items applied")
    Assertion.eq({code: count for code, count in left.items() if count > found.get(code, 0)}, {}, "no new finding")


def JT_move_items_refusals() -> None:
    """
        No move for a class, an import after another misplaced import (side-effect order), an item in place, and an
        item sharing its line; `reorder_proof` refuses a change of the code order.

        Returns
        ----------
        None
            Nothing.
    """
    _refused(MOVE, [
        ("export const origin = 0;\n\nexport class Point {}\n", 3, 14, "class"),
        ("import {a} from './a';\n\nexport const x = a;\nimport {c} from './c';\nimport {b} from './b';\n", 5, 1, "second misplaced import"),
        ("import {a} from './a';\n\nexport const x = a;\n", 1, 1, "in place"),
        ("export const x = 1; import {a} from './a';\n", 1, 21, "shared line"),
    ])
    Assertion(reorder_proof(analyse("const a = 1;\nconst b = 2;\n"), analyse("const b = 2;\nconst a = 1;\n")) is not None, "code order refused")
    Assertion(reorder_proof(analyse("import './a';\nimport './b';\n"), analyse("import './b';\nimport './a';\n")) is not None, "import order refused")
    Assertion(reorder_proof(analyse("const a = 1;\ntype T = 1;\n"), analyse("type T = 1;\nconst a = 1;\n")) is None, "type moved")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the module fixers (jccs_typescript.fixers.imports and structure; plan 28, T-40, T-43 to T-46, TS4 to TS6).
JTT_TYPESCRIPT_UNITS_Fixers_Modules: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Fixers_Modules.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Fixers_Modules.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Fixers_Modules))
